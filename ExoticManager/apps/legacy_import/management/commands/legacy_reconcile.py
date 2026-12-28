import json
from datetime import date
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from apps.legacy_import.models import ImportRun
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.services import cutoffs
from apps.reports.selectors import read_snapshot


class Command(BaseCommand):
    help = "Reconciliación de solo lectura contra los movimientos históricos extraídos de Manager."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID, required=True)
        parser.add_argument("--as-of", type=date.fromisoformat)

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            with read_snapshot():
                run = ImportRun.objects.get(business_id=options["business_id"])
                dates = [options["as_of"]] if options["as_of"] else cutoffs(run)
                results = [reconcile(run, cutoff) for cutoff in dates]
        except Exception as exc:
            raise CommandError(f"{type(exc).__name__}: {exc}") from exc
        matches = all(row["matches"] for row in results)
        self.stdout.write(
            json.dumps({"run_id": str(run.pk), "matches": matches, "periods": results}, ensure_ascii=False)
        )
        if not matches:
            raise CommandError("Conciliación con diferencias.")
