import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction


class Command(BaseCommand):
    help = "Comprueba notas de crédito y débito, aplicaciones y devoluciones de saldos a favor."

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
                result = {
                    "business_id": str(key),
                    "name": name,
                    "credit_notes_checked": 0,
                    "debit_notes_checked": 0,
                    "applications_checked": 0,
                    "refunds_checked": 0,
                    "reconciled": True,
                }
                for resource, table in (
                    ("credit_notes", "credit_notes_creditnote"),
                    ("debit_notes", "debit_notes_debitnote"),
                ):
                    cursor.execute(
                        f"SELECT exotic_note_credit_check(%s,id) FROM {table} WHERE business_id=%s",
                        [table, key],
                    )
                    result[resource + "_checked"] = len(cursor.fetchall())
                    cursor.execute(
                        f"SELECT exotic_note_source_check(source_id) FROM {table} WHERE business_id=%s AND source_id IS NOT NULL",
                        [key],
                    )
                    cursor.fetchall()
                    cursor.execute(
                        f"SELECT exotic_note_application_check(%s,id),bank_account_id IS NOT NULL FROM {table}application WHERE business_id=%s",
                        [table + "application", key],
                    )
                    applications = cursor.fetchall()
                    result["applications_checked"] += len(applications)
                    result["refunds_checked"] += sum(bank for _, bank in applications)
                results.append(result)
        self.stdout.write(json.dumps({"businesses": results}, ensure_ascii=False))
