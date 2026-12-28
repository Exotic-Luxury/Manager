from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.models import VersionedNamedRecord, tenant_key
from apps.ledger.models import AccountKind


class NonInventoryItem(VersionedNamedRecord):
    code = models.CharField(max_length=255, blank=True)
    unit_name = models.CharField(max_length=32, blank=True)
    sales_price = models.DecimalField(max_digits=24, decimal_places=10, default=Decimal(0))
    purchase_price = models.DecimalField(max_digits=24, decimal_places=10, default=Decimal(0))
    sales_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    purchase_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=Q(sales_price__gte=0, purchase_price__gte=0), name="noninventory_prices"
            ),
        ]
        indexes = [models.Index(fields=["business", "code"], name="noninventory_business_code_idx"),
            models.Index(fields=["business", "name", "id"], name="noninventory_business_name_idx"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.sales_account is not None and self.sales_account.group.kind != AccountKind.INCOME:
            raise ValidationError({"sales_account": "Seleccione una cuenta de ingresos."})
        if self.purchase_account is not None and self.purchase_account.group.kind not in (
            AccountKind.EXPENSE,
            AccountKind.ASSET,
        ):
            raise ValidationError({"purchase_account": "Seleccione una cuenta de gasto o activo."})
