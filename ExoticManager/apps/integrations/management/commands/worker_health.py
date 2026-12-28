import socket
from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.integrations.models import WorkerHeartbeat


class Command(BaseCommand):
    help = "Comprueba que el worker de esta instancia publica su heartbeat."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--max-age", type=int, default=120)

    def handle(self, *args: Any, **options: Any) -> None:
        cutoff = timezone.now() - timedelta(seconds=options["max_age"])
        if not WorkerHeartbeat.objects.filter(
            instance_name=socket.gethostname()[:128], stopped_at__isnull=True, last_seen_at__gte=cutoff
        ).exists():
            raise CommandError("El worker no tiene un heartbeat reciente.")
        self.stdout.write("ok")
