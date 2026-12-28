from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.models import VersionedNamedRecord, tenant_key
from apps.ledger.models import AccountKind, AccountRole
from apps.specialized.models import DimensionAllocation, SpecializedDocument


class SubledgerAccount(VersionedNamedRecord):
    code = models.CharField(max_length=64, blank=True, db_index=True)
    currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT, related_name="+")
    control_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    division = models.ForeignKey(
        "divisions.Division", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        abstract = True
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "code"], condition=~Q(code=""), name="%(app_label)s_%(class)s_exact_code"
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if (
            not self.control_account.is_active
            or self.control_account.role != AccountRole.GENERAL
            or self.control_account.group.kind
            not in (AccountKind.ASSET, AccountKind.LIABILITY, AccountKind.EQUITY)
        ):
            raise ValidationError({"control_account": "Seleccione una cuenta general activa de balance."})
        if not self.currency.is_active:
            raise ValidationError({"currency": "Seleccione una moneda activa."})
        if not self._state.adding:
            old = type(self)._default_manager.get(pk=self.pk)
            if (old.currency_id, old.control_account_id) != (
                self.currency_id,
                self.control_account_id,
            ) and DimensionAllocation.objects.filter(business=self.business, object_id=self.pk).exists():
                raise ValidationError("La moneda y cuenta histórica son inmutables.")


class Side(models.TextChoices):
    DEBIT = "debit", "Débito"
    CREDIT = "credit", "Crédito"


class SubledgerTransaction(SpecializedDocument):
    side = models.CharField(max_length=8, choices=Side.choices)
    amount = models.DecimalField(max_digits=24, decimal_places=8)
    offset_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    division = models.ForeignKey(
        "divisions.Division", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    project = models.ForeignKey(
        "projects.Project", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta(SpecializedDocument.Meta):
        abstract = True
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(condition=Q(amount__gt=0), name="%(app_label)s_%(class)s_amount_positive"),
        ]
