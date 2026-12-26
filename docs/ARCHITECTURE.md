# Enterprise Website — System Architecture, Audit & Evolution Blueprint

> **Purpose:** Authoritative architectural reference, empirical audit, and target evolution blueprint for human developers and future AI agents.
> **Baseline Verified:** 2026-12-26 | **Stack:** Django 5.2.19 LTS, Wagtail 8.1, `wagtail-localize` 1.14.5, `django-unfold` 0.110.1, DRF 3.18.2 (`drf-spectacular`, `django-filter`, `django-import-export`, `django-htmx`), `django-allauth` 65.22.0, Channels 4.3.2 / Daphne 4.2.3, Celery + Redis, Bootstrap 5.3.3 / Tailwind CDN / Minimal CSS | **Checks:** `manage.py check` (0 issues), `pytest` (528 passed), `audit-brief` (2026-12-26, 10 observations triaged).

---

## 1. Current Architecture Snapshot

### 1.1 Codebase Footprint (`diagnose.py arch-map`)
- **Files Scanned:** 594 | **Total Lines:** 58,530 | **Django Apps:** 19 internal apps (`enterprise_website/settings/apps.py`) plus standalone CLI package `create_enterprise_site`
- **Plan Ledger (`plan_engine.py discover`):**
  - `.TODO/audit_remediation_master_roadmap.md` & Step 1 (`step_1_asgi_runtime_and_security_hardening`) (active remediation roadmap from 2026-12-26 audit)
  - `.TODO/platform_evolution_master_roadmap.md` & Steps 1–5 (Phases 1–5 landed)
  - `.TODO/create_site_scaffolding_wizard.md` & `.TODO/create_enterprise_site_pip_cli.md`
  - `.TODO/multi_theme_architecture_plan.md` & `.TODO/coordinated_framework_upgrade_plan.md`
  - `.TODO/regress_audit_cleanup.md` (active cleanup backlog)

| Layer | Applications | Responsibility |
| :--- | :--- | :--- |
| **Project Core** | `enterprise_website` (`settings/`, `urls.py`, `asgi.py`, `celery.py`, `routing.py`) | Modular settings (`apps.py`, `base.py`, `integrations.py`, `security.py`, `storage.py`), ASGI/Channels + WSGI, Celery Beat |
| **Platform Infrastructure** | `plugin_registry` (`scaffolding/`), `menu_management`, `theme_management`, `user_management`, `language_management`, `location_management`, `timezone_management`, `task_runner`, `rest_api`, `custom_tags` | Plugin autodiscovery (`importlib.metadata` entry points), DB `PluginState` + Unfold Marketplace (`/admin/marketplace/`), `PluginGatingMiddleware`, pure-stdlib `scaffolding`, cached DB navbar trees, 3-theme loader & `@layer` contract, `SiteUser` auth + Allauth, Rosetta i18n, Geo master data, namespaced TZ middleware, async Celery/WebSocket jobs, DRF `/rest_api/` + `/api/v1/` OpenAPI (`drf-spectacular`), legacy template tags |
| **Content & Portal** | `cms` | Wagtail 8.1 pages (`StandardPage`, `BlogIndexPage`, `BlogPage`), `wagtail-localize` multilingual content, StreamField blocks, menu bridge (`cms/bridge.py`) |
| **Business Domains** | `crm`, `erp` | Leads/pipeline/sequences/segments/analytics (`crm`), products/inventory/locations/invoices/ReportLab PDFs (`erp`) |
| **Edge AI & Media** | `intelligent_tracker_hub`, `video_gallery` | HMAC-secured edge AI webhooks, camera telemetry, MJPEG proxy, gate access/whitelist sync, zero-copy evidence gallery |
| **Showcase / Standalone** | `home`, `polls`, `todo`, `webprogram` | Marketing pages & CRM lead capture (`home/services.py`), voting polls, HTMX-enabled todo list, Brython client-side Python demo (Labs zone) |
| **Standalone CLI** | `create_enterprise_site` | Pip-installable pure-stdlib project generator consuming `plugin_registry.scaffolding` |

### 1.2 High-Level Dependency Topology

```mermaid
flowchart TD
    subgraph Client["Presentation & Theme Shell"]
        Templates["Theme Shells (bootstrap5 / tailwind / minimal)"]
        Loader["theme_management.loaders.ThemeTemplateLoader"]
        Menus["menu_management.context_processors.dynamic_menu"]
    end

    subgraph Platform["Platform Backbone"]
        Plugins["plugin_registry (AppPlugin + PluginState + Marketplace)"]
        Auth["user_management.SiteUser + django-allauth"]
        Geo["location_management (Countries/States/Cities/Location)"]
        TZ["timezone_management.TimezoneMiddleware"]
        I18N["language_management + django-rosetta"]
        Tasks["task_runner (Celery + Channels WebSockets)"]
        API["rest_api (/rest_api/ & /api/v1/ OpenAPI)"]
    end

    subgraph Domains["Content, Business & Edge Domains"]
        CMS["cms (Wagtail Pages, Blog & StreamField)"]
        Home["home (Marketing, Products & CRM Lead Capture)"]
        CRM["crm (Leads, Contacts, Sequences)"]
        ERP["erp (Products, Stock, Invoices)"]
        Hub["intelligent_tracker_hub (/security/, /api/v1/)"]
        Gallery["video_gallery (/media/)"]
        Showcases["todo, polls, webprogram"]
    end

    Plugins --> Menus
    Plugins --> Loader
    Plugins --> Tasks
    Plugins --> API
    Templates --> Menus
    Templates --> Loader

    CMS --> Menus
    CMS --> Plugins
    Auth --> Geo
    Auth --> TZ
    CRM --> Geo
    CRM --> Tasks
    ERP --> Tasks
    Hub --> Geo
    Hub --> Gallery
    Hub --> CRM
    Hub --> Auth
    Home --> CMS
    Home --> CRM
    Home --> ERP
    Showcases --> Plugins
    Home --> Plugins
    I18N --> Tasks
```

