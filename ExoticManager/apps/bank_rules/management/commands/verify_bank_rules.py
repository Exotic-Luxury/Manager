import json
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.bank_rules.models import BankRule, BankStatementRow
from apps.businesses.models import Business


class Command(BaseCommand):
    help = "Comprueba documentos derivados de extractos bancarios."

    def handle(self, *args: Any, **options: Any) -> None:
        results = []
        for business in Business.objects.all():
            rows = BankStatementRow.objects.filter(business=business).select_related("receipt", "payment")
            for row in rows:
                doc = row.receipt or row.payment
                if doc and (
                    doc.business_id != business.pk
                    or doc.bank_account_id != row.bank_account_id
                    or doc.document_date != row.document_date
                    or doc.reference != row.external_id
                    or doc.total != abs(row.amount)
                ):
                    raise CommandError(f"Movimiento bancario {row.pk} difiere del documento generado.")
            results.append(
                {
                    "business_id": str(business.pk),
                    "rules": BankRule.objects.filter(business=business).count(),
                    "statement_rows": len(rows),
                    "classified": sum(bool(row.rule_id) for row in rows),
                }
            )
        self.stdout.write(json.dumps({"businesses": results}))
