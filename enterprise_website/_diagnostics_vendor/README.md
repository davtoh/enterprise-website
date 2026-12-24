# Vendored `system-diagnostics` Observation Engine (Wire Contract v1)

This directory vendors the pure-stdlib runtime modules and HUD assets from the `system-diagnostics` skill as a **fallback** so `enterprise_website` still supports `/api/diagnostics/*` in fresh clones and Docker containers when `SYSTEM_DIAGNOSTICS_DIR` and external skill directories are absent.

Resolution order in `enterprise_website/diagnostic_bridge.py`:

1. `SYSTEM_DIAGNOSTICS_DIR` (explicit override)
2. External skill directories (repo ancestors, `~/.claude/skills/`, sibling `system-diagnostics`, `~/.gemini/config/skills/`)
3. This vendored copy (`enterprise_website/_diagnostics_vendor/scripts`) as offline/clone fallback

## Contents

- `scripts/` — 17 standard-library-only Python modules:
  - 14 observation runtime modules (`observation_routes.py`, `observation_assets.py`, `observation_requests.py`, `observation_screenshots.py`, `observation_fetch.py`, `observation_store.py`, `observation_token.py`, `observation_fields.py`, `observation_identity.py`, `observation_merge.py`, `observation_queries.py`, `observation_revisions.py`, `observation_traces.py`, `observation_perf.py`)
  - 3 transitive stdlib-only dependencies imported by `observation_routes.py`, `observation_requests.py`, `observation_store.py`, and `observation_token.py` (`defect_catalog.py`, `defect_reconcile.py`, `scaffold_templates.py`)
- `assets/` — 20 `hud_*.js` ES5 script fragments bundled by `observation_assets.hud_bundle()`.

The sibling `scripts/` + `assets/` layout is preserved so `observation_assets.ASSETS_DIR` (`Path(__file__).resolve().parent.parent / "assets"`) resolves without patching any vendored module.

## Upstream Sync Metadata

- **Upstream source:** `system-diagnostics` skill (`scripts/` and `assets/`)
- **Pinned sync date:** `2026-12-20`
- **Packaging scope:** Excluded from `create-enterprise-site` (`pyproject.toml` packages only `create_enterprise_site*`, `plugin_registry`, and `plugin_registry.scaffolding*`).

## Refreshing the Vendored Copy

Copy the 17 Python modules from `<system-diagnostics>/scripts/` into `enterprise_website/_diagnostics_vendor/scripts/` and the 20 `hud_*.js` files from `<system-diagnostics>/assets/` into `enterprise_website/_diagnostics_vendor/assets/`, update the pinned sync date above, and re-run:

```bash
pytest tests/test_diagnostics_connector.py -v
```
