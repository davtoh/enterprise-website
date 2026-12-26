# Step 2: Multi-Theme Header, Dropdown & Hero CTA Parity (`OBS-001`–`OBS-006`)

**Parent Roadmap:** `.TODO/audit_remediation_master_roadmap.md` (Milestone 2 of 3)
**Observations Covered:** `OBS-001`, `OBS-002`, `OBS-003`, `OBS-004`, `OBS-005`, `OBS-006`
**Baseline Verified:** `pytest tests/test_theme_management.py -v` -> 25 passed; `diagnose.py audit` confirmed all target templates/stylesheets `< 350L` (`static/css/theme-adapter.css` is `335L`, leaving 15 lines of headroom; `tests/test_theme_management.py` is `373L` WARN, so all new tests belong in a new `tests/test_theme_layout.py`).

## Architectural Pre-Flight & Public Surface Invariants

1. **Zero `!important` & `@layer` Precedence:** All application CSS (`static/css/theme-tokens.css`, `static/css/theme-adapter.css`, and theme `partials/styles.html` `<style>` blocks) must remain free of `!important` (except `[x-cloak]`, enforced by `TestThemeHygieneAndLayout.test_zero_important_in_application_stylesheets`). Override `static/css/main.css` (`@layer framework`) rules cleanly from `@layer components` (`theme-tokens.css`) without modifying 4025L `main.css`.
2. **Semantic Landmarks & JS Compatibility:** Eliminate invalid nested `<header><header>` tags in `tailwind` and `minimal` while retaining `<header id="header">` on all themes so `static/js/controllers/navigation.js` (`$("#header").outerHeight()` and `.header-scrolled`) and legacy `templates/base.html` remain intact.
3. **Modularity Budget Guard:** Keep `static/css/theme-adapter.css` strictly `< 350L` (add only compact universal utilities; place Minimal-specific `.banner-area` hero styling, mobile collapse rules, and dropdown spacing in `templates/themes/minimal/partials/styles.html`, currently `224L`), and create `tests/test_theme_layout.py` (`< 350L`, classes `<= 12` methods, functions `<= 40L`) instead of appending to 373L `tests/test_theme_management.py`.
4. **i18n & FontAwesome 4.x Compliance:** All new controls (e.g., Minimal mobile navigation toggle) must use `fa fa-*` icons (`fa fa-bars`, `fa fa-times`) and reuse translated strings (`{% trans "Toggle navigation" %}`) with `aria-current="page"` on active links.
5. **Visible UI Verification Mandate:** Every multi-theme UI fix is verified both via Django test-client DOM/CSS contract tests in EN & FR and via a real-browser headless CDP layout audit across `768x900`, `1024x900`, and `1280x900` before resolving `OBS-001`–`OBS-006`.

## Scenario Combinations Matrix

| Scenario # | Theme / Locale | Viewport / Route | Expected Result | Verifier |
| :--- | :--- | :--- | :--- | :--- |
| **S1** | `bootstrap5` (EN & FR) | `1024x900`, `1280x900` on `/` & `/contact/` | Single-line vertically centered nav (`align-items-lg-center`, `text-nowrap`), active link uses `--brand-primary`, `#header.site-header` is sticky with `padding: 0` (no 20px fixed strip) | `pytest tests/test_theme_management.py tests/test_theme_layout.py -v` |
| **S2** | `tailwind` (EN & FR) | `768x900`, `1024x900`, `1280x900` on `/` & `/contact/` | Mobile drawer at `768px` (`lg:hidden`); single-line desktop nav at `>=1024px` (`lg:flex`) with `whitespace-nowrap`, `min-w-0`, `flex-shrink-0`, zero vertical clipping and zero `"Contact"`/theme-selector collision | `pytest tests/test_theme_management.py tests/test_theme_layout.py -v` |
| **S3** | `minimal` (EN & FR) | `768x900`, `1024x900`, `1280x900` on `/` & `/contact/` | Collapsible mobile drawer at `<1024px`, single-line desktop nav at `>=1024px`, dropdown panels anchored directly beneath trigger buttons (`.position-relative.d-inline-flex` backed by CSS) | `pytest tests/test_theme_management.py tests/test_theme_layout.py -v` |
| **S4** | `minimal` / all themes (EN & FR) | `1280x900` on `/` hero `.banner-area` | Dark high-contrast `.banner-area` background with `#ffffff` text in Minimal; `.btn-hero-cta:hover` and `:focus-visible` remain clearly visible across all 3 themes | `pytest tests/test_theme_management.py tests/test_theme_layout.py -v` |

---

## Milestone 1: Bootstrap 5 & Tailwind Header Parity (`OBS-001`, `OBS-002`, `OBS-003`, `OBS-006`)

