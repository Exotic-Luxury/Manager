from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedRecord, tenant_key
from apps.ledger.models import positive_side


class JournalStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    POSTED = "posted", "Contabilizado"
    REVERSED = "reversed", "Revertido"


class JournalEntry(VersionedRecord):
    entry_date = models.DateField()
    description = models.CharField(max_length=255, blank=True)
    reference = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=12, choices=JournalStatus.choices, default=JournalStatus.DRAFT)
    source = models.OneToOneField("ledger.AccountingSource", null=True, blank=True, on_delete=models.PROTECT)
    posted_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-entry_date", "-created_at", "id"]
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=(
                    Q(status="draft", source__isnull=True, posted_at__isnull=True, reference="")
                    | (
                        Q(status__in=["posted", "reversed"], source__isnull=False, posted_at__isnull=False)
                        & ~Q(reference="")
                    )
                ),
                name="journal_status_metadata",
            ),
        ]


class JournalEntryLine(ScopedRecord):
    journal_entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT)
    currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT)
    debit = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    credit = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)
    description = models.CharField(max_length=255, blank=True)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["journal_entry", "position"], name="journal_line_position"),
            models.CheckConstraint(condition=positive_side("debit", "credit"), name="journal_line_one_side"),
            models.CheckConstraint(condition=Q(position__gte=1), name="journal_line_position_positive"),
        ]
