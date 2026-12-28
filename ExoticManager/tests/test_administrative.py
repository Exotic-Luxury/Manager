from datetime import date, timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient
from test_documents import commercial, get, request, trade  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.customer_portals.models import PortalAccessGrant
from apps.folders.models import FolderMembership
from apps.recurring_transactions.models import RecurringSchedule
from apps.recurring_transactions.services import generate_one, next_occurrence

pytestmark = pytest.mark.django_db(transaction=True)


def test_folders_support_extensions_and_portal(trade):  # noqa: F811
    f = trade
    invoice = request(f, "sales_invoices", commercial(f, sale=True, price="100", tax=False))
    invoice = request(f, f"sales_invoices/{invoice['id']}/post", {}, version=invoice["version"], expected=200)
    folder = request(f, "folders", {"name": "Contratos"})
    membership = request(
        f,
        "folders/memberships",
        {"folder_id": folder["id"], "resource": "sales_invoices", "object_id": invoice["id"]},
    )
    assert membership["object_id"] == invoice["id"]
    assert (
        f["client"]
        .get(f"/api/v1/businesses/{f['business'].pk}/folders/memberships/", {"folder_id": folder["id"]})
        .json()["count"]
        == 1
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        FolderMembership.objects.create(
            business=f["business"], folder_id=folder["id"], resource="sales_invoices", object_id=f["other"].pk
        )
    support = request(
        f, "support", {"title": "Consulta", "description": "Validar un movimiento", "priority": "normal"}
    )
    support = request(
        f,
        "support/" + support["id"] + "/message",
        {"body": "Revisado"},
        version=support["version"],
        expected=200,
    )
    support = request(
        f,
        "support/" + support["id"] + "/resolve",
        {"status": "resolved", "resolution": "Conciliado"},
        version=support["version"],
        expected=200,
    )
    assert support["status"] == "resolved" and support["messages"][0]["body"] == "Revisado"
    extension = request(
        f,
        "extensions",
        {"code": "APP", "name": "Consulta", "url": "https://example.com/internal", "is_active": True},
    )
    request(
        f, "extensions/configurations", {"extension_id": extension["id"], "manifest": {"show_balance": True}}
    )
    request(
        f,
        "extensions",
        {"code": "INVALID", "name": "Inválida", "url": "http://example.com", "is_active": True},
        expected=400,
    )
    portal = request(f, "customer_portals", {"customer_id": f["customer"]["id"]})
    grant = request(
        f,
        "customer_portals/grants",
        {
            "portal_id": portal["id"],
            "label": "Ensayo",
            "expires_at": (timezone.now() + timedelta(days=1)).isoformat(),
        },
    )
    token = grant["access_url"].split("#token=")[1]
    assert token not in PortalAccessGrant.objects.get(pk=grant["id"]).token_digest
    external = APIClient(enforce_csrf_checks=True)
    base = f"/api/v1/portal/{portal['id']}/"
    assert external.get(base).status_code == 404
    external.get(f"/portal/{portal['id']}")
    csrf = external.cookies["csrftoken"].value
    assert (
        external.post(base + "session/", {"token": token}, format="json", HTTP_X_CSRFTOKEN=csrf).status_code
        == 200
    )
    documents = external.get(base).json()["documents"]
    assert len(documents) == 1 and documents[0]["id"] == invoice["id"]
    assert external.get(base + "documents/sales_invoices/" + invoice["id"] + "/").status_code == 200
    assert external.get(f"/api/v1/businesses/{f['business'].pk}/customers/").status_code in (401, 403)
    request(
        f, "customer_portals/grants/" + grant["id"] + "/revoke", {}, version=grant["version"], expected=200
    )
    assert external.get(base).status_code == 404


def test_recurrent_documents_are_unique_and_drafts(trade):  # noqa: F811
    f = trade
    template = request(f, "sales_invoices", commercial(f, sale=True, price="42", tax=False))
    schedule = request(
        f,
        "recurring_transactions",
        {
            "name": "Servicio mensual",
            "resource": "sales_invoices",
            "template_id": template["id"],
            "frequency": "monthly",
            "interval": 1,
            "next_date": "2026-12-19",
        },
    )
    occurrence = generate_one(schedule["id"], date(2026, 12, 19))
    assert occurrence is not None
    generated = get(f, "sales_invoices/" + str(occurrence.document_id))
    assert generated["status"] == "draft"
    assert generated["total"] == template["total"]
    assert generate_one(schedule["id"], date(2026, 12, 19)) is None
    series = RecurringSchedule.objects.get(pk=schedule["id"])
    assert series.occurrences.count() == 1 and series.next_date == date(2027, 1, 19)
    assert next_occurrence(date(2027, 1, 31), "monthly", 1, 31) == date(2027, 2, 28)
    assert next_occurrence(date(2027, 2, 28), "monthly", 1, 31) == date(2027, 3, 31)


def test_native_administrative_settings_are_migrated():
    from pathlib import Path
    from uuid import UUID

    from apps.customer_portals.models import CustomerPortal
    from apps.folders.models import Folder
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.sales_invoices.models import SalesInvoice
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_administration")
    actor = User.objects.create_superuser("administrative_etl", password="test-only-admin-password")
    target = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c404")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled"
    assert Folder.objects.get(business=run.business).name == "Contratos 2026"
    portal = CustomerPortal.objects.get(business=run.business)
    assert portal.show_credit_notes and portal.show_delivery_notes
    series = RecurringSchedule.objects.get(business=run.business)
    assert series.next_date == date(2027, 1, 31) and series.anchor_day == 31
    template = SalesInvoice.objects.get(pk=series.template_id)
    assert template.status == "draft" and template.total == 100 and template.due_date == date(2027, 2, 15)
    assert load_snapshot(snapshot, target, actor).pk == run.pk
