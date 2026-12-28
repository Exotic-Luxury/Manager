"""Read-only verification of the persisted general ledger."""

import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction


class Command(BaseCommand):
    help = "Comprueba saldos, movimientos finalizados y trazabilidad de las fuentes contables."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID)

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        business_id = options.get("business_id")
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute(
                """
                SELECT b.id, b.name, count(p.id), coalesce(sum(p.debit),0),
                       coalesce(sum(p.credit),0), count(p.id) FILTER (
                           WHERE NOT p.is_finalized OR p.line_count<2 OR p.debit<>p.credit OR p.debit<=0
                       )
                FROM businesses_business b
                LEFT JOIN (
                    SELECT h.id,h.business_id,h.is_finalized,count(l.id) line_count,
                           coalesce(sum(l.debit_base),0) debit, coalesce(sum(l.credit_base),0) credit
                    FROM ledger_posting h LEFT JOIN ledger_postingline l ON h.id=l.posting_id
                    GROUP BY h.id
                ) p ON b.id=p.business_id
                WHERE (%s::uuid IS NULL OR b.id=%s::uuid)
                GROUP BY b.id,b.name ORDER BY b.name,b.id
                """,
                [business_id, business_id],
            )
            rows = cursor.fetchall()
            if business_id and not rows:
                raise CommandError("Empresa no encontrada.")
            cursor.execute(
                "SELECT exotic_source_consistency(id) FROM ledger_accountingsource WHERE (%s::uuid IS NULL OR business_id=%s::uuid)",
                [business_id, business_id],
            )
            cursor.fetchall()
        result = [
            {
                "business_id": str(key),
                "name": name,
                "posting_count": count,
                "total_debit": str(debit),
                "total_credit": str(credit),
                "invalid_postings": invalid,
            }
            for key, name, count, debit, credit, invalid in rows
        ]
        self.stdout.write(json.dumps({"businesses": result}, ensure_ascii=False))
        if any(row["invalid_postings"] for row in result):
            raise CommandError("Se detectaron movimientos contables inválidos.")
