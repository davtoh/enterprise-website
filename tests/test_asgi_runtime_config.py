"""Runtime configuration tests for unified ASGI entrypoint, DB hardening, and logging."""

import asyncio
import importlib
import io
import logging
import pytest
from channels.routing import ProtocolTypeRouter
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth import get_user_model

import enterprise_website.asgi as asgi_module
from enterprise_website.settings import storage as storage_settings
from task_runner.models import TaskJob

User = get_user_model()


class TestAsgiEntrypoint:
    """Verify enterprise_website.asgi:application serves http and websocket scopes."""

    def test_protocol_type_router_registers_http_and_websocket(self):
        app = asgi_module.application
        assert isinstance(app, ProtocolTypeRouter)
        assert "http" in app.application_mapping
        assert "websocket" in app.application_mapping
        assert app.application_mapping["http"] is asgi_module.django_asgi_app

    @pytest.mark.django_db(transaction=True)
    def test_websocket_anonymous_rejected_via_asgi_entrypoint(self):
        async def _check():
            communicator = WebsocketCommunicator(
                asgi_module.application,
                "ws/tasks/asgi-anon-check/",
            )
            connected, _ = await communicator.connect()
            assert connected is False
            await communicator.disconnect()

        asyncio.run(_check())

    @pytest.mark.django_db(transaction=True)
    def test_websocket_staff_accepted_via_asgi_entrypoint(self, client):
        staff = User.objects.create_user(
            username="asgi_staff_tester",
            email="asgi_staff@example.com",
            password="TestPassword123!",
            is_staff=True,
        )
        TaskJob.objects.create(
            task_id="asgi-staff-task-001",
            name="ASGI Entrypoint Check",
            status=TaskJob.Status.RUNNING,
            progress=25,
            log_output="Ready\n",
        )
        client.force_login(staff)
        session_key = client.cookies["sessionid"].value
        headers = [(b"cookie", f"sessionid={session_key}".encode("ascii"))]

        async def _check():
            communicator = WebsocketCommunicator(
                asgi_module.application,
                "ws/tasks/asgi-staff-task-001/",
                headers=headers,
            )
            connected, _ = await communicator.connect()
            assert connected is True
            snapshot = await communicator.receive_json_from(timeout=3)
            assert snapshot["task_id"] == "asgi-staff-task-001"
            assert snapshot["progress"] == 25
            await communicator.disconnect()

        asyncio.run(_check())


class TestDatabaseStorageConfiguration:
    """Verify SQLite WAL/timeout hardening and env-configurable CONN_MAX_AGE."""

    def test_sqlite_timeout_and_wal_options_configured(self, monkeypatch):
        monkeypatch.setenv("USE_SQLITE", "True")
        reloaded = importlib.reload(storage_settings)
        try:
            default_db = reloaded.DATABASES["default"]
            assert default_db["ENGINE"] == "django.db.backends.sqlite3"
            options = default_db["OPTIONS"]
            assert options["timeout"] == 20
            init_cmd = options["init_command"].upper()
            assert "PRAGMA JOURNAL_MODE=WAL" in init_cmd
            assert "PRAGMA SYNCHRONOUS=NORMAL" in init_cmd
        finally:
            monkeypatch.undo()
            importlib.reload(storage_settings)

    @pytest.mark.django_db
    def test_sqlite_live_connection_applies_wal_on_file_db(self, tmp_path):
        from django.db.backends.sqlite3.base import DatabaseWrapper

        db_file = tmp_path / "wal_check.sqlite3"
        wrapper = DatabaseWrapper({
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": str(db_file),
            "OPTIONS": settings.DATABASES["default"].get("OPTIONS", {}),
            "ATOMIC_REQUESTS": False,
            "AUTOCOMMIT": True,
            "CONN_MAX_AGE": 0,
            "CONN_HEALTH_CHECKS": False,
            "TIME_ZONE": None,
            "USER": "",
            "PASSWORD": "",
            "HOST": "",
            "PORT": "",
            "TEST": {},
        }, alias="wal_check")
        try:
            with wrapper.cursor() as cursor:
                cursor.execute("PRAGMA journal_mode;")
                mode = cursor.fetchone()[0]
                cursor.execute("PRAGMA busy_timeout;")
                busy_timeout = cursor.fetchone()[0]
            assert mode.lower() == "wal"
            assert busy_timeout >= 20000
        finally:
            wrapper.close()

    def test_non_sqlite_conn_max_age_from_env(self, monkeypatch):
        monkeypatch.setenv("USE_SQLITE", "False")
        monkeypatch.setenv("DB_ENGINE", "django.db.backends.postgresql")
        monkeypatch.setenv("DB_CONN_MAX_AGE", "120")
        reloaded = importlib.reload(storage_settings)
        try:
            assert reloaded.DATABASES["default"]["CONN_MAX_AGE"] == 120
        finally:
            monkeypatch.undo()
            importlib.reload(storage_settings)

    def test_non_sqlite_conn_max_age_defaults_when_blank(self, monkeypatch):
        monkeypatch.setenv("USE_SQLITE", "False")
        monkeypatch.setenv("DB_ENGINE", "django.db.backends.postgresql")
        monkeypatch.setenv("DB_CONN_MAX_AGE", "   ")
        reloaded = importlib.reload(storage_settings)
        try:
            assert reloaded.DATABASES["default"]["CONN_MAX_AGE"] == 60
        finally:
            monkeypatch.undo()
            importlib.reload(storage_settings)


