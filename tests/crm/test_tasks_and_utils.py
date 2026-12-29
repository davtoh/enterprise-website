import datetime
import uuid
import pytest
from django.core import mail
from django.utils import timezone

from crm.models import (
    EmailSequence,
    EmailStep,
    SequenceEnrollment,
    SequenceEnrollmentStatus,
    EmailDeliveryLog,
    EmailDeliveryStatus,
    Segment,
)
from crm.tasks import process_email_sequences, send_segment_broadcast
from crm.utils import (
    render_email_content,
    get_crm_analytics_data,
)


@pytest.mark.django_db
def test_render_email_content(test_contact, test_lead):
    step = EmailStep(
        step_number=1,
        subject="Hello {{ contact.first_name }}!",
        body_template="Deal {{ lead.title }} with {{ company.name }}.\n{{ tracking_pixel }}",
    )
    subj, body = render_email_content(
        step=step,
        contact=test_contact,
        lead=test_lead,
        tracking_token=uuid.uuid4(),
        base_url="http://localhost:8000",
    )
    assert subj == "Hello Jane!"
    assert "Acme Cloud Platform Expansion" in body
    assert "Acme Corp" in body
    assert "crm/track/" in body


def _setup_active_sequence_and_step(test_contact, test_lead):
    seq = EmailSequence.objects.create(name="Onboarding Drip", is_active=True)
    EmailStep.objects.create(
        sequence=seq,
        step_number=1,
        delay_days=0,
        subject="Step 1 Subject",
        body_template="Hello step 1",
    )
    EmailStep.objects.create(
        sequence=seq,
        step_number=2,
        delay_days=2,
        subject="Step 2 Subject",
        body_template="Hello step 2",
    )
    enrollment = SequenceEnrollment.objects.create(
        sequence=seq,
        contact=test_contact,
        lead=test_lead,
        current_step_number=1,
        status=SequenceEnrollmentStatus.ACTIVE,
        next_send_at=timezone.now() - datetime.timedelta(minutes=5),
    )
    return enrollment


@pytest.mark.django_db
def test_process_email_sequences_task(db, test_contact, test_lead):
    enrollment = _setup_active_sequence_and_step(test_contact, test_lead)

    mail.outbox.clear()
    result = process_email_sequences()
    assert result["processed"] == 1
    assert result["sent"] == 1
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [test_contact.email]
    assert mail.outbox[0].subject == "Step 1 Subject"

    # Enrollment should advance to step 2
    enrollment.refresh_from_db()
    assert enrollment.current_step_number == 2
    assert enrollment.status == SequenceEnrollmentStatus.ACTIVE

    # Deliver log created
    delivery = EmailDeliveryLog.objects.filter(enrollment=enrollment).first()
    assert delivery is not None
    assert delivery.status == EmailDeliveryStatus.SENT


@pytest.mark.django_db
def test_send_segment_broadcast_task(db, test_contact, auth_user):
    seg = Segment.objects.create(
        name="All Subscribed",
        filter_rules={"subscribed": True},
    )
    mail.outbox.clear()
    res = send_segment_broadcast(
        segment_id=seg.pk,
        subject="Spring Sale Announcement",
        message="<p>Special offer for our partners.</p>",
        sender_user_id=auth_user.pk,
    )
    assert res["sent_count"] == 1
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [test_contact.email]
    assert mail.outbox[0].subject == "Spring Sale Announcement"


@pytest.mark.django_db
def test_crm_analytics_data(test_lead, test_contact):
    data = get_crm_analytics_data()
    assert "kpi" in data
    assert "funnel" in data
    assert "pipeline_revenue" in data
    assert "monthly_contacts" in data
    assert "email_stats" in data
    assert data["kpi"]["total_leads"] == 1
    assert data["kpi"]["total_contacts"] == 1


