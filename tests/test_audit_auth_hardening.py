"""Regression tests for Milestone 1 auth, privilege escalation, staff-zone, and plugin gating."""

import importlib

import pytest
from django.contrib.auth import get_user_model
from django.http import Http404, HttpResponse
from django.test import Client
from django.urls import clear_url_caches, reverse
from rest_framework.test import APIClient

from crm.models import Contact, EmailDeliveryLog, EmailDeliveryStatus
from intelligent_tracker_hub.api.streaming import _MAX_PROXY_FRAMES, _parse_max_frames
from intelligent_tracker_hub.models import Camera, CameraStatus
from plugin_registry import registry
from plugin_registry.middleware import PluginGatingMiddleware
from plugin_registry.models import PluginState
from task_runner.models import TaskJob

User = get_user_model()


@pytest.fixture
def regular_user(db):
    return User.objects.create_user(
        username="nonstaff_audit",
        email="nonstaff_audit@example.com",
        password="ValidPassword123!",
        is_staff=False,
        is_superuser=False,
    )


@pytest.fixture
def staff_user(db):
    return User.objects.create_user(
        username="staff_audit",
        email="staff_audit@example.com",
        password="ValidPassword123!",
        is_staff=True,
        is_superuser=False,
    )


@pytest.mark.django_db
class TestUserViewSetHardening:
    """AUD-01: prevent privilege escalation and unauthorized mutations on UserViewSet."""

    def test_non_staff_cannot_create_update_or_delete_users(self, regular_user):
        client = APIClient()
        client.force_authenticate(user=regular_user)

        create_resp = client.post(
            reverse("rest_api:siteuser-list"),
            {"username": "hacker", "email": "hacker@example.com"},
            format="json",
        )
        assert create_resp.status_code == 403

        detail_url = reverse("rest_api:siteuser-detail", kwargs={"pk": regular_user.pk})
        patch_resp = client.patch(
            detail_url,
            {"is_staff": True, "is_superuser": True, "first_name": "Pwned"},
            format="json",
        )
        assert patch_resp.status_code == 403
        regular_user.refresh_from_db()
        assert regular_user.is_staff is False
        assert regular_user.is_superuser is False

        del_resp = client.delete(detail_url)
        assert del_resp.status_code == 403
        assert User.objects.filter(pk=regular_user.pk).exists()

    def test_staff_cannot_escalate_flags_via_serializer(self, staff_user, regular_user):
        client = APIClient()
        client.force_authenticate(user=staff_user)
        detail_url = reverse("rest_api:siteuser-detail", kwargs={"pk": regular_user.pk})

        resp = client.patch(
            detail_url,
            {"is_staff": True, "is_superuser": True, "first_name": "Updated"},
            format="json",
        )
        assert resp.status_code == 200
        regular_user.refresh_from_db()
        assert regular_user.first_name == "Updated"
        assert regular_user.is_staff is False
        assert regular_user.is_superuser is False


