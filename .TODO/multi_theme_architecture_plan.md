# Implementation Plan: Enterprise Multi-Theme Architecture & Container Parity

**Plan Slug:** `multi_theme_architecture_plan`  
**Author:** Frontier Architect  
**Date:** 2026-11-11  
**Status:** Complete (All Milestones 1–4 Verified & Passed)  
**Execution Mode:** 1-Phase-Per-Turn Execution Gate (All 4 Phases Complete)

---

## 1. Executive Summary & Architectural Context

During our architectural interview (`/grill-me`), we resolved the key design dependencies for the enterprise multi-theme system:
1. **Product Strategy:** Multi-theme capability (Bootstrap 5.3, Tailwind CSS, Minimal Semantic) is maintained as an interactive showcase, but engineered with **strict decoupling** so that picking a single framework in the future requires **zero template rewrites** across domain apps (CRM, ERP, Todo, Blog, Auth).
2. **Hybrid Component & Layout Contract:** Domain templates use standard, ubiquitous layout classes (`.container`, `.row`, `.col-*`, `.card`, `.btn`) with zero Python runtime overhead, while complex showcase widgets (Header/Navbar, KPI cards) use theme-specific partials.
3. **CSS Cascade Layers (`@layer`):** Mathematical specificity guarantees that utility classes naturally override component styles without `!important`.
4. **Immediate Regression Fix:** Resolve the Tailwind CSS `.container` bug where lack of `margin-inline: auto` pins content hard to the left edge of wide screens.

---

## 2. Quantitative Modularity & File Budgets

All target files adhere strictly to project Modularity Budgets ($\le$ 350 lines soft ceiling, $\le$ 500 lines hard ceiling):

| Target File | Current Lines | Planned Net Lines | Budget Status | Responsibility |
| :--- | :--- | :--- | :--- | :--- |
| `static/css/theme-adapter.css` | 255 lines | ~285 lines | **PASS** (< 350L) | Layout adapter (`.container`, `.row`, `.col-*`, utilities) |
| `templates/themes/tailwind/partials/styles.html` | 146 lines | ~158 lines | **PASS** (< 350L) | Tailwind CDN config & theme styles |
| `templates/themes/minimal/partials/styles.html` | 216 lines | ~224 lines | **PASS** (< 350L) | Minimal Semantic tokens & layout |
| `static/css/theme-tokens.css` | 236 lines | ~248 lines | **PASS** (< 350L) | CSS custom properties & design tokens |
| `tests/test_theme_management.py` | 218 lines | ~275 lines | **PASS** (< 350L) | Automated parity & CSS hygiene test suite |

---

## 3. Surface Invariants & Public API Contracts

1. **HTML Class Contract:** Shared templates MUST remain decoupled from framework specifics; they consume `.container`, `.row`, `.col-*`, `.card`, `.btn`, `.btn-primary`.
2. **Container Centering Invariant:** In all 3 themes (`bootstrap5`, `tailwind`, `minimal`), `<div class="container">` MUST render with:
   - `width: 100%`
   - `margin-left: auto; margin-right: auto;`
   - Balanced horizontal gutters (`padding-left`, `padding-right`)
   - Responsive breakpoints matching the enterprise grid: `sm: 540px`, `md: 720px`, `lg: 960px`, `xl: 1140px`, `xxl: 1320px`.
3. **Zero `!important` Invariant:** Application stylesheets (`theme-tokens.css`, `theme-adapter.css`, `main.css`, templates) MUST NOT contain `!important`. Only vendor source code (`bootstrap/`, `magnific-popup.css`) and framework protocols (`[x-cloak]`, email tracking) retain `!important`.

---

## 4. Multi-Phase Roadmap & Milestones

### Phase 1: Container Parity & Tailwind Bridge (**ACTIVE EXECUTION TARGET**)
- [x] **static/css/theme-adapter.css**: Implement the universal `.container` and `.container-fluid` responsive grid rules under `@layer theme-adapter` with `margin-inline: auto` and gutter variables.
- [x] **templates/themes/tailwind/partials/styles.html**: Configure `tailwind.config` with `theme.container.center = true` and `theme.container.padding = '1rem'`.
- [x] **templates/themes/minimal/partials/styles.html**: Harmonize `.container` rules to use design token variables for gutters and widths.
- [x] **tests/test_theme_management.py**: Add `test_container_centering_across_all_themes` and `test_theme_adapter_defines_container` asserting centered containers and adapter linkage.

### Phase 2: Formal CSS Cascade Layers (`@layer`) Architecture (**DEFERRED TO TURN 2**)
- [x] **static/css/theme-tokens.css**: Declare explicit layer hierarchy `@layer tokens, framework, adapter, components, utilities;` and wrap token definitions in `@layer tokens`.
- [x] **static/css/theme-adapter.css**: Ensure all adapter rules and utility overrides sit cleanly inside their corresponding cascade layers.
- [x] **templates/themes/bootstrap5/partials/styles.html**: Align Bootstrap stylesheet loading with the global layer hierarchy.

### Phase 3: Automated CSS Hygiene & Anti-Regression Suite (**DEFERRED TO TURN 3**)
- [x] **tests/test_theme_management.py**: Add `test_zero_important_in_application_stylesheets` scanning `theme-tokens.css`, `theme-adapter.css`, and custom stylesheets.
- [x] **tests/test_theme_management.py**: Add DOM assertions checking that `<div class="container">` elements in CRM and Todo templates inherit centered layout across themes.

### Phase 4: Migration Log & Decoupling Documentation (**DEFERRED TO TURN 4**)
- [x] **MIGRATION_LOG.md**: Document the complete multi-theme architecture, container parity fix, and the 1-step decoupling recipe for future consolidation.
- [x] **docs/THEME_ARCHITECTURE.md**: Document the layout contract and developer guidelines for adding new views.

---

## 5. Scenario Combinations Matrix

| Scenario # | Theme Context | Target Template | Expected Container State | Verification Check |
| :--- | :--- | :--- | :--- | :--- |
| **S1** | `bootstrap5` | `crm/dashboard.html` | Centered (`margin: 0 auto; max-width: 1320px`) | `pytest tests/test_theme_management.py -k test_container` |
| **S2** | `tailwind` | `crm/dashboard.html` | Centered (`margin: 0 auto; max-width: 1280px`) | `pytest tests/test_theme_management.py -k test_container` |
| **S3** | `minimal` | `crm/dashboard.html` | Centered (`margin: 0 auto; max-width: 1200px`) | `pytest tests/test_theme_management.py -k test_container` |
| **S4** | All Themes | Application CSS | Zero `!important` occurrences | `pytest tests/test_theme_management.py -k test_zero_important` |
| **S5** | Regression | Full Test Suite | 100% Green (14+ tests passing) | `python manage.py test` |

---

## 6. Definition of Done (DoD) for Milestone 1

1. `.container` is defined in `theme-adapter.css` with responsive max-widths and `margin-right: auto; margin-left: auto;`.
2. `tailwind.config` specifies `container: { center: true, padding: '1rem' }`.
3. New automated test in `tests/test_theme_management.py` passes without error.
4. Full Django test suite (`python manage.py test`) runs and passes with zero regressions.
5. Interactive checkpoint prompt presented to the user to review before proceeding to Phase 2.

