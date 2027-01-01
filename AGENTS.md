# Project & Modernization AI Guidelines

Welcome to the project repository. When working on modernization, debugging, feature enhancement, or cross-language migrations within this codebase, all AI assistants and developers must adhere to the following rules:

---

## 1. Comment & Reference Preservation
- **Never delete reference comments:** Retain developer notes, stack overflow links, documentation URLs, and tutorial references (e.g., `# https://stackoverflow.com/...`).
- **Preserve user checklists:** Keep user notes and checklist files (such as `NOTES.txt`, `TODO.txt`) intact.
- **Annotate legacy code:** When deprecating or refactoring patterns, annotate rather than erase so learning context remains accessible.

---

## 2. Persistent Task & Migration Logging
- **Changelog & Plan State Engine:** Record completed milestones and notable fixes via `diagnose.py changelog add` into `CHANGELOG.md` (and track multi-step roadmaps in `.TODO/` / `.frontier/`). Never create or append to `MIGRATION_LOG.md`.
- **Quota & Token Boundary Resilience:** Keep `.frontier/plans/<slug>/` and `.frontier/LEARN_QUEUE.md` up-to-date so any subsequent AI instance can resume immediately via `plan_engine.py status` and `plan_engine.py next`.

---

## 3. Milestone-by-Milestone Workflow & Review
- **Incremental Milestones:** Group work into discrete, self-contained milestones.
- **Automated Verification:** Run automated system checks, route tests, or test suites at the end of each milestone.
- **Manual Verification Guide:** Provide clear, concrete manual testing instructions for the user to verify in their browser or terminal.
- **Pause for User Approval:** Allow the user to review, manually test, and commit their code milestone by milestone.

---

## 4. Security & Engineering Standards
- **OWASP & Framework Security:**
  - Zero plaintext secrets in code; isolate environment variables in `.env` (with `.env.example`).
  - Zero hardcoded infrastructure endpoints: Never embed connection strings (`redis://...`), hostnames/IPs (`127.0.0.1`, `localhost`), credentials, or ports (`6379`, `5432`, `3306`) as fallback defaults in Python code. All endpoints must resolve strictly from environment variables.
  - Strict CSRF protection on POST/PUT requests.
  - Safe error handling: use `get_object_or_404` instead of crashing on `DoesNotExist`.
  - Proper user authentication, permission checks, and safe URL redirects.
- **Cross-Platform Compatibility:**
  - Seamless execution across Windows, Linux, and macOS.
  - OS-agnostic pathing with `pathlib.Path`.
- **Clean Code & Idiomatic Style:**
  - Adhere to PEP 8 standards in Python and official conventions in target migration languages.
  - Maintain clean URL routing using framework reverse helpers (`reverse`, `reverse_lazy`, `{% url %}`).

---

## 5. Environment Discovery & Command Execution
- **Explicit Python Virtual Environment:** Always use the active local virtual environment at `.\.venv\Scripts\python.exe`.
- **Avoid Global `python` Calls:** Global PATH commands (like `python` or `py`) resolve to unconfigured or stub versions without Django dependencies installed.
- **Project Command Invocation:**
  ```powershell
  .\.venv\Scripts\python.exe manage.py <command>
  ```
- **Static Audit Settings Context:** Set `DJANGO_SETTINGS_MODULE=enterprise_website.settings` when running `diagnose.py audit` directly on Django modules or settings that import `django.conf.settings` at module level.
- **Authentication Model Context:**
  - `AUTH_USER_MODEL = 'user_management.SiteUser'`
  - Front-end auth is at `/accounts/login/` (any active `SiteUser`).
  - Admin auth is at `/admin/login/` (requires `is_staff=True`).

---

## 6. Internationalization (i18n) & Rosetta Translation
- **Mandatory Translation in Templates:** All user-facing strings must load `{% load i18n %}` and use `{% trans "..." %}` or `{% blocktrans %}...{% endblocktrans %}`.
- **Mandatory Translation in Python:**
  - Models, forms, and field labels use `gettext_lazy as _`.
  - Views and flash messages use `gettext as _` (`messages.success(request, _("..."))`).
