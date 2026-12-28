from django.db import models
from django.db.models import Q

from apps.common.document_models import CommercialDocument, CommercialLine


class PurchaseQuote(CommercialDocument):
    party = models.ForeignKey("suppliers.Supplier", null=True, blank=True, on_delete=models.PROTECT)
    expected_date = models.DateField(null=True, blank=True)

    class Meta(CommercialDocument.Meta):
        constraints = [
            *CommercialDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(status__in=["draft", "issued", "cancelled"]), name="purchase_quote_status"
            ),
        ]


class PurchaseQuoteLine(CommercialLine):
    document = models.ForeignKey(PurchaseQuote, on_delete=models.CASCADE, related_name="lines")
