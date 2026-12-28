import asyncio
import hashlib
import hmac
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import uuid4

import pytest
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from rest_framework.test import APIClient

from apps.audit.models import AuditEntry
from apps.bank_and_cash_accounts.models import BankAccount
from apps.businesses.models import BusinessMembership, MembershipModule, Role
from apps.businesses.services import create_business
from apps.common.json_contract import validate_keys
from apps.currencies.models import BusinessCurrency
from apps.customers.models import Customer
from apps.customers.services import create_customer
from apps.integrations.models import DomainEvent, WebhookDelivery
from apps.integrations.webhooks import deliver_one
from apps.inventory_locations.models import InventoryLocation
from apps.ledger.models import Account, AccountGroup
from apps.search.selectors import IDENTIFIERS
from apps.suppliers.models import Supplier
from config.asgi import application

pytestmark = pytest.mark.django_db


@pytest.fixture
def tenant():
    user = get_user_model().objects.create_user(username="owner", password="exotic-pilot-123")
    business = create_business(actor=user, name="Empresa piloto")
    other_user = get_user_model().objects.create_user(username="other", password="exotic-pilot-123")
    other = create_business(actor=other_user, name="Otra empresa")
    client = APIClient()
    client.force_login(user)
    return user, business, other, client


def endpoint(business, resource):
    return f"/api/v1/businesses/{business.pk}/{resource}/"


def test_login_csrf_and_company_scope(tenant):
    user, business, other, _ = tenant
    client = APIClient(enforce_csrf_checks=True)
    response = client.get("/api/v1/auth/session/")
    assert response.json() == {"authenticated": False, "user": None}
    credentials = {"username": user.username, "password": "exotic-pilot-123"}
    assert client.post("/api/v1/auth/login/", credentials, format="json").status_code == 403
    response = client.post(
        "/api/v1/auth/login/", credentials, format="json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value
    )
    assert response.status_code == 200, response.content
    assert response.json()["user"]["username"] == user.username
    assert [row["id"] for row in client.get("/api/v1/businesses/").json()] == [str(business.pk)]
    assert client.get(endpoint(other, "customers")).status_code == 404
    assert (
        client.post(
            "/api/v1/businesses/",
            {"name": "Sin permiso"},
            format="json",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        ).status_code
        == 403
    )
    assert (
        client.post("/api/v1/auth/logout/", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value).status_code
        == 204
    )
    assert client.get("/api/v1/auth/session/").json()["authenticated"] is False


def test_crud_version_audit_atomicity(tenant):
    user, business, other, client = tenant
    url = endpoint(business, "customers")
    response = client.post(url, {"name": "Cliente", "code": "C-01"}, format="json")
    assert response.status_code == 201, response.content
    payload = response.json()
    validate_keys(payload)
    assert payload["version"] == 1 and response["ETag"] == '"1"'
    detail = url + payload["id"] + "/"
    assert client.patch(detail, {"name": "Nuevo"}, format="json").status_code == 428
    changed = client.patch(detail, {"name": "Nuevo"}, format="json", HTTP_IF_MATCH='"1"')
    assert changed.status_code == 200, changed.content
    assert changed.json()["version"] == 2
    assert client.patch(detail, {"name": "Otra"}, format="json", HTTP_IF_MATCH='"1"').status_code == 412
    assert client.get(detail).json()["name"] == "Nuevo"
    assert client.get(endpoint(other, "customers") + payload["id"] + "/").status_code == 404
    assert client.delete(detail, HTTP_IF_MATCH='"2"').status_code == 204
    assert AuditEntry.objects.filter(business=business).count() == 3
    assert list(DomainEvent.objects.filter(business=business).values_list("event_type", flat=True)) == [
        "customer_created",
        "customer_updated",
        "customer_deleted",
    ]
    with pytest.raises(RuntimeError), transaction.atomic():
        create_customer(business=business, actor=user, data={"name": "Rollback"})
        raise RuntimeError("rollback")
    assert not Customer.objects.filter(business=business, name="Rollback").exists()
    assert DomainEvent.objects.filter(business=business).count() == 3


