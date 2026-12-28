import json
from pathlib import Path
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.legacy_import.dataset import read_snapshot
from apps.legacy_import.services import load_snapshot
from apps.users.models import User


class Command(BaseCommand):
    help = "Carga histórica con checkpoints; --dry-run prueba y revierte toda la simulación."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--source", type=Path, required=True)
        parser.add_argument("--business-id", type=UUID, required=True)
        parser.add_argument("--actor", required=True, help="Nombre de un superusuario activo para auditoría")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            actor = User.objects.get(username=options["actor"], is_superuser=True, is_active=True)
            snapshot = read_snapshot(options["source"])
            if options["dry_run"]:
                with transaction.atomic():
                    run = load_snapshot(snapshot, options["business_id"], actor)
                    transaction.set_rollback(True)
            else:
                run = load_snapshot(snapshot, options["business_id"], actor)
        except Exception as exc:
            raise CommandError(f"{type(exc).__name__}: {exc}") from exc
        self.stdout.write(
            json.dumps(
                {
                    "run_id": str(run.pk),
                    "business_id": str(run.business_id),
                    "dry_run": options["dry_run"],
                    "status": run.status,
                    "reconciliation": run.reconciliation,
                },
                ensure_ascii=False,
            )
        )
