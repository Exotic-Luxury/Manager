from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.json_contract import validate_keys
from apps.common.models import VersionedNamedRecord, VersionedRecord, tenant_key


class ExtensionRegistration(VersionedNamedRecord):
    code = models.CharField(max_length=64, db_index=True)
    description = models.TextField(blank=True)
    url = models.URLField(max_length=600, blank=True)
    is_active = models.BooleanField(default=False)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "code"], name="extension_code_unique"),
            models.CheckConstraint(
                condition=Q(is_active=False) | ~Q(url=""), name="active_extension_requires_url"
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.url:
            parsed = urlsplit(self.url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValidationError({"url": "Use una dirección HTTPS sin credenciales incorporadas."})


class ExtensionConfiguration(VersionedRecord):
    extension = models.OneToOneField(
        ExtensionRegistration, on_delete=models.CASCADE, related_name="configuration"
    )
    manifest = models.JSONField(default=dict, blank=True)

    def clean(self) -> None:
        super().clean()
        try:
            validate_keys(self.manifest)
        except Exception as exc:
            raise ValidationError({"manifest": "La configuración debe usar claves snake_case."}) from exc
