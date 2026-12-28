import asyncio
import hashlib
import hmac
import json
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from channels.testing import WebsocketCommunicator
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient
from test_documents import cash, commercial, get, invoice, post_cash, request
from test_documents import trade as trade
from test_finance import finance as finance

from apps.audit.models import AuditEntry
from apps.businesses.models import BusinessMembership, MembershipModule, Role
from apps.common.json_contract import validate_keys
from apps.customers.services import create_customer
from apps.integrations import webhooks
from apps.integrations.models import (
    DomainEvent,
    WebhookAttempt,
    WebhookDelivery,
    WebhookSubscription,
    WorkerHeartbeat,
)
from apps.users.models import ServiceCredential
from config.asgi import application

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def receiver():
    messages = []
    statuses: list[int] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            messages.append((dict(self.headers), body))
            code = statuses.pop(0) if statuses else 200
            self.send_response(code)
            if code == 429:
                self.send_header("Retry-After", "15")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {
            "url": f"http://127.0.0.1:{server.server_port}/hook",
            "messages": messages,
            "statuses": statuses,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def subscription(f, receiver, types, secret="phase-four-secret-" + "a" * 32):
    return request(
        f,
        "integrations/webhook_subscriptions",
        {"name": "Receptor", "url": receiver["url"], "event_types": types, "secret": secret},
    )


def signature(headers, body, secret):
    expected = hmac.new(
        secret.encode(), headers["X-Exotic-Timestamp"].encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    assert headers["X-Exotic-Signature"] == "sha256=" + expected
    payload = json.loads(body)
    validate_keys(payload)
    assert headers["X-Exotic-Event-Id"] == payload["event_id"]
    return payload


def test_signed_delivery_six_families_and_balance_events(trade, receiver):
    f = trade
    types = [
        "customer_created",
        "purchase_order_status_changed",
        "purchase_invoice_posted",
        "sales_invoice_posted",
        "payment_posted",
        "receipt_posted",
        "purchase_invoice_balance_changed",
        "sales_invoice_balance_changed",
    ]
    secret = "phase-four-secret-" + "a" * 32
    sub = subscription(f, receiver, types, secret)
    assert "secret" not in sub
    request(f, "customers", {"name": "Cliente integración"})
    order = request(f, "purchase_orders", commercial(f, quantity="2"))
    order = request(f, f"purchase_orders/{order['id']}/issue", {}, expected=200, version=order["version"])
    data = commercial(f, purchase_order_id=order["id"])
    data["lines"][0]["purchase_order_line_id"] = order["lines"][0]["id"]
    draft = request(f, "purchase_invoices", data)
    purchase = request(f, f"purchase_invoices/{draft['id']}/post", {}, expected=200, version=draft["version"])
    sale = invoice(f, sale=True)
    post_cash(f, cash(f, invoice_doc=purchase, amount="60"))
    post_cash(f, cash(f, sale=True, invoice_doc=sale, amount="119"), sale=True)
    deliveries = WebhookDelivery.objects.filter(subscription_id=sub["id"]).count()
    assert deliveries >= len(types)
    while webhooks.deliver_one():
        pass
    payloads = [signature(headers, body, secret) for headers, body in receiver["messages"]]
    assert set(types) == set(payload["event_type"] for payload in payloads)
    assert len(payloads) == deliveries == len({payload["event_id"] for payload in payloads})
    assert not WebhookDelivery.objects.exclude(status="succeeded").exists()
    posted = next(payload for payload in payloads if payload["event_type"] == "purchase_invoice_posted")
    assert posted["data"]["total_amount"] == "119.00000000" and posted["data"]["currency_code"] == "COP"
    assert get(f, "integrations/metrics")["succeeded"] == deliveries
    listed = get(f, "integrations/deliveries")
    assert listed["count"] == deliveries
    detail = get(f, f"integrations/deliveries/{listed['results'][0]['id']}")
    assert detail["history"][0]["status_code"] == 200


def test_webhook_retry_permanent_failure_lease_recovery_and_secret_rotation(finance, receiver):
    f = finance
    secret = "phase-four-secret-" + "a" * 32
    new_secret = "phase-four-secret-" + "b" * 32
    sub = subscription(f, receiver, ["customer_created"], secret)
    request(f, "customers", {"name": "Cliente reintentos"})
    delivery = WebhookDelivery.objects.get(subscription_id=sub["id"])
    receiver["statuses"].extend([503, 429, 400])
    assert webhooks.deliver_one()
    delivery.refresh_from_db()
    assert delivery.attempts == 1 and delivery.status == "pending" and delivery.available_at > timezone.now()
    WebhookDelivery.objects.filter(pk=delivery.pk).update(available_at=timezone.now())
    assert webhooks.deliver_one()
    delivery.refresh_from_db()
    assert delivery.attempts == 2 and delivery.status == "pending"
    assert (delivery.available_at - timezone.now()).total_seconds() > 13
    WebhookDelivery.objects.filter(pk=delivery.pk).update(available_at=timezone.now())
    assert webhooks.deliver_one()
    delivery.refresh_from_db()
    assert delivery.status == "failed" and delivery.attempts == 3
    assert not webhooks.deliver_one()
    rotated = request(
        f,
        f"integrations/webhook_subscriptions/{sub['id']}/rotate_secret",
        {"secret": new_secret},
        expected=200,
        version=sub["version"],
    )
    assert "secret" not in rotated
    assert WebhookSubscription.objects.get(pk=sub["id"]).secret != new_secret
    request(f, f"integrations/deliveries/{delivery.pk}/retry", {}, expected=200, version=delivery.version)
    claim = webhooks.claim_delivery()
    assert claim and claim[0] == delivery.pk
    WebhookDelivery.objects.filter(pk=delivery.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
    new_claim = webhooks.claim_delivery()
    assert new_claim and new_claim[0] == delivery.pk and new_claim[1] != claim[1]
    webhooks.finish_delivery(delivery.pk, claim[1], 200, "")
    delivery.refresh_from_db()
    assert delivery.status == "processing" and delivery.attempts == 5
    assert WebhookAttempt.objects.get(delivery=delivery, attempt_number=4).error == "lease_expired"
    # Release second abandoned claim and let the real HTTP delivery recover it.
    WebhookDelivery.objects.filter(pk=delivery.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
    assert webhooks.deliver_one()
    delivery.refresh_from_db()
    assert delivery.status == "succeeded" and delivery.attempts == 6 and delivery.cycle_attempts == 3
    payloads = [
        signature(headers, body, secret if i < 3 else new_secret)
        for i, (headers, body) in enumerate(receiver["messages"])
    ]
    assert len({payload["event_id"] for payload in payloads}) == 1
    assert len({headers["X-Exotic-Delivery-Id"] for headers, _ in receiver["messages"]}) == 1
    assert list(delivery.history.values_list("attempt_number", flat=True)) == list(range(1, 7))


def test_webhook_maintenance_scope_and_ssrf(finance, receiver, settings, monkeypatch):
    f = finance
    sub = subscription(f, receiver, ["customer_created"])
    request(f, "customers", {"name": "Pendiente"})
    setting = get(f, "integrations/settings")
    request(
        f,
        "integrations/settings",
        {"delivery_paused": True},
        method="patch",
        expected=200,
        version=setting["version"],
    )
    request(f, "customers", {"name": "Importación"})
    assert WebhookDelivery.objects.filter(subscription_id=sub["id"]).count() == 1
    assert not webhooks.deliver_one()
    assert DomainEvent.objects.filter(event_type="customer_created", business=f["business"]).count() == 2
    setting = get(f, "integrations/settings")
    request(
        f,
        "integrations/settings",
        {"delivery_paused": False},
        method="patch",
        expected=200,
        version=setting["version"],
    )
    assert webhooks.deliver_one() and len(receiver["messages"]) == 1
    other = WebhookSubscription.objects.create(
        business=f["other"], name="Otra", url=receiver["url"], secret="fake", event_types=[]
    )
    event = DomainEvent.objects.filter(business=f["business"], event_type="customer_created").first()
    assert event is not None
    with pytest.raises(IntegrityError), transaction.atomic():
        WebhookDelivery.objects.create(event=event, subscription=other, available_at=timezone.now())
    settings.WEBHOOK_ALLOWED_HOSTS = ["allowed.test"]
    settings.WEBHOOK_ALLOWED_PRIVATE_HOSTS = []
    settings.WEBHOOK_ALLOW_HTTP = False
    settings.WEBHOOK_ALLOWED_PORTS = [443]
    from rest_framework.exceptions import ValidationError

    with pytest.raises(ValidationError):
        webhooks.validate_endpoint("https://allowed.test:8443/hook")
    with pytest.raises(ValidationError):
        webhooks.validate_endpoint("https://allowed.test@evil.test/hook")
    monkeypatch.setattr(
        webhooks.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("169.254.169.254", 443))]
    )
    with pytest.raises(ValidationError):
        webhooks.resolve_endpoint("https://allowed.test/hook")
    monkeypatch.setattr(
        webhooks.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    target, authority, sni = webhooks.resolve_endpoint("https://allowed.test/path")
    assert target.host == "8.8.8.8" and authority == sni == "allowed.test" and target.path == "/path"


def test_service_credentials_scope_rotation_revocation_and_audit(finance):
    f = finance
    created = request(
        f,
        "integrations/credentials",
        {"name": "Servicio lectura", "scopes": [{"module": "customers", "can_write": False}]},
    )
    token = created["token"]
    credential = ServiceCredential.objects.get(pk=created["id"])
    assert token not in credential.secret_digest and len(credential.secret_digest) == 64
    assert "secret_digest" not in get(f, "integrations/credentials")["results"][0]
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION="Bearer " + token)
    root = f"/api/v1/businesses/{f['business'].pk}/"
    assert api.get(root + "customers/").status_code == 200
    assert api.post(root + "customers/", {"name": "No permiso"}, format="json").status_code == 403
    assert api.get(root + "reports/balance_sheet/").status_code == 404
    assert api.get(f"/api/v1/businesses/{f['other'].pk}/customers/").status_code == 404
    assert api.get(root + "integrations/credentials/").status_code == 404
    write = request(
        f,
        "integrations/credentials",
        {"name": "Servicio escritura", "scopes": [{"module": "customers", "can_write": True}]},
    )
    api.credentials(HTTP_AUTHORIZATION="Bearer " + write["token"])
    response = api.post(root + "customers/", {"name": "Creado por token"}, format="json")
    assert response.status_code == 201, response.content
    assert (
        AuditEntry.objects.get(object_id=response.json()["id"]).service_credential_id
        == ServiceCredential.objects.get(pk=write["id"]).pk
    )
    rotated = request(
        f, f"integrations/credentials/{write['id']}/rotate", {}, expected=200, version=write["version"]
    )
    assert api.get(root + "customers/").status_code == 401
    api.credentials(HTTP_AUTHORIZATION="Bearer " + rotated["token"])
    assert api.get(root + "customers/").status_code == 200
    request(f, f"integrations/credentials/{write['id']}/revoke", {}, expected=200, version=rotated["version"])
    assert api.get(root + "customers/").status_code == 401
    assert not AuditEntry.objects.filter(after__has_key="secret_digest").exists()


def test_realtime_report_invalidation_permission_changes_and_session_revocation(finance):
    f = finance
    viewer = f["user"]
    membership = BusinessMembership.objects.get(business=f["business"], user=viewer)
    membership.role = Role.VIEWER
    membership.all_modules = False
    membership.save()
    MembershipModule.objects.create(membership=membership, code="reports")
    # The owner for the write is a separate authorized actor.
    from django.contrib.auth import get_user_model

    owner = get_user_model().objects.create_user(username="writer4", password="test-pass")
    BusinessMembership.objects.create(business=f["business"], user=owner, role=Role.OWNER)
    session_key = f["client"].cookies["sessionid"].value
    headers = [(b"cookie", f"sessionid={session_key}".encode()), (b"origin", b"http://localhost")]

    async def scenario():
        from channels.db import database_sync_to_async

        ws = WebsocketCommunicator(application, f"/ws/businesses/{f['business'].pk}/events/", headers=headers)
        connected, _ = await ws.connect()
        assert connected
        try:
            await database_sync_to_async(create_customer)(
                business=f["business"], actor=owner, data={"name": "Actualiza informe"}
            )
            notice = await ws.receive_json_from(timeout=5)
            assert notice["resource"] == "reports" and "aggregate_id" not in notice
            await database_sync_to_async(MembershipModule.objects.create)(
                membership=membership, code="customers"
            )
            await ws.send_json_to({"type": "ping"})
            assert await ws.receive_json_from() == {"type": "permissions_changed"}
            assert await ws.receive_json_from() == {"type": "pong"}
            await database_sync_to_async(create_customer)(
                business=f["business"], actor=owner, data={"name": "Actualiza cliente"}
            )
            messages = [await ws.receive_json_from(timeout=5), await ws.receive_json_from(timeout=5)]
            assert {m["resource"] for m in messages} == {"customers", "reports"}
            await database_sync_to_async(Session.objects.filter(session_key=session_key).delete)()
            await ws.send_json_to({"type": "ping"})
            closed = await ws.receive_output(timeout=5)
            assert closed["type"] == "websocket.close" and closed["code"] == 4403
        finally:
            await ws.disconnect()

    asyncio.run(scenario())


def test_observability_health_metrics_and_worker(finance, settings, monkeypatch):
    f = finance
    client = f["client"]
    response = client.get("/health/ready/", HTTP_X_REQUEST_ID="correlation-test")
    assert response.status_code == 200 and response["X-Request-ID"] == "correlation-test"
    assert response.json()["redis"] == "ok"
    assert client.get("/metrics/").status_code == 403
    settings.OBSERVABILITY_METRICS_TOKEN = "fixture-observability-token"
    response = client.get("/metrics/", HTTP_AUTHORIZATION="Bearer fixture-observability-token")
    assert response.status_code == 200
    metrics = response.content.decode()
    for label in (
        "exotic_http_requests_total",
        "exotic_http_request_duration_seconds_bucket",
        "exotic_dependency_ready",
        "exotic_postgresql_connections",
        "exotic_outbox_pending_events",
        "exotic_webhook_deliveries",
        "exotic_worker_active",
    ):
        assert label in metrics
    monkeypatch.setattr("apps.observability.views.redis_ready", lambda: False)
    assert client.get("/health/ready/").status_code == 503 and client.get("/health/live/").status_code == 200
    call_command("dispatch_events", once=True)
    worker = WorkerHeartbeat.objects.get()
    assert worker.stopped_at is not None and worker.last_error == ""
