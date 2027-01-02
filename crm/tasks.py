import datetime
import logging
import uuid
from celery import Task, shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
try:
    from task_runner.base import TrackedTask
except ImportError:
    TrackedTask = Task
from .utils import render_email_content

logger = logging.getLogger(__name__)


def _complete_enrollment(enrollment, seq, contact, lead):
    """Mark an enrollment completed and record a completion interaction."""
    from .models import InteractionLog, InteractionType, SequenceEnrollmentStatus

    enrollment.status = SequenceEnrollmentStatus.COMPLETED
    enrollment.completed_at = timezone.now()
    enrollment.save(update_fields=["status", "completed_at"])
    InteractionLog.objects.create(
        lead=lead,
        contact=contact,
        interaction_type=InteractionType.SEQUENCE_STEP,
        summary=f"Sequence completed: '{seq.name}'",
        details=f"Contact finished all steps in drip sequence '{seq.name}'.",
    )


def _advance_enrollment_step(enrollment, seq):
    """Advance an active enrollment to its next EmailStep, or mark it completed."""
    from .models import EmailStep, SequenceEnrollmentStatus

    next_step = EmailStep.objects.filter(
        sequence=seq,
        step_number=enrollment.current_step_number + 1,
    ).first()
    if next_step:
        enrollment.current_step_number = next_step.step_number
        enrollment.next_send_at = timezone.now() + datetime.timedelta(days=next_step.delay_days)
        enrollment.save(update_fields=["current_step_number", "next_send_at"])
    else:
        enrollment.status = SequenceEnrollmentStatus.COMPLETED
        enrollment.completed_at = timezone.now()
        enrollment.save(update_fields=["status", "completed_at"])


def _dispatch_sequence_step_email(enrollment, seq, step, contact, lead):
    """Render, send, log post-send, and advance a single email sequence step."""
    from .models import EmailDeliveryLog, EmailDeliveryStatus, InteractionLog, InteractionType

    tracking_token = uuid.uuid4()
    rendered_subject, rendered_body = render_email_content(
        step=step, contact=contact, lead=lead,
        tracking_token=tracking_token, base_url=getattr(settings, "SITE_URL", ""),
    )
    try:
        send_mail(
            subject=rendered_subject, message=rendered_body,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", ""),
            recipient_list=[contact.email], html_message=rendered_body, fail_silently=False,
        )
    except Exception as exc:
        logger.exception("Failed to send sequence email to %s: %s", contact.email, exc)
        EmailDeliveryLog.objects.create(
            enrollment=enrollment, step=step, contact=contact, lead=lead,
            recipient_email=contact.email, subject=rendered_subject,
            tracking_token=tracking_token, status=EmailDeliveryStatus.FAILED,
            error_message=str(exc),
        )
        return False

    EmailDeliveryLog.objects.create(
        enrollment=enrollment, step=step, contact=contact, lead=lead,
        recipient_email=contact.email, subject=rendered_subject,
        tracking_token=tracking_token, status=EmailDeliveryStatus.SENT,
    )
    InteractionLog.objects.create(
        lead=lead, contact=contact, interaction_type=InteractionType.SEQUENCE_STEP,
        summary=f"Drip Email Sent: {rendered_subject}",
        details=f"Step #{step.step_number} of sequence '{seq.name}' dispatched to {contact.email}.",
    )
    _advance_enrollment_step(enrollment, seq)
    return True


def _claim_and_process_enrollment(enrollment_id, now):
    """Lock one due enrollment row, re-check eligibility, and process it atomically."""
    from .models import SequenceEnrollment, SequenceEnrollmentStatus

    with transaction.atomic():
        locked = (
            SequenceEnrollment.objects.select_for_update(skip_locked=True)
            .filter(
                pk=enrollment_id,
                status=SequenceEnrollmentStatus.ACTIVE,
                next_send_at__lte=now,
            )
            .first()
        )
        if locked is None:
            return False, False
        enrollment = SequenceEnrollment.objects.select_related(
            "sequence", "contact", "lead"
        ).get(pk=locked.pk)
        return True, _process_single_enrollment(enrollment)


def _process_single_enrollment(enrollment):
    """Evaluate and dispatch one due enrollment; return True if an email was sent."""
    from .models import EmailStep, SequenceEnrollmentStatus

    seq, contact, lead = enrollment.sequence, enrollment.contact, enrollment.lead
    if not seq.is_active or not contact.is_subscribed:
        enrollment.status = SequenceEnrollmentStatus.PAUSED
        enrollment.save(update_fields=["status"])
        return False
    step = EmailStep.objects.filter(sequence=seq, step_number=enrollment.current_step_number).first()
    if not step:
        _complete_enrollment(enrollment, seq, contact, lead)
        return False
    return _dispatch_sequence_step_email(enrollment, seq, step, contact, lead)


