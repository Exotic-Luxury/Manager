from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, tenant_key
from apps.document_templates.models import DocumentResource


class EmailMessage(ScopedRecord):
    legacy_id = models.UUIDField(null=True, blank=True)
    source_object_id = models.UUIDField(null=True)
    document_resource = models.CharField(max_length=40, choices=DocumentResource.choices, blank=True)
    document_id = models.UUIDField(null=True, blank=True)
    sender = models.TextField(blank=True)
    recipient = models.TextField(blank=True)
    subject = models.TextField(blank=True)
    body = models.TextField(blank=True)
    legacy_content = models.TextField(blank=True)
    filename = models.TextField(blank=True)
    legacy_actor = models.TextField(blank=True)
    legacy_timestamp_ticks = models.BigIntegerField(default=0)
    sent_at = models.DateTimeField(null=True)
    seen_ticks = models.BigIntegerField(default=0)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "legacy_id"], name="email_legacy_identity"),
            models.CheckConstraint(
                condition=Q(legacy_id__isnull=False)
                | Q(document_id__isnull=False) & ~Q(document_resource=""),
                name="email_operational_document",
            ),
        ]


class EmailTemplate(VersionedNamedRecord):
    resource = models.CharField(max_length=40, choices=DocumentResource.choices)
    subject = models.CharField(max_length=255, blank=True)
    body = models.TextField(max_length=20000, blank=True)
    is_active = models.BooleanField(default=True)
    legacy_subject = models.TextField(blank=True)
    legacy_body = models.TextField(blank=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "resource", "name"], name="email_template_unique"),
        ]

    def clean(self) -> None:
        from apps.emails.templates import validate_template

        super().clean()
        validate_template(self.subject)
        validate_template(self.body)
        if "\r" in self.subject or "\n" in self.subject:
            raise ValidationError({"subject": "Ingrese una sola línea de asunto."})


class DeliveryState(models.TextChoices):
    PENDING = "pending", "Pendiente"
    SENDING = "sending", "Envío en curso"
    SENT = "sent", "Enviado"
    FAILED = "failed", "Fallido"
    UNCERTAIN = "uncertain", "Resultado indeterminado"


class EmailDelivery(ScopedRecord):
    message = models.OneToOneField(EmailMessage, on_delete=models.PROTECT, related_name="delivery")
    requested_by = models.ForeignKey("users.User", on_delete=models.PROTECT)
    request_id = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=12, choices=DeliveryState.choices, default=DeliveryState.PENDING)
    pdf = models.BinaryField()
    pdf_sha256 = models.CharField(max_length=64)
    attempted_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=255, blank=True)

    class Meta(ScopedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "request_id"], name="email_delivery_request_unique"),
            models.CheckConstraint(
                condition=Q(status=DeliveryState.PENDING, attempted_at__isnull=True, finished_at__isnull=True)
                | Q(status=DeliveryState.SENDING, attempted_at__isnull=False, finished_at__isnull=True)
                | Q(
                    status__in=[DeliveryState.SENT, DeliveryState.FAILED, DeliveryState.UNCERTAIN],
                    attempted_at__isnull=False,
                    finished_at__isnull=False,
                ),
                name="email_delivery_status_metadata",
            ),
        ]
