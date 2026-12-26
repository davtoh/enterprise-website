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
