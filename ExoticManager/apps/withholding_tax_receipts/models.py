from django.db import models
from django.db.models import Q

from apps.specialized.models import SpecializedDocument


class WithholdingTaxReceipt(SpecializedDocument):
    customer = models.ForeignKey(
        "customers.Customer", on_delete=models.PROTECT, related_name="withholding_receipts"
    )
    currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT)
    receivable_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    recognized_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=24, decimal_places=8)

    class Meta(SpecializedDocument.Meta):
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(condition=Q(amount__gt=0), name="withholding_receipt_amount_positive"),
        ]