@pytest.mark.parametrize(
    "invalid",
    [
        '{"name":"X","Code":"A"}',
        '{"name":"X","code":"A","code":"B"}',
        '{"name":"X","extra":{"camelCase":1}}',
        '{"name":"X","unknown_field":1}',
        '{"name":"X","is_active":NaN}',
    ],
)
def test_strict_json(tenant, invalid):
    _, business, _, client = tenant
    response = client.post(endpoint(business, "customers"), invalid, content_type="application/json")
    assert response.status_code == 400
    validate_keys(response.json())
    assert not Customer.objects.filter(business=business).exists()


STOCK_RESOURCES = {"goods_receipts", "delivery_notes", "inventory_transfers", "inventory_write_offs"}
UNIQUE_IDENTIFIERS = STOCK_RESOURCES | {"inventory_locations", "projects"}


def create_identifier(spec, business, value, label):
    defaults = {spec.field: value, spec.label: label}
    if spec.resource in STOCK_RESOURCES:
        location, _ = InventoryLocation.objects.get_or_create(business=business, code="FIXTURE-A",
                                                              defaults={"name": "Almacén A"})
        defaults.update(location=location, document_date="2026-12-19")
        if spec.resource == "inventory_transfers":
            defaults["destination"], _ = InventoryLocation.objects.get_or_create(
                business=business, code="FIXTURE-B", defaults={"name": "Almacén B"})
        elif spec.resource == "inventory_write_offs":
            group, _ = AccountGroup.objects.get_or_create(business=business, code="FIXTURE-EXP",
                defaults={"name": "Gastos", "kind": "expense"})
            defaults["expense_account"], _ = Account.objects.get_or_create(business=business, code="FIXTURE-BI",
                defaults={"name": "Bajas", "group": group})
        elif spec.resource == "goods_receipts":
            defaults["party"] = Supplier.objects.create(business=business, name="Proveedor")
        else:
            defaults["party"] = Customer.objects.create(business=business, name="Cliente")
    if spec.resource == "inventory_kits":
        group, _ = AccountGroup.objects.get_or_create(business=business, code="FIXTURE-KIT-INC", defaults={"name": "Ventas", "kind": "income"})
        defaults["sales_account"], _ = Account.objects.get_or_create(business=business, code="FIXTURE-KIT-REV", defaults={"name": "Ventas", "group": group})
    if spec.resource == "production_orders":
        defaults["location"], _ = InventoryLocation.objects.get_or_create(business=business, code="FIXTURE-A", defaults={"name": "Almacén A"})
        defaults["document_date"] = "2026-12-19"
    if spec.resource in {"inter_account_transfers", "bank_reconciliations"}:
        group, _ = AccountGroup.objects.get_or_create(business=business, code="FIXTURE-ASSET",
            defaults={"name": "Activo", "kind": "asset"})
        currency = BusinessCurrency.objects.get(business=business, currency_id=business.currency_code)
        banks = []
        for code in ("FIXTURE-BANK-A", "FIXTURE-BANK-B"):
            account, _ = Account.objects.get_or_create(business=business, code=code,
                defaults={"name": code, "group": group, "role": "bank_cash"})
            bank, _ = BankAccount.objects.get_or_create(business=business, code=code,
                defaults={"name": code, "account": account, "currency": currency})
            banks.append(bank)
        if spec.resource == "inter_account_transfers":
            defaults.update(from_bank=banks[0], to_bank=banks[1], document_date="2026-12-19",
                            sent_amount=1, received_amount=1)
        else:
            defaults.update(bank_account=banks[0], statement_date="2026-12-19", statement_balance=0)
    return spec.model._default_manager.create(business=business, **defaults)


