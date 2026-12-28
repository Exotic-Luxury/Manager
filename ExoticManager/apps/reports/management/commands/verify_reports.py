"""Reconcile report read models with the persisted ledger in one read-only snapshot."""

import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Max, Sum
from django.utils import timezone

from apps.bank_and_cash_accounts.models import BankAccount
from apps.businesses.models import Business
from apps.ledger.models import Posting, PostingLine
from apps.reports import selectors

ZERO = Decimal(0)


class Command(BaseCommand):
    help = "Concilia balances, resultados, mayor, cartera y bancos con las partidas contabilizadas."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID)
        parser.add_argument("--date-from", type=date.fromisoformat)
        parser.add_argument("--date-to", type=date.fromisoformat)

    def handle(self, *args: Any, **options: Any) -> None:
        reports = []
        with selectors.read_snapshot():
            companies = Business.objects.all()
            if options.get("business_id"):
                companies = companies.filter(pk=options["business_id"])
                if not companies.exists():
                    raise CommandError("Empresa no encontrada.")
            for business in companies:
                latest = Posting.objects.filter(business=business, is_finalized=True).aggregate(
                    latest=Max("effective_date")
                )["latest"]
                end = options.get("date_to") or max(timezone.localdate(), latest or date.min)
                start = options.get("date_from")
                if start and start > end:
                    raise CommandError("Rango de fechas inválido.")
                period = selectors.Period(start, end)
                cumulative = selectors.Period(None, end)
                trial = selectors.trial_balance(business, period)
                sheet = selectors.balance_sheet(business, cumulative, None)
                profit = selectors.profit_and_loss(business, period, None)
                total_profit = selectors.profit_and_loss(business, cumulative, None)
                bank = selectors.bank_balances(business, period)
                resources = {"sales_invoices", "purchase_invoices", "payments", "receipts", "ledger"}
                ar = selectors.portfolio(business, "receivable", end, visible_resources=resources)
                ap = selectors.portfolio(business, "payable", end, visible_resources=resources)
                totals = (
                    PostingLine.objects.filter(
                        business=business, posting__is_finalized=True, posting__effective_date__lte=end
                    )
                    .values("account_id")
                    .annotate(debit=Sum("debit_base"), credit=Sum("credit_base"))
                )
                direct = {row["account_id"]: row["debit"] - row["credit"] for row in totals}
                bad_accounts = [
                    row["account_code"]
                    for row in trial["accounts"]
                    if Decimal(row["balance"]) != direct.get(row["account_id"], ZERO)
                ]
                bank_accounts = BankAccount.objects.filter(business=business).values_list(
                    "account_id", flat=True
                )
                expected_bank = sum((direct.get(key, ZERO) for key in bank_accounts), ZERO)
                prior_result = ZERO
                if start and start > date.min:
                    prior = selectors.profit_and_loss(
                        business, selectors.Period(None, start - timedelta(days=1)), None
                    )
                    prior_result = Decimal(prior["totals"]["net_income"])
                consistent = (
                    trial["balanced"]
                    and sheet["balanced"]
                    and not bad_accounts
                    and ar["reconciled"]
                    and ap["reconciled"]
                    and Decimal(sheet["totals"]["accumulated_result"])
                    == Decimal(total_profit["totals"]["net_income"])
                    and prior_result + Decimal(profit["totals"]["net_income"])
                    == Decimal(total_profit["totals"]["net_income"])
                    and Decimal(bank["closing_base"]) == expected_bank
                )
                if not consistent:
                    raise CommandError(
                        f"Los informes de la empresa {business.pk} no concilian; cuentas discrepantes: {bad_accounts}."
                    )
                reports.append(
                    {
                        "business_id": str(business.pk),
                        "name": business.name,
                        "date_from": start.isoformat() if start else None,
                        "date_to": end.isoformat(),
                        "currency_code": business.currency_code,
                        "trial_debit": trial["total_debit"],
                        "trial_credit": trial["total_credit"],
                        "balance_sheet": sheet["totals"],
                        "profit_and_loss": profit["totals"],
                        "receivable_net_base": ar["net_base"],
                        "payable_net_base": ap["net_base"],
                        "receivable_other_control_base": ar["other_control_base"],
                        "payable_other_control_base": ap["other_control_base"],
                        "cash_base": bank["closing_base"],
                        "accounts_checked": len(trial["accounts"]),
                        "reconciled": True,
                    }
                )
        self.stdout.write(json.dumps({"businesses": reports}, ensure_ascii=False))