### 1.3 Verified Cross-App Coupling Matrix

| App | Depends On | Depended Upon By | Notes |
| :--- | :--- | :--- | :--- |
| `plugin_registry` | None (`scaffolding/` is pure stdlib) | `menu_management`, `theme_management`, `task_runner`, `cms`, `rest_api`, `create_enterprise_site`, all `plugin.py` apps | DB `PluginState`, `PluginMarketplaceView` (`/admin/marketplace/`), `PluginGatingMiddleware`, `importlib.metadata` entry points, and `scaffolding` |
| `cms` | `plugin_registry`, `menu_management`, Wagtail | `home`, `menu_management` (`cms.bridge`) | `StandardPage`, `BlogIndexPage`, `BlogPage`, `wagtail-localize`, optional cross-app block loader |
| `menu_management` | `plugin_registry`, `cms.bridge` | Global templates (`dynamic_menu` context processor) | Cached DB `Menu` + `MenuItem` (`get_cached_menu_tree`) synced idempotently via `sync_menus` |
| `theme_management` | `plugin_registry` | Global templates (`ThemeMiddleware`, `ThemeTemplateLoader`) | Precedence: `?theme=` -> session -> cookie -> `SITE_THEME` |
| `location_management` | `custom_tags.utils` | `user_management`, `crm`, `intelligent_tracker_hub` | Authoritative `Location` site model for physical security & CRM |
| `timezone_management` | None | `user_management`, `todo` | `app_name = 'timezone_management'` (`timezone_management/urls.py`); active `TimezoneMiddleware` in `settings.base.MIDDLEWARE` |
| `user_management` | `location_management`, `timezone_management`, `custom_tags.utils` | `task_runner`, `crm`, `erp`, `intelligent_tracker_hub`, `rest_api` | `AUTH_USER_MODEL = 'user_management.SiteUser'` |
| `language_management` | `plugin_registry`, `task_runner` (task ref) | Rosetta, global templates | Services: `catalog_engine.py`, `translator.py`; `set_language_and_sync_profile` syncs `SiteUser.preferred_language` |
| `task_runner` | `plugin_registry`, `user_management`, Celery, Channels | `language_management`, `crm`, `erp` | Tracks `TaskJob` and broadcasts WebSocket progress |
| `rest_api` | `plugin_registry`, `user_management`, DRF, `drf-spectacular` | `/rest_api/` & `/api/v1/` consumers | `UserViewSet` (`IsAuthenticated` + staff/self queryset); `v1_urls.py` mounts OpenAPI schema, `intelligent_tracker_hub.api_urls`, and `get_active_api_urlpatterns()` |
| `crm` | `plugin_registry`, `task_runner`, `location_management`, `user_management` | `intelligent_tracker_hub`, `home`, `erp` | `Contact` stores physical access & face embedding fields; module-level `SecurityClearance` / `PresenceStatus` |
| `erp` | `plugin_registry`, `task_runner`, `user_management`, `crm`, ReportLab | `home` (`ProductsView`), `cms` | Atomic `StockMovement`, `Invoice` + ReportLab PDF |
| `intelligent_tracker_hub` | `plugin_registry`, `location_management`, `video_gallery`, `crm`, `user_management` | Edge AI Vision Microservice (`intelligent-tracker`) | Shared HMAC/audit helpers in `api/_helpers.py`; separate `/api/v1/` HMAC API |
| `video_gallery` | `plugin_registry` | `intelligent_tracker_hub`, `cms` | Referenced by `SecurityEvent.video_evidence`; public/staff isolation enforced |
| `home` | `plugin_registry`, `theme_management`, `cms.models`, `crm.models`, `erp.models`, `todo.models` | `menu_management` | Zero DB models; integrates Wagtail pages, `ProductsView`, and `ContactView` CRM lead ingestion (`home/services.py`) |
| `polls`, `todo`, `webprogram` | `plugin_registry`; `todo` reads `django_timezone` | `custom_tags` (`present.py` delegates `show_results` to `polls.templatetags.poll_tags`) | Isolated showcase apps (`webprogram` in Labs zone) |

---

## 2. Empirical Audit: Bugs, Security Risks, Debt & Modularity Hotspots

### 2.1 Functional Bugs, Security Risks & Dead Code

