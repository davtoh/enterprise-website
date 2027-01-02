import asyncio
import json

import pytest
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import Client
from django.urls import reverse

from enterprise_website.routing import application
from intelligent_tracker_hub.models import (
    AccessDirection,
    Camera,
    CameraStatus,
    SecurityAuditLog,
    SecurityEvent,
    SecurityEventType,
    SecuritySeverity,
    VerificationMethod,
    VisitorAccessLog,
)
from intelligent_tracker_hub.security import WebhookDispatcher
from task_runner.models import TaskJob
from video_gallery.models import VideoGallery, VideoItem

User = get_user_model()


@pytest.fixture
def non_staff_user(db):
    return User.objects.create_user(
        username="regular_viewer",
        email="viewer@example.com",
        password="ValidPassword123!",
        is_staff=False,
    )


def _session_headers(user):
    session_client = Client()
    session_client.force_login(user)
    session_key = session_client.cookies["sessionid"].value
    return [(b"cookie", f"sessionid={session_key}".encode("ascii"))]


@pytest.mark.django_db
def test_camera_viewset_permissions_and_hmac_heartbeat(client, auth_user, non_staff_user, test_location):
    cam = Camera.objects.create(
        camera_id="cam-perm-01",
        name="Permission Test Cam",
        site=test_location,
        status=CameraStatus.ONLINE,
    )
    list_url = reverse("intelligent_tracker_api:cameras-list")
    detail_url = reverse("intelligent_tracker_api:cameras-detail", kwargs={"pk": cam.pk})

    # Anonymous rejected
    assert client.get(list_url).status_code == 403
    assert client.get(detail_url).status_code == 403
    assert client.post(
        list_url,
        data=json.dumps({"camera_id": "cam-anon", "name": "Anon"}),
        content_type="application/json",
    ).status_code == 403

    # Non-staff rejected
    client.force_login(non_staff_user)
    assert client.get(list_url).status_code == 403
    assert client.get(detail_url).status_code == 403

    # Staff allowed
    client.force_login(auth_user)
    assert client.get(list_url).status_code == 200
    assert client.get(detail_url).status_code == 200

    # HMAC edge heartbeat still works without session auth
    client.logout()
    raw_body, headers = WebhookDispatcher().sign_payload({
        "camera_id": "cam-perm-hmac",
        "name": "HMAC Cam",
        "status": "ONLINE",
        "site_code": test_location.code,
    })
    hb_url = reverse("intelligent_tracker_api:camera_heartbeat")
    hb_resp = client.post(
        hb_url,
        data=raw_body,
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE=headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=headers["X-Tracker-Timestamp"],
    )
    assert hb_resp.status_code == 200


@pytest.mark.django_db
def test_visitor_access_viewset_permissions_and_hmac_ingest(
    client, auth_user, non_staff_user, test_contacts, test_location
):
    access_log = VisitorAccessLog.objects.create(
        contact=test_contacts[0],
        site=test_location,
        camera_id="cam-gate-perm",
        direction=AccessDirection.ENTRY,
        verification_method=VerificationMethod.FACE,
        access_granted=True,
    )
    list_url = reverse("intelligent_tracker_api:visitor-access-catalog-list")
    detail_url = reverse("intelligent_tracker_api:visitor-access-catalog-detail", kwargs={"pk": access_log.pk})

    # Anonymous rejected
    assert client.get(list_url).status_code == 403
    assert client.get(detail_url).status_code == 403

    # Non-staff rejected
    client.force_login(non_staff_user)
    assert client.get(list_url).status_code == 403
    assert client.get(detail_url).status_code == 403

    # Staff allowed
    client.force_login(auth_user)
    assert client.get(list_url).status_code == 200
    assert client.get(detail_url).status_code == 200

    # HMAC edge access ingest still works without session auth
    client.logout()
    raw_body, headers = WebhookDispatcher().sign_payload({
        "site_id": test_location.id,
        "camera_id": "cam-gate-hmac",
        "contact_id": test_contacts[0].id,
        "direction": "ENTRY",
        "verification_method": "face",
        "access_granted": True,
    })
    ingest_url = reverse("intelligent_tracker_api:security_access")
    ingest_resp = client.post(
        ingest_url,
        data=raw_body,
        content_type="application/json",
        HTTP_X_TRACKER_SIGNATURE=headers["X-Tracker-Signature"],
        HTTP_X_TRACKER_TIMESTAMP=headers["X-Tracker-Timestamp"],
    )
    assert ingest_resp.status_code == 201