@pytest.mark.parametrize("spec", IDENTIFIERS, ids=lambda spec: spec.resource)
def test_exact_field_per_module(tenant, spec):
    _, business, other, client = tenant
    for value in ("EX-10", "EX-100", "ex-10", " EX-10", "EX-10 "):
        create_identifier(spec, business, value, "Nombre")
    create_identifier(spec, other, "EX-10", "Ajeno")
    if spec.resource not in UNIQUE_IDENTIFIERS:
        create_identifier(spec, business, "EX-10", "Duplicado")
    response = client.get(endpoint(business, spec.resource), {spec.field: "EX-10", "page_size": 1})
    assert response.status_code == 200, response.content
    expected = 1 if spec.resource in UNIQUE_IDENTIFIERS else 2
    assert response.json()["count"] == expected
    assert response.json()["results"][0][spec.field] == "EX-10"
    if expected == 2:
        second = client.get(endpoint(business, spec.resource), {spec.field: "EX-10", "page_size": 1, "page": 2})
        assert second.json()["results"][0][spec.field] == "EX-10"
    assert client.get(endpoint(business, spec.resource), {spec.field.title(): "EX-10"}).status_code == 400


def test_global_exact_search_permissions_and_pagination(tenant):
    user, business, other, client = tenant
    for spec in IDENTIFIERS:
        for value in ("CODE-1", "CODE-10", "code-1"):
            create_identifier(spec, business, value, "Prueba")
        create_identifier(spec, other, "CODE-1", "Ajeno")
    url = endpoint(business, "search")
    response = client.get(url, {"q": "CODE-1"})
    assert response.status_code == 200, response.content
    payload = response.json()
    validate_keys(payload)
    assert payload["count"] == len(IDENTIFIERS)
    assert {row["resource"] for row in payload["results"]} == {spec.resource for spec in IDENTIFIERS}
    assert all(row["matched_value"] == "CODE-1" for row in payload["results"])
    assert client.get(url, {"reference": "CODE-1"}).json()["count"] == sum(spec.field == "reference" for spec in IDENTIFIERS)
    assert client.get(url, {"item_code": "CODE-1"}).json()["count"] == sum(spec.field == "item_code" for spec in IDENTIFIERS)
    assert client.get(url, {"code": "CODE-1"}).json()["count"] == sum(spec.field == "code" for spec in IDENTIFIERS)
    assert client.get(url, {"q": "CODE-1", "page_size": 2}).json()["count"] == len(IDENTIFIERS)
    assert client.get(url, {"q": "CODE", "page_size": 2}).json()["count"] == 0
    assert client.get(url, {"q": "CODE-1", "code": "CODE-1"}).status_code == 400
    assert client.get(url, {"Reference": "CODE-1"}).status_code == 400
    membership = BusinessMembership.objects.get(user=user, business=business)
    membership.all_modules = False
    membership.role = Role.VIEWER
    membership.save()
    MembershipModule.objects.create(membership=membership, code="customers")
    restricted = client.get(url, {"q": "CODE-1"}).json()
    assert restricted["count"] == 1
    assert restricted["results"][0]["resource"] == "customers"
    assert client.get(endpoint(business, "sales_orders")).status_code == 404
    assert (
        client.post(endpoint(business, "customers"), {"name": "Sin permiso"}, format="json").status_code
        == 403
    )


