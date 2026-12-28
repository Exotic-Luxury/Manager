from django.db.models import F, OuterRef
from django.db.models.functions import Coalesce

from apps.common.document_selectors import aggregate_subquery
from apps.specialized.models import DimensionAllocation


def dimension_amount(kind: str, account_field: str, *, native: bool = False) -> Coalesce:
    """Balance of a dimension in the parent row's account, within its company."""
    rows = DimensionAllocation.objects.filter(
        business_id=OuterRef("business_id"),
        kind=kind,
        object_id=OuterRef("pk"),
        posting_line__business_id=OuterRef("business_id"),
        posting_line__account_id=OuterRef(account_field),
        posting_line__posting__is_finalized=True,
    )
    if native:
        rows = rows.filter(posting_line__currency_id=OuterRef("currency_id"))
    debit = "posting_line__debit" if native else "posting_line__debit_base"
    credit = "posting_line__credit" if native else "posting_line__credit_base"
    return aggregate_subquery(rows.annotate(net=F(debit) - F(credit)), "object_id", "net")
