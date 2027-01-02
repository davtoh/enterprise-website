"""Unit tests for stdlib scaffolding decoupling, shared cli_runner, and standalone CLI."""

import io
import os
from pathlib import Path
import subprocess
import sys
import tomllib

from create_enterprise_site import __version__
from create_enterprise_site.cli import build_parser, main as cli_main
from plugin_registry.scaffolding import SiteManifest
from plugin_registry.scaffolding.cli_runner import execute_scaffolding
from tests.test_create_site import _run_generated_manage

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestStdlibScaffoldingDecoupling:
    """Verify `plugin_registry.scaffolding` imports and runs without Django configured or installed."""

    def test_import_and_manifest_without_django_settings_or_django_module(self):
        script = (
            "import sys; sys.modules['django'] = None; "
            "from plugin_registry.scaffolding import SiteManifest, ProjectGenerator, cli_runner; "
            "m = SiteManifest(project_name='pure_stdlib_site', plugins=['erp']); "
            "m.validate(); "
            "assert 'crm' in m.plugins; "
            "assert ProjectGenerator(m).source_root.is_dir(); "
            "print('STDLIB_OK')"
        )
        env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
        result = subprocess.run(
            [sys.executable, "-c", script], cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stderr
        assert "STDLIB_OK" in result.stdout

    def test_submodule_import_does_not_shadow_registry_singleton(self):
        script = (
            "import os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'enterprise_website.settings'); "
            "from plugin_registry.registry import get_active_api_urlpatterns, registry as direct_registry; "
            "from plugin_registry import registry; "
            "assert registry is direct_registry, f'Expected singleton, got {registry!r}'; "
            "assert hasattr(registry, 'autodiscover') and hasattr(registry, 'get_plugin'); "
            "assert callable(get_active_api_urlpatterns); "
            "print('SINGLETON_OK')"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], cwd=str(REPO_ROOT), capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stderr
        assert "SINGLETON_OK" in result.stdout


class TestCliRunnerParity:
    """Verify pure-stdlib `cli_runner.execute_scaffolding` matches `manage.py create_site` behavior."""

    def test_execute_scaffolding_non_interactive_and_dry_run(self, tmp_path):
        out = io.StringIO()
        manifest_file = tmp_path / "m.json"
        dry_res = execute_scaffolding(
            {"project_name": "runner_demo", "plugins": "erp", "no_input": True, "dump_manifest": str(manifest_file), "dry_run": True},
            stdout=out,
        )
        assert dry_res is None and manifest_file.is_file()
        assert SiteManifest.from_json_file(manifest_file).plugins == ["crm", "erp"]

        target = tmp_path / "runner_site"
        dest = execute_scaffolding(
            {"project_name": "runner_demo", "target_dir": str(target), "plugins": "polls", "include_docker": False, "no_input": True},
            stdout=out,
            source_root=REPO_ROOT,
        )
        assert dest == target.resolve()
        assert (target / "manage.py").is_file() and (target / "polls").is_dir()
        assert "Next Steps:" in out.getvalue()

    def test_execute_scaffolding_interactive_prompts(self, tmp_path):
        target = tmp_path / "prompted_site"
        stdin = io.StringIO(f"prompted_site\nPrompted Title\nDesc\n{target}\ntailwind\nen,es\ntodo\nsqlite\nn\n")
        out = io.StringIO()
        dest = execute_scaffolding({}, stdout=out, stdin=stdin, source_root=REPO_ROOT)
        assert dest == target.resolve()
        saved = SiteManifest.from_json_file(target / "site_manifest.json")
        assert saved.theme == "tailwind" and saved.plugins == ["todo"] and saved.include_docker is False


class TestCreateEnterpriseSiteCli:
    """End-to-end tests for `create_enterprise_site.cli.main` and `python -m create_enterprise_site`."""

    def test_cli_main_generates_minimal_site_and_runs_check_and_migrate(self, tmp_path):
        target = tmp_path / "minimal_cli_site"
        out, err = io.StringIO(), io.StringIO()
        code = cli_main(
            ["minimal_cli_site", "--no-input", "--plugins", "none", "--no-docker", "--target-dir", str(target), "--template-dir", str(REPO_ROOT)],
            stdout=out,
            stderr=err,
        )
        assert code == 0, err.getvalue()
        assert err.getvalue() == "" and (target / "manage.py").is_file()
        assert not (target / "crm").exists() and not (target / "docker-compose.yml").exists()

        check_res = _run_generated_manage(target, "check")
        assert check_res.returncode == 0, check_res.stderr
        migrate_res = _run_generated_manage(target, "migrate", "--noinput")
        assert migrate_res.returncode == 0, migrate_res.stderr

    def test_python_m_create_enterprise_site_generates_full_site_without_django_settings(self, tmp_path):
        target = tmp_path / "full_cli_site"
        env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
        env["PYTHONPATH"] = str(REPO_ROOT)
        cmd = [
            sys.executable, "-m", "create_enterprise_site", "full_cli_site", "--no-input",
            "--plugins", "all", "--theme", "tailwind", "--languages", "en,es",
            "--target-dir", str(target), "--template-dir", str(REPO_ROOT),
        ]
        result = subprocess.run(cmd, cwd=str(tmp_path), env=env, capture_output=True, text=True, check=False)
        assert result.returncode == 0, result.stderr
        assert "Next Steps:" in result.stdout
        assert (target / "manage.py").is_file() and (target / "crm").is_dir() and (target / "erp").is_dir() and (target / "docker-compose.yml").is_file()

        check_res = _run_generated_manage(target, "check")
        assert check_res.returncode == 0, check_res.stderr
        migrate_res = _run_generated_manage(target, "migrate", "--noinput")
        assert migrate_res.returncode == 0, migrate_res.stderr

    def test_cli_dry_run_dump_manifest_and_error_exit_code(self, tmp_path):
        manifest_path = tmp_path / "cli_manifest.json"
        out, err = io.StringIO(), io.StringIO()
        code = cli_main(
            ["dry_cli_site", "--no-input", "--plugins", "erp", "--dry-run", "--dump-manifest", str(manifest_path)],
            stdout=out,
            stderr=err,
        )
        assert code == 0, err.getvalue()
        assert manifest_path.is_file() and "Dry run complete" in out.getvalue()

        bad_code = cli_main(["bad_site", "--no-input", "--template-dir", str(tmp_path / "missing_repo")], stdout=out, stderr=err)
        assert bad_code == 1 and "Error:" in err.getvalue()

    def test_pyproject_console_script_version_and_doc_flag_parity(self):
        pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        assert pyproject["project"]["version"] == __version__
        assert pyproject["project"]["scripts"]["create-enterprise-site"] == "create_enterprise_site.cli:main"

        ver = subprocess.run(
            [sys.executable, "-m", "create_enterprise_site", "--version"],
            cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
        )
        assert ver.returncode == 0 and __version__ in ver.stdout

        doc_text = (REPO_ROOT / "documentation" / "create_site.md").read_text(encoding="utf-8")
        flags = {opt for act in build_parser()._actions for opt in act.option_strings if opt.startswith("--") and opt != "--help"}
        missing = [opt for opt in sorted(flags) if opt not in doc_text]
        assert not missing, f"Undocumented CLI flags in documentation/create_site.md: {missing}"
