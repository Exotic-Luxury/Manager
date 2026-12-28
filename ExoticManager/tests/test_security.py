from datetime import timedelta
from uuid import uuid4

import pytest
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from apps.businesses.models import BusinessMembership, BusinessModule, MembershipModule, Role
from apps.businesses.services import create_business
from apps.customers.services import create_customer
from apps.integrations import webhooks
from apps.integrations.events import record_event
from apps.integrations.models import DomainEvent, WebhookDelivery, WebhookSubscription
from apps.users.authentication import ServiceTokenAuthentication
from apps.users.models import ServiceCredential, User
from config.urls import router

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def security():
    owner = User.objects.create_user("security_owner", password="security-test-password")
    business = create_business(actor=owner, name="Empresa autorizada")
    stranger = User.objects.create_user("security_outsider", password="security-test-password")
    other = create_business(actor=stranger, name="Empresa ajena")
    client = APIClient()
    client.force_login(owner)
    return owner, business, other, client


def root(business):
    return f"/api/v1/businesses/{business.pk}/"


def restricted_user(business, name, modules, role=Role.EDITOR):
    user = User.objects.create_user(name, password="security-test-password")
    membership = BusinessMembership.objects.create(business=business, user=user, role=role, all_modules=False)
    MembershipModule.objects.bulk_create(
        [MembershipModule(membership=membership, code=module, can_edit=True) for module in modules]
    )
    client = APIClient()
    client.force_login(user)
    return user, client


def create(client, business, path, data, expected=201):
    response = client.post(root(business) + path + "/", data, format="json")
    assert response.status_code == expected, (path, response.status_code, response.json())
    return response.json()


def test_rest_collection_permissions_include_metadata(security):
    _, business, other, client = security
    _, limited = restricted_user(business, "limited", ["summary"])
    anonymous = APIClient()
    failures = []
    for prefix, _, _ in router.registry:
        for actor, url, expected in (
            (anonymous, root(business) + prefix + "/", {401, 403}),
            (client, root(other) + prefix + "/", {404}),
            (limited, root(business) + prefix + "/", {403, 404}),
        ):
            for method in ("get", "options", "post"):
                response = (
                    getattr(actor, method)(url, {}, format="json")
                    if method == "post"
                    else getattr(actor, method)(url)
                )
                if response.status_code not in expected:
                    failures.append((method, prefix, response.status_code, sorted(expected)))
    assert not failures


def test_audit_does_not_reveal_private_support_or_hidden_links(security):
    _, business, _, client = security
    editor, limited = restricted_user(business, "limited_audit", ["audit", "support", "folders"])
    private = create(client, business, "support", {"title": "Privada", "description": "Solo propietario"})
    own = create(limited, business, "support", {"title": "Propia", "description": "Mi solicitud"})
    customer = create(client, business, "customers", {"name": "Cliente privado"})
    folder = create(client, business, "folders", {"name": "Carpeta"})
    link = create(
        client,
        business,
        "folders/memberships",
        {"folder_id": folder["id"], "resource": "customers", "object_id": customer["id"]},
    )
    assert limited.get(root(business) + f"support/{private['id']}/").status_code == 404
    assert limited.get(root(business) + f"folders/memberships/{link['id']}/").status_code == 404
    audit = limited.get(root(business) + "audit/").json()["results"]
    assert own["id"] in {r["object_id"] for r in audit}
    assert private["id"] not in {r["object_id"] for r in audit}
    assert link["id"] not in {r["object_id"] for r in audit}
    assert editor.pk