- [x] **static/css/theme-tokens.css**: Add `@layer components` `#header.site-header` (`position: sticky; top: 0; padding: 0; background: transparent; z-index: 1020;`) and `#header.site-header.header-scrolled { background: transparent; }` overrides to neutralize legacy `main.css` fixed/20px-padding rules without `!important`, and enforce `white-space: nowrap` + `--brand-primary` active styling on `.navbar-brand-theme .nav-link` (`OBS-001`, `OBS-002`).
- [x] **templates/themes/bootstrap5/base.html**: Add `class="site-header sticky-top"` on outer `<header id="header">` so sticky positioning owns the landmark cleanly without double-wrapping fixed + sticky-top (`OBS-002`).
- [x] **templates/themes/bootstrap5/partials/header.html**: Remove duplicate `sticky-top` on inner `<nav>`, add `align-items-lg-center gap-lg-1` on primary `ul.navbar-nav`, add `flex-shrink-0` on brand and right utility `ul`, add `text-nowrap` across nav links/buttons (including `templates/themes/bootstrap5/partials/theme_selector.html`), and replace active `text-primary` with `aria-current="page"` (`OBS-001`, `OBS-002`).
- [x] **templates/themes/tailwind/partials/header.html**: Convert inner nested `<header>` to a non-landmark `<div>`, replace fixed `h-16` with `min-h-16 py-2 gap-3 lg:gap-4`, promote desktop nav from `md:flex`/`md:hidden` to `lg:flex`/`lg:hidden` with `min-w-0 flex-1 gap-1 xl:gap-2`, add `whitespace-nowrap` and `flex-shrink-0` across links/brand/right controls (including `templates/themes/tailwind/partials/theme_selector.html`), add `aria-current="page"`, and render child/auth/locale links in the mobile drawer (`OBS-003`, `OBS-006`).
- [x] **tests/test_theme_layout.py**: Create dedicated layout contract test suite (`< 350L`, leaving 373L `tests/test_theme_management.py` untouched) verifying Bootstrap 5 and Tailwind header parity, zero nested `<header>`, `@layer` `#header` override, and EN/FR rendering without `!important`.

Verifier: `pytest tests/test_theme_management.py tests/test_theme_layout.py -v`

---

## Milestone 2: Minimal Semantic Dropdown Anchoring, Mobile Collapse & Hero CTA Contrast (`OBS-003`, `OBS-004`, `OBS-005`)

*Deferred to Next Turn / Milestone*

- [ ] **static/css/theme-adapter.css**: Add compact `@layer utilities` positioning/flex/contrast rules (`.position-relative`, `.d-inline-flex`, `.text-nowrap`, `.flex-shrink-0`, `.text-white`, `.text-white-50`) while keeping the stylesheet strictly `< 350L` (`OBS-004`, `OBS-005`).
- [ ] **templates/themes/minimal/partials/styles.html**: Replace fixed `height: 64px` with `min-height: 64px` + nowrap/gap rules, add `< 1024px` responsive mobile toggle/drawer styles, refine trigger-anchored `.minimal-dropdown` / `.dropdown-panel` offsets, and style `.banner-area` with a dark high-contrast slate-to-brand gradient and `#ffffff` text (`OBS-003`, `OBS-004`, `OBS-005`).
- [ ] **static/css/theme-tokens.css**: Refine `.btn-hero-cta:hover` and `.btn-hero-cta:focus-visible` with translucent `rgba(255, 255, 255, 0.16)` background, `#ffffff` border/text, and visible focus outline across all 3 themes (`OBS-005`).
- [ ] **templates/themes/minimal/partials/header.html**: Convert inner nested `<header>` to `<div class="minimal-header-inner" x-data="{ mobileMenuOpen: false }">`, add Alpine.js mobile collapse toggle (`fa fa-bars` / `fa fa-times`, `aria-label="{% trans 'Toggle navigation' %}"`) and mobile drawer, add `text-nowrap` and `aria-current="page"`, and verify `position-relative d-inline-flex` wrappers across header and `templates/themes/minimal/partials/theme_selector.html` (`OBS-003`, `OBS-004`).
- [ ] **tests/test_theme_layout.py**: Add Minimal Semantic CSS-utility coverage and layout assertions verifying dropdown wrapper classes exist in CSS, zero nested `<header>`, mobile toggle i18n/FA4 icons, and dark `.banner-area` + `.btn-hero-cta:hover` contrast (`OBS-003`, `OBS-004`, `OBS-005`).

Verifier: `pytest tests/test_theme_management.py tests/test_theme_layout.py -v`

---

## Milestone 3: Real-Browser EN/FR Multi-Viewport Verification, `OBS-001`–`OBS-006` Closure & Sign-Off

*Deferred to Next Turn / Milestone*

- [ ] **tests/test_theme_layout.py**: Execute a real-browser headless CDP verification (`diagnose.py ui --headless` against an ephemeral local Django server across `bootstrap5`, `tailwind`, and `minimal` in EN and FR at `768x900`, `1024x900`, and `1280x900` on `/` and `/contact/`) confirming zero horizontal overflow, single-line aligned headers, zero nav/theme-selector collision, trigger-anchored Minimal dropdowns, and high-contrast Minimal `.btn-hero-cta:hover`, then tear down the ephemeral server cleanly.
- [ ] **.diagnostics/observations.jsonl**: Resolve `OBS-001`, `OBS-002`, `OBS-003`, `OBS-004`, `OBS-005`, and `OBS-006` via `diagnose.py observations resolve` with root-cause summary and commit SHA, then verify via `diagnose.py observations list` that none of `OBS-001`–`OBS-006` remain open.
- [ ] **CHANGELOG.md**: Record Step 2 completion via `diagnose.py changelog add --plan step_2_multitheme_ui_remediation --no-commit-hint`.
- [ ] **tests/test_theme_management.py**: Run full theme test suite, modularity audit across all modified files (`< 350L`, zero `!important`), and repository hygiene scan (`diagnose.py scan --path .`) before closing Step 2 and syncing `audit_remediation_master_roadmap`.

Verifier: `pytest tests/test_theme_management.py tests/test_theme_layout.py -v`
