from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.common.models import BusinessRecord, UUIDModel, VersionedRecord, tenant_key


class DomainEvent(BusinessRecord):
    event_type = models.CharField(max_length=100)
    resource = models.CharField(max_length=64)
    aggregate_id = models.UUIDField()
    aggregate_version = models.PositiveIntegerField()
    data = models.JSONField()
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["business", "created_at"], name="event_business_date_idx"),
            models.Index(
                fields=["created_at"], condition=Q(notified_at__isnull=True), name="event_unnotified_idx"
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "resource", "aggregate_id", "aggregate_version"],
                name="unique_domain_event_version",
            ),
        ]


class WebhookSubscription(VersionedRecord):
    name = models.CharField(max_length=128)
    url = models.URLField(max_length=2048)
    secret = models.TextField()
    secret_updated_at = models.DateTimeField(default=timezone.now)
    event_types = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedRecord.Meta):
        ordering = ["name", "id"]
        constraints = [tenant_key()]

    def __str__(self) -> str:
        return self.name


class DeliveryStatus(models.TextChoices):
    PENDING = "pending", "Pendiente"
    PROCESSING = "processing", "Procesando"
    SUCCEEDED = "succeeded", "Entregado"
    FAILED = "failed", "Fallido"


class WebhookDelivery(UUIDModel):
    event = models.ForeignKey(DomainEvent, on_delete=models.PROTECT, related_name="deliveries")
    subscription = models.ForeignKey(WebhookSubscription, on_delete=models.PROTECT)
    status = models.CharField(max_length=16, choices=DeliveryStatus.choices, default=DeliveryStatus.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    cycle_attempts = models.PositiveIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    completed_at = models.DateTimeField(null=True, blank=True)
    available_at = models.DateTimeField()
    lease_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "subscription"], name="unique_event_delivery"),
            models.CheckConstraint(
                condition=Q(attempts__gte=models.F("cycle_attempts")), name="delivery_cycle_attempts_bounds"
            ),
        ]
        indexes = [models.Index(fields=["status", "available_at"], name="delivery_available_idx")]


class WebhookAttempt(UUIDModel):
    delivery = models.ForeignKey(WebhookDelivery, on_delete=models.PROTECT, related_name="history")
    attempt_number = models.PositiveIntegerField()
    lease_token = models.UUIDField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    status_code = models.PositiveIntegerField(null=True)
    error = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["attempt_number"]
        constraints = [
            models.UniqueConstraint(fields=["delivery", "attempt_number"], name="unique_webhook_attempt")
        ]


class WorkerHeartbeat(UUIDModel):
    instance_name = models.CharField(max_length=128)
    last_seen_at = models.DateTimeField(default=timezone.now)
    processed = models.PositiveBigIntegerField(default=0)
    last_error = models.CharField(max_length=128, blank=True)
    stopped_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-last_seen_at"]
        indexes = [models.Index(fields=["last_seen_at"], name="worker_seen_idx")]


class WebhookSettings(VersionedRecord):
    delivery_paused = models.BooleanField(default=False)

    class Meta:
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business"], name="webhook_settings_business_unique"),
        ]
