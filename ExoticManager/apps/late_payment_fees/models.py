from django.db import models
from django.db.models import Q

from apps.specialized.models import SpecializedDocument


class LatePaymentFee(SpecializedDocument):
    invoice = models.ForeignKey(
        "sales_invoices.SalesInvoice", on_delete=models.PROTECT, related_name="late_payment_fees"
    )
    income_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=24, decimal_places=8)

    class Meta(SpecializedDocument.Meta):
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(condition=Q(amount__gt=0), name="late_fee_amount_positive"),
        ]
