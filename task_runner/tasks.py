import collections
import io
import logging
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from celery import shared_task
from django.conf import settings
from django.core.management import call_command
from .base import TrackedTask

logger = logging.getLogger(__name__)

MAX_OUTPUT_LINES = 500
MAX_LINE_LENGTH = 4096
PROGRESS_FLUSH_INTERVAL_SEC = 0.25
READER_POLL_INTERVAL_SEC = 0.1
TERMINATE_GRACE_SECONDS = 2.0


class TaskLogStream(io.StringIO):
    """Custom stream that redirects command stdout/stderr to a TrackedTask live log."""

    def __init__(self, task_instance, initial_progress=10, max_progress=95):
        super().__init__()
        self.task_instance = task_instance
        self.current_progress = initial_progress
        self.max_progress = max_progress

    def write(self, s):
        ret = super().write(s)
        stripped = s.strip()
        if stripped:
            # Advance progress incrementally as output arrives
            if self.current_progress < self.max_progress:
                self.current_progress += 2
            self.task_instance.update_job_progress(
                percent=min(self.max_progress, self.current_progress),
                log_line=stripped,
            )
        return ret


@shared_task(base=TrackedTask, bind=True, name="task_runner.run_auto_translate")
def run_auto_translate(
    self,
    lang=None,
    backend="mymemory",
    no_fuzzy=False,
    skip_mismatched_fuzzy=False,
    no_compile=False,
    max_entries=None,
    delay=0.15,
):
    """
    Executes the auto_translate catalog localization command in the background,
    streaming progress and translation logs live via WebSocket.
    """
    self.update_job_progress(5, f"Starting auto-translate with backend '{backend}'...")
    stream = TaskLogStream(self, initial_progress=10, max_progress=95)

    options = {
        "backend": backend,
        "no_fuzzy": no_fuzzy,
        "skip_mismatched_fuzzy": skip_mismatched_fuzzy,
        "no_compile": no_compile,
        "delay": delay,
        "stdout": stream,
        "stderr": stream,
    }
    if lang:
        options["lang"] = lang
    if max_entries:
        options["max"] = int(max_entries)

    try:
        call_command("auto_translate", **options)
        self.update_job_progress(100, "Auto-translate completed successfully.")
        return {"status": "success", "backend": backend, "lang": lang}
    except Exception as exc:
        self.update_job_progress(100, f"Auto-translate failed: {exc}")
        raise


@shared_task(base=TrackedTask, bind=True, name="task_runner.run_collectstatic")
def run_collectstatic(self, clear=False):
    """
    Collects static files into STATIC_ROOT in the background, streaming output lines.
    """
    self.update_job_progress(5, "Starting background static file collection...")
    stream = TaskLogStream(self, initial_progress=10, max_progress=95)

    options = {
        "interactive": False,
        "stdout": stream,
        "stderr": stream,
    }
    if clear:
        options["clear"] = True

    try:
        call_command("collectstatic", **options)
        self.update_job_progress(100, "Static files collected successfully.")
        return {"status": "success"}
    except Exception as exc:
        self.update_job_progress(100, f"Collectstatic failed: {exc}")
        raise


def _strip_windows_outer_quotes(token):
    """Strip one balanced pair of outer quotes left by Windows shlex(posix=False)."""
    if len(token) >= 2 and token[0] == token[-1] and token[0] in ('"', "'"):
        return token[1:-1]
    return token


def _parse_command_args(command):
    """Parse a string or sequence command into a non-empty argv list (no shell)."""
    if isinstance(command, str):
        if sys.platform == "win32":
            args = [_strip_windows_outer_quotes(t) for t in shlex.split(command, posix=False)]
        else:
            args = shlex.split(command, posix=True)
    elif isinstance(command, (list, tuple)):
        args = [str(part) for part in command]
    else:
        raise ValueError("Command must be a string or sequence of arguments.")
    if not args or not args[0]:
        raise ValueError("Command cannot be empty.")
    return args


