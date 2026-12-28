from django.db import models

from apps.common.models import VersionedNamedRecord, tenant_key


class InventoryLocation(VersionedNamedRecord):
    code = models.CharField(max_length=32)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "code"], name="inventory_location_code_unique"),
        ]