- **Rosetta Catalog Maintenance:**
  - Keep all catalogs up-to-date with `.\.venv\Scripts\python.exe manage.py makemessages --all --ignore=.venv`.
  - Maintain PO files and compile with `.\.venv\Scripts\python.exe manage.py compilemessages`.
  - Enable machine translation bootstrapping and in-app Rosetta translation suggestions for fast localization.

## 7. Frontend, UI Standards & Port Isolation
- **Bootstrap Modernization & Custom Style Elimination:**
  - Modernized templates (Milestone 12+) standardize on **Bootstrap 5.3+**.
  - **Eliminate custom styles:** Avoid and remove ad-hoc inline styles (`style="..."`) and custom modal hacks. Use framework utilities (`gap-*`, `me-*`, `ms-*`, `d-flex`) and clean semantic classes.
  - Interactive components must migrate from dual `data-toggle`/`data-bs-toggle` to standard native `data-bs-*` attributes (`data-bs-toggle="modal"`, `data-bs-target`, etc.).
- **FontAwesome 4.x Icon Prefix:**
  - Always prefix icons with `fa fa-<name>` (e.g., `fa fa-tasks`). Omitting `fa` causes empty square glyphs.
- **Port Security & Docker Overrides:**
  - Never expose internal database/cache ports in `docker-compose.yml`. Host port bindings belong strictly in `docker-compose.override.yml`.

---

## 8. Plugin Registry, Labs & Unfold Admin Invariants
- **Lazy Model Imports in Plugin Discovery:** `PluginRegistry` and plugin `ready()` hooks execute before Django's app registry is fully populated. Always defer ORM model imports (`PluginState`, etc.) inside hook methods/functions (`get_enabled_plugins()`, `_get_plugin_states()`, etc.), and defer router/serializer imports inside `AppPlugin.get_api_urlpatterns()` (when `PluginRegistryConfig.ready()` runs before `user_management`) to avoid `AppRegistryNotReady` on `get_user_model()`.
- **PluginRegistry Method Budget & Block ORM Deferral:** Keep `PluginRegistry` within the 12-method class budget by extracting stateless helpers (e.g., `_get_plugin_states`) to module level, and defer ORM imports inside Wagtail block `get_context()` when blocks are referenced by `AppPlugin.stream_blocks`.
- **Explicit `AppPlugin.dependencies` & Optional-App Guards:** Cross-app plugins must declare `AppPlugin.dependencies` explicitly (`erp` $\to$ `["crm"]`; `intelligent_tracker_hub` $\to$ `["crm", "video_gallery", "rest_api"]`). Guard optional cross-app imports/integrations in `home/services.py`, `cms/blocks.py`, `custom_tags/templatetags/present.py`, and Celery `TrackedTask` bases (`crm/tasks.py`, `erp/tasks.py`) so standalone scaffolded sites pass `manage.py check` without unselected apps.
- **Management Command E2E Test Splitting:** Place `manage.py <cmd>` E2E tests in a dedicated `tests/test_<cmd>_command.py` when the feature's base test file approaches 300 lines to stay under the 350L modularity budget.
- **Labs Plugins URL Prefix:** Every plugin registered with `zone="labs"` must declare an explicit `url_prefix` on its `AppPlugin` class so dynamic plugin routing stays isolated, never collides with root or CMS routes, and `PluginGatingMiddleware` can intercept routes when `ENABLE_LABS_PLUGINS=False`.
- **Custom Unfold `/admin/*` Route Ordering & Context:** Mount custom `/admin/*` views **before** `path("admin/", admin.site.urls)` in `urlpatterns`, wrap them with `admin.site.admin_view(...)`, and merge `admin.site.each_context(request)` into template context so Unfold navigation, breadcrumbs, and permissions render properly.

---

## 9. Wagtail CMS, Signals & Cache Invariants
- **Wagtail Test Page Attachment & M2M Order:** Attach Wagtail test pages to `Site.objects.get(is_default_site=True).root_page`, and save `BlogPage` instances via `add_child()` before adding `ParentalManyToManyField` categories.
- **Compact CMS Signal Registration & Versioned Cache Keys:** Loop signal connections over model tuples in `register_cms_signals()` to stay under the 40-line function budget, and use versioned cache keys (`cache.incr`) for backend-agnostic menu invalidation.
- **Cache Isolation for `seed_initial_cms_pages()` Tests:** Tests that trigger Wagtail `page_published` signals or `sync_wagtail_menus()` populate `LocMemCache` via `cms/signals.py`. Pytest classes using `seed_initial_cms_pages()` must clear `django.core.cache.cache` in an `autouse` fixture to prevent leaking `main_navigation` into subsequent fallback-nav tests.

