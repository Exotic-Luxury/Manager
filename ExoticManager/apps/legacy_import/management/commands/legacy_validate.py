import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.legacy_import.dataset import read_snapshot
from apps.legacy_import.services import coverage


class Command(BaseCommand):
    help = "Verifica formato, hashes, inventario y cobertura de un snapshot de ManagerServer."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--source", type=Path, required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            snapshot = read_snapshot(options["source"])
            issues = coverage(snapshot)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            json.dumps(
                {
                    "source_business_id": snapshot.data["source_business_id"],
                    "objects": len(snapshot.records),
                    "issues": issues,
                    "valid": not issues,
                },
                ensure_ascii=False,
            )
        )
        if issues:
            raise CommandError("Se detectaron objetos fuera de la cobertura migratoria.")