| Status / Severity | Area / File | Verified Finding | Current State / Remaining Remediation |
| :--- | :--- | :--- | :--- |
| **RESOLVED (Security)** | `rest_api/views.py#L8-L22`, `rest_api/serializers.py`, `rest_api/urls.py` | `UserViewSet` previously lived in `urls.py` and exposed `SiteUser` fields anonymously. | Extracted into `views.py`/`serializers.py`; `UserViewSet` now enforces `IsAuthenticated` with staff/self-only queryset. Global `DEFAULT_PERMISSION_CLASSES` in `settings/integrations.py#L72-L74` remains `DjangoModelPermissionsOrAnonReadOnly`. |
| **PARTIALLY RESOLVED (Secret Hygiene)** | `templates/partials/scripts.html`, `enterprise_website/settings/base.py`, `integrations.py`, `docker-compose.yml` | Commented Google Maps API key removed from `templates/partials/scripts.html` (24L). | Fallback `SECRET_KEY`, `INTELLIGENT_TRACKER_SECRET_KEY`, `DB_PASSWORD`, and `keys.json` loading remain in `settings/base.py`, `settings/integrations.py`, and `docker-compose.yml`; scaffolding defaults in `plugin_registry/scaffolding/settings_renderers.py` now use pure `os.getenv(..., '')`. |
| **RESOLVED (Flow)** | `home/views.py#L65-L89` & `home/services.py#L100-L123` | `ContactView.post` previously dropped submitted payloads. | Wired to `ingest_website_contact_submission(...)` to atomically upsert `crm.Contact` (normalized lowercase email), create `crm.Lead` (`LeadSource.WEBSITE`) + `crm.InteractionLog`, and create a follow-up `todo.Todo`. |
| **MOSTLY RESOLVED (Dead View)** | `user_management/views.py` (190L) | Broken unrouted `upload_pic` view previously remained in `views.py`. | `upload_pic` removed; orphaned `user_management/templates/user_management/upload_image_form.html` still remains on disk. |
| **RESOLVED (CMS / Menu)** | `menu_management/context_processors.py`, theme headers, `cms/` | Uncached menus, 2-level cap, non-clickable dropdown parents, and no dynamic CMS/blog. | Uses `get_cached_menu_tree` with versioned invalidation; headers support clickable parents + 2-level dropdowns + `section_sidebar`; dynamic multilingual pages/blog backed by Wagtail 8.1 + `wagtail-localize`. |
| **RESOLVED (i18n / Dead Code)** | `webprogram/views.py` (15L) | Hardcoded Japanese string and unrouted dead `index2` view. | `index2` removed; title wrapped in `_("Brython WebProgram")`. |
| **PARTIALLY RESOLVED (Routing & Coupling)** | `timezone_management/urls.py`, `custom_tags/templatetags/present.py`, `language_management/views.py`, `language_management/models.py` | Missing `app_name`, `present.py` polling coupling, unused import in `language_management/views.py`, unused `LayoutLanguages`. | `app_name = 'timezone_management'` added (with root fallback alias in `enterprise_website/urls.py`); `present.py` delegates to `polls.templatetags.poll_tags`; unused import removed. `LayoutLanguages` + `LayoutLanguagesForm` remain in `language_management/models.py#L7-L25`. |
| **LOW (Packaging / Static Debt)** | `polls/` (`setup.py`, `MANIFEST.in`, `README.rst`), `templates/base.html`, `static/js/vendor/` | Legacy tutorial packaging files remain in `polls/`; root `templates/base.html` and third-party minified vendor bundles remain. | Exclude/ignore third-party minified bundles in `static/js/vendor/` during scans, archive `polls` packaging remnants, and retire unused legacy `templates/base.html` once verified unreferenced. |

### 2.2 Modularity Budget Hotspots (`diagnose.py arch-map --full`)
- **Files >= 500L (HARD):** 5 vendor/theme static files (`static/css/main.css` 4025L, `static/js/slick.js` 2892L, `static/scss/bootstrap/_variables.scss` 894L, `static/scss/theme/_reset.scss` 748L, `static/css/linearicons.css` 536L). `intelligent_tracker_hub/templates/intelligent_tracker_hub/dashboard.html` is resolved (now **12L**).
- **Files 350-499L (WARN):** `static/scss/bootstrap/_reboot.scss` (482L), `intelligent_tracker_hub/models.py` (421L), `language_management/services/translator.py` (419L), `erp/templates/erp/dashboard.html` (410L), `home/templates/home/index.html` (396L), `task_runner/templates/task_runner/job_list.html` (357L), `static/css/magnific-popup.css` (351L).
- **Classes > 12 Methods:** `language_management/management/commands/auto_translate.py::Command` (15 methods, 259L).
- **Functions > 40L (30 total, down from 39):** Resolved via decomposition: `erp/pdf.py::generate_invoice_pdf` (26L), `menu_management/sync.py::sync_plugin_menus` (file 145L), and edge API handlers extracted to shared `intelligent_tracker_hub/api/_helpers.py`. Top remaining offenders:
  - `crm/tasks.py::process_email_sequences` (137L)
  - `crm/utils.py::get_crm_analytics_data` (116L)
  - `language_management/services/catalog_engine.py::process_catalog` (115L)
  - `intelligent_tracker_hub/api/whitelist_sync.py::get` (113L)
  - `language_management/management/commands/auto_translate.py::handle` (110L)
  - `intelligent_tracker_hub/api/cameras.py::post` (103L)
  - `intelligent_tracker_hub/views.py::get_context_data` (101L)
  - `intelligent_tracker_hub/api/streaming.py::generate_synthetic_mjpeg_stream` (89L)
- **Unused Imports:** Reported across **49 files** (down from 54; `enterprise_website/urls.py`, `home/views.py`, and `language_management/views.py` cleaned; `intelligent_tracker_hub/views.py` still retains unused imports).

### 2.3 Live Runtime, Security & Multi-Theme Audit (2026-12-26)

