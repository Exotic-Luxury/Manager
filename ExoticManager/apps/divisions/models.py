from django.db import models

from apps.common.models import VersionedNamedRecord, tenant_key


class Division(VersionedNamedRecord):
    code = models.CharField(max_length=32)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "code"], name="division_unique_code"),
        ]
