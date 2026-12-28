from django.conf import settings
from django.db import models

from apps.common.models import BusinessRecord


class ImportRun(BusinessRecord):
    source_business_id = models.UUIDField()
    snapshot_sha256 = models.CharField(max_length=64)
    dataset_sha256 = models.CharField(max_length=64)
    source_version = models.CharField(max_length=40)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=16, default="staged")
    manifest = models.JSONField()
    reconciliation = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source_business_id"], name="legacy_one_source_run"),
            models.UniqueConstraint(fields=["business"], name="legacy_one_target_run"),
            models.UniqueConstraint(fields=["business", "id"], name="legacy_run_scope"),
            models.UniqueConstraint(fields=["business", "dataset_sha256"], name="legacy_run_dataset"),
            models.UniqueConstraint(
                fields=["source_business_id", "snapshot_sha256", "business"], name="legacy_run_snapshot"
            ),
        ]


class LegacyObjectMap(BusinessRecord):
    run = models.ForeignKey(ImportRun, on_delete=models.PROTECT, related_name="object_maps")
    source_business_id = models.UUIDField()
    source_type_id = models.UUIDField()
    source_object_id = models.UUIDField()
    source_type = models.CharField(max_length=100)
    source_checksum = models.CharField(max_length=64)
    legacy_timestamp_ticks = models.BigIntegerField()
    payload = models.JSONField()
    destination_model = models.CharField(max_length=100, blank=True)
    destination_id = models.UUIDField(null=True)
    status = models.CharField(max_length=16, default="staged")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_business_id", "source_type_id", "source_object_id"],
                name="legacy_object_identity",
            ),
        ]


class ImportCheckpoint(BusinessRecord):
    run = models.ForeignKey(ImportRun, on_delete=models.PROTECT, related_name="checkpoints")
    phase = models.CharField(max_length=40)
    processed = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "phase"], name="legacy_checkpoint_phase")]


class ImportIssue(BusinessRecord):
    run = models.ForeignKey(ImportRun, on_delete=models.PROTECT, related_name="issues")
    code = models.CharField(max_length=80)
    object_id = models.UUIDField(null=True)
    detail = models.TextField()
    resolved = models.BooleanField(default=False)
