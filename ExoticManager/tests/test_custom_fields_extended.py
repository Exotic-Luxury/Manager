from pathlib import Path
from uuid import UUID

import pytest
from django.db import IntegrityError, transaction
from test_documents import commercial, get, request, trade  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.custom_fields.extended_values import output
from apps.custom_fields.models import CustomFieldDefinition, ExtendedFieldRecord, ExtendedFieldValue
from apps.legacy_import.dataset import read_snapshot
from apps.legacy_import.services import load_snapshot
from apps.projects.models import Project
from apps.sales_invoices.models import SalesInvoice
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_custom_fields_on_documents_and_lines(trade):  # noqa: F811
    f = trade

    def definition(resource, code, **extra):
        return request(
            f,
            "custom_fields/definitions",
            {
                "name": code,
                "code": code,
                "resource": resource,
                "field_type": "text",
                "display_on_view": True,
                **extra,
            },
        )

    invoice_field = definition("sales_invoices", "contrato")
    line_field = definition("sales_invoice_lines", "serie")
    invoice = request(
        f,
        "sales_invoices",
        commercial(
            f,
            sale=True,
            reference="EXT-FV",
            lines=[
                {
                    "account_id": f["revenue"]["id"],
                    "description": "Primera",
                    "quantity": "1",
                    "unit_price": "40",
                },
                {
                    "account_id": f["revenue"]["id"],
                    "description": "Segunda",
                    "quantity": "1",
                    "unit_price": "60",
                },
            ],
        ),
    )
    resource = f"custom_fields/values/sales_invoices/{invoice['id']}"
    header = request(
        f,
        resource,
        {"values": [{"field_id": invoice_field["id"], "value": "C-001"}]},
        method="patch",
        version=1,
        expected=200,
    )
    assert header["version"] == 2
    line = invoice["lines"][0]
    line_resource = f"custom_fields/values/sales_invoice_lines/{line['id']}"
    request(
        f,
        line_resource,
        {"values": [{"field_id": line_field["id"], "value": "SERIE-A"}]},
        method="patch",
        version=1,
        expected=200,
    )
    lines = [
        {
            "line_id": item["id"],
            "account_id": f["revenue"]["id"],
            "description": item["description"],
            "quantity": "1",
            "unit_price": item["unit_price"],
        }
        for item in reversed(invoice["lines"])
    ]
    invoice = request(
        f,
        "sales_invoices/" + invoice["id"],
        {"lines": lines},
        method="patch",
        version=invoice["version"],
        expected=200,
    )
    first = next(item for item in invoice["lines"] if item["description"] == "Primera")
    assert (
        get(f, f"custom_fields/values/sales_invoice_lines/{first['id']}")["values"][0]["value"] == "SERIE-A"
    )
    assert get(f, resource)["values"][0]["value"] == "C-001"
    invoice = request(f, f"sales_invoices/{invoice['id']}/post", {}, version=invoice["version"], expected=200)
    request(
        f,
        resource,
        {"values": [{"field_id": invoice_field["id"], "value": "C-002"}]},
        method="patch",
        version=2,
        expected=200,
    )
    assert (
        get(f, "sales_invoices/" + invoice["id"])["version"] == invoice["version"]
        and get(f, "ledger/trial_balance")["balanced"]
    )
    fields = get(f, f"custom_fields/document_values/sales_invoices/{invoice['id']}")
    assert fields["header"]["values"][0]["value"] == "C-002" and len(fields["lines"]) == 2
    row = ExtendedFieldRecord.objects.get(
        business=f["business"], resource="sales_invoices", record_id=invoice["id"]
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ExtendedFieldValue.objects.create(
            business=f["business"], record=row, definition_id=line_field["id"], value="wrong resource"
        )
    quote_field = definition("sales_quotes", "referencia")
    definition("sales_orders", "referencia")
    quote = request(f, "sales_quotes", commercial(f, sale=True, reference="Q-EXT"))
    request(
        f,
        f"custom_fields/values/sales_quotes/{quote['id']}",
        {"values": [{"field_id": quote_field["id"], "value": "Copiar"}]},
        method="patch",
        version=1,
        expected=200,
    )
    request(f, f"sales_quotes/{quote['id']}/issue", {}, version=quote["version"], expected=200)
    order = request(f, "sales_orders", commercial(f, sale=True, reference="O-EXT", quote_id=quote["id"]))
    assert get(f, f"custom_fields/values/sales_orders/{order['id']}")["values"][0]["value"] == "Copiar"


def test_manager_custom_fields_on_project_document_and_line():
    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_custom_fields")
    actor = User.objects.create_superuser("custom_etl", password="test-only-custom-field-password")
    target = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c394")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    project = Project.objects.get(business=run.business, name="Proyecto contrato")
    invoice = SalesInvoice.objects.get(business=run.business, reference="F-CUSTOM")
    assert output(run.business, "projects", project.pk)["values"][0]["value"] == "PROY-123"
    assert output(run.business, "sales_invoices", invoice.pk)["values"][0]["value"] == "FV-123"
    line = invoice.lines.get()
    fields = {item["name"]: item for item in output(run.business, "sales_invoice_lines", line.pk)["values"]}
    assert (
        fields["Serie"]["value"] == "SERIE-01"
        and fields["Serie"]["locked"]
        and fields["Capacidad"]["value"] == "12.5"
    )
    assert CustomFieldDefinition.objects.filter(business=run.business, name="Contrato").count() == 2
    assert load_snapshot(snapshot, target, actor).pk == run.pk


def test_native_specialized_custom_fields_and_draft_edit():
    from rest_framework.test import APIClient

    from apps.depreciation_entries.models import DepreciationEntry
    from apps.employees.models import Employee
    from apps.fixed_assets.models import FixedAsset
    from apps.folders.models import Folder
    from apps.legacy_import.services import activate

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_specialized_fields")
    actor = User.objects.create_superuser("specialized_field_etl", password="test-only-specialized-field")
    target = UUID("ac48df4a-9551-4a08-85f0-3c88788633e1")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    asset = FixedAsset.objects.get(business=run.business, item_code="AF-META")
    employee = Employee.objects.get(business=run.business, code="EMP-META")
    folder = Folder.objects.get(business=run.business, name="Archivo de control")
    depreciation = DepreciationEntry.objects.get(business=run.business, reference="DEP-META")
    for resource, record, value in [
        ("employees", employee, "EMP-88"), ("fixed_assets", asset, "AF-99"), ("folders", folder, "CAR-22"),
        ("depreciation_entries", depreciation, "DEP-11"), ("depreciation_lines", depreciation.lines.get(), "Cierre"),
    ]:
        assert output(run.business, resource, record.pk)["values"][0]["value"] == value
    assert run.business.extendedfieldrecord_set.count() == 5
    assert load_snapshot(snapshot, target, actor).pk == run.pk
    activate(run, actor, "APROBACION-SINTETICA-CAMPOS")
    client = APIClient()
    client.force_authenticate(actor)
    f = {"business": run.business, "client": client}
    draft = request(f, "depreciation_entries", {"document_date": "2026-12-20", "lines": [
        {"asset_id": str(asset.pk), "amount_base": "10"},
    ]})
    line_id = draft["lines"][0]["id"]
    definition = CustomFieldDefinition.objects.get(business=run.business, resource="depreciation_lines")
    request(f, f"custom_fields/values/depreciation_lines/{line_id}", {"values": [
        {"field_id": str(definition.pk), "value": "Conservar"},
    ]}, method="patch", version=1, expected=200)
    updated = request(f, f"depreciation_entries/{draft['id']}", {"lines": [
        {"line_id": line_id, "asset_id": str(asset.pk), "amount_base": "20"},
    ]}, method="patch", version=draft["version"], expected=200)
    fields = get(f, f"custom_fields/document_values/depreciation_entries/{draft['id']}")
    assert fields["lines"][0]["record_id"] == updated["lines"][0]["id"]
    assert fields["lines"][0]["values"][0]["value"] == "Conservar"
    assert not ExtendedFieldRecord.objects.filter(business=run.business, record_id=line_id).exists()
