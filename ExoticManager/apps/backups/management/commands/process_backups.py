import time
from typing import Any

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.backups.services import process_one


class Command(BaseCommand):
    help = "Ejecuta el trabajador exclusivo de copias y recuperación de PostgreSQL."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--once", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        while True:
            close_old_connections()
            processed = process_one()
            if options["once"]:
                return
            if not processed:
                time.sleep(2)
