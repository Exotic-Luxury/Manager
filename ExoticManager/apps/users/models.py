from uuid import uuid4

from django.contrib.auth.models import AbstractUser
from django.db import models

from apps.common.models import VersionedRecord, tenant_key


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    service_credential: "ServiceCredential | None" = None


class ServiceCredential(VersionedRecord):
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="service_credentials")
    name = models.CharField(max_length=128)
    secret_digest = models.CharField(max_length=64)
    scopes = models.JSONField(default=dict)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [tenant_key()]

    def __str__(self) -> str:
        return self.name
