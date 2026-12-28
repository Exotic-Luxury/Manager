from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, tenant_key
from apps.ledger.models import AccountKind, AccountRole
from apps.specialized.models import DimensionAllocation, SpecializedDocument


class Investment(VersionedNamedRecord):
    code = models.CharField(max_length=64, blank=True, db_index=True)
    description = models.TextField(blank=True)
    cost_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    valuation_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    realized_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    unrealized_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    division = models.ForeignKey(
        "divisions.Division", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "code"], condition=~Q(code=""), name="investment_code_unique"
            ),
        ]

    def clean(self) -> None:
        super().clean()
        for field, kinds in [
            ("cost_account", (AccountKind.ASSET,)),
            ("valuation_account", (AccountKind.ASSET,)),
            ("realized_account", (AccountKind.INCOME, AccountKind.EXPENSE)),
            ("unrealized_account", (AccountKind.INCOME, AccountKind.EXPENSE)),
        ]:
            account = getattr(self, field)
            if (
                not account.is_active
                or account.role != AccountRole.GENERAL
                or account.group.kind not in kinds
            ):
                raise ValidationError(
                    {field: "Seleccione una cuenta general activa de naturaleza apropiada."}
                )
        if self.cost_account_id == self.valuation_account_id:
            raise ValidationError("Las cuentas de costo y valoración deben ser distintas.")
        if not self._state.adding:
            old = Investment.objects.get(pk=self.pk)
            if (old.cost_account_id, old.valuation_account_id) != (
                self.cost_account_id,
                self.valuation_account_id,
            ) and DimensionAllocation.objects.filter(
                business=self.business, kind="investment", object_id=self.pk
            ).exists():
                raise ValidationError("Las cuentas históricas de inversión son inmutables.")


class InvestmentOperation(models.TextChoices):
    BUY = "buy", "Adquisición"
    SELL = "sell", "Venta"


class InvestmentTransaction(SpecializedDocument):
    investment = models.ForeignKey(Investment, on_delete=models.PROTECT, related_name="transactions")
    operation = models.CharField(max_length=8, choices=InvestmentOperation.choices)
    quantity = models.DecimalField(max_digits=24, decimal_places=8)
    amount_base = models.DecimalField(max_digits=24, decimal_places=8)
    offset_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    historical_cost_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    released_valuation_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(SpecializedDocument.Meta):
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(quantity__gt=0, amount_base__gt=0, historical_cost_base__gte=0),
                name="investment_transaction_positive",
            ),
        ]


class InvestmentValuation(SpecializedDocument):
    investment = models.ForeignKey(Investment, on_delete=models.PROTECT, related_name="valuations")
    market_price_base = models.DecimalField(max_digits=24, decimal_places=8)
    market_value_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    variation_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(SpecializedDocument.Meta):
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(market_price_base__gte=0, market_value_base__gte=0),
                name="investment_valuation_positive",
            ),
        ]


class InvestmentMovement(ScopedRecord):
    investment = models.ForeignKey(Investment, on_delete=models.PROTECT, related_name="movements")
    posting_line = models.OneToOneField(
        "ledger.PostingLine", on_delete=models.PROTECT, related_name="investment_movement"
    )
    quantity = models.DecimalField(max_digits=24, decimal_places=8)

    class Meta(ScopedRecord.Meta):
        constraints = [
            tenant_key(),
            models.CheckConstraint(condition=~Q(quantity=0), name="investment_movement_nonzero"),
        ]