@pytest.mark.django_db
def test_security_event_and_audit_viewset_permissions(client, auth_user, non_staff_user, test_location):
    event = SecurityEvent.objects.create(
        event_type=SecurityEventType.INTRUSION,
        site=test_location,
        camera_id="cam-sec-perm",
        severity=SecuritySeverity.HIGH,
    )
    audit = SecurityAuditLog.objects.create(
        ip_address="192.0.2.10",
        endpoint="/api/v1/security/events/",
        status_code=201,
        processed_successfully=True,
    )
    urls = [
        reverse("intelligent_tracker_api:security-events-catalog-list"),
        reverse("intelligent_tracker_api:security-events-catalog-detail", kwargs={"pk": event.pk}),
        reverse("intelligent_tracker_api:security-audit-logs-list"),
        reverse("intelligent_tracker_api:security-audit-logs-detail", kwargs={"pk": audit.pk}),
    ]

    for url in urls:
        assert client.get(url).status_code == 403

    client.force_login(non_staff_user)
    for url in urls:
        assert client.get(url).status_code == 403

    client.force_login(auth_user)
    for url in urls:
        assert client.get(url).status_code == 200


@pytest.mark.django_db
def test_video_evidence_archive_requires_staff(client, auth_user, non_staff_user):
    gallery = VideoGallery.objects.create(name="Archive Auth Gallery", slug="archive-auth-gallery")
    item = VideoItem.objects.create(
        gallery=gallery,
        title="Frozen Clip",
        source_type=VideoItem.SOURCE_MP4,
        video_file=ContentFile(b"0123456789ABCDEFGH", name="archive_perm.mp4"),
    )
    url = reverse("intelligent_tracker_api:video_gallery_archive", kwargs={"video_id": item.id})

    assert client.post(url).status_code == 403

    client.force_login(non_staff_user)
    assert client.post(url).status_code == 403

    client.force_login(auth_user)
    resp = client.post(url)
    assert resp.status_code == 200
    assert resp.json()["status"] == "already_archived"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "gallery_kwargs,item_kwargs,link_event,anon_status",
    [
        ({"is_public": True, "requires_staff": False}, {"is_public": True, "requires_staff": False}, False, 200),
        ({"is_public": True, "requires_staff": False}, {"is_public": True, "requires_staff": True}, False, 403),
        ({"is_public": True, "requires_staff": False}, {"is_public": False, "requires_staff": False}, False, 403),
        ({"is_public": False, "requires_staff": False}, {"is_public": True, "requires_staff": False}, False, 403),
        ({"is_public": True, "requires_staff": True}, {"is_public": True, "requires_staff": False}, False, 403),
        ({"is_public": True, "requires_staff": False}, {"is_public": True, "requires_staff": False}, True, 403),
    ],
)
def test_video_stream_gateway_visibility_enforcement(
    client,
    auth_user,
    non_staff_user,
    test_location,
    gallery_kwargs,
    item_kwargs,
    link_event,
    anon_status,
):
    gallery = VideoGallery.objects.create(
        name="Vis Gallery",
        slug=f"vis-gallery-{anon_status}-{int(link_event)}",
        **gallery_kwargs,
    )
    item = VideoItem.objects.create(
        gallery=gallery,
        title="Visibility Clip",
        source_type=VideoItem.SOURCE_MP4,
        video_file=ContentFile(b"0123456789ABCDEFGH", name="vis_perm.mp4"),
        **item_kwargs,
    )
    if link_event:
        SecurityEvent.objects.create(
            event_type=SecurityEventType.INTRUSION,
            site=test_location,
            camera_id="cam-vis",
            severity=SecuritySeverity.HIGH,
            video_evidence=item,
        )

    url = reverse("intelligent_tracker_api:video_gallery_stream", kwargs={"video_id": item.id})

    assert client.get(url).status_code == anon_status

    client.force_login(non_staff_user)
    assert client.get(url).status_code == anon_status

    client.force_login(auth_user)
    assert client.get(url).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_task_progress_websocket_auth_enforcement(auth_user, non_staff_user):
    TaskJob.objects.create(
        task_id="ws-auth-task-1",
        name="Auth Check Task",
        status=TaskJob.Status.RUNNING,
        progress=25,
    )
    non_staff_headers = _session_headers(non_staff_user)
    staff_headers = _session_headers(auth_user)

    async def _run():
        # Anonymous rejected before accept()
        anon_comm = WebsocketCommunicator(application, "ws/tasks/ws-auth-task-1/")
        connected, close_code = await anon_comm.connect()
        assert connected is False
        assert close_code == 4403

        # Non-staff rejected before accept()
        user_comm = WebsocketCommunicator(
            application,
            "ws/tasks/ws-auth-task-1/",
            headers=non_staff_headers,
        )
        connected, close_code = await user_comm.connect()
        assert connected is False
        assert close_code == 4403

        # Staff accepted and receives initial snapshot
        staff_comm = WebsocketCommunicator(
            application,
            "ws/tasks/ws-auth-task-1/",
            headers=staff_headers,
        )
        connected, _ = await staff_comm.connect()
        assert connected is True
        snapshot = await staff_comm.receive_json_from(timeout=3)
        assert snapshot["task_id"] == "ws-auth-task-1"
        assert snapshot["progress"] == 25
        await staff_comm.disconnect()

    asyncio.run(_run())