---

## 10. Cross-App Models, Forms, APIs & Middleware Invariants
- **Shared Edge API Helpers (`api/_helpers.py`):** Centralize shared HMAC verification, audit logging, base64 decoding, and site-resolution boilerplate in `intelligent_tracker_hub/api/_helpers.py` rather than duplicating helpers across edge ingest endpoints.
- **DRF Auth & Scoping Semantics:** DRF `SessionAuthentication` returns `403` for unauthenticated requests, while non-staff detail lookups outside queryset scope return `404`.
- **URL Namespacing Backwards Compatibility:** When adding `app_name` to an existing Django app's `urls.py`, retain a root fallback alias in project `urls.py` to preserve backwards compatibility for un-namespaced `reverse()` callers while migrating templates and tests.
- **CRM Module-Level Choices:** `SecurityClearance` and `PresenceStatus` are module-level `TextChoices` in `crm.models`, not nested on `Contact`.
- **CRM Contact Email Normalization:** Normalize contact emails to lowercase before `update_or_create` in `home/services.py` (`ingest_website_contact_submission` / `_upsert_contact_by_email`).
- **ModelForm Backfilled Fields:** When backfilling `ModelForm` fields in `model.save()` (e.g., `Invoice.customer_name` from `crm_company`/`crm_contact`), set `blank=True` on the model fields and enforce conditional presence in `Form.clean()`.
- **TimeZone Display & Middleware Activation:** Ensure `TimeZone.__str__` returns a readable label, `TimezoneMiddleware` reads `user.timezone.timezone`, and `TimezoneMiddleware` is registered in `settings.base.MIDDLEWARE` for live activation.
- **Diagnostics Middleware Ordering & Logging Propagation:** Keep `DiagnosticsSafeRedirectMiddleware` wrapping Wagtail's `RedirectMiddleware` in `settings.base.MIDDLEWARE` so `X-Diagnostics-Contract: 1` `404` responses skip `wagtailcore_site` redirect DB lookups (preventing `500` on unmigrated DBs), and keep `LOGGING['disable_existing_loggers'] = False` in `settings.integrations` so module-level loggers, one-time missing-engine warnings, and pytest `caplog` propagate cleanly.
- **ASGI Async Streaming Invariant (`OBS-009`):** Never pass synchronous generators to `StreamingHttpResponse` under Django 5.2 ASGI/Daphne (`__aiter__` materializes sync iterators with `sync_to_async(list)`). Use `async def` generators with cancellation-safe `asyncio.sleep`, bounded sizes/timeouts, and context-managed HTTP streams.
- **Security Hub DRF & WebSocket Auth Invariant:** Require explicit staff authentication (or HMAC verification on edge ingest endpoints) on all `intelligent_tracker_hub/api/` ViewSets and `task_runner` WebSocket consumers; never leave security/camera/video-archive endpoints as `AllowAny` or anonymous read.
- **Outbound Embed Referrer-Policy Invariant (`OBS-008`):** Keep `SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"` in `settings/security.py`, matching `nginx/templates/default.conf.template`, and `referrerpolicy="strict-origin-when-cross-origin"` on `video_gallery` embed iframes.
- **DRF Serializer & Staff-Zone Authorization (`AUD-01`, `AUD-03`, `AUD-04`, `AUD-14`):** Keep `is_staff`/`is_superuser` read-only on `UserSerializer` and restrict privilege/account writes to `IsAdminUser`; enforce `is_staff` (never `LoginRequiredMixin`-only) on all Staff-zone views (`crm`, `erp`, `intelligent_tracker_hub`, `task_runner`) and lock down camera streams, telemetry, security stats, and task-status endpoints; enforce `AppPlugin.requires_staff` and plugin API gating in `PluginGatingMiddleware` / `rest_api/v1_urls.py`.
- **Fail-Closed Secrets & Outbound SSRF Defense (`AUD-02`, `AUD-08`, `AUD-09`):** `INTELLIGENT_TRACKER_SECRET_KEY` must fail closed to `""` (never a hardcoded string fallback); require timestamped HMAC verification for edge ingest/whitelist sync; validate all outbound edge/video/archive HTTP targets and redirects (`allow_redirects=False` or pre-connect redirect hook) against loopback, private RFC1918, link-local, IPv4-mapped IPv6, and metadata endpoints (with explicit `INTELLIGENT_TRACKER_ALLOWED_HOSTS` opt-in for trusted local/LAN trackers). When an allowlist entry pins `host:port`, fail closed immediately on mismatched port rather than falling through to DNS resolution.
- **JS i18n Escaping & Non-BS5 Interactive Shim (`AUD-07`, `AUD-10`):** In Django templates, `{% trans %}` cannot take `|escapejs` directly inside `<script>` or `onblur` handlers; always bind via `{% trans "..." as var %}{{ var|escapejs }}` and assert the bound variable is escaped (French apostrophes break JS parsing otherwise). Keep Tailwind/Minimal BS5 `data-bs-toggle="modal|dropdown|collapse"` compatibility rules in `theme-interactive.{css,js}` (`@layer adapter` CSS + vanilla/Alpine shim without loading Bootstrap JS), and avoid literal `!important` even in CSS comments tested by substring checks.