Findings from `/frontier-architect audit` (`OBS-001`–`OBS-010`, all triaged in `.diagnostics/`; tracked under `.TODO/audit_remediation_master_roadmap.md`):

- **P0 — ASGI/Daphne Sync-Generator Leak & Unbounded Downloads (`OBS-009`):** Django 5.2 `StreamingHttpResponse.__aiter__()` materializes synchronous generators via `await sync_to_async(list)(self.streaming_content)`. `intelligent_tracker_hub/api/streaming.py` returns **infinite** sync MJPEG generators (plus unclosed `requests.get(..., stream=True)`), and `intelligent_tracker_hub/api/video_streaming.py` returns sync file/proxy generators plus unbounded `_download_remote_video()` behind `AllowAny`. Causes unbounded RAM growth, un-cancellable zombie threads, and Daphne `500` errors.
- **P0/P1 — Anonymous API & WebSocket Exposure:** `CameraViewSet` (`intelligent_tracker_hub/api/cameras.py`), `VisitorAccessLogViewSet` (`access_control.py`), and `VideoEvidenceArchiveApiView` (`video_streaming.py`) set `AllowAny`; `SecurityEventViewSet` / `SecurityAuditLogViewSet` (`security_events.py`) inherit `DjangoModelPermissionsOrAnonReadOnly` (anonymous read). `task_runner/consumers.py` accepts unauthenticated WebSocket connections.
- **P1 — ASGI WebSocket, SQLite & Logging Gaps:** `Dockerfile` serves `enterprise_website.asgi:application` where `"websocket"` is commented out (diverging from `enterprise_website/routing.py`). `enterprise_website/settings/storage.py` lacks SQLite `timeout`/WAL mode and Postgres `CONN_MAX_AGE`. `enterprise_website/settings/integrations.py` routes `django.request` `ERROR` only to `mail_admins` (`propagate: False`).
- **P0–P2 — Multi-Theme UI Regressions (`OBS-001`–`OBS-006`):** Bootstrap 5 (`OBS-001`, `OBS-002`) lacks `align-items-lg-center` on `ul.navbar-nav` and `text-nowrap` on FR labels, while legacy `#header` (`static/css/main.css`) uses `position: fixed; padding-bottom: 20px` over `.navbar-brand-theme`. Tailwind (`OBS-003`, `OBS-006`) uses fixed `h-16` with `md:flex`, missing `gap-*`, `min-w-0`, `flex-shrink-0`, and `whitespace-nowrap`, colliding `"Contact"` with the theme selector. Minimal (`OBS-003`, `OBS-004`, `OBS-005`) lacks `.position-relative`/`.d-inline-flex` (anchoring dropdowns to `<header>`), lacks mobile collapse, and has no `.banner-area` background CSS (rendering `.btn-hero-cta:hover` white-on-`#f8fafc`).
- **P1 — Video Embeds & Tracker Config UX (`OBS-008`, `OBS-007`):** YouTube Error 153 is caused by triple `Referer` stripping: Django's default `SECURE_REFERRER_POLICY = 'same-origin'` (unset in `settings/security.py`), `nginx/templates/default.conf.template` hardcoding `Referrer-Policy "same-origin"`, and all 3 `video_gallery` embed iframes omitting `referrerpolicy="strict-origin-when-cross-origin"`. `intelligent_tracker_hub` lacks a global `INTELLIGENT_TRACKER_BASE_URL` setting, auto-seeds `cam-north-gate-01` as `mock://`, has a doc/code secret env-var mismatch (`TRACKER_SHARED_SECRET` vs `INTELLIGENT_TRACKER_SECRET_KEY`), and permanently locks tiles to `?mock=1` on `onerror`.
- **P2 (Cross-Repo) — HUD MPA Persistence (`OBS-010`):** DevTools HUD `Record`/`Perf` state resets on Django full-page navigations. Per the 1-Repo-Per-Plan Placement Rule, remediation is tracked in the `system-diagnostics` / skills repo (this repo re-syncs `_diagnostics_vendor/` afterward).

---

## 3. Target Objective for Future Agents

### 3.1 Core Problem to Solve
Today, `enterprise_website` is a **well-engineered infrastructure shell hosting disconnected vertical apps**:
1. **No Dynamic Content / Blog Engine:** `home` renders static HTML templates. Admins cannot create a new navigation tab with nested sub-pages, edit landing-page blocks, or publish multilingual blog articles from the admin.
2. **Siloed "Stack of Tools" UX:** Public pages (`home`), business suites (`crm`, `erp`), security (`intelligent_tracker_hub`), media (`video_gallery`), and utilities (`polls`, `todo`, `webprogram`) operate in separate silos with inconsistent entry points, no shared search/activity stream, and no cross-app embeddable blocks.
3. **Under-Leveraged Plugin Contract:** `plugin_registry.AppPlugin` currently registers only `menu_items`, `tasks`, `settings_defaults`, and `plugin_templates`. It does not expose **embeddable page widgets/blocks**, **API routers**, **dashboard KPI cards**, or **site-search providers**, nor is there a clean adapter pattern for installing third-party Django ecosystem packages.