def test_integrations_obey_event_module_permissions(security):
    owner, business, _, client = security
    _, limited = restricted_user(
        business, "limited_integration", ["integrations", "customers"], role=Role.OWNER
    )
    customer = create_customer(business=business, actor=owner, data={"name": "Cliente permitido"})
    hidden = record_event(
        business=business,
        resource="sales_invoices",
        event_type="sales_invoice_created",
        aggregate_id=uuid4(),
        aggregate_version=1,
        data={"reference": "Factura privada"},
    )
    visible = DomainEvent.objects.get(aggregate_id=customer.pk, event_type="customer_created")
    payload = {
        "name": "Receptor de ensayo",
        "url": "http://127.0.0.1:8765/hook",
        "secret": "test-only-secret-" + "x" * 32,
        "event_types": ["sales_invoice_created"],
    }
    full_subscription = create(client, business, "integrations/webhook_subscriptions", payload)
    assert limited.get(root(business) + f"integrations/events/{visible.pk}/").status_code == 200
    assert limited.get(root(business) + f"integrations/events/{hidden.pk}/").status_code == 404
    assert (
        "sales_invoice_created"
        not in limited.get(root(business) + "integrations/catalog/").json()["event_types"]
    )
    assert (
        limited.get(
            root(business) + f"integrations/webhook_subscriptions/{full_subscription['id']}/"
        ).status_code
        == 404
    )
    assert limited.post(
        root(business) + "integrations/webhook_subscriptions/", payload, format="json"
    ).status_code in (400, 403)
    payload["event_types"] = ["customer_created"]
    allowed = create(limited, business, "integrations/webhook_subscriptions", payload)
    response = limited.patch(
        root(business) + f"integrations/webhook_subscriptions/{allowed['id']}/",
        {"event_types": ["sales_invoice_created"]},
        format="json",
        HTTP_IF_MATCH='"1"',
    )
    assert response.status_code in (400, 403)


def test_portal_grant_cannot_be_reassigned_or_used_when_disabled(security):
    _, business, _, client = security
    first = create(client, business, "customers", {"name": "Primer cliente"})
    second = create(client, business, "customers", {"name": "Segundo cliente"})
    portal = create(client, business, "customer_portals", {"customer_id": first["id"]})
    grant = create(
        client,
        business,
        "customer_portals/grants",
        {
            "portal_id": portal["id"],
            "label": "Acceso",
            "expires_at": (timezone.now() + timedelta(days=1)).isoformat(),
        },
    )
    external = APIClient(enforce_csrf_checks=True)
    external.get(f"/portal/{portal['id']}")
    endpoint = f"/api/v1/portal/{portal['id']}/"
    response = external.post(
        endpoint + "session/",
        {"token": grant["access_url"].split("#token=")[1]},
        format="json",
        HTTP_X_CSRFTOKEN=external.cookies["csrftoken"].value,
    )
    assert response.status_code == 200
    assert external.get(endpoint).json()["customer_name"] == "Primer cliente"
    update = client.patch(
        root(business) + f"customer_portals/{portal['id']}/",
        {"customer_id": second["id"]},
        format="json",
        HTTP_IF_MATCH='"1"',
    )
    assert update.status_code == 400
    BusinessModule.objects.filter(business=business, code="customer_portals").update(enabled=False)
    assert external.get(endpoint).status_code == 404


def test_restricted_owner_cannot_grant_portal_for_hidden_customer(security):
    _, business, _, client = security
    customer = create(client, business, "customers", {"name": "Cliente restringido"})
    _, limited = restricted_user(business, "limited_portal", ["customer_portals"], role=Role.OWNER)
    response = limited.post(
        root(business) + "customer_portals/", {"customer_id": customer["id"]}, format="json"
    )
    assert response.status_code in (403, 404)


@pytest.mark.parametrize(
    "change", ["inactive_business", "removed_event", "disabled_integration", "disabled_resource"]
)
def test_queued_webhook_is_rechecked_before_network_access(security, monkeypatch, change):
    owner, business, _, client = security
    sub = create(
        client,
        business,
        "integrations/webhook_subscriptions",
        {
            "name": "Receptor",
            "url": "http://127.0.0.1:8765/hook",
            "secret": "test-secret-" + "x" * 32,
            "event_types": ["customer_created"],
        },
    )
    create_customer(business=business, actor=owner, data={"name": "Pendiente"})
    if change == "inactive_business":
        business.is_active = False
        business.save(update_fields=["is_active"])
    elif change == "removed_event":
        WebhookSubscription.objects.filter(pk=sub["id"]).update(event_types=["customer_updated"])
    else:
        BusinessModule.objects.filter(
            business=business, code="integrations" if change == "disabled_integration" else "customers"
        ).update(enabled=False)
    accessed = []

    def fail_if_called(url):
        accessed.append(url)
        raise OSError("No se debe iniciar la entrega")

    monkeypatch.setattr(webhooks, "resolve_endpoint", fail_if_called)
    assert webhooks.deliver_one()
    delivery = WebhookDelivery.objects.get(subscription_id=sub["id"])
    assert not accessed
    assert delivery.status == "failed"


