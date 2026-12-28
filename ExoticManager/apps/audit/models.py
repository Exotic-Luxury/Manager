from django.conf import settings
from django.db import models

from apps.common.models import BusinessRecord


class AuditEntry(BusinessRecord):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    service_credential = models.ForeignKey(
        "users.ServiceCredential", null=True, blank=True, on_delete=models.PROTECT
    )
    legacy_commit_id = models.UUIDField(null=True, blank=True)
    legacy_change_id = models.UUIDField(null=True, blank=True)
    legacy_timestamp_ticks = models.BigIntegerField(null=True, blank=True)
    legacy_actor = models.TextField(blank=True)
    action = models.CharField(max_length=64)
    resource = models.CharField(max_length=64)
    object_id = models.UUIDField()
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "legacy_change_id"],
                condition=models.Q(legacy_change_id__isnull=False),
                name="audit_legacy_change_unique",
            )
        ]
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["business", "object_id"], name="audit_business_object_idx"),
            models.Index(fields=["business", "-created_at", "id"], name="audit_business_order_idx"),
        ]
