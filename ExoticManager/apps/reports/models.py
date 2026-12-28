from django.conf import settings
from django.db import models

from apps.common.models import VersionedRecord, tenant_key


class ReportKind(models.TextChoices):
    TRIAL_BALANCE = "trial_balance", "Balance de comprobación"
    BALANCE_SHEET = "balance_sheet", "Balance general"
    PROFIT_AND_LOSS = "profit_and_loss", "Estado de resultados"
    GENERAL_LEDGER = "general_ledger", "Libro mayor por cuenta"
    PORTFOLIO = "portfolio", "Cartera"
    BANK_BALANCES = "bank_balances", "Saldos de bancos y caja"


class SavedReport(VersionedRecord):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=128)
    report = models.CharField(max_length=32, choices=ReportKind.choices)
    filters = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "owner", "name"], name="saved_report_owner_name"),
        ]

    def __str__(self) -> str:
        return self.name
