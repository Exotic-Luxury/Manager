from uuid import uuid4

from django.db import models


class UUIDModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class BusinessRecord(UUIDModel):
    business = models.ForeignKey("businesses.Business", on_delete=models.PROTECT)

    class Meta:
        abstract = True


class NamedRecord(BusinessRecord):
    name = models.CharField(max_length=255)

    class Meta:
        abstract = True
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return self.name


class ReferenceRecord(BusinessRecord):
    reference = models.CharField(max_length=255, blank=True)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        abstract = True
        ordering = ["reference", "id"]
        indexes = [models.Index(fields=["business", "reference"], name="%(app_label)s_ref_idx")]

    def __str__(self) -> str:
        return self.reference or str(self.pk)


def tenant_key() -> models.UniqueConstraint:
    return models.UniqueConstraint(fields=["business", "id"], name="%(app_label)s_%(class)s_tenant_key")


class ScopedRecord(BusinessRecord):
    class Meta:
        abstract = True
        constraints = [tenant_key()]

    def clean(self) -> None:
        from django.core.exceptions import ObjectDoesNotExist, ValidationError

        super().clean()
        errors = {}
        for field in self._meta.fields:
            if isinstance(field, models.ForeignKey) and field.name != "business":
                related_model = field.remote_field.model
                if isinstance(related_model, type) and issubclass(related_model, BusinessRecord):
                    if getattr(self, field.attname) is None:
                        continue
                    try:
                        related = getattr(self, field.name)
                    except ObjectDoesNotExist:
                        continue
                    if related.business_id != self.business_id:
                        errors[field.name] = "La relación pertenece a otra empresa."
        if errors:
            raise ValidationError(errors)


class VersionedRecord(ScopedRecord):
    version = models.PositiveIntegerField(default=1)

    class Meta(ScopedRecord.Meta):
        abstract = True


class VersionedNamedRecord(VersionedRecord):
    name = models.CharField(max_length=255)

    class Meta(VersionedRecord.Meta):
        abstract = True
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return self.name


class DocumentCreateRequest(BusinessRecord):
    actor = models.ForeignKey("users.User", on_delete=models.PROTECT)
    resource = models.CharField(max_length=64)
    key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    response = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "actor", "resource", "key"], name="document_create_request_unique"
            )
        ]