def test_revoked_service_credential_cannot_write_after_authentication(security):
    _, business, _, client = security
    result = create(
        client,
        business,
        "integrations/credentials",
        {"name": "Escritura", "scopes": [{"module": "customers", "can_write": True}]},
    )
    request = Request(APIRequestFactory().get("/", HTTP_AUTHORIZATION="Bearer " + result["token"]))
    actor, _ = ServiceTokenAuthentication().authenticate(request)
    ServiceCredential.objects.filter(pk=result["id"]).update(revoked_at=timezone.now())
    with pytest.raises((Http404, PermissionDenied, AuthenticationFailed)):
        create_customer(business=business, actor=actor, data={"name": "No autorizado tras revocación"})


def test_sensitive_responses_are_not_cacheable_and_schema_is_private(security):
    _, business, _, client = security
    assert APIClient().get("/api/schema.yaml").status_code in (401, 403)
    assert "no-store" in client.get(root(business) + "customers/")["Cache-Control"]
    credential = client.post(
        root(business) + "integrations/credentials/",
        {"name": "Lectura", "scopes": [{"module": "customers", "can_write": False}]},
        format="json",
    )
    assert credential.status_code == 201 and "no-store" in credential["Cache-Control"]


def test_direct_resource_endpoints_and_metadata_require_module(security):
    _, business, other, client = security
    _, limited = restricted_user(business, "direct_limited", ["summary"])
    missing = uuid4()
    paths = [
        "ledger/trial_balance/",
        "reports/dashboard/",
        "reports/balance_sheet/",
        "reports/options/accounts/",
        "currencies/catalog/",
        "taxes/calculate/",
        f"document_pdf/sales_invoices/{missing}/",
        f"document_presentations/sales_invoices/{missing}/",
        f"custom_fields/values/customers/{missing}/",
        f"custom_fields/document_values/sales_invoices/{missing}/",
        "integrations/catalog/",
        "integrations/settings/",
        "integrations/metrics/",
    ]
    for path in paths:
        for method in ("get", "options"):
            assert getattr(limited, method)(root(business) + path).status_code in (403, 404), path
            assert getattr(client, method)(root(other) + path).status_code == 404, path
            assert getattr(APIClient(), method)(root(business) + path).status_code in (401, 403), path


def test_viewer_and_bearer_permissions_and_object_isolation(security):
    _, business, other, client = security
    customer = create(client, business, "customers", {"name": "Autorizado"})
    other_owner = User.objects.get(username="security_outsider")
    foreign = create_customer(business=other, actor=other_owner, data={"name": "Ajeno"})
    _, viewer = restricted_user(business, "security_viewer", ["customers"], role=Role.VIEWER)
    target = root(business) + f"customers/{customer['id']}/"
    assert viewer.get(target).status_code == 200
    assert viewer.options(target).status_code == 200
    assert viewer.patch(target, {"name": "Bloqueado"}, format="json", HTTP_IF_MATCH='"1"').status_code == 403
    assert viewer.delete(target, HTTP_IF_MATCH='"1"').status_code == 403
    assert client.get(root(business) + f"customers/{foreign.pk}/").status_code == 404
    result = create(
        client,
        business,
        "integrations/credentials",
        {"name": "Lectura", "scopes": [{"module": "customers", "can_write": False}]},
    )
    bearer = APIClient()
    bearer.credentials(HTTP_AUTHORIZATION="Bearer " + result["token"])
    assert bearer.get(target).status_code == 200
    assert bearer.get(root(other) + "customers/").status_code == 404
    assert bearer.get(root(business) + "integrations/catalog/").status_code in (403, 404)
    assert bearer.patch(target, {"name": "Bloqueado"}, format="json", HTTP_IF_MATCH='"1"').status_code == 403
    _, limited = restricted_user(
        business, "security_scope_admin", ["integrations", "audit", "customers"], role=Role.OWNER
    )
    hidden = create(
        client,
        business,
        "integrations/credentials",
        {"name": "Facturas", "scopes": [{"module": "sales_invoices", "can_write": True}]},
    )
    url = root(business) + f"integrations/credentials/{hidden['id']}/"
    assert limited.get(url).status_code == 404
    assert limited.post(url + "rotate/", {}, format="json", HTTP_IF_MATCH='"1"').status_code == 404
    assert limited.post(url + "revoke/", {}, format="json", HTTP_IF_MATCH='"1"').status_code == 404
    audit = limited.get(root(business) + "audit/").json()["results"]
    assert hidden["id"] not in {row["object_id"] for row in audit}


