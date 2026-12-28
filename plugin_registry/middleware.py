from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpResponseForbidden
from django.utils.translation import gettext as _

from .registry import registry


def _strip_language_prefix(path: str, request) -> str:
    """Strip active LocaleMiddleware language prefix from a leading-slash-free path."""
    lang_code = getattr(request, "LANGUAGE_CODE", "") or ""
    if lang_code and (path == lang_code or path.startswith(f"{lang_code}/")):
        return path[len(lang_code):].lstrip("/")
    return path


def _matches_prefix(path: str, prefix: str) -> bool:
    """Return True when path equals prefix or starts with '<prefix>/'."""
    return path == prefix or path.startswith(f"{prefix}/")


def _matches_any_prefix(raw_path: str, stripped_path: str, prefixes) -> bool:
    """Return True if raw_path or stripped_path matches any configured prefix."""
    for raw_prefix in prefixes:
        prefix = (raw_prefix or "").strip("/")
        if prefix and (_matches_prefix(raw_path, prefix) or _matches_prefix(stripped_path, prefix)):
            return True
    return False


def _enforce_staff_access(request):
    """Return 302 login redirect (HTML anon) or 403 Forbidden for non-staff requests."""
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        if getattr(user, "is_active", False) and getattr(user, "is_staff", False):
            return None
        return HttpResponseForbidden(_("Staff access is required."))
    accept_header = (request.META.get("HTTP_ACCEPT") or "").lower()
    path_trimmed = (getattr(request, "path_info", "") or "").rstrip("/")
    if "application/json" in accept_header or path_trimmed.endswith(("/status", "/data")):
        return HttpResponseForbidden(_("Staff access is required."))
    return redirect_to_login(request.get_full_path())


class PluginGatingMiddleware:
    """Gate disabled plugins (HTTP 404) and enforce requires_staff on plugin URL prefixes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        raw_path = (getattr(request, "path_info", "") or "").lstrip("/")
        if raw_path:
            stripped_path = _strip_language_prefix(raw_path, request)
            for slug, plugin_cls in registry.get_all_plugins().items():
                if getattr(plugin_cls, "is_system", False):
                    continue
                api_prefixes = getattr(plugin_cls, "api_url_prefixes", ()) or ()
                if api_prefixes and _matches_any_prefix(raw_path, stripped_path, api_prefixes):
                    if not registry.is_plugin_enabled(slug):
                        raise Http404(_("Plugin '%(name)s' is currently disabled.") % {"name": slug})
                    continue
                prefix = (getattr(plugin_cls, "url_prefix", "") or "").strip("/")
                if not prefix:
                    continue
                if _matches_prefix(raw_path, prefix) or _matches_prefix(stripped_path, prefix):
                    if not registry.is_plugin_enabled(slug):
                        raise Http404(_("Plugin '%(name)s' is currently disabled.") % {"name": slug})
                    public_prefixes = getattr(plugin_cls, "public_url_prefixes", ()) or ()
                    if getattr(plugin_cls, "requires_staff", False) and not _matches_any_prefix(
                        raw_path, stripped_path, public_prefixes
                    ):
                        denied = _enforce_staff_access(request)
                        if denied is not None:
                            return denied
        return self.get_response(request)