@pytest.mark.django_db
def test_process_email_sequences_locks_and_logs_post_send(test_contact, test_lead, monkeypatch):
    """Due enrollments are locked with skip_locked=True and logged only after send_mail succeeds."""
    from unittest.mock import patch
    from django.db.models import QuerySet

    enrollment = _setup_active_sequence_and_step(test_contact, test_lead)
    observed = {"logs_during_send": None, "html": "", "lock_kwargs": []}
    orig_sfu = QuerySet.select_for_update

    def _spy_sfu(self, *args, **kwargs):
        if self.model is SequenceEnrollment:
            observed["lock_kwargs"].append(kwargs)
        return orig_sfu(self, *args, **kwargs)

    def _spy_send_mail(**kwargs):
        observed["logs_during_send"] = EmailDeliveryLog.objects.filter(enrollment=enrollment).count()
        observed["html"] = kwargs.get("html_message", "")
        return 1

    monkeypatch.setattr(QuerySet, "select_for_update", _spy_sfu)
    with patch("crm.tasks.send_mail", side_effect=_spy_send_mail):
        result = process_email_sequences()

    assert result == {"processed": 1, "sent": 1}
    assert any(kw.get("skip_locked") is True for kw in observed["lock_kwargs"])
    assert observed["logs_during_send"] == 0
    delivery = EmailDeliveryLog.objects.get(enrollment=enrollment)
    assert delivery.status == EmailDeliveryStatus.SENT
    assert str(delivery.tracking_token) in observed["html"]


@pytest.mark.django_db
def test_process_email_sequences_failure_logs_failed_without_advancing(test_contact, test_lead):
    """send_mail failure records FAILED post-send and leaves enrollment on current step."""
    from unittest.mock import patch

    enrollment = _setup_active_sequence_and_step(test_contact, test_lead)
    with patch("crm.tasks.send_mail", side_effect=RuntimeError("SMTP down")):
        result = process_email_sequences()

    assert result == {"processed": 1, "sent": 0}
    enrollment.refresh_from_db()
    assert enrollment.current_step_number == 1
    assert enrollment.status == SequenceEnrollmentStatus.ACTIVE
    delivery = EmailDeliveryLog.objects.get(enrollment=enrollment)
    assert delivery.status == EmailDeliveryStatus.FAILED
    assert "SMTP down" in delivery.error_message


@pytest.mark.django_db
def test_send_segment_broadcast_post_send_logging(test_contact, auth_user):
    """Broadcast creates EmailDeliveryLog post-send with matching token for SENT and FAILED."""
    from unittest.mock import patch

    seg = Segment.objects.create(name="Token Check", filter_rules={"subscribed": True})
    observed = {"logs_during_send": None, "html": ""}

    def _spy_send_mail(**kwargs):
        observed["logs_during_send"] = EmailDeliveryLog.objects.filter(contact=test_contact).count()
        observed["html"] = kwargs.get("html_message", "")
        return 1

    with patch("crm.tasks.send_mail", side_effect=_spy_send_mail):
        res = send_segment_broadcast(seg.pk, "OK Subj", "<p>Hi</p>", sender_user_id=auth_user.pk)

    assert res["sent_count"] == 1
    assert observed["logs_during_send"] == 0
    ok_log = EmailDeliveryLog.objects.get(contact=test_contact, subject="OK Subj")
    assert ok_log.status == EmailDeliveryStatus.SENT
    assert str(ok_log.tracking_token) in observed["html"]

    with patch("crm.tasks.send_mail", side_effect=RuntimeError("relay rejected")):
        fail_res = send_segment_broadcast(seg.pk, "Fail Subj", "<p>Hi</p>", sender_user_id=auth_user.pk)

    assert fail_res["sent_count"] == 0
    fail_log = EmailDeliveryLog.objects.get(contact=test_contact, subject="Fail Subj")
    assert fail_log.status == EmailDeliveryStatus.FAILED
    assert "relay rejected" in fail_log.error_message
