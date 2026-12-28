from collections.abc import Iterator
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.db.models import Count
from django.utils import timezone
from prometheus_client import REGISTRY, Counter, Gauge, Histogram
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily
from redis import Redis

REQUESTS = Counter("exotic_http_requests", "HTTP requests completed.", ["method", "route", "status"])
LATENCY = Histogram(
    "exotic_http_request_duration_seconds",
    "HTTP request duration in seconds.",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.7, 1, 2, 5, 10),
)
IN_PROGRESS = Gauge("exotic_http_requests_in_progress", "HTTP requests currently executing.")
WEBSOCKETS = Gauge("exotic_websocket_connections", "Open WebSocket connections in this process.")
WEBSOCKET_EVENTS = Counter("exotic_websocket_events", "WebSocket event outcomes.", ["outcome"])


def database_ready() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            return cursor.fetchone() == (1,)
    except Exception:
        return False


def redis_ready() -> bool:
    try:
        with Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1) as client:
            return bool(client.ping())
    except Exception:
        return False


class OperationalCollector:
    def describe(self) -> list:
        # Registration must not access databases during Django startup.
        return []

    def collect(self) -> Iterator:
        from apps.integrations.models import DomainEvent, WebhookAttempt, WebhookDelivery, WorkerHeartbeat

        dependencies = GaugeMetricFamily(
            "exotic_dependency_ready", "Dependency availability (1 ready).", labels=["dependency"]
        )
        db_ok = database_ready()
        dependencies.add_metric(["postgresql"], int(db_ok))
        dependencies.add_metric(["redis"], int(redis_ready()))
        yield dependencies
        collector_ok = GaugeMetricFamily(
            "exotic_operational_collection_success", "Operational database metrics available."
        )
        if not db_ok:
            collector_ok.add_metric([], 0)
            yield collector_ok
            return
        now = timezone.now()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()")
                connections = cursor.fetchone()[0]
            delivery_counts = {
                row["status"]: row["count"]
                for row in WebhookDelivery.objects.values("status").annotate(count=Count("id"))
            }
            oldest_delivery = (
                WebhookDelivery.objects.filter(status__in=["pending", "processing"])
                .order_by("created_at")
                .values_list("created_at", flat=True)
                .first()
            )
            events = DomainEvent.objects.filter(notified_at__isnull=True)
            oldest_event = events.order_by("created_at").values_list("created_at", flat=True).first()
            event_count = events.count()
            workers = WorkerHeartbeat.objects.filter(stopped_at__isnull=True)
            last_seen = workers.order_by("-last_seen_at").values_list("last_seen_at", flat=True).first()
            active_workers = workers.filter(last_seen_at__gte=now - timedelta(seconds=120)).count()
            attempts = WebhookAttempt.objects.filter(finished_at__isnull=False)
            succeeded = attempts.filter(error="").count()
            failed = attempts.exclude(error="").count()
        except Exception:
            collector_ok.add_metric([], 0)
            yield collector_ok
            return
        collector_ok.add_metric([], 1)
        yield collector_ok
        yield GaugeMetricFamily(
            "exotic_postgresql_connections", "Sessions connected to the database.", value=connections
        )
        counts = GaugeMetricFamily(
            "exotic_webhook_deliveries", "Durable deliveries by status.", labels=["status"]
        )
        for status in ("pending", "processing", "succeeded", "failed"):
            counts.add_metric([status], delivery_counts.get(status, 0))
        yield counts
        yield GaugeMetricFamily(
            "exotic_webhook_oldest_pending_seconds",
            "Age of oldest outstanding delivery.",
            value=max(0, (now - oldest_delivery).total_seconds()) if oldest_delivery else 0,
        )
        yield GaugeMetricFamily(
            "exotic_outbox_pending_events", "Events awaiting notification.", value=event_count
        )
        yield GaugeMetricFamily(
            "exotic_outbox_oldest_pending_seconds",
            "Age of oldest unnotified event.",
            value=max(0, (now - oldest_event).total_seconds()) if oldest_event else 0,
        )
        yield GaugeMetricFamily(
            "exotic_worker_active", "Workers with recent heartbeats.", value=active_workers
        )
        yield GaugeMetricFamily(
            "exotic_worker_heartbeat_age_seconds",
            "Age of most recent running worker heartbeat.",
            value=max(0, (now - last_seen).total_seconds()) if last_seen else 0,
        )
        outcomes = CounterMetricFamily(
            "exotic_webhook_attempts", "Completed webhook attempts.", labels=["outcome"]
        )
        outcomes.add_metric(["succeeded"], succeeded)
        outcomes.add_metric(["failed"], failed)
        yield outcomes


REGISTRY.register(OperationalCollector())
