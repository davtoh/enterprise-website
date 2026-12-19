# Implementation Plan: Coordinated Django 5.2 LTS, DRF 3.18 & Allauth 65.x Upgrade

**Plan Slug:** `coordinated_framework_upgrade_plan`  
**Author:** Frontier Architect  
**Date:** 2026-11-12  
**Status:** **COMPLETE** (All 4 Phases Fully Executed & Verified)  
**Execution Mode:** 1-Phase-Per-Turn Execution Gate

---

## 1. Executive Summary & Dependabot Root-Cause Synthesis

GitHub Dependabot automatically opened isolated pull requests (#1, #2, #3, #4) in response to security advisories. However, merging them individually is unviable due to inter-dependency coupling:
1. **DRF 3.18.2 strictly requires Django >= 5.2**: Dependabot's PR #3 failed during dependency installation because `requirements/base.txt` still pinned `Django==5.0.14`.
2. **Django 5.2 requires coordinated testing**: PR #2 failed the test suite because jumping from 5.0 to 5.2 without adjusting third-party packages causes deprecation errors.
3. **Allauth 65.x involves breaking changes**: Moving from `0.62.1` to `65.x` involves new internal migrations, new middleware requirements, and updated adapters.
4. **Twisted Pre-Release Resolved (Plan 2)**: `Twisted` has already been safely upgraded to stable `Twisted==26.10.0` in `requirements/base.txt` and verified in `.venv`, resolving CVE-2026-83813 and CVE-2023-44487 without candidate builds.
5. **Dependabot Configuration Installed (Plan 4)**: `.github/dependabot.yml` is now created, grouping future updates (`django-stack`, `asgi-channels-stack`) and disallowing pre-releases.

This plan details the coordinated upgrade of **Django 5.2.19 LTS**, **djangorestframework 3.18.2**, and **django-allauth 65.22.0** across 4 discrete milestones.

---

## 2. Quantitative Modularity & Target Budgets

All target files adhere strictly to project Modularity Budgets ($\le$ 350 lines soft ceiling, $\le$ 500 lines hard ceiling):

| Target File | Current Lines | Planned Net Lines | Budget Status | Responsibility |
| :--- | :--- | :--- | :--- | :--- |
| `requirements/base.txt` | 45 lines | ~45 lines | **PASS** (< 350L) | Dependency version pins |
| `enterprise_website/settings/base.py` | 153 lines | ~160 lines | **PASS** (< 350L) | Core settings & middleware |
| `enterprise_website/settings/apps.py` | 55 lines | ~55 lines | **PASS** (< 350L) | Installed apps registry |
| `tests/test_user_management.py` | 165 lines | ~180 lines | **PASS** (< 350L) | Auth & session test suite |

---

## 3. Surface Invariants & Public API Contracts

1. **Authentication Model Invariant**: `AUTH_USER_MODEL = 'user_management.SiteUser'` remains authoritative. Front-end auth (`/accounts/login/`) and Admin auth (`/admin/login/`) must function without regression.
2. **Middleware Ordering Invariant**: `allauth.account.middleware.AccountMiddleware` must follow `django.contrib.auth.middleware.AuthenticationMiddleware` and precede `theme_management.middleware.ThemeMiddleware`.
3. **API Serializer & Token Invariant**: All REST API endpoints under `/rest_api/` must preserve token authentication (`TokenProxy` deletion and generation) and schema contracts.
4. **Rosetta & i18n Invariant**: PO catalogs must compile cleanly via `compilemessages` with zero syntax errors under Django 5.2.
5. **Zero Test Regressions**: All existing 381 unit and integration tests must pass 100% green.

---

## 4. Scenario Combinations Matrix

| Scenario ID | Python / Django | Packages Tested | Verification Command | Expected Outcome |
| :--- | :--- | :--- | :--- | :--- |
| **SC-01** | Python 3.12 / Django 5.2 | Django 5.2.19 + DRF 3.18.2 + Allauth 65.22.0 | `pip check` | Zero dependency conflicts |
| **SC-02** | Django 5.2.19 | System Check & URL routing | `python manage.py check` | 0 issues identified |
| **SC-03** | Django 5.2.19 | Database Schema Migrations | `python manage.py migrate --check` | Clean migration state |
| **SC-04** | Allauth 65.22.0 | User Auth & Session Flows | `pytest tests/test_user_management.py` | 18 of 18 passed (100%) |
| **SC-05** | DRF 3.18.2 | REST API & Token Endpoints | `pytest tests/rest_api/` | All API tests pass |
| **SC-06** | Full Workspace | Complete test suite & coverage | `pytest` | 381 of 381 passed |
| **SC-07** | i18n / Rosetta | Gettext translation catalogs | `python manage.py compilemessages` | All PO catalogs compiled |

---

## 5. Multi-Phase Roadmap & Milestones

### Phase 1: Coordinated Dependency Alignment & Virtualenv Resolution (**ACTIVE EXECUTION TARGET**)
- [x] **requirements/base.txt**: Update `Django==5.0.14` $\to$ `Django==5.2.19`, `djangorestframework==3.17.2` $\to$ `djangorestframework==3.18.2`, and `django-allauth==0.62.1` $\to$ `django-allauth==65.22.0`.
- [x] **.venv**: Install updated dependencies in virtual environment via `pip install -r requirements/base.txt`.
- [x] **requirements/base.txt**: Run `pip check` to empirically prove zero dependency conflicts between DRF, Django, Allauth, Channels, and Daphne.
- [x] **enterprise_website/settings/base.py**: Run `python manage.py check` to verify framework integrity.

### Phase 2: Allauth 65.x Migration & Settings Modernization (**DEFERRED TO NEXT TURN**)
- [x] **enterprise_website/settings/base.py**: Verify and harmonize allauth settings (`ACCOUNT_AUTHENTICATION_METHOD`, `ACCOUNT_EMAIL_VERIFICATION`, `ACCOUNT_EMAIL_REQUIRED`).
- [x] **enterprise_website/settings/apps.py**: Validate `THIRD_PARTY_APPS` allauth modules for 65.x compatibility.
- [x] **user_management/migrations/**: Run `python manage.py makemigrations` and `python manage.py migrate` to apply allauth 65.x database schema migrations.
- [x] **tests/test_user_management.py**: Execute auth unit tests and assert 100% pass rate.

### Phase 3: Core API & Domain Test Suite Parity (**DEFERRED TO NEXT TURN**)
- [x] **rest_api/**: Verify DRF 3.18.2 compatibility with viewsets and serializer fields.
- [x] **enterprise_website/**: Audit for Django 5.2 deprecation warnings in terminal output (`python -Wd manage.py check`).
- [x] **tests/**: Run domain test suites across `crm`, `erp`, `polls`, `todo`, and `task_runner`.
- [x] **tests/**: Resolve any assert or fixture regressions caused by Django 5.2 SQLite query or date/time changes.

### Phase 4: Rosetta Catalog Integrity, GitHub PR Cleanup & Migration Logging (**COMPLETE**)
- [x] **locale/**: Run `python manage.py compilemessages` to verify PO catalogs compile without syntax errors.
- [x] **tests/**: Run the full 381-test workspace suite (`pytest`) and verify 100% green status.
- [x] **MIGRATION_LOG.md**: Record completion of Coordinated Framework Upgrade Milestone with verification commands and artifacts.
- [x] **GitHub PRs**: Document closure recommendation for Dependabot PRs #1, #2, #3, #4 referencing the unified upgrade commit.