@pytest.mark.django_db(transaction=True)
def test_webhook_delivery_and_signature(tenant):
    _, business, _, client = tenant
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((dict(self.headers), data))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        secret = "fixture-secret-" + "x" * 32
        response = client.post(
            endpoint(business, "integrations/webhook_subscriptions"),
            {
                "name": "Receptor local prueba",
                "url": f"http://127.0.0.1:{server.server_port}/hook",
                "secret": secret,
                "event_types": ["customer_created"],
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        assert "secret" not in response.json()
        created = client.post(endpoint(business, "customers"), {"name": "Cliente webhook"}, format="json")
        assert created.status_code == 201
        assert WebhookDelivery.objects.count() == 1
        assert deliver_one()
        assert len(received) == 1
        headers, body = received[0]
        expected = hmac.new(
            secret.encode(), headers["X-Exotic-Timestamp"].encode() + b"." + body, hashlib.sha256
        ).hexdigest()
        assert headers["X-Exotic-Signature"] == "sha256=" + expected
        payload = json.loads(body)
        validate_keys(payload)
        assert payload["aggregate_id"] == created.json()["id"]
        assert WebhookDelivery.objects.get().status == "succeeded"
        assert not deliver_one()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.django_db(transaction=True)
def test_channels_session_permission_and_event(tenant):
    user, business, other, client = tenant
    cookie = f"sessionid={client.cookies['sessionid'].value}".encode()
    headers = [(b"cookie", cookie), (b"origin", b"http://localhost")]

    async def scenario():
        from channels.db import database_sync_to_async

        denied = WebsocketCommunicator(application, f"/ws/businesses/{other.pk}/events/", headers=headers)
        connected, _ = await denied.connect()
        assert not connected
        await denied.disconnect()
        socket = WebsocketCommunicator(application, f"/ws/businesses/{business.pk}/events/", headers=headers)
        connected, _ = await socket.connect()
        assert connected
        try:
            await socket.send_json_to({"type": "ping"})
            assert await socket.receive_json_from() == {"type": "pong"}
            customer = await database_sync_to_async(create_customer)(
                business=business, actor=user, data={"name": "Realtime"}
            )
            message = await socket.receive_json_from(timeout=5)
            validate_keys(message)
            assert message["event_type"] == "customer_created"
            assert message["aggregate_id"] == str(customer.pk)
        finally:
            await socket.disconnect()

    asyncio.run(scenario())


def test_admin_and_health(tenant):
    user, _, _, _ = tenant
    user.is_staff = user.is_superuser = True
    user.save()
    admin_client = Client()
    admin_client.force_login(user)
    assert admin_client.get("/admin/").status_code == 200
    assert admin_client.get("/health/").json()["database"] == "postgresql"
    assert admin_client.get("/api/schema.yaml").status_code == 200


def test_idempotent_create_returns_original_result(tenant):
    _, business, _, client = tenant
    url = endpoint(business, "customers")
    key = str(uuid4())
    data = {"name": "Repetible", "code": "I-1"}
    first = client.post(url, data, format="json", HTTP_IDEMPOTENCY_KEY=key)
    duplicate = client.post(url, data, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == duplicate.status_code == 201
    assert first.json() == duplicate.json()
    assert Customer.objects.filter(business=business).count() == 1
    assert DomainEvent.objects.filter(business=business).count() == 1
    assert (
        client.post(url, {**data, "name": "Otra"}, format="json", HTTP_IDEMPOTENCY_KEY=key).status_code == 409
    )


@pytest.mark.django_db(transaction=True)
def test_webhook_retry_and_no_rollback_delivery(tenant, monkeypatch):
    from django.utils import timezone

    from apps.integrations import webhooks
    from apps.integrations.models import WebhookAttempt, WebhookSubscription

    user, business, _, client = tenant
    subscription = WebhookSubscription.objects.create(
        business=business,
        name="Receptor",
        url="https://example.test/hook",
        secret=webhooks.encrypt_secret("fixture-secret-for-retry"),
        event_types=["customer_created"],
    )
    with pytest.raises(RuntimeError), transaction.atomic():
        create_customer(business=business, actor=user, data={"name": "No confirmar"})
        raise RuntimeError("rollback")
    assert not WebhookDelivery.objects.filter(subscription=subscription).exists()

    class Receiver:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            from contextlib import nullcontext
            from types import SimpleNamespace

            return nullcontext(SimpleNamespace(status_code=statuses.pop(0), headers={}))

    statuses = [503, 200]
    monkeypatch.setattr(
        webhooks.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr(webhooks.httpx, "Client", Receiver)
    assert (
        client.post(endpoint(business, "customers"), {"name": "Confirmado"}, format="json").status_code == 201
    )
    delivery = WebhookDelivery.objects.get(subscription=subscription)
    assert webhooks.deliver_one()
    delivery.refresh_from_db()
    assert delivery.status == "pending" and delivery.attempts == 1
    assert delivery.available_at > timezone.now()
    WebhookDelivery.objects.filter(pk=delivery.pk).update(available_at=timezone.now())
    assert webhooks.deliver_one()
    delivery.refresh_from_db()
    assert delivery.status == "succeeded" and delivery.attempts == 2
    assert list(
        WebhookAttempt.objects.filter(delivery=delivery)
        .order_by("attempt_number")
        .values_list("status_code", flat=True)
    ) == [503, 200]
