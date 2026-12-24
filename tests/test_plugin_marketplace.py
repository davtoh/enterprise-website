import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache

from menu_management.context_processors import get_menu_tree
from menu_management.models import Menu, MenuItem
from menu_management.sync import sync_plugin_menus
from plugin_registry import AppPlugin, MenuItemDefinition, registry
from plugin_registry.models import PluginState

User = get_user_model()


@pytest.fixture
def clean_menu_db(db):
    MenuItem.objects.all().delete()
    Menu.objects.all().delete()


@pytest.mark.django_db
class TestZoneSeparationAndPropagation:
    """Milestone 2 tests for Staff/Labs/System plugin zones and menu propagation."""

    def test_staff_zone_plugins_propagate_requires_staff_to_menus(self, clean_menu_db):
        from plugin_registry.base import PluginZone

        registry.autodiscover()
        for slug in ("crm", "erp", "intelligent_tracker_hub", "task_runner"):
            plugin_cls = registry.get_plugin(slug)
            assert plugin_cls is not None
            assert plugin_cls.get_zone() == PluginZone.STAFF
            assert plugin_cls.requires_staff is True
            assert plugin_cls.requires_auth is True

        sync_plugin_menus()
        regular_user = User.objects.create_user(username="regular_user", password="pw", is_staff=False)
        staff_user = User.objects.create_user(username="staff_user", password="pw", is_staff=True)

        regular_apps = next(
            item for item in get_menu_tree("main_navbar", user=regular_user) if item["title"] == "Apps"
        )
        regular_titles = [child["title"] for child in regular_apps["children"]]
        for staff_label in ("CRM", "ERP", "Security Hub", "Background Tasks"):
            assert staff_label not in regular_titles

        staff_apps = next(
            item for item in get_menu_tree("main_navbar", user=staff_user) if item["title"] == "Apps"
        )
        staff_titles = [child["title"] for child in staff_apps["children"]]
        for staff_label in ("CRM", "ERP", "Security Hub", "Background Tasks"):
            assert staff_label in staff_titles

    def test_sync_plugin_menus_propagates_plugin_level_defaults(self, clean_menu_db):
        class StaffDefaultPlugin(AppPlugin):
            name = "staff_default_test"
            requires_auth = True
            requires_staff = True
            menu_items = [
                MenuItemDefinition(
                    label="Staff Default Item",
                    url_path="/staff-default/",
                    parent_slug="Apps",
                )
            ]

        registry.register(StaffDefaultPlugin)
        try:
            sync_plugin_menus()
            item = MenuItem.objects.get(plugin_source="staff_default_test")
            assert item.requires_auth is True
            assert item.requires_staff is True
        finally:
            registry._plugins.pop("staff_default_test", None)

    def test_core_plugins_have_is_system_protection(self):
        registry.autodiscover()
        for slug in ("home", "theme_management", "language_management"):
            plugin_cls = registry.get_plugin(slug)
            assert plugin_cls is not None
            assert plugin_cls.is_system is True
            PluginState.objects.create(slug=slug, is_enabled=False)
            assert registry.is_plugin_enabled(slug) is True


