from django.db import models

from apps.common.models import VersionedNamedRecord, VersionedRecord, tenant_key


class Folder(VersionedNamedRecord):
    description = models.TextField(blank=True)


class FolderMembership(VersionedRecord):
    folder = models.ForeignKey(Folder, on_delete=models.CASCADE, related_name="memberships")
    resource = models.CharField(max_length=64)
    object_id = models.UUIDField()

    class Meta(VersionedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["folder", "resource", "object_id"], name="folder_membership_unique"
            ),
        ]
