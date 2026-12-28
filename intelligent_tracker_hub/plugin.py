from django.utils.translation import gettext_lazy as _
from plugin_registry.base import AppPlugin, MenuItemDefinition, PluginZone


class IntelligentTrackerPlugin(AppPlugin):
    """
    Plugin definition for Intelligent Tracker Edge AI Security Hub module.
    Exposes security operations in dynamic menus and defines integration endpoints.
    """

    name = "intelligent_tracker_hub"
    verbose_name = _("Edge AI Security Hub")
    description = _(
        "Spatial security command hub integrating real-time edge AI vision, "
        "intrusion webhooks, video evidence archiving, and access control."
    )
    category = "productivity"
    icon = "fa fa-shield"
    zone = PluginZone.STAFF
    requires_staff = True
    requires_auth = True
    dependencies = ["crm", "video_gallery", "rest_api"]

    url_namespace = "intelligent_tracker_hub"
    url_prefix = "security"
    api_url_prefixes = ["api/v1/security", "api/v1/gallery"]

    @classmethod
    def get_api_urlpatterns(cls):
        """Return Intelligent Tracker API URL patterns lazily to avoid AppRegistryNotReady."""
        from django.urls import include, path

        return [path("", include("intelligent_tracker_hub.api_urls"))]

    menu_items = [
        MenuItemDefinition(
            label=_("Security Hub"),
            url_name="intelligent_tracker_hub:dashboard",
            icon="fa fa-shield",
            order=33,
            parent_slug="Apps",
            requires_auth=True,
            requires_staff=True,
        ),
    ]

    settings_defaults = {
        "INTELLIGENT_TRACKER_BASE_URL": "",
        "INTELLIGENT_TRACKER_SECRET_KEY": "",
    }
