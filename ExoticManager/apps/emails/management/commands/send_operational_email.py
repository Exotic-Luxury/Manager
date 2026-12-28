import time
from typing import Any

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.emails.operations import send_one


class Command(BaseCommand):
    help = "Envía correspondencia operativa persistida con el mailer configurado."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--once", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        while True:
            close_old_connections()
            processed = send_one()
            if options["once"]:
                return
            if not processed:
                time.sleep(2)
