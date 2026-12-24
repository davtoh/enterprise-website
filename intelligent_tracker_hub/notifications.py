import logging
from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def _resolve_arrival_recipient(contact) -> str:
    """Select notification recipient email from contact host, settings, or fallback."""
    if hasattr(contact, "assigned_to") and contact.assigned_to and contact.assigned_to.email:
        return contact.assigned_to.email
    dispatch_email = getattr(settings, "SECURITY_DISPATCH_EMAIL", None)
    if dispatch_email:
        return dispatch_email
    default_from = getattr(settings, "DEFAULT_FROM_EMAIL", None)
    if default_from:
        return default_from
    return "security-desk@example.com"


_ARRIVAL_EMAIL_TEMPLATE = (
    "================================================================================\n"
    "ENTERPRISE SECURITY OPERATIONS CENTER - ACCESS NOTIFICATION\n"
    "CENTRO DE OPERACIONES DE SEGURIDAD - NOTIFICACIÓN DE ACCESO\n"
    "================================================================================\n\n"
    "[ENGLISH]\n"
    "Visitor / Staff Access Event Logged:\n"
    "- Name: {name}\n"
    "- Clearance Level: {clearance}\n"
    "- Company: {company}\n"
    "- Facility / Site: {site}\n"
    "- Gate / Camera: {camera_id}\n"
    "- Verification Method: {method}\n"
    "- Direction: {direction}\n"
    "- Status: {status}\n"
    "- Timestamp (UTC): {timestamp}\n\n"
    "--------------------------------------------------------------------------------\n"
    "[ESPAÑOL]\n"
    "Registro de Acceso de Visitante / Personal:\n"
    "- Nombre: {name}\n"
    "- Nivel de Autorización: {clearance}\n"
    "- Empresa: {company}\n"
    "- Instalación / Sitio: {site}\n"
    "- Puerta / Cámara: {camera_id}\n"
    "- Método de Verificación: {method}\n"
    "- Dirección: {direction}\n"
    "- Estado: {status}\n"
    "- Fecha y Hora (UTC): {timestamp}\n\n"
    "================================================================================\n"
    "Enterprise Website Intelligent Tracker Hub Integration\n"
)


def _format_arrival_email_body(contact, access_log, company_name: str, site_name: str) -> str:
    """Build bilingual (EN/ES) plain-text access notification body."""
    status_str = (
        "GRANTED / AUTORIZADO"
        if access_log.access_granted
        else f"DENIED / DENEGADO ({access_log.denial_reason})"
    )
    return _ARRIVAL_EMAIL_TEMPLATE.format(
        name=contact.full_name,
        clearance=contact.get_security_clearance_display(),
        company=company_name,
        site=site_name,
        camera_id=access_log.camera_id,
        method=access_log.get_verification_method_display(),
        direction=access_log.get_direction_display(),
        status=status_str,
        timestamp=f"{access_log.timestamp:%Y-%m-%d %H:%M:%S}",
    )


def _dispatch_arrival_email(recipient_email: str, subject: str, body: str, contact, access_log) -> bool:
    """Send formatted arrival notification email with graceful failure logging."""
    try:
        from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@enterprise-website.local")
        send_mail(
            subject=subject,
            message=body,
            from_email=from_email,
            recipient_list=[recipient_email],
            fail_silently=False,
        )
        logger.info(
            "Visitor arrival notification sent successfully to %s for contact %s (%s)",
            recipient_email,
            contact.full_name,
            access_log.camera_id,
        )
        return True
    except Exception as exc:
        logger.warning("Failed to dispatch arrival email to %s: %s", recipient_email, exc)
        return False


def send_visitor_arrival_notification(contact, access_log) -> bool:
    """
    Dispatches automated bilingual host arrival notification (English & Spanish)
    when an authorized or restricted entity passes a physical access gate.
    """
    if not contact or not access_log:
        return False
    recipient_email = _resolve_arrival_recipient(contact)
    company_name = contact.company.name if contact.company else "Independent / Guest"
    site_name = access_log.site.name if access_log.site else "Facility Gate"
    subject = f"[Security Hub] Arrival Notification: {contact.full_name} @ {site_name}"
    body = _format_arrival_email_body(contact, access_log, company_name, site_name)
    return _dispatch_arrival_email(recipient_email, subject, body, contact, access_log)
