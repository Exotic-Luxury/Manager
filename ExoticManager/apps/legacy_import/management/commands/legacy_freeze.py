from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from apps.legacy_import.models import ImportRun
from apps.legacy_import.services import freeze
from apps.users.models import User


class Command(BaseCommand):
    help = "Congela las escrituras de una empresa migrada, pausa webhooks y conserva datos."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID, required=True)
        parser.add_argument("--actor", required=True)
        parser.add_argument("--reason", required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            actor = User.objects.get(username=options["actor"], is_superuser=True, is_active=True)
            run = ImportRun.objects.get(business_id=options["business_id"])
            freeze(run, actor, options["reason"])
        except Exception as exc:
            raise CommandError(f"{type(exc).__name__}: {exc}") from exc
        self.stdout.write(self.style.SUCCESS("Empresa congelada; se conservan documentos y evidencia."))