### 3.2 North-Star Architectural Principles
Future agents evolving this platform should follow these invariants:
1. **Single Cohesive Experience (Zone Separation):** Separate the UX cleanly into **Public Portal** (CMS pages, blog, public catalog, contact/lead capture, polls, media), **Customer/Member Portal** (profile, bookings/tickets/invoices), **Staff Operations Workspace** (`crm`, `erp`, `intelligent_tracker_hub`, `task_runner`, Admin/CMS), and **Labs/Sandbox** (`webprogram`, `todo` unless promoted).
2. **Ecosystem-First, Adapter-Wrapped:** Prefer battle-tested Django 5.2 packages wrapped behind thin project adapters (`AppPlugin` + `ThemeTemplateLoader` + `theme-adapter.css`) rather than building bespoke rich-text editors, page trees, or OpenAPI generators from scratch.
3. **Content-to-Domain Pipelines:** Every public interaction should feed a real domain model (e.g., Contact/CTA forms -> `crm.Lead`; Product showcase -> `erp.Product`; Blog embeds -> `video_gallery.VideoItem` and `polls.Question`).
4. **Multi-Theme & i18n Parity:** Any CMS/Blog or ecosystem UI added must extend `base.html`, use `@layer` / `theme-adapter.css` semantic classes, avoid `!important` and inline styles, and support `en/es/pt/fr/it/ja`.
5. **Modularity Discipline:** Keep new Python modules <= 350L and functions <= 40L; decompose existing WARN/HARD files before adding features to them.

---

## 4. Django Ecosystem & Marketplace Evaluation

The table below evaluates established Django 5.2-compatible packages (PyPI / Django Packages ecosystem) against this project's existing `AppPlugin`, `menu_management`, `theme_management`, and `rosetta` architecture.

| Capability Needed | Ecosystem Contenders | Fit with `enterprise_website` | Pros & Trade-offs | Integration Path via Project Architecture |
| :--- | :--- | :--- | :--- | :--- |
| **Hierarchical Pages & Blog Builder** | **Wagtail** (`wagtail` + `puput` or custom `BlogPage`) | **High (Recommended)** | Native Django ORM `Page` tree, `StreamField` block composer, drafts/revisions/previews, scheduled publishing, built-in image/document library. Runs its own `/cms/` editorial UI alongside `/admin/`. | Mount Wagtail under `/cms/` and fallback catch-all route; build a `cms_bridge` `AppPlugin` that syncs top-level `show_in_menus` Wagtail pages into `menu_management` and renders `StreamField` blocks with `bootstrap5`/`tailwind`/`minimal` partial templates. |
| **Inline WYSIWYG Page & Blog Builder** | **django CMS** (`django-cms` + `djangocms-blog` + `djangocms-frontend`) | **Medium** | Best-in-class *frontend inline* drag-and-drop editing and Bootstrap 5 frontend plugins; multilingual via `django-parler`. However, deeper middleware/URL coupling with existing 18 apps and heavier upgrade lock-in. | Wrap `apphooks` around existing `home`/`crm`/`erp` namespaces; requires aligning `ThemeMiddleware` and `LocaleMiddleware` carefully with `cms.middleware`. |
| **Minimalist Custom CMS / Page Tree** | **feincms3** (`django-content-editor` + `django-tree-queries`) or `django-treebeard` + `django-ckeditor-5` | **High (Lightweight)** | Zero separate CMS admin; lives 100% inside Django Admin; extreme control over models and `theme-adapter.css` templates. Trade-off: lacks Wagtail's live preview, workflow states, and media library out of the box. | Create a `cms` app registering `Page` + `BlogPost` plugins, using `django-content-editor` regions rendered through `ThemeTemplateLoader`. |
| **Modern Admin & Staff Workspace UI** | **django-unfold** (Tailwind) or **django-jazzmin** (BS5/AdminLTE) | **High** | `django-unfold` transforms stock Django Admin into a modern SaaS backoffice with grouped sidebars, KPI cards, and dark mode; `django-jazzmin` stays Bootstrap-aligned. | Place before `django.contrib.admin` in `INSTALLED_APPS`; drive Unfold sidebar sections directly from `plugin_registry.registry.get_all_plugins()` grouped by `category`. |
| **Model-Level Content Translation** | **django-modeltranslation** or **django-parler** (or `wagtail-localize`) | **High (Required for Dynamic Pages)** | `.po`/Rosetta only translates static template strings, **not** admin-created page titles, tabs, or blog posts. `modeltranslation` adds per-language columns transparently; `parler` uses translation tables; `wagtail-localize` integrates with PO/DeepL. | Pair with `language_management` so admin-created tabs/pages/posts automatically translate across `LANGUAGES` (`en, es, pt, fr, it, ja`). |
| **Unified API & OpenAPI Docs** | **drf-spectacular** (on existing DRF) or **django-ninja** | **High** | `drf-spectacular` auto-generates OpenAPI 3 / Swagger / Redoc from existing DRF 3.18.2 without rewriting endpoints. | Add an `api_router` hook to `AppPlugin` so `crm`, `erp`, `intelligent_tracker_hub`, `polls`, and `user_management` mount cleanly under `/api/v1/` with unified docs. |
| **Query Filtering & Bulk Admin Ops** | **django-filter**, **django-import-export** | **High** | Eliminates manual `request.GET` filtering boilerplate in `crm`/`erp`/`video_gallery` and enables CSV/XLSX import/export in admin. | Wire `FilterSet` classes into list views/API viewsets and `ImportExportModelAdmin` into `erp`/`crm`/`location_management`. |
| **HTMX Ergonomics & Partial Rendering** | **django-htmx**, **django-template-partials** | **High** | `htmx` 1.9.12 is already loaded in templates (`todo` uses `HX-Request`), but `django-htmx` middleware (`request.htmx`) and named inline partials make partial updates clean across all apps. | Add `django-htmx` middleware to support zero-reload page blocks, inline polls, and live CRM/ERP tables across all 3 themes. |
| **Media & Cloud Storage** | **django-filer** / **django-storages** | **Medium-High** | `django-filer` adds folder-organized media management; `django-storages` swaps local `media/` for S3/GCS/Azure in production. | Share media vault between Blog/Pages, `erp.Product` images, and `video_gallery` thumbnails. |