def _build_script_env():
    """Build subprocess env with active virtualenv bin directory prepended to PATH."""
    env = os.environ.copy()
    venv_bin = Path(sys.executable).parent
    env["PATH"] = str(venv_bin) + os.pathsep + env.get("PATH", "")
    env["VIRTUAL_ENV"] = str(venv_bin.parent)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _terminate_process(process):
    """Gracefully terminate a runaway subprocess, escalating to kill if needed."""
    if process is None or process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=TERMINATE_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        try:
            process.wait(timeout=TERMINATE_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            logger.warning("Process %s did not exit after kill().", getattr(process, "pid", "?"))
    except OSError as exc:
        logger.warning("Error terminating process: %s", exc)


def _drain_stdout_into_buffer(process, pending_lines, state, data_ready, lock, stop_event):
    """Background reader pushing bounded stdout lines to a shared deque."""
    try:
        if process.stdout is None:
            return
        while not stop_event.is_set():
            raw_line = process.stdout.readline()
            if not raw_line:
                break
            line = raw_line.rstrip()[:MAX_LINE_LENGTH]
            with lock:
                if len(pending_lines) == pending_lines.maxlen:
                    state["dropped"] += 1
                pending_lines.append(line)
            data_ready.set()
    except (OSError, ValueError) as exc:
        logger.debug("Stdout reader exited: %s", exc)
    finally:
        with lock:
            state["eof"] = True
        data_ready.set()


def _flush_pending_output(task_instance, pending_lines, output_lines, state, lock, progress_state, force=False):
    """Emit throttled progress/log batch from pending_lines onto the main task thread."""
    now = time.monotonic()
    last_flush = progress_state["last_flush"]
    if not force and last_flush is not None and (now - last_flush) < PROGRESS_FLUSH_INTERVAL_SEC:
        return False
    with lock:
        if not pending_lines:
            return False
        batch = list(pending_lines)
        pending_lines.clear()
        dropped = state["dropped"]
        state["dropped"] = 0
    progress_state["line_count"] += len(batch)
    progress_state["dropped_total"] += dropped
    output_lines.extend(batch)
    progress_state["last_flush"] = now
    chunk = "\n".join(batch)
    if dropped:
        chunk = f"[... {dropped} line(s) dropped to bound memory ...]\n{chunk}"
    percent = min(90, 10 + (progress_state["line_count"] * 5))
    task_instance.update_job_progress(percent, chunk)
    return True


def _monitor_process_output(task_instance, process, pending_lines, output_lines, state, data_ready, lock, timeout):
    """Wait for subprocess EOF while enforcing real wall-clock timeout via monotonic clock."""
    deadline = (time.monotonic() + float(timeout)) if timeout is not None else None
    progress_state = {"last_flush": None, "line_count": 0, "dropped_total": 0}
    while True:
        _flush_pending_output(task_instance, pending_lines, output_lines, state, lock, progress_state, force=False)
        with lock:
            eof = state["eof"]
            has_pending = bool(pending_lines)
            if not eof and not has_pending:
                data_ready.clear()
        if eof and not has_pending:
            break
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _flush_pending_output(task_instance, pending_lines, output_lines, state, lock, progress_state, force=True)
                _terminate_process(process)
                err_msg = f"Process timed out after {timeout}s"
                task_instance.update_job_progress(100, err_msg)
                raise TimeoutError(err_msg)
            wait_for = min(READER_POLL_INTERVAL_SEC, remaining)
        else:
            wait_for = READER_POLL_INTERVAL_SEC
        if not eof and not has_pending:
            data_ready.wait(timeout=wait_for)
    _flush_pending_output(task_instance, pending_lines, output_lines, state, lock, progress_state, force=True)
    return progress_state


def _close_process_pipes(process, reader, stop_event):
    """Stop reader thread, terminate lingering process, and close stdio pipes."""
    stop_event.set()
    if process is not None and process.poll() is None:
        _terminate_process(process)
    if reader is not None and reader.is_alive():
        reader.join(timeout=TERMINATE_GRACE_SECONDS)
    if process is None:
        return
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is not None and not stream.closed:
            try:
                stream.close()
            except (OSError, ValueError):
                pass


def _write_stdin_safely(process, stdin_data):
    """Write optional stdin payload and close stdin handle."""
    if stdin_data and process.stdin:
        try:
            process.stdin.write(stdin_data)
            process.stdin.close()
        except OSError as exc:
            logger.warning("Error writing stdin to process: %s", exc)


def _resolve_command_and_env(command):
    """Parse argv without a shell, build venv-aware env, and resolve executable."""
    args = _parse_command_args(command)
    env = _build_script_env()
    resolved_exe = shutil.which(args[0], path=env["PATH"])
    if resolved_exe:
        args[0] = resolved_exe
    return args, env


@shared_task(base=TrackedTask, bind=True, name="task_runner.run_external_script")
def run_external_script(self, command, stdin_data=None, timeout=300):
    """Executes an external script without a shell, streaming bounded throttled output."""
    if timeout is not None and timeout < 0:
        raise ValueError("timeout must be non-negative")
    self.update_job_progress(5, f"Executing script: {command}")
    args, env = _resolve_command_and_env(command)
    pending_lines = collections.deque(maxlen=MAX_OUTPUT_LINES)
    output_lines = collections.deque(maxlen=MAX_OUTPUT_LINES)
    state = {"eof": False, "dropped": 0}
    lock, data_ready, stop_event = threading.Lock(), threading.Event(), threading.Event()
    process, reader = None, None
    try:
        process = subprocess.Popen(
            args, stdin=subprocess.PIPE if stdin_data else None,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, shell=False, env=env, cwd=str(settings.BASE_DIR),
        )
        _write_stdin_safely(process, stdin_data)
        reader = threading.Thread(
            target=_drain_stdout_into_buffer,
            args=(process, pending_lines, state, data_ready, lock, stop_event),
            daemon=True,
        )
        reader.start()
        stats = _monitor_process_output(self, process, pending_lines, output_lines, state, data_ready, lock, timeout)
        exit_code = process.wait(timeout=TERMINATE_GRACE_SECONDS)
    finally:
        _close_process_pipes(process, reader, stop_event)
    if exit_code != 0:
        err_msg = f"Process exited with non-zero status code: {exit_code}"
        self.update_job_progress(100, err_msg)
        raise RuntimeError(err_msg)
    self.update_job_progress(100, "Script completed successfully.")
    return {
        "status": "success", "exit_code": exit_code,
        "lines_emitted": stats["line_count"], "lines_retained": len(output_lines),
        "lines_dropped": stats["dropped_total"],
    }
