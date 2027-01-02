# Pending Work Handoff Backlog (2027-01-01, Triaged)

Slug: `pending_handoff_20270101` | Git state: 0 unpushed commit(s) | Branch: `feature/hud-cheked-improvements`.
Triaged from `plan_engine.py compile-pending --root . --write --init` during the 2027-01-01 retrospective.

## Milestone 1: Actionable Follow-Ups & Cross-Repo Hygiene

### Completed in 2027-01-01 Retrospective
- [x] **AGENTS.md**: Folded all 7 deduplicated `LEARN_QUEUE.md` deltas into §10–12 (including `{% trans ... as var %}{{ var|escapejs }}`, `theme-interactive.{css,js}`, pinned `host:port` fail-closed SSRF, ZIP Unix symlink mode, root `conftest.py`, `PluginGatingMiddleware` `db` fixture, `load_dotenv` patch on `importlib.reload`). Size: 15,905 / 24,000 bytes.
- [x] **.frontier/LEARN_QUEUE.md**: Cleared 7 folded project candidates, 1 resolved tooling gap, and 1 stale escalated root cause (`ceec1ef7`, fixed upstream in `skills` commit `d84a94d`).
- [x] **.venv tooling**: Installed `ruff 0.17.8` and `mypy 2.5.0` so `diagnose.py audit` no longer skips lint/typecheck stages.

### Deferred / Optional Follow-Ups (Accepted Hygiene & Cross-Repo)
- [ ] **requirements/local.txt**: Optionally pin `ruff` and `mypy` for CI/teammate parity (currently installed locally in `.venv` only).
- [ ] **plan-doctor / squash-merge reconciliation (PR #8 `0c41bed`)**: Wait for active `skills` session (`pending_skills_triage_20270101`) to land edits to `plan_commit_resolve.py` / `plan_pending_compiler.py`, then re-check the 8 PR #8 squash-merged plans (`create_enterprise_site_pip_cli`, `create_site_scaffolding_wizard`, `platform_evolution_master_roadmap`, `step_1_security_hygiene_hardening`, `step_2_plugin_marketplace_and_unfold_admin`, `step_3_wagtail_cms_blog_and_navigation`, `step_4_cross_app_blocks_and_pipelines`, `step_5_unified_api_and_modularity_paydown`) — all original SHAs still exist on `feature/major-architecture-vulnerability-improvements{,-2}`.
- [ ] **skills `plan_doctor.py` SSOT fix (cross-repo)**: Update `_fix_unreachable` / `check_drift` to report unresolved squash-merged SHAs instead of printing `no unreachable-sha drift.` (avoid editing `skills/` while `pending_skills_triage_20270101` is in flight).
- [ ] **Legacy docs classification**: Keep `INTELLIGENT_TRACKER_INTEGRATION_PLAN.md` and `milestone_plan.md` intact as historical design docs (`legacy_no_milestones` hygiene — no migration required).
- [ ] **Historical retro-integrity warnings (waived)**: Leave `coordinated_framework_upgrade_plan` (3/4), `intelligent_tracker_phase_e5_alignment` (0/3), `observations_connector` (0/3), and `retro_16sess_followups_backlog` (0/1) as waived historical gaps rather than inventing fabricated retrospective entries.

Verifier: `pytest`
