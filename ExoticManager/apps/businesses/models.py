from django.conf import settings
from django.db import models

from apps.common.models import UUIDModel


class Business(UUIDModel):
    name = models.CharField(max_length=255)
    currency_code = models.CharField(max_length=3, default="COP")
    is_active = models.BooleanField(default=True)
    migration_status = models.CharField(
        max_length=12,
        default="active",
        choices=[
            ("active", "Operativa"),
            ("importing", "En migración"),
            ("ready", "Conciliada"),
        ],
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(migration_status__in=["active", "importing", "ready"]),
                name="business_migration_status_valid",
            )
        ]
        ordering = ["name", "id"]
        verbose_name_plural = "businesses"

    def __str__(self) -> str:
        return self.name


class Role(models.TextChoices):
    OWNER = "owner", "Administrador"
    EDITOR = "editor", "Editor"
    VIEWER = "viewer", "Consulta"


class BusinessMembership(UUIDModel):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.VIEWER)
    all_modules = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business", "user"], name="unique_business_user")]


class BusinessModule(UUIDModel):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="modules")
    code = models.CharField(max_length=64)
    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business", "code"], name="unique_business_module")]


class MembershipModule(UUIDModel):
    membership = models.ForeignKey(BusinessMembership, on_delete=models.CASCADE, related_name="module_grants")
    code = models.CharField(max_length=64)
    can_edit = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["membership", "code"], name="unique_membership_module")
        ]