@pytest.mark.django_db
class TestUnfoldAdminAndMarketplace:
    """Milestone 3 tests for django-unfold Admin & Module Marketplace."""

    def test_unfold_admin_renders_for_staff(self, client):
        staff = User.objects.create_user(
            username="unfold_staff", password="pw", is_staff=True, is_superuser=True
        )
        client.force_login(staff)
        response = client.get("/admin/")
        assert response.status_code == 200
        body = response.content.decode("utf-8")
        assert "Module Marketplace" in body
        assert "Enterprise Workspace" in body

    def test_marketplace_requires_staff_access(self, client):
        resp_anon = client.get("/admin/marketplace/")
        assert resp_anon.status_code == 302
        assert "/admin/login/" in resp_anon.url

        regular = User.objects.create_user(username="non_staff", password="pw", is_staff=False)
        client.force_login(regular)
        resp_reg = client.get("/admin/marketplace/")
        assert resp_reg.status_code == 302
        assert "/admin/login/" in resp_reg.url

    def test_marketplace_get_and_zone_filtering(self, client):
        staff = User.objects.create_user(username="mkt_staff", password="pw", is_staff=True)
        client.force_login(staff)

        resp = client.get("/admin/marketplace/")
        assert resp.status_code == 200
        body = resp.content.decode("utf-8")
        assert "Module Marketplace" in body
        assert "todo" in body

        resp_staff_zone = client.get("/admin/marketplace/?zone=staff")
        assert resp_staff_zone.status_code == 200
        staff_body = resp_staff_zone.content.decode("utf-8")
        assert "crm" in staff_body
        assert "todo" not in staff_body

    def test_marketplace_post_toggles_plugin_state(self, client):
        staff = User.objects.create_user(username="toggle_staff", password="pw", is_staff=True)
        client.force_login(staff)

        resp_disable = client.post(
            "/admin/marketplace/",
            {"slug": "todo", "action": "disable"},
            follow=True,
        )
        assert resp_disable.status_code == 200
        assert PluginState.objects.get(slug="todo").is_enabled is False
        assert registry.is_plugin_enabled("todo") is False

        resp_enable = client.post(
            "/admin/marketplace/",
            {"slug": "todo", "action": "enable"},
            follow=True,
        )
        assert resp_enable.status_code == 200
        assert PluginState.objects.get(slug="todo").is_enabled is True
        assert registry.is_plugin_enabled("todo") is True

    def test_marketplace_blocks_disabling_system_plugin(self, client):
        staff = User.objects.create_user(username="sys_staff", password="pw", is_staff=True)
        client.force_login(staff)

        resp = client.post(
            "/admin/marketplace/",
            {"slug": "home", "action": "disable"},
            follow=True,
        )
        assert resp.status_code == 200
        assert "cannot be disabled" in resp.content.decode("utf-8")
        assert registry.is_plugin_enabled("home") is True

    def test_menu_tree_caches_per_role_and_invalidates_on_plugin_state(
        self, clean_menu_db, django_assert_num_queries
    ):
        cache.clear()
        sync_plugin_menus()
        regular_user = User.objects.create_user(username="cache_reg", password="pw", is_staff=False)
        staff_user = User.objects.create_user(username="cache_staff", password="pw", is_staff=True)

        reg_tree = get_menu_tree("main_navbar", user=regular_user)
        staff_tree = get_menu_tree("main_navbar", user=staff_user)

        reg_apps = next(item for item in reg_tree if item["title"] == "Apps")
        staff_apps = next(item for item in staff_tree if item["title"] == "Apps")
        assert "CRM" not in [c["title"] for c in reg_apps["children"]]
        assert "CRM" in [c["title"] for c in staff_apps["children"]]

        with django_assert_num_queries(0):
            assert get_menu_tree("main_navbar", user=regular_user) == reg_tree
            assert get_menu_tree("main_navbar", user=staff_user) == staff_tree

        PluginState.objects.create(slug="todo", is_enabled=False)
        updated_reg_tree = get_menu_tree("main_navbar", user=regular_user)
        updated_apps = next(item for item in updated_reg_tree if item["title"] == "Apps")
        assert "Todo List" not in [c["title"] for c in updated_apps["children"]]

    def test_get_active_api_urlpatterns_respects_plugin_state(self):
        from plugin_registry.registry import PluginRegistry, get_active_api_urlpatterns

        method_names = [
            name
            for name, member in vars(PluginRegistry).items()
            if callable(member)
        ]
        assert len(method_names) <= 12

        active_names = [getattr(p, "name", None) for p in get_active_api_urlpatterns()]
        assert "siteuser-list" in active_names

        state = PluginState.objects.create(slug="rest_api", is_enabled=False)
        try:
            disabled_names = [getattr(p, "name", None) for p in get_active_api_urlpatterns()]
            assert "siteuser-list" not in disabled_names
        finally:
            state.delete()
