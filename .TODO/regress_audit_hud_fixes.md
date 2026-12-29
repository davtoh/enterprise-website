# Regress-Audit & PR #15 CI Remediation Backlog

Source: `/frontier-architect regress-audit` on `feature/hud-cheked-improvements` (`a6ae85ee`) vs `main` (`97a384da`), cross-checked against GitHub Actions PR #15 run `52459583588` (`334 failed, 402 passed, 3 errors` — exact match to the clean-worktree `regress-audit` result).

## Milestone 1: Add root pytest configuration fixture setting deterministic test-only…

- [x] **conftest.py**: Add root pytest configuration fixture setting deterministic test-only `SECRET_KEY` and `ALLOWED_HOSTS` (e.g. `["127.0.0.1", "localhost", "testserver"]`) when unset so clean checkouts and CI pass without `.env` while keeping `enterprise_website/settings/base.py` fail-closed (fixes 330 `ImproperlyConfigured` failures, 3 teardown errors, `test_language_switch_dynamic_port_same_origin` `DisallowedHost`, and `test_tracker_db_outbox_flush_syncs_to_hub` downstream 500; also update `.github/workflows/ci.yml` `pytest` step env if needed to mirror clean-checkout settings).

Verifier: `pytest -q`

## Milestone 2: Stop test_docker_compose_has_no_secret_fallbacks_or_flower_port_binding…

- [x] **tests/test_asgi_runtime_config.py**: Stop `test_docker_compose_has_no_secret_fallbacks_or_flower_port_binding` from unconditionally reading gitignored `docker-compose.override.yml`; assert `docker-compose.yml` invariants unconditionally and validate `docker-compose.override.yml.example` (plus check local `docker-compose.override.yml` only when present, and add the commented or local `flower` port `5555` example entry to `docker-compose.override.yml.example` to match `CHANGELOG.md`).

Verifier: `pytest -q`

## Milestone 3: Remove unconditional path(""…

- [x] **plugin_registry/scaffolding/renderers.py**: Remove unconditional `path("", include("intelligent_tracker_hub.api_urls"))` when `intelligent_tracker_hub` is selected (already mounted via `*get_active_api_urlpatterns()` in `rest_api/v1_urls.py`), replace `${DB_USER:-postgres}` / `${DB_PASSWORD:-changeme}` defaults in `render_docker_compose()`, and include `INTELLIGENT_TRACKER_*` keys in `render_env_example()`.

Verifier: `pytest -q`

## Milestone 4: Align scaffolded INSTALLED_APPS and settings with live project

- [x] **plugin_registry/scaffolding/settings_renderers.py**: Align scaffolded `INSTALLED_APPS` and settings with live project (`unfold.contrib.*` parity with `enterprise_website/settings/apps.py`, plus `INTELLIGENT_TRACKER_BASE_URL`, `INTELLIGENT_TRACKER_ALLOWED_HOSTS`, and `LOGGING` with `disable_existing_loggers: False`).

Verifier: `pytest -q`

## Milestone 5: Update drifted documentation

- [x] **docs/config alignment**: Update drifted documentation and environment template files to match `HEAD`:
  - [x] `documentation/INTELLIGENT_TRACKER_INTEGRATION_GUIDE.md`: Document mandatory `X-Tracker-Timestamp` canonical HMAC signing, remove false whitelist session-auth claim, align whitelist ETag/response and gate-access payload schemas (`version_hash`, `server_time`, `contact_id`, `queue_id`, `ENTRY`/`EXIT`, `face`, `access_granted`, `license_plate`), clarify RFC1918/loopback SSRF allowlisting via `INTELLIGENT_TRACKER_ALLOWED_HOSTS`, and refresh stale `271 Tests` count.
  - [x] `docs/ARCHITECTURE.md`: Remove unconditional `intelligent_tracker_hub.api_urls` claim, resolved secret fallback items, deleted `upload_image_form.html` entry, stale file line counts, and outdated active/deferred roadmap status labels.
  - [x] `.env.example`: Document `INTELLIGENT_TRACKER_ALLOWED_HOSTS`, `TRACKER_MAX_VIDEO_ARCHIVE_BYTES`, `DB_CONN_MAX_AGE`, `EMAIL_BACKEND`, `EMAIL_HOST`, and `EMAIL_PORT`.
  - [x] `CHANGELOG.md`: Reconcile the `docker-compose.override.yml` Flower port `5555` note with `docker-compose.override.yml.example`.

Verifier: `pytest -q`