---

## 5. Three-Tier Target Architecture Options

1. **Tier 1 — Pragmatic Custom Page & Blog App (`pages` + `django-treebeard` + `django-unfold`)**
   - Build a focused `pages` Django app inside the existing admin (`django-unfold` styled) with hierarchical `Page` (treebeard), `BlogPost`, `Category`/`Tag`, and JSON/inline content blocks (`django-content-editor`).
   - *Best when:* You want 100% of management in a single Django Admin, minimal external framework conventions, and fast incremental shipping.
2. **Tier 2 — Hybrid Ecosystem Platform (`Wagtail` + `AppPlugin v2` + `django-unfold`) [Recommended]**
   - Use **Wagtail** as the hierarchical Page & Blog engine (`StreamField` blocks + draft/publish/schedule + previews + `show_in_menus` sync into `menu_management`), while keeping `crm`, `erp`, `intelligent_tracker_hub`, and `task_runner` in a `django-unfold`-themed Staff Workspace.
   - Extend `AppPlugin` (`plugin_registry/base.py`) with **Page Block Providers** (so any app—`polls`, `video_gallery`, `erp`, `crm`—can expose reusable `StreamField`/widget blocks that editors drop onto any page or blog post!) and **API Router hooks**.
   - *Best when:* You want a state-of-the-art editorial/blog experience AND true cross-app composition without reinventing a CMS.
3. **Tier 3 — Visual Inline Builder + Headless Composable API (`django CMS` OR Headless `Wagtail` + `drf-spectacular`/`django-ninja`)**
   - Either adopt `django CMS` (`djangocms-frontend` BS5 + `djangocms-blog`) for live on-page drag-and-drop editing, OR decouple content delivery via headless APIs + server-driven HTMX/Alpine block registry.
   - *Best when:* Non-technical editors strictly demand live on-page WYSIWYG editing or multi-channel headless mobile/web consumers.

---

## 6. Cross-Tool Synergy & Separation-of-Usages Matrix

To eliminate the *"stack of disconnected tools"* feel, every existing app is evaluated below for **where it belongs**, **what it should reuse from / feed into other apps**, and **whether to merge, embed, or isolate it**.