---

## 11. Standalone `create-enterprise-site` Packaging & Stdlib Invariants
- **Pure-Stdlib `scaffolding` & PEP 562 Lazy Package Exports:** Keep `plugin_registry/__init__.py` free of eager Django imports via PEP 562 `__getattr__` so `plugin_registry.scaffolding` and `create_enterprise_site` execute cleanly without `DJANGO_SETTINGS_MODULE` or Django dependencies installed.
- **PEP 621 Packaging Scope (`pyproject.toml`):** Keep `plugin_registry` alongside `create_enterprise_site*` and `plugin_registry.scaffolding*` in `[tool.setuptools.packages.find]` so `plugin_registry/__init__.py` is packaged without bundling Django-coupled `plugin_registry` submodules.
- **Archive & Install Verification Parity:** Reject path-traversal (`Zip-Slip`/`Tar-Slip`), ZIP Unix symlink mode `(external_attr >> 16) & 0o170000 == 0o120000`, and symlink/hardlink entries uniformly across `.tar` and `.zip` in `create_enterprise_site/fetcher.py`; enforce SSRF public-host/IP checks on remote HTTPS archive fetches; verify local wheel/editable install in an isolated venv with `setuptools` when `.venv` omits build backends.
- **Scaffolding Settings & Optional-App Parity (`AUD-05`, `AUD-06`, `AUD-16`):** Keep `plugin_registry/scaffolding/settings_renderers.py` synced with live module paths (`theme_management.loaders.ThemeTemplateLoader`), Celery task names (`crm.*`/`erp.*`), `SECURE_REFERRER_POLICY`, and SQLite WAL/timeout settings; guard optional `erp`/`cms` imports in `home/views.py` via `apps.is_installed(...)`; validate redirect hops before connecting in `create_enterprise_site/fetcher.py`.

---

## 12. Testing & Fixtures Invariants
- **Root `conftest.py` & `SECRET_KEY` Backfill:** `pytest-django` runs `pytest_load_initial_conftests` before root `conftest.py` is imported, so root `conftest.py` must catch `ImproperlyConfigured` on `settings.SECRET_KEY` and backfill test settings in `pytest_configure`.
- **Middleware Cache `db` Fixture:** `test_whitelist_delta_sync_api_unauthorized` and `test_security_access_ingest_api_unauthorized` require the `db` fixture because `PluginGatingMiddleware` calls `_get_plugin_states()` once the 300s `PLUGIN_STATE_CACHE_KEY` cache expires or is cold.
- **Settings Reload & `.env` Isolation:** When testing unset environment defaults via `importlib.reload` on a settings module that invokes `load_dotenv()`, patch `dotenv.load_dotenv` to a no-op so local `.env` files do not re-populate cleared env vars.

---

*Detailed modular rules are located in `.agents/rules/`.*
