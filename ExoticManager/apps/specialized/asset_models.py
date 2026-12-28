from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, tenant_key
from apps.ledger.models import AccountKind, AccountRole
from apps.specialized.models import SpecializedDocument


class AssetMethod(models.TextChoices):
    STRAIGHT_LINE = "straight_line", "Línea recta"
    DECLINING = "declining", "Saldo decreciente"
    MANUAL = "manual", "Manual"


class AssetCatalog(VersionedNamedRecord):
    item_code = models.CharField(max_length=64, blank=True, db_index=True)
    description = models.TextField(blank=True)
    cost_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    accumulated_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    expense_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    disposal_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    division = models.ForeignKey(
        "divisions.Division", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    method = models.CharField(max_length=16, choices=AssetMethod.choices, default=AssetMethod.DECLINING)
    annual_rate = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal(0))
    residual_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        abstract = True
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "item_code"],
                condition=~Q(item_code=""),
                name="%(app_label)s_%(class)s_code_unique",
            ),
            models.CheckConstraint(
                condition=Q(annual_rate__gte=0, annual_rate__lte=100, residual_base__gte=0),
                name="%(app_label)s_%(class)s_rate_residual",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        for field, kinds in [
            ("cost_account", [AccountKind.ASSET]),
            ("accumulated_account", [AccountKind.ASSET]),
            ("expense_account", [AccountKind.EXPENSE]),
            ("disposal_account", [AccountKind.EXPENSE, AccountKind.INCOME]),
        ]:
            account = getattr(self, field)
            if (
                account.role != AccountRole.GENERAL
                or account.group.kind not in kinds
                or not account.is_active
            ):
                raise ValidationError({field: "Seleccione una cuenta activa de naturaleza apropiada."})
        if self.cost_account_id == self.accumulated_account_id:
            raise ValidationError(
                "Costo y depreciación o amortización acumulada requieren cuentas distintas."
            )
        if not self._state.adding:
            old = type(self)._default_manager.get(pk=self.pk)
            from apps.specialized.models import DimensionAllocation

            if DimensionAllocation.objects.filter(
                business=self.business,
                object_id=self.pk,
                kind=(self._meta.model_name or "")
                .replace("fixedasset", "fixed_asset")
                .replace("intangibleasset", "intangible_asset"),
            ).exists() and (
                old.cost_account_id != self.cost_account_id
                or old.accumulated_account_id != self.accumulated_account_id
            ):
                raise ValidationError(
                    "Las cuentas del valor histórico de un activo con movimientos son inmutables."
                )


class AcquisitionBase(SpecializedDocument):
    offset_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    amount_base = models.DecimalField(max_digits=24, decimal_places=8)

    class Meta(SpecializedDocument.Meta):
        abstract = True
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(amount_base__gt=0), name="%(app_label)s_%(class)s_amount_positive"
            ),
        ]


class DisposalBase(SpecializedDocument):
    proceeds_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    proceeds_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    cost_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    accumulated_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(SpecializedDocument.Meta):
        abstract = True
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(proceeds_base=0, proceeds_account__isnull=True)
                | Q(proceeds_base__gt=0, proceeds_account__isnull=False),
                name="%(app_label)s_%(class)s_proceeds",
            ),
        ]


class PeriodicAssetLine(ScopedRecord):
    position = models.PositiveIntegerField()
    amount_base = models.DecimalField(max_digits=24, decimal_places=8)
    division = models.ForeignKey(
        "divisions.Division", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta(ScopedRecord.Meta):
        abstract = True
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=Q(amount_base__gt=0), name="%(app_label)s_%(class)s_amount_positive"
            ),
        ]
