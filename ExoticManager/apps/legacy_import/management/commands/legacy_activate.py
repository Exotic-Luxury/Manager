from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from apps.legacy_import.models import ImportRun
from apps.legacy_import.services import activate
from apps.users.models import User


class Command(BaseCommand):
    help = "Habilita escrituras tras conciliar el snapshot final y registrar la aprobación."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID, required=True)
        parser.add_argument("--actor", required=True)
        parser.add_argument("--approval-reference", required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            actor = User.objects.get(username=options["actor"], is_superuser=True, is_active=True)
            run = ImportRun.objects.get(business_id=options["business_id"])
            activate(run, actor, options["approval_reference"])
        except Exception as exc:
            raise CommandError(f"{type(exc).__name__}: {exc}") from exc
        self.stdout.write(
            self.style.SUCCESS("Empresa activada. Las entregas de webhooks conservan su pausa.")
        )
