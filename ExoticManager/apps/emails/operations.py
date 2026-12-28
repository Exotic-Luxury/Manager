"""Persist document correspondence before submitting it to the configured Django mailer."""

import hashlib
import json
import smtplib
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.mail import EmailMessage as OutgoingEmail
from django.core.validators import validate_email
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import record_change
from apps.businesses.access import lock_business
from apps.businesses.models import Business
from apps.document_templates.registry import document_for
from apps.document_templates.rendering import render_pdf
from apps.emails.models import DeliveryState, EmailDelivery, EmailMessage, EmailTemplate
from apps.emails.templates import merge, merge_context
from apps.users.models import User

LOCK_ID = 1588890643


def preview(
    business: Business, actor: User, resource: str, document_id: UUID, template_id: UUID | None
) -> dict[str, str]:
    document: Any = document_for(business, actor, resource, document_id)
    if template_id:
        template = EmailTemplate.objects.filter(
            business=business, resource=resource, pk=template_id, is_active=True
        ).first()
        if template is None:
            raise ValidationError("Seleccione una plantilla activa del documento.")
        subject, body = template.subject, template.body
    else:
        subject = "{{document_type}} {{reference}} · {{business_name}}"
        body = "Hola {{party_name}},\n\nAdjuntamos {{document_type}} {{reference}} de {{business_name}}.\n\nSaludos."
    context = merge_context(business, resource, document)
    return {
        "recipient": getattr(getattr(document, "party", None), "email", "") or "",
        "subject": merge(subject, context),
        "body": merge(body, context),
    }


def audit(delivery: EmailDelivery, action: str, version: int) -> None:
    record_change(
        business=delivery.business,
        actor=delivery.requested_by,
        resource="emails",
        object_id=delivery.message_id,
        version=version,
        action=action,
        before=None,
        after={
            "id": str(delivery.message_id),
            "status": delivery.status,
            "document_resource": delivery.message.document_resource,
            "document_id": str(delivery.message.document_id),
        },
    )


@transaction.atomic
def queue_email(
    *,
    business: Business,
    actor: User,
    resource: str,
    document_id: UUID,
    request_id: UUID,
    recipient: str,
    subject: str,
    body: str,
) -> EmailMessage:
    business = lock_business(actor, business, "emails")
    document: Any = document_for(business, actor, resource, document_id, write=True)
    if document.status not in ("posted", "issued"):
        raise ValidationError("Solo se pueden enviar documentos emitidos o contabilizados.")
    if "\r" in subject or "\n" in subject or not subject.strip():
        raise ValidationError({"subject": "Ingrese un asunto en una sola línea."})
    try:
        validate_email(recipient)
        validate_email(settings.OPERATIONAL_EMAIL_FROM)
    except Exception as exc:
        raise ValidationError("Verifique la dirección del destinatario y el remitente configurado.") from exc
    request_hash = hashlib.sha256(
        json.dumps(
            {
                "resource": resource,
                "document_id": str(document_id),
                "recipient": recipient,
                "subject": subject,
                "body": body,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    previous = (
        EmailDelivery.objects.filter(business=business, request_id=request_id)
        .select_related("message")
        .first()
    )
    if previous:
        if previous.request_hash != request_hash:
            raise ValidationError("El identificador de solicitud ya se utilizó para otro correo.")
        return previous.message
    pdf = render_pdf(business, resource, document)
    filename = f"{resource}-{document_id}.pdf"
    message = EmailMessage.objects.create(
        business=business,
        source_object_id=document_id,
        document_resource=resource,
        document_id=document_id,
        sender=settings.OPERATIONAL_EMAIL_FROM,
        recipient=recipient,
        subject=subject,
        body=body,
        filename=filename,
    )
    delivery = EmailDelivery.objects.create(
        business=business,
        message=message,
        requested_by=actor,
        request_id=request_id,
        request_hash=request_hash,
        pdf=pdf,
        pdf_sha256=hashlib.sha256(pdf).hexdigest(),
    )
    audit(delivery, "queued", 1)
    return message


@transaction.atomic
def claim_delivery() -> EmailDelivery | None:
    # A lost connection after SMTP acceptance can leave an uncertain result. A human can explicitly compose a new request.
    for interrupted in EmailDelivery.objects.select_for_update().filter(status=DeliveryState.SENDING):
        interrupted.status = DeliveryState.UNCERTAIN
        interrupted.finished_at = timezone.now()
        interrupted.error = "El trabajador se interrumpió durante el envío."
        interrupted.save(update_fields=["status", "finished_at", "error", "updated_at"])
        audit(interrupted, "uncertain", 2)
    item = (
        EmailDelivery.objects.select_for_update()
        .filter(status=DeliveryState.PENDING)
        .order_by("created_at", "id")
        .first()
    )
    if item:
        item.status = DeliveryState.SENDING
        item.attempted_at = timezone.now()
        item.save(update_fields=["status", "attempted_at", "updated_at"])
    return item


def deliver(item: EmailDelivery) -> None:
    message = item.message
    status, error = DeliveryState.SENT, ""
    try:
        pdf = bytes(item.pdf)
        if hashlib.sha256(pdf).hexdigest() != item.pdf_sha256:
            raise ValueError("PDF inválido")
        mail = OutgoingEmail(
            message.subject,
            message.body,
            message.sender,
            [message.recipient],
            headers={"Message-ID": f"<{item.pk}@exoticmanager.local>"},
        )
        mail.attach(message.filename, pdf, "application/pdf")
        if mail.send(using="default") != 1:
            raise RuntimeError("El correo no recibió confirmación de envío.")
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, ValueError):
        status, error = DeliveryState.FAILED, "El destinatario, remitente o adjunto no pudo procesarse."
    except Exception:
        status, error = DeliveryState.UNCERTAIN, "El servidor de correo no confirmó el envío."
    with transaction.atomic():
        item.status = status
        item.error = error
        item.finished_at = timezone.now()
        item.save(update_fields=["status", "error", "finished_at", "updated_at"])
        if status == DeliveryState.SENT:
            message.sent_at = item.finished_at
            message.save(update_fields=["sent_at", "updated_at"])
        audit(item, status, 2)


def send_one() -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [LOCK_ID])
        result = cursor.fetchone()
        if not result or not result[0]:
            return False
    try:
        item = claim_delivery()
        if item is None:
            return False
        deliver(item)
        return True
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [LOCK_ID])