@pytest.mark.django_db
class TestStaffZoneViewsAndEndpoints:
    """AUD-03 & AUD-04: enforce is_staff across CRM, ERP, SOC, streaming, stats, and tasks."""

    @pytest.mark.parametrize(
        "url_name",
        [
            "crm:dashboard",
            "crm:pipeline",
            "crm:lead_list",
            "crm:analytics",
            "erp:dashboard",
            "erp:inventory_dashboard",
            "erp:product_list",
            "erp:invoice_list",
            "erp:movement_list",
            "intelligent_tracker_hub:dashboard",
            "intelligent_tracker_hub:audit_log",
            "task_runner:list",
        ],
    )
    def test_staff_zone_html_views_reject_anon_and_non_staff(self, regular_user, staff_user, url_name):
        client = Client()
        url = reverse(url_name)

        anon_resp = client.get(url)
        assert anon_resp.status_code == 302
        assert "/accounts/login" in anon_resp.url

        client.force_login(regular_user)
        assert client.get(url).status_code == 403

        client.force_login(staff_user)
        assert client.get(url).status_code == 200

    def test_crm_tracking_pixel_remains_public_when_enabled(self):
        contact = Contact.objects.create(first_name="Track", last_name="Me", email="track@example.com")
        delivery = EmailDeliveryLog.objects.create(
            contact=contact,
            recipient_email=contact.email,
            subject="Tracking Test",
            status=EmailDeliveryStatus.SENT,
        )
        client = Client()
        resp = client.get(reverse("crm:email_tracking_pixel", kwargs={"token": delivery.tracking_token}))
        assert resp.status_code == 200
        assert resp["Content-Type"] == "image/gif"

    def test_stream_telemetry_stats_and_task_status_require_staff(self, regular_user, staff_user):
        Camera.objects.create(camera_id="cam-audit-01", name="Audit Cam", stream_url="mock://", status=CameraStatus.ONLINE)
        job = TaskJob.objects.create(task_id="audit-task-01", name="Audit Task", created_by=staff_user)

        endpoints = [
            reverse("intelligent_tracker_api:camera_stream_live", kwargs={"camera_id": "cam-audit-01"}) + "?single_frame=1",
            reverse("intelligent_tracker_api:camera_telemetry_live", kwargs={"camera_id": "cam-audit-01"}),
            reverse("intelligent_tracker_api:security_stats"),
            reverse("task_runner:status", kwargs={"task_id": job.task_id}),
        ]

        anon_client = Client()
        for url in endpoints:
            assert anon_client.get(url).status_code == 403

        user_client = Client()
        user_client.force_login(regular_user)
        for url in endpoints:
            assert user_client.get(url).status_code == 403

        staff_client = Client()
        staff_client.force_login(staff_user)
        for url in endpoints:
            assert staff_client.get(url).status_code == 200

    def test_live_stream_frames_param_is_bounded(self, rf):
        assert _parse_max_frames(rf.get("/?single_frame=1")) == 1
        assert _parse_max_frames(rf.get("/?frames=999999")) == _MAX_PROXY_FRAMES
        assert _parse_max_frames(rf.get("/?frames=-5")) == 1
        assert _parse_max_frames(rf.get("/?frames=0")) == 1
        assert _parse_max_frames(rf.get("/?frames=12")) == 12
        assert _parse_max_frames(rf.get("/?frames=abc")) is None
        assert _parse_max_frames(rf.get("/")) is None


@pytest.mark.django_db
class TestPluginGatingHardening:
    """AUD-14: enforce requires_staff in middleware and gate tracker API URLs behind PluginState."""

    def test_middleware_blocks_anon_and_non_staff_for_requires_staff_plugins(self, rf, regular_user, staff_user):
        middleware = PluginGatingMiddleware(lambda req: HttpResponse("ok"))

        anon_req = rf.get("/crm/")
        anon_resp = middleware(anon_req)
        assert anon_resp.status_code == 302
        assert "/accounts/login" in anon_resp.url

        non_staff_req = rf.get("/erp/")
        non_staff_req.user = regular_user
        assert middleware(non_staff_req).status_code == 403

        json_anon_req = rf.get("/tasks/123/status/", HTTP_ACCEPT="application/json")
        assert middleware(json_anon_req).status_code == 403

        staff_req = rf.get("/security/")
        staff_req.user = staff_user
        assert middleware(staff_req).status_code == 200

    def test_tracker_api_gated_when_plugin_disabled(self, rf):
        import rest_api.v1_urls as v1_urls_mod

        PluginState.objects.update_or_create(slug="intelligent_tracker_hub", defaults={"is_enabled": False})
        from django.core.cache import cache

        cache.clear()
        middleware = PluginGatingMiddleware(lambda req: HttpResponse("ok"))
        try:
            with pytest.raises(Http404):
                middleware(rf.get("/api/v1/security/stats/"))
            with pytest.raises(Http404):
                middleware(rf.get("/api/v1/gallery/register/"))

            importlib.reload(v1_urls_mod)
            clear_url_caches()
            namespaces = [getattr(p, "app_name", None) for p in v1_urls_mod.urlpatterns]
            assert "intelligent_tracker_api" not in namespaces
            flat_patterns = []
            for p in v1_urls_mod.urlpatterns:
                if hasattr(p, "url_patterns"):
                    flat_patterns.extend(str(sub.pattern) for sub in p.url_patterns)
                else:
                    flat_patterns.append(str(p.pattern))
            assert not any(pat.startswith("security/") for pat in flat_patterns)
            assert not any(pat.startswith("gallery/") for pat in flat_patterns)
        finally:
            PluginState.objects.filter(slug="intelligent_tracker_hub").delete()
            cache.clear()
            importlib.reload(v1_urls_mod)
            clear_url_caches()
            assert registry.is_plugin_enabled("intelligent_tracker_hub") is True
