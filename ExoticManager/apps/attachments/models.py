from django.db import models

from apps.common.models import ScopedRecord, VersionedRecord, tenant_key


class StoredFile(ScopedRecord):
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    content = models.BinaryField(editable=False)

    class Meta:
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "sha256"], name="stored_file_hash"),
        ]


class Attachment(VersionedRecord):
    file = models.ForeignKey(StoredFile, on_delete=models.PROTECT)
    name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=255, blank=True)
    source_object_id = models.UUIDField(null=True)
    legacy_id = models.UUIDField(null=True)
    document_resource = models.CharField(max_length=64, blank=True)
    document_id = models.UUIDField(null=True)
    legacy_timestamp_ticks = models.BigIntegerField(default=0)
    kind = models.CharField(max_length=16, default="attachment")

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["business", "document_resource", "document_id"], name="attachment_document_idx")]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "kind", "legacy_id"], name="attachment_legacy_identity"
            ),
            models.CheckConstraint(
                condition=(models.Q(document_resource="", document_id__isnull=True)
                           | (~models.Q(document_resource="") & models.Q(document_id__isnull=False))),
                name="attachment_document_pair",
            ),
            models.UniqueConstraint(
                fields=["business", "document_resource", "document_id", "name", "file"],
                condition=models.Q(kind="upload"), name="attachment_upload_identity",
            ),
            models.CheckConstraint(
                condition=(models.Q(kind="upload", legacy_id__isnull=True, document_id__isnull=False)
                           | (~models.Q(kind="upload") & models.Q(legacy_id__isnull=False))),
                name="attachment_origin",
            ),
        ]
