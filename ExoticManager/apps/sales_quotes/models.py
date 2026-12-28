from django.db import models
from django.db.models import Q

from apps.common.document_models import CommercialDocument, CommercialLine


class SalesQuote(CommercialDocument):
    party = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.PROTECT)
    expected_date = models.DateField(null=True, blank=True)

    class Meta(CommercialDocument.Meta):
        constraints = [
            *CommercialDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(status__in=["draft", "issued", "cancelled"]), name="sales_quote_status"
            ),
        ]


class SalesQuoteLine(CommercialLine):
    document = models.ForeignKey(SalesQuote, on_delete=models.CASCADE, related_name="lines")
