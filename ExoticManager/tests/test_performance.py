from datetime import date
from decimal import Decimal

import pytest
from test_documents import invoice, request, url
from test_documents import trade as trade
from test_finance import finance  # noqa: F401

from apps.customers.models import Customer
from apps.folders.models import Folder, FolderMembership
from apps.investments.models import Investment
from apps.purchase_invoices.models import PurchaseInvoice
from apps.sales_invoices.models import SalesInvoice

pytestmark = pytest.mark.django_db(transaction=True)


def test_invoice_page_query_budget_with_physical_document_field(trade, django_assert_max_num_queries):
    f = trade
    for sale, model, resource in (
        (True, SalesInvoice, "sales_invoices"),
        (False, PurchaseInvoice, "purchase_invoices"),
    ):
        posted = invoice(f, sale=sale, tax=False, reference="PERF-POSTED")
        model.objects.bulk_create(
            [
                model(
                    business=f["business"],
                    party_id=f["customer" if sale else "supplier"]["id"],
                    currency=f["base"],
                    reference=f"PERF-DRAFT-{index:03}",
                    document_date=date(2026, 12, 19),
                )
                for index in range(40)
            ]
        )
        with django_assert_max_num_queries(12):
            response = f["client"].get(url(f, resource), {"page_size": 100})
            assert response.status_code == 200
        rows = response.json()["results"]
        assert len(rows) == 41
        assert all(row["physical_document_id"] is None for row in rows)
        actual = next(row for row in rows if row["id"] == posted["id"])
        assert actual["posting_id"] == posted["posting_id"]
        assert Decimal(actual["outstanding"]) == Decimal("100")


def test_folder_labels_are_resolved_per_model_and_company(trade, django_assert_max_num_queries):
    f = trade
    customers = Customer.objects.bulk_create(
        [
            Customer(business=f["business"], code=f"PERF-{index}", name=f"Nombre {index}")
            for index in range(50)
        ]
    )
    folder = Folder.objects.create(business=f["business"], name="Rendimiento")
    FolderMembership.objects.bulk_create(
        [
            FolderMembership(business=f["business"], folder=folder, resource="customers", object_id=row.pk)
            for row in customers
        ]
    )
    with django_assert_max_num_queries(12):
        response = f["client"].get(url(f, "folders/memberships"), {"page_size": 100})
        assert response.status_code == 200
    assert {row["object_id"]: row["object_name"] for row in response.json()["results"]} == {
        str(row.pk): row.name for row in customers
    }


def test_investment_balance_page_has_constant_query_budget(trade, django_assert_max_num_queries):
    f = trade
    cost = request(
        f, "ledger/accounts", {"code": "INV-COST", "name": "Costo inversión", "group_id": f["asset"]["id"]}
    )
    valuation = request(
        f,
        "ledger/accounts",
        {"code": "INV-VAL", "name": "Valoración inversión", "group_id": f["asset"]["id"]},
    )
    accounts = {
        "cost_account_id": cost["id"],
        "valuation_account_id": valuation["id"],
        "realized_account_id": f["revenue"]["id"],
        "unrealized_account_id": f["cost"]["id"],
    }
    investment = request(
        f, "investments", {"name": "Inversión contabilizada", "code": "INV-POST", **accounts}
    )
    operation = request(
        f,
        "investments/transactions",
        {
            "investment_id": investment["id"],
            "operation": "buy",
            "document_date": "2026-12-19",
            "quantity": "2",
            "amount_base": "100",
            "offset_account_id": f["cash"]["id"],
        },
    )
    request(
        f, f"investments/transactions/{operation['id']}/post", {}, expected=200, version=operation["version"]
    )
    Investment.objects.bulk_create(
        [
            Investment(business=f["business"], name=f"Inversión {index}", code=f"INV-{index}", **accounts)
            for index in range(30)
        ]
    )
    with django_assert_max_num_queries(10):
        response = f["client"].get(url(f, "investments"), {"page_size": 100})
        assert response.status_code == 200
    rows = response.json()["results"]
    assert len(rows) == 31
    posted = next(row for row in rows if row["id"] == investment["id"])
    assert Decimal(posted["quantity"]) == 2
    assert Decimal(posted["cost_base"]) == Decimal("100")
    assert all(Decimal(row["carrying_base"]) == 0 for row in rows if row["id"] != investment["id"])


def test_summary_counts_use_a_single_aggregate_round_trip(trade, django_assert_max_num_queries):
    f = trade
    Customer.objects.bulk_create([Customer(business=f["business"], name=f"Cliente {i}") for i in range(10)])
    with django_assert_max_num_queries(10):
        response = f["client"].get(url(f, "summary"))
        assert response.status_code == 200
    counts = {row["resource"]: row["count"] for row in response.json()}
    assert counts["customers"] == 11 and counts["sales_invoices"] == 0 and counts["suppliers"] == 1


def test_indexed_deep_catalog_page_preserves_order_counts_and_links(trade, django_assert_max_num_queries):
    f = trade
    Customer.objects.bulk_create(
        [
            Customer(business=f["business"], name=f"Cliente {index // 3:04}", code=f"DEEP-{index}")
            for index in range(1100)
        ],
        batch_size=500,
    )
    expected = list(
        Customer.objects.filter(business=f["business"]).order_by("name", "id").values_list("pk", flat=True)
    )
    with django_assert_max_num_queries(9):
        response = f["client"].get(url(f, "customers"), {"page_size": 100, "page": 11})
        assert response.status_code == 200
    page = response.json()
    assert page["count"] == len(expected)
    assert [row["id"] for row in page["results"]] == [str(key) for key in expected[1000:1100]]
    assert "page=10" in page["previous"] and "page=12" in page["next"]
    last = f["client"].get(url(f, "customers"), {"page_size": 100, "page": "last"}).json()
    assert [row["id"] for row in last["results"]] == [str(key) for key in expected[1100:]]
    assert last["next"] is None
