from django.conf import settings
from django.db import models

from apps.common.models import ScopedRecord, VersionedRecord


class SupportPriority(models.TextChoices):
    LOW = "low", "Baja"
    NORMAL = "normal", "Normal"
    HIGH = "high", "Alta"


class SupportStatus(models.TextChoices):
    OPEN = "open", "Abierta"
    IN_PROGRESS = "in_progress", "En curso"
    RESOLVED = "resolved", "Resuelta"


class SupportRequest(VersionedRecord):
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=160)
    description = models.TextField()
    priority = models.CharField(max_length=8, choices=SupportPriority.choices, default=SupportPriority.NORMAL)
    status = models.CharField(max_length=16, choices=SupportStatus.choices, default=SupportStatus.OPEN)
    resolution = models.TextField(blank=True)

    class Meta(VersionedRecord.Meta):
        ordering = ["-created_at", "id"]


class SupportMessage(ScopedRecord):
    request = models.ForeignKey(SupportRequest, on_delete=models.PROTECT, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    body = models.TextField()