def test_csrf_login_rate_limit_and_staff_admin(security, settings):
    from django.test import RequestFactory
    from redis import Redis

    from apps.users.rate_limit import login_keys

    owner, business, _, _ = security
    settings.AUTH_LOGIN_ACCOUNT_LIMIT = 2
    source = "192.0.2.240"
    # Each test run starts with fresh counters for this synthetic identity.
    keys = login_keys(RequestFactory().get("/", REMOTE_ADDR=source), owner.username)
    with Redis.from_url(settings.REDIS_URL) as redis:
        redis.delete(*keys)
    client = APIClient(enforce_csrf_checks=True)
    client.get("/api/v1/auth/session/")
    login = "/api/v1/auth/login/"
    assert (
        client.post(
            login, {"username": owner.username, "password": "bad"}, format="json", REMOTE_ADDR=source
        ).status_code
        == 403
    )
    csrf = client.cookies["csrftoken"].value
    for i in range(2):
        response = client.post(
            login,
            {"username": owner.username, "password": "bad"},
            format="json",
            REMOTE_ADDR=source,
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_X_FORWARDED_FOR=f"203.0.113.{i + 1}",
        )
        assert response.status_code in (401, 403)
    response = client.post(
        login,
        {"username": owner.username, "password": "security-test-password"},
        format="json",
        REMOTE_ADDR=source,
        HTTP_X_CSRFTOKEN=csrf,
        HTTP_X_FORWARDED_FOR="203.0.113.99",
    )
    assert response.status_code == 429 and int(response["Retry-After"]) > 0
    with Redis.from_url(settings.REDIS_URL) as redis:
        redis.delete(*keys)
    assert (
        client.post(
            login,
            {"username": owner.username, "password": "security-test-password"},
            format="json",
            REMOTE_ADDR=source,
            HTTP_X_CSRFTOKEN=csrf,
        ).status_code
        == 200
    )
    assert (
        client.post(
            root(business) + "customers/", {"name": "sin csrf"}, format="json", REMOTE_ADDR=source
        ).status_code
        == 403
    )
    owner.is_staff = True
    owner.save(update_fields=["is_staff"])
    assert client.get("/admin/").status_code == 302
    assert client.get("/api/schema.yaml").status_code in (401, 403)


def test_websocket_origin_and_private_support(security):
    import asyncio

    from channels.db import database_sync_to_async
    from channels.testing import WebsocketCommunicator

    from config.asgi import application

    _, business, _, owner_client = security
    _, limited = restricted_user(business, "security_socket", ["support"])
    cookie = f"sessionid={limited.cookies['sessionid'].value}".encode()
    path = f"/ws/businesses/{business.pk}/events/"

    async def scenario():
        cross_origin = WebsocketCommunicator(
            application, path, headers=[(b"cookie", cookie), (b"origin", b"http://localhost:9999")]
        )
        connected, _ = await cross_origin.connect()
        assert not connected
        await cross_origin.disconnect()
        socket = WebsocketCommunicator(
            application, path, headers=[(b"cookie", cookie), (b"origin", b"http://localhost")]
        )
        connected, _ = await socket.connect()
        assert connected
        try:
            await database_sync_to_async(create)(
                owner_client, business, "support", {"title": "Privado", "description": "No visible"}
            )
            assert await socket.receive_nothing(timeout=0.25)
            own = await database_sync_to_async(create)(
                limited, business, "support", {"title": "Propio", "description": "Visible"}
            )
            notice = await socket.receive_json_from(timeout=5)
            assert notice["aggregate_id"] == own["id"]
        finally:
            await socket.disconnect()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "169.254.169.254",
        "100.100.100.200",
        "::ffff:169.254.169.254",
        "64:ff9b::a9fe:a9fe",
        "2002:a9fe:a9fe::1",
        "fd00:ec2::254",
    ],
)
def test_webhook_dns_must_reject_nonpublic_and_transition_addresses(settings, monkeypatch, address):
    from rest_framework.exceptions import ValidationError

    settings.WEBHOOK_ALLOWED_HOSTS = ["receiver.example"]
    settings.WEBHOOK_ALLOWED_PRIVATE_HOSTS = []
    settings.WEBHOOK_ALLOW_HTTP = False
    monkeypatch.setattr(
        webhooks.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(0, 0, 0, "", ("8.8.8.8", 443)), (0, 0, 0, "", (address, 443))],
    )
    with pytest.raises(ValidationError):
        webhooks.resolve_endpoint("https://receiver.example/hook")


