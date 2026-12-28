import pytest
from unittest.mock import patch
from django.contrib.auth import get_user_model
from channels.testing import WebsocketCommunicator
from enterprise_website.routing import application

from task_runner.models import TaskJob
from task_runner.tasks import run_auto_translate, run_collectstatic, run_external_script
from task_runner.base import TrackedTask
from celery import shared_task

User = get_user_model()


@pytest.fixture
def staff_user(db):
    user = User.objects.create_user(
        username="admin_tester",
        email="admin@example.com",
        password="TestPassword123!",
        is_staff=True,
    )
    return user


@pytest.fixture
def regular_user(db):
    user = User.objects.create_user(
        username="regular_tester",
        email="user@example.com",
        password="TestPassword123!",
        is_staff=False,
    )
    return user


@pytest.fixture
def sample_job(db, staff_user):
    return TaskJob.objects.create(
        task_id="test-task-uuid-1234",
        name="Sample Background Task",
        status=TaskJob.Status.PENDING,
        progress=0,
        log_output="Task registered.",
        created_by=staff_user,
    )


@pytest.mark.django_db
class TestTaskJobModel:
    """Tests for the TaskJob model lifecycle, state transitions, and logging."""

    def test_task_job_defaults(self, sample_job):
        assert sample_job.status == TaskJob.Status.PENDING
        assert sample_job.progress == 0
        assert "Sample Background Task" in str(sample_job)
        assert sample_job.to_dict()["task_id"] == "test-task-uuid-1234"
        assert sample_job.to_dict()["created_by"] == "admin_tester"

    def test_update_progress(self, sample_job):
        sample_job.update_progress(45, log_line="Processed batch 1")
        sample_job.refresh_from_db()
        assert sample_job.progress == 45
        assert "Processed batch 1" in sample_job.log_output

        # Clamp boundaries
        sample_job.update_progress(150)
        assert sample_job.progress == 100
        sample_job.update_progress(-20)
        assert sample_job.progress == 0

    def test_mark_started_and_success(self, sample_job):
        sample_job.mark_started(log_line="Worker started processing")
        sample_job.refresh_from_db()
        assert sample_job.status == TaskJob.Status.RUNNING
        assert "Worker started processing" in sample_job.log_output

        sample_job.mark_success(result={"files": 42}, log_line="Done!")
        sample_job.refresh_from_db()
        assert sample_job.status == TaskJob.Status.SUCCESS
        assert sample_job.progress == 100
        assert '{"files": 42}' in sample_job.result_data
        assert "Done!" in sample_job.log_output

    def test_mark_failure(self, sample_job):
        sample_job.mark_failure(error="Connection timed out", traceback_str="Traceback details...")
        sample_job.refresh_from_db()
        assert sample_job.status == TaskJob.Status.FAILURE
        assert sample_job.error_message == "Connection timed out"
        assert "[ERROR] Traceback details..." in sample_job.log_output


@pytest.mark.django_db
class TestTrackedTaskAndCelery:
    """Tests for TrackedTask Celery base class and example background tasks."""

    def test_tracked_task_success(self):
        @shared_task(base=TrackedTask, bind=True, name="test.dummy_success")
        def dummy_task(self):
            self.update_job_progress(50, "Working...")
            return "SUCCESS_RESULT"

        # Run synchronously in eager mode
        res = dummy_task.apply()
        assert res.get() == "SUCCESS_RESULT"

        job = TaskJob.objects.filter(name="test.dummy_success").first()
        assert job is not None
        assert job.status == TaskJob.Status.SUCCESS
        assert job.progress == 100
        assert "Working..." in job.log_output

    def test_tracked_task_failure(self):
        @shared_task(base=TrackedTask, bind=True, name="test.dummy_failure")
        def failing_task(self):
            raise ValueError("Intentional crash for testing")

        with pytest.raises(ValueError, match="Intentional crash for testing"):
            failing_task.apply()

        job = TaskJob.objects.filter(name="test.dummy_failure").first()
        assert job is not None
        assert job.status == TaskJob.Status.FAILURE
        assert "Intentional crash for testing" in job.error_message

    @patch("task_runner.tasks.call_command")
    def test_run_collectstatic_task(self, mock_call):
        res = run_collectstatic.apply(kwargs={"clear": False})
        assert res.get() == {"status": "success"}
        mock_call.assert_called_once()
        job = TaskJob.objects.filter(name="task_runner.run_collectstatic").first()
        assert job.status == TaskJob.Status.SUCCESS

    @patch("task_runner.tasks.call_command")
    def test_run_auto_translate_task(self, mock_call):
        res = run_auto_translate.apply(kwargs={"lang": "es", "backend": "mymemory", "max_entries": 3})
        assert res.get()["status"] == "success"
        mock_call.assert_called_once()
        job = TaskJob.objects.filter(name="task_runner.run_auto_translate").first()
        assert job.status == TaskJob.Status.SUCCESS

    def test_run_external_script_task_success(self):
        # Run a quick python echo command
        res = run_external_script.apply(args=['python -c "print(\'Hello Celery\')"'])
        assert res.get()["status"] == "success"
        assert res.get()["exit_code"] == 0

        job = TaskJob.objects.filter(name="task_runner.run_external_script").first()
        assert job is not None
        assert job.status == TaskJob.Status.SUCCESS
        assert "Hello Celery" in job.log_output

    def test_run_external_script_task_failure(self):
        with pytest.raises(RuntimeError):
            run_external_script.apply(args=['python -c "import sys; sys.exit(42)"'])

        job = TaskJob.objects.filter(name="task_runner.run_external_script").latest("created_at")
        assert job.status == TaskJob.Status.FAILURE
        assert "42" in job.error_message or "42" in job.log_output


