"""Tests for scaffolding route, Docker Compose, and .env.example renderers."""

from plugin_registry.scaffolding import SiteManifest
from plugin_registry.scaffolding.renderers import (
    render_docker_compose,
    render_env_example,
    render_rest_api_v1_urls,
)


class TestScaffoldingRenderers:
    """Verify rendered URLs, Compose fail-closed env vars, and tracker .env keys."""

    def test_rest_api_v1_urls_avoids_duplicate_tracker_include(self):
        manifest = SiteManifest(project_name="acme_sec", plugins=["intelligent_tracker_hub"])
        manifest.validate()

        rendered = render_rest_api_v1_urls(manifest)
        assert "intelligent_tracker_hub.api_urls" not in rendered
        assert "from django.urls import path" in rendered
        assert "include" not in rendered
        assert "*get_active_api_urlpatterns()" in rendered

    def test_docker_compose_uses_fail_closed_db_credentials(self):
        manifest = SiteManifest(project_name="acme_sec", plugins=["intelligent_tracker_hub"])
        manifest.validate()

        rendered = render_docker_compose(manifest)
        assert "POSTGRES_USER: ${DB_USER:?DB_USER must be set}" in rendered
        assert "POSTGRES_PASSWORD: ${DB_PASSWORD:?DB_PASSWORD must be set}" in rendered
        assert "${DB_USER:-postgres}" not in rendered
        assert "${DB_PASSWORD:-changeme}" not in rendered

    def test_env_example_includes_tracker_keys_only_when_selected(self):
        minimal = SiteManifest(project_name="acme_min", plugins=[])
        minimal.validate()
        tracker = SiteManifest(project_name="acme_sec", plugins=["intelligent_tracker_hub"])
        tracker.validate()

        min_env = render_env_example(minimal)
        sec_env = render_env_example(tracker)
        for key in (
            "INTELLIGENT_TRACKER_BASE_URL=",
            "INTELLIGENT_TRACKER_SECRET_KEY=",
            "INTELLIGENT_TRACKER_ALLOWED_HOSTS=",
        ):
            assert key in sec_env
            assert key not in min_env
