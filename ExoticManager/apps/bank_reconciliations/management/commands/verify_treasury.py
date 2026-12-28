import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction


class Command(BaseCommand):
    help = "Comprueba transferencias entre cuentas y conciliaciones bancarias confirmadas."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID)

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        scope = options["business_id"]
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute(
                "SELECT id,name FROM businesses_business WHERE (%s::uuid IS NULL OR id=%s::uuid) ORDER BY name,id",
                [scope, scope],
            )
            companies = cursor.fetchall()
            if scope and not companies:
                raise CommandError("Empresa no encontrada.")
            results = []
            for key, name in companies:
                cursor.execute(
                    "SELECT exotic_transfer_source_check(source_id) FROM inter_account_transfers_interaccounttransfer WHERE business_id=%s AND source_id IS NOT NULL",
                    [key],
                )
                transfers = len(cursor.fetchall())
                cursor.execute(
                    "SELECT exotic_reconciliation_check(id),status FROM bank_reconciliations_bankreconciliation WHERE business_id=%s",
                    [key],
                )
                reconciliations = cursor.fetchall()
                results.append(
                    {
                        "business_id": str(key),
                        "name": name,
                        "transfers_checked": transfers,
                        "reconciliations_checked": len(reconciliations),
                        "confirmed_reconciliations": sum(status == "posted" for _, status in reconciliations),
                        "reconciled": True,
                    }
                )
        self.stdout.write(json.dumps({"businesses": results}, ensure_ascii=False))
