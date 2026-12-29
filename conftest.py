"""Root pytest configuration providing deterministic test-only defaults.

Keeps enterprise_website/settings/base.py and integrations.py fail-closed while
allowing clean checkouts and CI pipelines to run pytest without a local .env or
keys.json file.
"""

from __future__ import annotations

import os

import pytest

# Deterministic, non-production test defaults (no django-insecure- prefix).
_TEST_ENV_DEFAULTS: dict[str, str] = {
    "SECRET_KEY": "pytest-only-deterministic-key-not-for-production-use-0123456789abcdef",
    "ALLOWED_HOSTS": "127.0.0.1,localhost,testserver",
    "INTELLIGENT_TRACKER_SECRET_KEY": "pytest-only-tracker-hmac-key-not-for-production-use-0123456789",
}


def _apply_test_env_defaults() -> None:
    """Populate required env vars when unset or empty."""
    for key, value in _TEST_ENV_DEFAULTS.items():
        if not os.environ.get(key, "").strip():
            os.environ[key] = value


def _apply_django_settings_defaults() -> None:
    """Backfill Django settings when pytest-django loaded them before conftest.

    pytest-django's pytest_load_initial_conftests runs before root conftest.py
    is imported, so settings may already be initialized with fail-closed empty
    values in clean checkouts without .env or keys.json.
    """
    from django.conf import settings
    from django.core.exceptions import ImproperlyConfigured

    if not settings.configured:
        return

    try:
        current_secret = settings.SECRET_KEY
    except ImproperlyConfigured:
        current_secret = ""
    if not current_secret:
        settings.SECRET_KEY = _TEST_ENV_DEFAULTS["SECRET_KEY"]

    if not getattr(settings, "ALLOWED_HOSTS", None):
        settings.ALLOWED_HOSTS = [
            host.strip()
            for host in _TEST_ENV_DEFAULTS["ALLOWED_HOSTS"].split(",")
            if host.strip()
        ]

    if not getattr(settings, "INTELLIGENT_TRACKER_SECRET_KEY", ""):
        default_tracker_key = _TEST_ENV_DEFAULTS["INTELLIGENT_TRACKER_SECRET_KEY"]
        settings.INTELLIGENT_TRACKER_SECRET_KEY = default_tracker_key
        from enterprise_website.settings import integrations as integrations_settings

        integrations_settings.INTELLIGENT_TRACKER_SECRET_KEY = default_tracker_key

    # Fast deterministic password hasher for tests (no effect outside pytest).
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


_apply_test_env_defaults()


def pytest_configure(config: pytest.Config) -> None:
    """Ensure deterministic test settings exist before test collection begins."""
    _apply_test_env_defaults()
    _apply_django_settings_defaults()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip re-exported facade test duplicates when their defining module is also collected."""
    defined_keys = set()
    for item in items:
        mod = getattr(item, "module", None)
        func = getattr(item, "function", None)
        if mod is not None and func is not None and mod.__name__ == func.__module__:
            defined_keys.add((func.__module__, func.__qualname__))
    if not defined_keys:
        return
    kept: list[pytest.Item] = []
    deselected: list[pytest.Item] = []
    for item in items:
        mod = getattr(item, "module", None)
        func = getattr(item, "function", None)
        if (
            mod is not None
            and func is not None
            and mod.__name__ != func.__module__
            and (func.__module__, func.__qualname__) in defined_keys
        ):
            deselected.append(item)
        else:
            kept.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = kept


@pytest.fixture(autouse=True, scope="session")
def _ensure_django_test_settings() -> None:
    """Session guard keeping test-only defaults populated across test setup."""
    _apply_django_settings_defaults()
