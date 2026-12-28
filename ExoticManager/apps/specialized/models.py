from decimal import Decimal

from django.db import models
from django.db.models import Q

from apps.common.document_models import DocumentStatus
from apps.common.models import ScopedRecord, VersionedRecord, tenant_key


class SpecializedDocument(VersionedRecord):
    reference = models.CharField(max_length=255, blank=True, db_index=True)
    document_date = models.DateField()
    description = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=12, choices=DocumentStatus.choices, default=DocumentStatus.DRAFT)
    source = models.OneToOneField(
        "ledger.AccountingSource", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)
    total_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(VersionedRecord.Meta):
        abstract = True
        ordering = ["-document_date", "reference", "id"]
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=Q(status="draft", source__isnull=True, posted_at__isnull=True)
                | Q(status__in=["posted", "reversed"], source__isnull=False, posted_at__isnull=False),
                name="%(app_label)s_%(class)s_status",
            ),
            models.CheckConstraint(condition=Q(total_base__gte=0), name="%(app_label)s_%(class)s_total"),
        ]


class SpecializedSource(ScopedRecord):
    source = models.OneToOneField(
        "ledger.AccountingSource", on_delete=models.PROTECT, related_name="specialized"
    )
    resource = models.CharField(max_length=40)
    document_id = models.UUIDField()

    class Meta(ScopedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "resource", "document_id"], name="specialized_document_source_unique"
            ),
        ]


class ExpectedPostingLine(ScopedRecord):
    operation = models.ForeignKey(SpecializedSource, on_delete=models.PROTECT, related_name="expected_lines")
    source_line_id = models.UUIDField()
    position = models.PositiveIntegerField()
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT)
    currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT)
    debit = models.DecimalField(max_digits=24, decimal_places=8)
    credit = models.DecimalField(max_digits=24, decimal_places=8)
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)
    dimension_kind = models.CharField(max_length=32, blank=True)
    dimension_id = models.UUIDField(null=True, blank=True)

    class Meta(ScopedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["operation", "source_line_id"], name="specialized_expected_line_source"
            ),
            models.UniqueConstraint(
                fields=["operation", "position"], name="specialized_expected_line_position"
            ),
            models.CheckConstraint(
                condition=Q(debit__gt=0, credit=0) | Q(credit__gt=0, debit=0),
                name="specialized_expected_line_side",
            ),
        ]


class DimensionKind(models.TextChoices):
    FIXED_ASSET = "fixed_asset", "Activo fijo"
    INTANGIBLE_ASSET = "intangible_asset", "Activo intangible"
    INVESTMENT = "investment", "Inversión"
    EMPLOYEE = "employee", "Empleado"
    CAPITAL_ACCOUNT = "capital_account", "Cuenta de capital"
    SPECIAL_ACCOUNT = "special_account", "Cuenta especial"
    EXPENSE_CLAIM_PAYER = "expense_claim_payer", "Acreedor de gastos"


class DimensionAllocation(ScopedRecord):
    posting_line = models.ForeignKey(
        "ledger.PostingLine", on_delete=models.PROTECT, related_name="specialized_dimensions"
    )
    kind = models.CharField(max_length=32, choices=DimensionKind.choices)
    object_id = models.UUIDField()

    class Meta(ScopedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["posting_line", "kind"], name="one_specialized_dimension_per_kind"
            ),
        ]
        indexes = [
            models.Index(fields=["business", "kind", "object_id"], name="specialized_dimension_lookup")
        ]
