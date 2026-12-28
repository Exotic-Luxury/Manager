from django.db import models
from django.db.models import Q

from apps.common.document_models import CommercialDocument, CommercialLine


class PurchaseOrder(CommercialDocument):
    party = models.ForeignKey("suppliers.Supplier", null=True, blank=True, on_delete=models.PROTECT)
    quote = models.ForeignKey(
        "purchase_quotes.PurchaseQuote", null=True, blank=True, on_delete=models.PROTECT, related_name="orders"
    )
    expected_date = models.DateField(null=True, blank=True)

    class Meta(CommercialDocument.Meta):
        constraints = [
            *CommercialDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(status__in=["draft", "issued", "cancelled"]), name="purchase_order_status"
            ),
        ]


class PurchaseOrderLine(CommercialLine):
    document = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