def test_strict_json_rejects_oversize_and_nonfinite(security, settings):
    _, business, _, client = security
    endpoint = root(business) + "customers/"
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 128
    oversized = client.post(endpoint, '{"name":"' + ("a" * 200) + '"}', content_type="application/json")
    assert oversized.status_code == 413
    nonfinite = client.post(endpoint, '{"name":1e999}', content_type="application/json")
    assert nonfinite.status_code == 400


def test_portal_issuer_revocation_closes_existing_session(security):
    owner, business, _, client = security
    customer = create(client, business, "customers", {"name": "Cliente"})
    portal = create(client, business, "customer_portals", {"customer_id": customer["id"]})
    grant = create(
        client,
        business,
        "customer_portals/grants",
        {
            "portal_id": portal["id"],
            "label": "Temporal",
            "expires_at": (timezone.now() + timedelta(days=1)).isoformat(),
        },
    )
    external = APIClient(enforce_csrf_checks=True)
    external.get(f"/portal/{portal['id']}")
    endpoint = f"/api/v1/portal/{portal['id']}/"
    token = grant["access_url"].split("#token=")[1]
    response = external.post(
        endpoint + "session/",
        {"token": token},
        format="json",
        HTTP_X_CSRFTOKEN=external.cookies["csrftoken"].value,
    )
    assert response.status_code == 200
    owner.is_active = False
    owner.save(update_fields=["is_active"])
    assert external.get(endpoint).status_code == 404


def test_service_credential_rate_is_scoped_and_has_retry_after(security, settings):
    _, business, _, client = security
    settings.SERVICE_API_READ_LIMIT = 2
    output = create(
        client,
        business,
        "integrations/credentials",
        {
            "name": "Limitada",
            "scopes": [{"module": "customers", "can_write": False}],
        },
    )
    bearer = APIClient()
    bearer.credentials(HTTP_AUTHORIZATION="Bearer " + output["token"])
    for _ in range(2):
        assert bearer.get(root(business) + "customers/").status_code == 200
    rejected = bearer.get(root(business) + "customers/")
    assert rejected.status_code == 429
    assert int(rejected["Retry-After"]) > 0
    assert client.get(root(business) + "customers/").status_code == 200


def test_admin_and_api_share_login_admission(security, settings):
    from django.test import RequestFactory
    from redis import Redis

    from apps.users.rate_limit import login_keys

    settings.AUTH_LOGIN_ACCOUNT_LIMIT = 1
    name = "admin_security_" + uuid4().hex
    admin = User.objects.create_superuser(name, password="security-test-password")
    source = "192.0.2.241"
    keys = login_keys(RequestFactory().get("/", REMOTE_ADDR=source), name)
    client = APIClient(enforce_csrf_checks=True)
    client.get("/admin/login/")
    csrf = client.cookies["csrftoken"].value
    response = client.post(
        "/admin/login/",
        {"username": admin.username, "password": "wrong", "csrfmiddlewaretoken": csrf},
        REMOTE_ADDR=source,
    )
    assert response.status_code == 200
    result = client.post(
        "/api/v1/auth/login/",
        {"username": admin.username, "password": "security-test-password"},
        format="json",
        REMOTE_ADDR=source,
        HTTP_X_CSRFTOKEN=csrf,
    )
    assert result.status_code == 429
    with Redis.from_url(settings.REDIS_URL) as redis:
        redis.delete(*keys)


def test_webhook_policy_change_during_dns_prevents_http(security, monkeypatch):
    owner, business, _, client = security
    subscription = create(
        client,
        business,
        "integrations/webhook_subscriptions",
        {
            "name": "Cambio concurrente",
            "url": "http://127.0.0.1:8765/hook",
            "secret": "test-secret-" + "x" * 32,
            "event_types": ["customer_created"],
        },
    )
    create_customer(business=business, actor=owner, data={"name": "En resolución"})
    resolve = webhooks.resolve_endpoint

    def revoke_after_resolution(url):
        result = resolve(url)
        WebhookSubscription.objects.filter(pk=subscription["id"]).update(is_active=False)
        return result

    opened = []
    monkeypatch.setattr(webhooks, "resolve_endpoint", revoke_after_resolution)
    monkeypatch.setattr(webhooks.httpx, "Client", lambda *args, **kwargs: opened.append(True))
    assert webhooks.deliver_one()
    assert not opened
    delivery = WebhookDelivery.objects.get(subscription_id=subscription["id"])
    assert delivery.status == "failed" and delivery.last_error == "delivery_not_authorized"
