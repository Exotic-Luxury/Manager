import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import random
import socket
import ssl
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.integrations.event_types import PUBLIC_EVENT_RESOURCES
from apps.integrations.events import event_payload, notify_event, record_event
from apps.integrations.models import (
    DeliveryStatus,
    DomainEvent,
    WebhookAttempt,
    WebhookDelivery,
    WebhookSettings,
)

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
LEASE_SECONDS = 90


def cipher() -> MultiFernet:
    legacy = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
    keys = [Fernet(value.encode()) for value in settings.WEBHOOK_ENCRYPTION_KEYS]
    return MultiFernet([*keys, Fernet(legacy)])


def encrypt_secret(secret: str) -> str:
    return cipher().encrypt(secret.encode()).decode()


def validate_endpoint(url: str) -> None:
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise ValidationError("Destino de webhook inválido.") from exc
    allowed = {host.lower() for host in settings.WEBHOOK_ALLOWED_HOSTS}
    private_allowed = {host.lower() for host in settings.WEBHOOK_ALLOWED_PRIVATE_HOSTS}
    local_http = settings.WEBHOOK_ALLOW_HTTP and hostname in private_allowed
    if (
        (parsed.scheme != "https" and not (parsed.scheme == "http" and local_http))
        or hostname not in allowed
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or (port not in settings.WEBHOOK_ALLOWED_PORTS and not local_http)
        or not 1 <= port <= 65535
    ):
        raise ValidationError("El destino y puerto del webhook deben pertenecer a la lista autorizada.")