class TestRequestErrorLogging:
    """Verify django.request ERROR records reach the console handler."""

    def test_django_request_logger_includes_console_handler(self):
        logger_cfg = settings.LOGGING["loggers"]["django.request"]
        assert "console" in logger_cfg["handlers"]
        assert logger_cfg["level"] == "ERROR"
        assert logger_cfg["propagate"] is False

    def test_django_request_error_emits_to_console(self, monkeypatch):
        logger = logging.getLogger("django.request")
        stream_handlers = [
            h for h in logger.handlers if isinstance(h, logging.StreamHandler)
        ]
        assert len(stream_handlers) >= 1
        buffer = io.StringIO()
        monkeypatch.setattr(stream_handlers[0], "stream", buffer)
        logger.error("ASGI 500 traceback verification marker")
        assert "ASGI 500 traceback verification marker" in buffer.getvalue()


class TestTwelveFactorConfigHardening:
    """Verify settings, Compose, secret_keys, and CRM tasks avoid hardcoded secrets/hosts."""

    def test_base_settings_secret_key_and_allowed_hosts_fail_closed(self, monkeypatch):
        import json
        import dotenv
        from enterprise_website.settings import base as base_settings

        monkeypatch.setattr(dotenv, "load_dotenv", lambda *_a, **_kw: False)
        monkeypatch.setattr(json, "load", lambda *_a, **_kw: {})
        monkeypatch.delenv("SECRET_KEY", raising=False)
        monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
        reloaded = importlib.reload(base_settings)
        try:
            assert reloaded.SECRET_KEY == ""
            assert reloaded.ALLOWED_HOSTS == []
        finally:
            monkeypatch.undo()
            importlib.reload(base_settings)

    def test_integrations_email_settings_are_env_driven(self, monkeypatch):
        from enterprise_website.settings import integrations as integrations_settings

        monkeypatch.delenv("EMAIL_HOST", raising=False)
        monkeypatch.delenv("EMAIL_PORT", raising=False)
        reloaded = importlib.reload(integrations_settings)
        try:
            assert reloaded.EMAIL_HOST == ""
            assert reloaded.EMAIL_PORT == 0
            monkeypatch.setenv("EMAIL_HOST", "smtp.example.org")
            monkeypatch.setenv("EMAIL_PORT", "587")
            reloaded = importlib.reload(integrations_settings)
            assert reloaded.EMAIL_HOST == "smtp.example.org"
            assert reloaded.EMAIL_PORT == 587
        finally:
            monkeypatch.undo()
            importlib.reload(integrations_settings)

    def test_docker_compose_has_no_secret_fallbacks_or_flower_port_binding(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        base_compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
        override_example = (root / "docker-compose.override.yml.example").read_text(encoding="utf-8")
        override_path = root / "docker-compose.override.yml"

        assert "django-insecure-" not in base_compose
        assert "enterprise_secure_password" not in base_compose
        assert "enterprise_user" not in base_compose
        assert "NGINX_SERVER_NAME:-localhost" not in base_compose
        assert "SECRET_KEY=${SECRET_KEY:?SECRET_KEY must be set}" in base_compose
        assert "DB_PASSWORD=${DB_PASSWORD:?DB_PASSWORD must be set}" in base_compose
        assert "FLOWER_PORT:-5555" not in base_compose
        assert "FLOWER_PORT:-5555" in override_example
        if override_path.is_file():
            override_compose = override_path.read_text(encoding="utf-8")
            assert "FLOWER_PORT:-5555" in override_compose

    def test_secret_keys_default_db_user_empty_and_sets_0600_mode(self, tmp_path, monkeypatch):
        import os
        from custom_tags.management.commands.secret_keys import Command, DEFAULT_KEYS

        assert DEFAULT_KEYS["DB_USER"] == ""
        keys_path = tmp_path / "keys.json"
        chmod_calls = []
        real_chmod = os.chmod

        def spy_chmod(path, mode):
            chmod_calls.append((str(path), mode))
            return real_chmod(path, mode)

        monkeypatch.setattr(os, "chmod", spy_chmod)
        cmd = Command()
        data = cmd.generate_keys_file(str(keys_path))
        assert data["DB_USER"] == ""
        assert (str(keys_path), 0o600) in chmod_calls
        if os.name == "posix":
            assert (os.stat(keys_path).st_mode & 0o077) == 0

    def test_crm_tasks_uses_reverse_and_no_localhost_fallback(self):
        from pathlib import Path

        crm_tasks = (Path(__file__).resolve().parent.parent / "crm" / "tasks.py").read_text(encoding="utf-8")
        assert "http://localhost:8000" not in crm_tasks
        assert 'reverse("crm:email_tracking_pixel"' in crm_tasks

