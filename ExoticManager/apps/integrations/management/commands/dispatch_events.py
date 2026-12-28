import logging
import signal
import socket
from time import monotonic, sleep
from typing import Any

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from apps.integrations.models import WorkerHeartbeat
from apps.integrations.webhooks import dispatch_pending
from apps.recurring_transactions.services import process_due

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Entrega eventos y webhooks pendientes."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--once", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        worker = None
        last_heartbeat = 0.0
        processed = 0
        last_error = ""
        delay = 1
        stopping = False

        def stop(signum, frame):
            nonlocal stopping
            stopping = True

        previous_signal = signal.signal(signal.SIGTERM, stop)
        try:
            while not stopping:
                try:
                    close_old_connections()
                    if worker is None:
                        worker = WorkerHeartbeat.objects.create(instance_name=socket.gethostname()[:128])
                    if monotonic() - last_heartbeat >= 5 or last_error:
                        WorkerHeartbeat.objects.filter(pk=worker.pk).update(
                            last_seen_at=timezone.now(), processed=processed, last_error=last_error
                        )
                        last_heartbeat = monotonic()
                    delivered = dispatch_pending()
                    generated = process_due()
                    worked = delivered or generated
                    if worked:
                        processed += 1
                    if last_error:
                        last_error = ""
                        last_heartbeat = 0
                    delay = 1
                    if options["once"] and not worked:
                        return
                    if not worked:
                        sleep(1)
                except Exception as exc:
                    last_error = type(exc).__name__
                    logger.warning(
                        "Error recuperable en el worker",
                        extra={"worker_id": str(worker.pk) if worker else None, "error_code": last_error},
                    )
                    if options["once"]:
                        raise
                    sleep(delay)
                    delay = min(30, delay * 2)
        except KeyboardInterrupt:
            return
        finally:
            signal.signal(signal.SIGTERM, previous_signal)
            if worker:
                try:
                    close_old_connections()
                    WorkerHeartbeat.objects.filter(pk=worker.pk).update(
                        last_seen_at=timezone.now(),
                        processed=processed,
                        last_error=last_error,
                        stopped_at=timezone.now(),
                    )
                except Exception:
                    logger.warning(
                        "No se pudo registrar la detención del worker", extra={"worker_id": str(worker.pk)}
                    )
