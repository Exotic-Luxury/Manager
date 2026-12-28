from decimal import Decimal

from django.db import models
from django.db.models import Q

from apps.specialized.models import SpecializedDocument


class BillableTimeEntry(SpecializedDocument):
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT)
    currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT)
    hours = models.PositiveIntegerField(default=0)
    minutes = models.PositiveSmallIntegerField(default=0)
    hourly_rate = models.DecimalField(max_digits=24, decimal_places=8)
    amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    accrued_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    income_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)

    class Meta(SpecializedDocument.Meta):
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(hours__gte=0, minutes__lte=59, hourly_rate__gt=0, amount__gte=0)
                & (Q(hours__gt=0) | Q(minutes__gt=0)),
                name="billable_time_duration_rate",
            ),
        ]


class SettlementMode(models.TextChoices):
    INVOICE = "invoice", "Facturado"
    WRITE_OFF = "write_off", "Dado de baja"


class BillableTimeSettlement(SpecializedDocument):
    entry = models.ForeignKey(BillableTimeEntry, on_delete=models.PROTECT, related_name="settlements")
    mode = models.CharField(max_length=12, choices=SettlementMode.choices)
    invoice = models.ForeignKey(
        "sales_invoices.SalesInvoice",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="billable_time_settlements",
    )

    class Meta(SpecializedDocument.Meta):
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.UniqueConstraint(
                fields=["entry"], condition=Q(status="posted"), name="billable_time_single_settlement"
            ),
            models.CheckConstraint(
                condition=Q(mode="invoice", invoice__isnull=False)
                | Q(mode="write_off", invoice__isnull=True),
                name="billable_time_settlement_shape",
            ),
        ]