def resolve_endpoint(url: str) -> tuple[httpx.URL, str, str]:
    """Validate all resolved addresses and connect to one pinned IP with the original TLS SNI."""
    validate_endpoint(url)
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL as exc:
        raise ValidationError("Destino de webhook inválido.") from exc
    parsed = urlsplit(url)
    parsed_port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    target_port = target.port if target.port is not None else (443 if target.scheme == "https" else 80)
    if target.host != parsed.hostname or target.scheme != parsed.scheme or target_port != parsed_port:
        raise ValidationError("El destino del webhook no tiene una interpretación inequívoca.")
    host = target.host
    port = target.port if target.port is not None else (443 if target.scheme == "https" else 80)
    private_allowed = host.lower() in {value.lower() for value in settings.WEBHOOK_ALLOWED_PRIVATE_HOSTS}
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = []
    for record in records:
        ip = ipaddress.ip_address(record[4][0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        blocked = (
            ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
            or str(ip) in {"fd00:ec2::254", "100.100.100.200"}
            or (ip.is_loopback and not (private_allowed and settings.WEBHOOK_ALLOW_HTTP))
            or (isinstance(ip, ipaddress.IPv6Address) and (
                ip.sixtofour is not None or ip.teredo is not None
                or ip in ipaddress.ip_network("64:ff9b::/96") or ip in ipaddress.ip_network("64:ff9b:1::/48")
            ))
        )
        if blocked or (not ip.is_global and not private_allowed):
            raise ValidationError("El destino de webhook resuelve a una dirección de red no autorizada.")
        addresses.append(str(ip))
    if not addresses:
        raise OSError("DNS resolution returned no address")
    authority = target.netloc.decode()
    return target.copy_with(host=addresses[0]), authority, host


def delivery_event(delivery: WebhookDelivery) -> None:
    record_event(
        business=delivery.event.business,
        resource="integrations",
        event_type="webhook_delivery_updated",
        aggregate_id=delivery.pk,
        aggregate_version=delivery.version,
        data={
            "id": str(delivery.pk),
            "subscription_id": str(delivery.subscription_id),
            "status": delivery.status,
            "attempts": delivery.attempts,
        },
    )


def complete_attempt(attempt: WebhookAttempt, now: datetime, status_code: int | None, error: str) -> None:
    attempt.finished_at = now
    attempt.duration_ms = max(0, int((now - attempt.created_at).total_seconds() * 1000))
    attempt.status_code = status_code
    attempt.error = error
    attempt.save(update_fields=["finished_at", "duration_ms", "status_code", "error", "updated_at"])


def finish_terminal(delivery: WebhookDelivery, now: datetime, error: str) -> None:
    delivery.status = DeliveryStatus.FAILED if error else DeliveryStatus.SUCCEEDED
    delivery.completed_at = now
    delivery.last_error = error
    delivery.lease_token = None
    delivery.lease_until = None
    delivery.version += 1
    delivery.save()
    delivery_event(delivery)


@transaction.atomic
def claim_delivery() -> tuple[UUID, UUID] | None:
    now = timezone.now()
    suspended = WebhookSettings.objects.filter(
        business_id=OuterRef("event__business_id"), delivery_paused=True
    )
    while True:
        delivery = (
            WebhookDelivery.objects.select_for_update(skip_locked=True, of=("self",))
            .filter(
                Q(status=DeliveryStatus.PENDING, available_at__lte=now)
                | Q(status=DeliveryStatus.PROCESSING, lease_until__lte=now)
            )
            .filter(~Exists(suspended))
            .order_by("available_at", "id")
            .first()
        )
        if delivery is None:
            return None
        if delivery.status == DeliveryStatus.PROCESSING:
            previous = WebhookAttempt.objects.filter(
                delivery=delivery, lease_token=delivery.lease_token, finished_at__isnull=True
            ).first()
            if previous is None:
                # Processing claims made by the previous application version were counted on completion.
                delivery.attempts += 1
                delivery.cycle_attempts += 1
                previous = WebhookAttempt.objects.create(
                    delivery=delivery, attempt_number=delivery.attempts, lease_token=delivery.lease_token
                )
            complete_attempt(previous, now, None, "lease_expired")
            if delivery.cycle_attempts >= MAX_ATTEMPTS:
                finish_terminal(delivery, now, "lease_expired")
                continue
        if delivery.cycle_attempts >= MAX_ATTEMPTS:
            finish_terminal(delivery, now, delivery.last_error or "attempt_limit")
            continue
        token = uuid4()
        delivery.attempts += 1
        delivery.cycle_attempts += 1
        delivery.status = DeliveryStatus.PROCESSING
        delivery.completed_at = None
        delivery.lease_token = token
        delivery.lease_until = now + timedelta(seconds=LEASE_SECONDS)
        delivery.version += 1
        delivery.save()
        WebhookAttempt.objects.create(delivery=delivery, attempt_number=delivery.attempts, lease_token=token)
        return delivery.pk, token


def retry_delay(attempt: int, retry_after: float | None) -> float:
    base = min(300.0, 2.0 ** min(attempt, 10))
    delay = base + random.uniform(0, base / 4)
    return max(delay, min(retry_after, 3600)) if retry_after is not None else delay


@transaction.atomic
def finish_delivery(
    delivery_id: UUID,
    token: UUID,
    status_code: int | None,
    error: str,
    *,
    retryable: bool = True,
    retry_after: float | None = None,
) -> None:
    now = timezone.now()
    delivery = (
        WebhookDelivery.objects.select_for_update()
        .filter(pk=delivery_id, lease_token=token, status=DeliveryStatus.PROCESSING, lease_until__gt=now)
        .first()
    )
    if delivery is None:
        return
    attempt = WebhookAttempt.objects.get(delivery=delivery, lease_token=token, finished_at__isnull=True)
    complete_attempt(attempt, now, status_code, error)
    if not error or not retryable or delivery.cycle_attempts >= MAX_ATTEMPTS:
        finish_terminal(delivery, now, error)
    else:
        delivery.status = DeliveryStatus.PENDING
        delivery.available_at = now + timedelta(seconds=retry_delay(delivery.cycle_attempts, retry_after))
        delivery.last_error = error
        delivery.lease_token = None
        delivery.lease_until = None
        delivery.version += 1
        delivery.save()
        delivery_event(delivery)
    logger.info(
        "Resultado de entrega webhook",
        extra={
            "delivery_id": str(delivery_id),
            "attempt": attempt.attempt_number,
            "delivery_status": delivery.status,
            "status_code": status_code,
            "error_code": error,
            "duration_ms": attempt.duration_ms,
        },
    )


def parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return max(0.0, float(int(value)))
    except ValueError:
        try:
            timestamp = parsedate_to_datetime(value)
            if timestamp.tzinfo is None:
                return None
            return max(0.0, (timestamp - timezone.now()).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None


def delivery_authorized(delivery: WebhookDelivery) -> bool:
    subscription, event = delivery.subscription, delivery.event
    business = event.business
    return (
        subscription.is_active and subscription.business_id == event.business_id
        and business.is_active and business.migration_status == "active"
        and event.event_type in subscription.event_types
        and PUBLIC_EVENT_RESOURCES.get(event.event_type) == event.resource
        and business.modules.filter(code="integrations", enabled=True).exists()
        and business.modules.filter(code=event.resource, enabled=True).exists()
    )


@transaction.atomic
def release_delivery(delivery_id: UUID, token: UUID, reason: str) -> None:
    now = timezone.now()
    delivery = WebhookDelivery.objects.select_for_update().filter(
        pk=delivery_id, status=DeliveryStatus.PROCESSING, lease_token=token,
    ).first()
    if delivery is None:
        return
    attempt = WebhookAttempt.objects.get(delivery=delivery, lease_token=token, finished_at__isnull=True)
    complete_attempt(attempt, now, None, reason)
    delivery.status = DeliveryStatus.PENDING
    delivery.cycle_attempts -= 1
    delivery.available_at = now
    delivery.lease_token = None
    delivery.lease_until = None
    delivery.version += 1
    delivery.save()
    delivery_event(delivery)


def deliver_one() -> bool:
    claimed = claim_delivery()
    if claimed is None:
        return False
    delivery_id, token = claimed
    delivery = WebhookDelivery.objects.select_related("event__business", "subscription").get(pk=delivery_id)
    if not delivery_authorized(delivery):
        finish_delivery(delivery_id, token, None, "delivery_not_authorized", retryable=False)
        return True
    if WebhookSettings.objects.filter(business_id=delivery.event.business_id, delivery_paused=True).exists():
        release_delivery(delivery_id, token, "delivery_paused")
        return True
    status_code = None
    error = ""
    retryable = True
    retry_after = None
    try:
        subscription = delivery.subscription
        endpoint, authority, host = resolve_endpoint(subscription.url)
        # DNS can take time. Re-read the lease and policy before opening a
        # connection so a configuration change during resolution is honored.
        current = WebhookDelivery.objects.select_related("event__business", "subscription").filter(
            pk=delivery_id, status=DeliveryStatus.PROCESSING, lease_token=token,
        ).first()
        if current is None:
            return True
        if not delivery_authorized(current):
            finish_delivery(delivery_id, token, None, "delivery_not_authorized", retryable=False)
            return True
        if WebhookSettings.objects.filter(business_id=current.event.business_id, delivery_paused=True).exists():
            release_delivery(delivery_id, token, "delivery_paused")
            return True
        if current.subscription.version != subscription.version:
            release_delivery(delivery_id, token, "configuration_changed")
            return True
        body = json.dumps(event_payload(delivery.event), ensure_ascii=False, separators=(",", ":")).encode()
        timestamp = str(int(timezone.now().timestamp()))
        secret = cipher().decrypt(subscription.secret.encode())
        signature = hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "Host": authority,
            "X-Exotic-Event-Id": str(delivery.event_id),
            "X-Exotic-Delivery-Id": str(delivery.pk),
            "X-Exotic-Timestamp": timestamp,
            "X-Exotic-Signature": f"sha256={signature}",
        }
        verify: ssl.SSLContext | bool = True
        if settings.WEBHOOK_CA_BUNDLE:
            context = ssl.create_default_context()
            context.load_verify_locations(cafile=settings.WEBHOOK_CA_BUNDLE)
            verify = context
        with httpx.Client(
            timeout=httpx.Timeout(10.0, connect=5.0), follow_redirects=False, trust_env=False, verify=verify
        ) as client:
            with client.stream(
                "POST", endpoint, content=body, headers=headers, extensions={"sni_hostname": host}
            ) as response:
                status_code = response.status_code
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
        if not 200 <= status_code < 300:
            error = f"HTTP {status_code}"
            retryable = status_code in (408, 425, 429) or 500 <= status_code < 600
    except ValidationError:
        error = "endpoint_not_allowed"
        retryable = False
    except Exception as exc:
        error = type(exc).__name__
    finish_delivery(delivery_id, token, status_code, error, retryable=retryable, retry_after=retry_after)
    return True


def dispatch_pending() -> bool:
    pending = list(DomainEvent.objects.filter(notified_at__isnull=True).values_list("id", flat=True)[:25])
    for event_id in pending:
        notify_event(event_id)
    return deliver_one()