def _send_broadcast_to_contact(segment, contact, subject, message, sender_user, base_url, from_email):
    """Embed a tracking pixel URL via reverse(), send mail, and log delivery post-send."""
    from .models import EmailDeliveryLog, EmailDeliveryStatus, InteractionLog, InteractionType

    tracking_token = uuid.uuid4()
    pixel_path = reverse("crm:email_tracking_pixel", kwargs={"token": tracking_token})
    tracking_url = f"{base_url.rstrip('/')}{pixel_path}"
    pixel_tag = f'<img src="{tracking_url}" width="1" height="1" alt="" border="0" style="display:none !important;" />'
    full_html = f"{message}\n\n{pixel_tag}"

    try:
        send_mail(
            subject=subject, message=message, from_email=from_email,
            recipient_list=[contact.email], html_message=full_html, fail_silently=False,
        )
    except Exception as exc:
        logger.exception("Failed to send broadcast email to %s: %s", contact.email, exc)
        EmailDeliveryLog.objects.create(
            contact=contact, recipient_email=contact.email, subject=subject,
            tracking_token=tracking_token, status=EmailDeliveryStatus.FAILED,
            error_message=str(exc),
        )
        return False

    EmailDeliveryLog.objects.create(
        contact=contact, recipient_email=contact.email, subject=subject,
        tracking_token=tracking_token, status=EmailDeliveryStatus.SENT,
    )
    InteractionLog.objects.create(
        contact=contact, user=sender_user, interaction_type=InteractionType.BROADCAST,
        summary=f"Broadcast received: {subject}",
        details=f"Campaign sent via segment '{segment.name}'.",
    )
    return True


@shared_task(base=TrackedTask, bind=True, name="crm.process_email_sequences")
def process_email_sequences(self):
    """
    Background worker task that evaluates all active email sequence enrollments
    due for dispatch, renders templates, sends emails via Django mail backend,
    updates delivery logs, and advances sequence steps.
    """
    from .models import SequenceEnrollment, SequenceEnrollmentStatus

    now = timezone.now()
    due_ids = list(
        SequenceEnrollment.objects.filter(
            status=SequenceEnrollmentStatus.ACTIVE,
            next_send_at__lte=now,
        ).values_list("pk", flat=True)
    )

    total_due = len(due_ids)
    if hasattr(self, "update_job_progress"):
        self.update_job_progress(10, f"Found {total_due} sequence enrollments due for processing.")

    processed = 0
    sent_count = 0
    for idx, enrollment_id in enumerate(due_ids, 1):
        was_processed, was_sent = _claim_and_process_enrollment(enrollment_id, now)
        if was_processed:
            processed += 1
        if was_sent:
            sent_count += 1
        if hasattr(self, "update_job_progress") and total_due > 0:
            percent = int(10 + (idx / total_due) * 85)
            self.update_job_progress(percent, f"Processed {processed}/{total_due} enrollments ({sent_count} sent).")

    summary_msg = f"Finished sequence processing: {processed} evaluated, {sent_count} emails sent."
    if hasattr(self, "update_job_progress"):
        self.update_job_progress(100, summary_msg)
    return {"processed": processed, "sent": sent_count}


@shared_task(base=TrackedTask, bind=True, name="crm.send_segment_broadcast")
def send_segment_broadcast(self, segment_id: int, subject: str, message: str, sender_user_id=None):
    """
    Broadcasts an email campaign to all subscribed contacts in a Customer Segment.
    """
    from django.contrib.auth import get_user_model
    from .models import Segment

    segment = Segment.objects.get(pk=segment_id)
    contacts = segment.get_matching_contacts().filter(is_subscribed=True)
    total_contacts = contacts.count()
    if hasattr(self, "update_job_progress"):
        self.update_job_progress(5, f"Starting broadcast to {total_contacts} contacts in segment '{segment.name}'")

    sent_count = 0
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "")
    base_url = getattr(settings, "SITE_URL", "")
    User = get_user_model()
    sender_user = User.objects.filter(pk=sender_user_id).first() if sender_user_id else None

    for idx, contact in enumerate(contacts, 1):
        if _send_broadcast_to_contact(segment, contact, subject, message, sender_user, base_url, from_email):
            sent_count += 1
        if hasattr(self, "update_job_progress") and total_contacts > 0:
            pct = int(5 + (idx / total_contacts) * 90)
            self.update_job_progress(pct, f"Sent broadcast {idx}/{total_contacts}")

    result_msg = f"Completed broadcast to segment '{segment.name}': {sent_count}/{total_contacts} sent."
    if hasattr(self, "update_job_progress"):
        self.update_job_progress(100, result_msg)
    return {"sent_count": sent_count, "total_contacts": total_contacts}
