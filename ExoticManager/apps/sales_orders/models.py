from django.db import models
from django.db.models import Q

from apps.common.document_models import CommercialDocument, CommercialLine


class SalesOrder(CommercialDocument):
    party = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.PROTECT)
    quote = models.ForeignKey(
        "sales_quotes.SalesQuote", null=True, blank=True, on_delete=models.PROTECT, related_name="orders"
    )
    expected_date = models.DateField(null=True, blank=True)

    class Meta(CommercialDocument.Meta):
        constraints = [
            *CommercialDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(status__in=["draft", "issued", "cancelled"]), name="sales_order_status"
            ),
        ]


class SalesOrderLine(CommercialLine):
    document = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="lines")