| App / Tool | Primary Audience & Zone | Keep Together or Separate? | Concrete Reuse & Cross-Tool Integration | Architectural Recommendation |
| :--- | :--- | :--- | :--- | :--- |
| **`home`** | Public Portal | **Merge into CMS / Page Engine** | Currently static views; `ContactView` drops data; `products.html` is hardcoded. Convert Home, About, Services into CMS-managed root pages; wire Contact form directly to **`crm.Lead` + `crm.InteractionLog`**; render Products dynamically from **`erp.Product`** (`is_public=True`). | **Upgrade / Absorb:** Replace static pages with dynamic CMS `Page` models while preserving legacy URL redirects (`/about.html`, etc.). |
| **`menu_management` & `plugin_registry`** | Platform Backbone | **Central Unifier (Keep & Upgrade)** | Currently syncs static `AppPlugin.menu_items` only (2-level header). Extend `AppPlugin` with `blocks/widgets`, `dashboard_widgets`, `search_provider`, and `api_urlpatterns`. Let `menu_management` merge **Plugin Tabs** + **CMS Page Tree** + **Footer Menu**. | **Upgrade to v2 Backbone:** Add caching, 3-level/mega-menu rendering, clickable parent pages, and CMS page FK links. |
| **`theme_management`** | Platform Presentation | **Keep Unified (Enforce Everywhere)** | Already enforces `bootstrap5` / `tailwind` / `minimal` via `@layer`. Ensure new CMS/Blog blocks and `django-htmx` partials render cleanly under `theme-adapter.css`, and retire legacy `templates/base.html` drift. | **Keep & Enforce:** Make every CMS `StreamField`/block template theme-aware via `ThemeTemplateLoader`. |
| **`video_gallery`** | Cross-Cutting Media Asset Hub | **Reuse Everywhere (Public + Security)** | Currently only linked by `intelligent_tracker_hub.SecurityEvent`. Keep public curated galleries (`is_public=True`) separate from private security evidence (`requires_staff=True`), and expose `VideoItem` as an **embeddable CMS/Blog block** and **`erp.Product` demo media**. | **Unify as Media Provider:** Separate public showcase vs private security vault via permissions, and register a CMS video block. |
| **`polls`** | Public & Member Engagement | **Embed, Don't Silo** | Instead of hiding polls only under `/polls/`, expose an `AppPlugin` **Poll Embed Block** so editors can drop live polls inside Blog posts, Product pages, or Community announcements, and optionally store poll respondent emails/feedback as **`crm.InteractionLog`**. | **Keep & Embed:** Add CMS widget + clean `custom_tags/present.py` coupling by moving tag into `polls`. |
| **`crm`** | Staff Backoffice + Public Lead Funnel | **Separate Staff UI; Expose Public Capture Hooks** | `crm.Contact` already links to `location_management` and `intelligent_tracker_hub` (visitor clearance). Add a **Lead Capture Service** reused by `home` Contact form, Newsletter signup, Blog CTA blocks, and `erp` Quote Requests. | **Keep Backoffice Separate; Share Intake API:** Expose reusable `LeadFormBlock` for CMS pages and link `Contact` <-> `SiteUser` (optional portal link). |
| **`erp`** | Staff Backoffice + Public Product Catalog | **Separate Inventory/Invoicing; Expose Catalog** | `erp.Product` has prices, SKU, descriptions, categories—while `home/products.html` is static! Add `is_published` / `public_summary` / `featured_image` on `Product` (or CMS `ProductShowcaseBlock`) so public Products pages stay synced with real ERP inventory. Link `Invoice.customer` optionally to **`crm.Company` / `crm.Contact`** instead of plain text! | **Integrate with CRM & Public Pages:** Link `erp.Invoice` -> `crm.Company/Contact`; expose read-only `ProductCatalogBlock` to public pages; remove or implement stub plugins cleanly. |
| **`intelligent_tracker_hub`** | Staff Security Ops + Edge API | **Strictly Isolate Security Zone** | Already well-integrated with `location_management`, `crm.Contact`, `video_gallery`, and `user_management`. Keep `/security/` and `/api/v1/` strictly gated (`is_staff` + HMAC) and **not** mixed into public nav (`requires_staff=True` in `AppPlugin`). | **Keep Isolated & Modularize:** Decompose `dashboard.html` (630L) and `api/*.py` functions > 40L; keep strict boundary from public CMS. |
| **`todo`** | Staff / Cross-App Action Center | **Promote to Cross-App `ActionItem` (`requires_staff=True` / User Portal)** | Currently a standalone 1-model CRUD demo (`title`, `text`, `created_at`) with no `user` FK. Add `owner` (`SiteUser`), `status`, `due_at`, and generic `content_type`/`object_id` target so it acts as a **Cross-App ActionItem / Follow-up Drawer** for `crm.Lead`, `erp.Invoice`, and `SecurityEvent` (while keeping its multi-theme `plugin_templates` test role). | **Promote & Integrate:** Attach owner + `GenericForeignKey`, gate behind auth/staff workspace, and auto-create follow-up tasks from Lead Intake. |
| **`webprogram`** | Developer Sandbox / Labs | **Separate into Optional "Labs" Plugin** | Brython client-side Python demo has no coupling to enterprise workflows (`crm`, `erp`, `cms`). | **Isolate / Feature-Flag:** Keep behind an optional `ENABLE_LABS_PLUGINS` toggle / staff-only Labs menu rather than top-level public enterprise nav. |
| **`task_runner`** | Staff Ops Infrastructure | **Keep Shared Engine; Hide from Public** | Already used by `language_management`, `crm`, and `erp`. Keep `/tasks/` staff-only (`requires_staff=True`) and surface job-progress toast/drawer widgets inside `crm` broadcasts, `erp` bulk invoicing, and `language_management` auto-translate. | **Keep as Shared Ops Backbone:** Expose reusable HTMX/WebSocket job-status partial for any app triggering async work. |
| **`language_management` + `timezone_management` + `location_management`** | Platform Utilities | **Keep Shared Core; Merge UX Controls** | `location_management` is already the shared geo master. `language_management` (`LayoutLanguages` dead model) and `timezone_management` (missing `app_name`) should combine into a clean **Locale & Preferences** service (auto-syncing user `SiteUser.timezone` and `preferred_language` across sessions). | **Consolidate Preferences:** Fix `app_name`, remove `LayoutLanguages` dead model, add model-level i18n via `wagtail-localize` for dynamic CMS/Blog content. |
| **`rest_api`** | API Gateway | **Merge with `/api/v1/` & Secure** | Currently only exposes `SiteUser` (anonymously readable!). Unify `/rest_api/` and `/api/v1/` under a single versioned `/api/v1/` namespace with `drf-spectacular` Swagger docs and per-plugin router registration (`AppPlugin.api_urlpatterns`). | **Unify & Harden:** Fix anonymous `UserViewSet` exposure immediately; add `drf-spectacular` + plugin API auto-mounting. |

---

## 7. Locked Architectural Decisions (`/grill-me` — 2026-11-14)

All 6 design-tree branches have been resolved with the user and form the binding contract for future agents:

1. **CMS & Blog Engine — Wagtail Hybrid (`wagtail` + `StreamField` + Live Preview + Userbar + `cms_bridge`)**
   - Mount Wagtail editorial UI at `/cms/` (with frontend Userbar + Side-by-Side Live Preview + Draftail WYSIWYG) and serve dynamic hierarchical `Page` trees + `BlogIndexPage` / `BlogPage` via theme-aware templates extending `base.html` and `theme-adapter.css`.
2. **Backoffice & Staff Workspace — `django-unfold` (`/admin/`) + Wagtail (`/cms/`) + Frontend Ops Dashboards**
   - Skin `/admin/` with `django-unfold` (modern Tailwind UI) with cross-links to `/cms/` (editorial content), `/rosetta/` (static PO translations), and frontend operational dashboards (`/crm/`, `/erp/`, `/security/`, `/tasks/`).
