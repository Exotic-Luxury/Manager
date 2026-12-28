from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, tenant_key


class JobStatus(models.TextChoices):
    PENDING = "pending", "Pendiente"
    RUNNING = "running", "En curso"
    SUCCEEDED = "succeeded", "Completado"
    FAILED = "failed", "Fallido"


class RecoveryJob(ScopedRecord):
    requested_by = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=12, choices=JobStatus.choices, default=JobStatus.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=255, blank=True)

    class Meta(ScopedRecord.Meta):
        abstract = True
        ordering = ["-created_at", "id"]
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=Q(
                    status=JobStatus.PENDING, started_at__isnull=True, finished_at__isnull=True, attempts=0
                )
                | Q(
                    status=JobStatus.RUNNING,
                    started_at__isnull=False,
                    finished_at__isnull=True,
                    attempts__gte=1,
                )
                | Q(
                    status__in=[JobStatus.SUCCEEDED, JobStatus.FAILED],
                    started_at__isnull=False,
                    finished_at__isnull=False,
                    attempts__gte=1,
                ),
                name="%(app_label)s_%(class)s_status_metadata",
            ),
        ]


class BackupJob(RecoveryJob):
    """A full PostgreSQL snapshot; accessible only to platform administrators."""

    source_database = models.CharField(max_length=63, blank=True)
    file_size = models.PositiveBigIntegerField(null=True, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    fingerprint = models.JSONField(default=dict, blank=True)


class RestoreJob(RecoveryJob):
    backup = models.ForeignKey(BackupJob, on_delete=models.PROTECT, related_name="restorations")
    target_database = models.CharField(max_length=63, blank=True)
    verification = models.JSONField(default=dict, blank=True)
