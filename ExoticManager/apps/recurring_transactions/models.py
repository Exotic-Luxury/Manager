from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, tenant_key


class Frequency(models.TextChoices):
    DAILY = "daily", "Diaria"
    WEEKLY = "weekly", "Semanal"
    MONTHLY = "monthly", "Mensual"
    YEARLY = "yearly", "Anual"


class RecurringSchedule(VersionedNamedRecord):
    resource = models.CharField(max_length=64)
    template_id = models.UUIDField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    frequency = models.CharField(max_length=10, choices=Frequency.choices)
    interval = models.PositiveSmallIntegerField(default=1)
    anchor_day = models.PositiveSmallIntegerField(default=1)
    next_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    last_error = models.CharField(max_length=255, blank=True)
    retry_after = models.DateTimeField(null=True, blank=True)

    class Meta(VersionedNamedRecord.Meta):
        indexes = [models.Index(fields=["is_active", "next_date", "retry_after"], name="recurring_due_idx")]
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=Q(interval__gte=1, interval__lte=120, anchor_day__gte=1, anchor_day__lte=31),
                name="recurring_frequency_range",
            ),
        ]


class RecurringOccurrence(ScopedRecord):
    schedule = models.ForeignKey(RecurringSchedule, on_delete=models.PROTECT, related_name="occurrences")
    scheduled_date = models.DateField()
    resource = models.CharField(max_length=64)
    document_id = models.UUIDField()

    class Meta(ScopedRecord.Meta):
        ordering = ["-scheduled_date", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["schedule", "scheduled_date"], name="recurring_occurrence_unique"
            ),
            models.UniqueConstraint(fields=["resource", "document_id"], name="recurring_document_unique"),
        ]