3. **Navigation Hierarchy & Dynamic i18n — Unified `menu_management` + `wagtail-localize`**
   - Sync Wagtail `show_in_menus` pages idempotently into `menu_management` alongside `AppPlugin.menu_items` and custom links (single unified navbar).
   - Add per-role/locale caching (invalidated on `MenuItem`/Wagtail publish signals), support **clickable parent tabs** + **2-level header dropdowns** + **contextual section sidebar for 3rd-level sub-pages**, and translate dynamic CMS/Blog content across all 6 locales via `wagtail-localize` (integrating with `.po` / DeepL / Google Translate).
4. **Zone Separation & Tool Lifecycle — Public Portal vs. Staff Workspace vs. Labs**
   - **Public Portal:** CMS Pages, Blog, Public `erp` Product Showcase, Public `video_gallery`, Embedded `polls`, Contact/Lead Capture.
   - **Staff Workspace (`requires_staff=True`):** `crm`, `erp`, `intelligent_tracker_hub`, `task_runner`, `/cms/`, `/admin/`, and promoted **`todo` (`ActionItem`)** linked to `SiteUser` + generic target entities (`crm.Lead`, `erp.Invoice`, `SecurityEvent`).
   - **Labs (`ENABLE_LABS_PLUGINS`):** `webprogram` (Brython) isolated behind feature flag / Labs menu.
5. **Cross-App Data & Block Reuse (`AppPlugin v2`)**
   - **Lead Intake Pipeline:** `home` Contact & CMS CTA blocks create `crm.Lead` + auto-create a staff follow-up `ActionItem` (`todo`).
   - **Public Catalog & CRM Invoicing:** Published `erp.Product` records render on public Product pages & CMS blocks; `erp.Invoice` links optionally to `crm.Company`/`crm.Contact`.
   - **Composable CMS Blocks:** `AppPlugin v2` allows apps (`video_gallery`, `polls`, `erp`, `crm`) to expose Wagtail `StreamField` blocks (gating private `SecurityEvent` video evidence strictly to staff).
   - **Locale & Preferences Consolidation:** Fix `timezone_management` `app_name`, remove dead `LayoutLanguages`, and sync user preferences with `SiteUser`.
6. **Security Hardening, API Unification & In-App Plugin Marketplace**
   - **Hardening:** Lock down `/rest_api/users/` (`IsAdminUser` / authenticated self-only), strip `templates/partials/scripts.html#L31` literal key comment, enforce strict production env-var checks (`DEBUG=False`), and resolve dead views (`user_management.views.upload_pic`, `webprogram.views.index2`).
   - **Unified API (`/api/v1/`):** Consolidate `/rest_api/` and `intelligent_tracker_hub` `/api/v1/` behind `drf-spectacular` (OpenAPI 3 / Swagger) with `AppPlugin v2` router auto-mounting.
   - **In-App Module Marketplace (`PluginState` + Entry Points):** Persist `PluginState` (`is_enabled`, `config_json`) in DB, render a Marketplace card UI in `django-unfold`, discover external plugin packages via `importlib.metadata.entry_points(group="enterprise_website.plugins")`, and gate URLs/menus/blocks/tasks safely at runtime without mutating `INSTALLED_APPS` or dropping schema tables.

---

## 8. Recommended Phased Roadmap for Future Agents

> Execute strictly one milestone at a time via `/plan` / `plan_engine.py`, keeping new modules <= 350 lines and functions <= 40 lines, and running `pytest` + `diagnose.py` verification at every gate.

| Phase | Milestone Focus | Key Deliverables |
| :--- | :--- | :--- |
| **Phase 1** | **Security, Dead-Code & Hygiene Hardening** | Lock down `UserViewSet` permissions, move serializers/views out of `rest_api/urls.py`, strip literal key comment in `scripts.html`, remove dead `upload_pic`/`index2`/`LayoutLanguages`, add `app_name` to `timezone_management/urls.py`, wrap `webprogram` title in `_()`, and wire `ContactView.post` to persist/create `crm.Lead`. |
| **Phase 2** | **`AppPlugin v2` & In-App Module Marketplace** | Add `PluginState` model, runtime route/menu/block gating middleware/helpers, `importlib.metadata` entry-point discovery, `django-unfold` `/admin/` skin + Marketplace management view, and zone separation (`Public` vs `Staff` vs `ENABLE_LABS_PLUGINS` for `webprogram`). |
| **Phase 3** | **Wagtail Hybrid CMS, Blog & `menu_management` Bridge** | Integrate `wagtail` + `wagtail-localize`, create `home`/`cms` `StandardPage` + `BlogIndexPage`/`BlogPage` + theme-aware `StreamField` blocks, build `cms_bridge` syncing `show_in_menus` into cached `menu_management`, and upgrade theme headers for clickable parents + 2-level dropdown + 3rd-level sidebar trees. |
| **Phase 4** | **Cross-App Pipelines & Composable Blocks** | Register `AppPlugin v2` Wagtail blocks for `video_gallery` (public vs staff evidence split), `polls` (move `show_results` tag out of `custom_tags`), `erp.Product` public showcase, and `crm` Lead CTA; link `erp.Invoice` -> `crm.Company/Contact`; promote `todo` to cross-app `ActionItem` (`GenericForeignKey`). |
| **Phase 5** | **Unified `/api/v1/` + Modularity Paydown** | Mount `drf-spectacular` Swagger/OpenAPI + plugin API routers under `/api/v1/`, add `django-filter` / `django-import-export` / `django-htmx`, and decompose existing HARD/WARN files (`intelligent_tracker_hub/dashboard.html`, `erp/pdf.py`, `intelligent_tracker_hub/api/*.py`). |