@pytest.mark.django_db(transaction=True)
class TestTaskProgressConsumer:
    """Tests for Django Channels TaskProgressConsumer WebSocket communication."""

    def test_websocket_connect_and_receive_snapshot(self, client, staff_user):
        import asyncio

        client.force_login(staff_user)
        session_key = client.cookies["sessionid"].value
        headers = [(b"cookie", f"sessionid={session_key}".encode("ascii"))]

        job = TaskJob.objects.create(
            task_id="ws-task-uuid-999",
            name="WebSocket Streaming Job",
            status=TaskJob.Status.RUNNING,
            progress=40,
            log_output="Initial line\n",
        )

        async def _test():
            communicator = WebsocketCommunicator(
                application,
                "ws/tasks/ws-task-uuid-999/",
                headers=headers,
            )
            connected, _ = await communicator.connect()
            assert connected is True

            # First message should be the initial snapshot
            response = await communicator.receive_json_from(timeout=3)
            assert response["task_id"] == "ws-task-uuid-999"
            assert response["status"] == "RUNNING"
            assert response["progress"] == 40
            assert "Initial line" in response["log_output"]

            # Test live broadcast update
            from asgiref.sync import sync_to_async
            await sync_to_async(job.update_progress)(65, log_line="New streaming log")
            broadcast_msg = await communicator.receive_json_from(timeout=3)
            assert broadcast_msg["progress"] == 65
            assert "New streaming log" in broadcast_msg["log_output"]

            await communicator.disconnect()

        asyncio.run(_test())


@pytest.mark.django_db
class TestRunExternalScriptHardening:
    """Hardening tests for shell=False, real timeouts, pipe cleanup, and bounded buffering."""

    def test_never_invokes_popen_with_shell_true(self):
        import subprocess as sp
        captured = {}
        real_popen = sp.Popen

        def spy_popen(*args, **kwargs):
            captured["shell"] = kwargs.get("shell")
            captured["args"] = args[0]
            return real_popen(*args, **kwargs)

        with patch("task_runner.tasks.subprocess.Popen", side_effect=spy_popen):
            res = run_external_script.apply(args=['python -c "print(\'no shell\')"'])
        assert res.get()["status"] == "success"
        assert captured["shell"] is False
        assert isinstance(captured["args"], list)

    def test_timeout_terminates_process_and_closes_pipes(self):
        import subprocess as sp
        import sys
        import time

        created = {}
        real_popen = sp.Popen

        def spy_popen(*args, **kwargs):
            proc = real_popen(*args, **kwargs)
            created["proc"] = proc
            return proc

        cmd = [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"]
        started = time.monotonic()
        with patch("task_runner.tasks.subprocess.Popen", side_effect=spy_popen):
            with pytest.raises(TimeoutError, match="timed out"):
                run_external_script.apply(args=[cmd], kwargs={"timeout": 0.6})
        elapsed = time.monotonic() - started
        assert elapsed < 5.0
        proc = created["proc"]
        assert proc.poll() is not None
        assert proc.stdout is None or proc.stdout.closed

        job = TaskJob.objects.filter(name="task_runner.run_external_script").latest("created_at")
        assert job.status == TaskJob.Status.FAILURE
        assert "timed out" in job.error_message.lower()

    def test_output_buffer_is_bounded_and_progress_is_throttled(self, monkeypatch):
        import sys
        from task_runner import tasks as task_mod

        monkeypatch.setattr(task_mod, "MAX_OUTPUT_LINES", 20)
        monkeypatch.setattr(task_mod, "PROGRESS_FLUSH_INTERVAL_SEC", 10.0)
        update_calls = []
        orig_update = TrackedTask.update_job_progress

        def spy_update(self_task, percent, log_line=None):
            update_calls.append((percent, log_line))
            return orig_update(self_task, percent, log_line=log_line)

        cmd = [sys.executable, "-c", "for i in range(120): print(f'line-{i}')"]
        with patch.object(TrackedTask, "update_job_progress", spy_update):
            result = run_external_script.apply(args=[cmd]).get()

        assert result["status"] == "success"
        assert result["lines_retained"] <= 20
        assert len(update_calls) < 15

    def test_empty_command_and_negative_timeout_rejected(self):
        with pytest.raises(ValueError, match="non-negative"):
            run_external_script.apply(args=[["python", "--version"]], kwargs={"timeout": -1})
        with pytest.raises(ValueError, match="empty"):
            run_external_script.apply(args=["   "])

    def test_windows_quote_stripping_preserves_backslashes(self):
        from task_runner.tasks import _strip_windows_outer_quotes
        assert _strip_windows_outer_quotes('"print(\'hi\')"') == "print('hi')"
        assert _strip_windows_outer_quotes(r"C:\venv\Scripts\python.exe") == r"C:\venv\Scripts\python.exe"



