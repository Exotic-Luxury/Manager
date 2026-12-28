from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.stock_models import StockDocument, StockLine
from apps.ledger.models import AccountKind, AccountRole


class InventoryWriteOff(StockDocument):
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)
    expense_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    source = models.OneToOneField("ledger.AccountingSource", null=True, blank=True, on_delete=models.PROTECT)
    total_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(StockDocument.Meta):
        constraints = [
            *StockDocument.Meta.constraints,
            models.CheckConstraint(condition=Q(total_base__gte=0), name="write_off_positive_cost"),
            models.CheckConstraint(condition=Q(total_base=0, source__isnull=True) |
                                   Q(total_base__gt=0, source__isnull=False, status__in=["posted", "reversed"]),
                                   name="write_off_source_required"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.expense_account_id and (
            self.expense_account.group.kind != AccountKind.EXPENSE or self.expense_account.role != AccountRole.GENERAL
        ):
            raise ValidationError({"expense_account": "Seleccione una cuenta de gasto general."})


class InventoryWriteOffLine(StockLine):
    document = models.ForeignKey(InventoryWriteOff, on_delete=models.CASCADE, related_name="lines")
