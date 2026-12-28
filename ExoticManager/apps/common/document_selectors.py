from decimal import Decimal

from django.db.models import DecimalField, Exists, F, OuterRef, Q, QuerySet, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.common.document_models import DocumentStatus
from apps.common.document_services import DocumentSpec

ZERO = Decimal(0)


def aggregate_subquery(queryset: QuerySet, group: str, field: str) -> Coalesce:
    """Sum a related monetary field without grouping or joining the outer document queryset."""
    return Coalesce(
        Subquery(queryset.order_by().values(group).annotate(value=Sum(field)).values("value")[:1]),
        Value(ZERO),
        output_field=DecimalField(max_digits=38, decimal_places=8),
    )


def order_lines(spec: DocumentSpec) -> QuerySet:
    from apps.delivery_notes.models import DeliveryNoteLine
    from apps.goods_receipts.models import GoodsReceiptLine

    line_model = DeliveryNoteLine if spec.resource == "sales_orders" else GoodsReceiptLine
    fulfilled = line_model.objects.filter(order_line_id=OuterRef("pk"),
                                          document__status=DocumentStatus.POSTED).order_by().values(
        "order_line_id").annotate(total=Sum("quantity")).values("total")
    return spec.line_model._default_manager.order_by("position").annotate(
        _fulfilled_qty=Coalesce(Subquery(fulfilled), ZERO),
        _billed_qty=Sum("invoice_lines__quantity", filter=Q(invoice_lines__document__status=DocumentStatus.POSTED),
                        default=ZERO)
    )


def outstanding_orders(queryset: QuerySet, spec: DocumentSpec) -> QuerySet:
    pending = order_lines(spec).filter(document_id=OuterRef("pk"), _billed_qty__lt=F("quantity"))
    return queryset.filter(status=DocumentStatus.ISSUED).filter(Exists(pending))


def unconverted_quotes(queryset: QuerySet) -> QuerySet:
    return queryset.filter(status=DocumentStatus.ISSUED, document_date__lte=timezone.localdate()).filter(
        Q(expected_date__isnull=True) | Q(expected_date__gte=timezone.localdate())
    ).exclude(orders__status__in=[DocumentStatus.DRAFT, DocumentStatus.ISSUED]).exclude(
        invoices__status__in=[DocumentStatus.DRAFT, DocumentStatus.POSTED]
    )
