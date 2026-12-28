from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from django.db import IntegrityError, transaction
from test_documents import commercial, get, request
from test_documents import trade as trade_fixture  # noqa: F401
from test_finance import finance  # noqa: F401
from test_stock import stock  # noqa: F401
from test_valuation import reverse_invoice, valued  # noqa: F401

from apps.inventory_items.models import StockCostLayer
from apps.legacy_import.dataset import MigrationError, read_snapshot
from apps.legacy_import.models import ImportRun
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.services import load_snapshot
from apps.purchase_invoices.models import PurchaseLandedCost
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_landed_costs_on_ordered_purchase_are_valued_taxed_and_reversed(valued):  # noqa: F811
    f=valued
    second=request(f,"inventory_items",{"item_code":"F-B","name":"Segundo","inventory_account_id":f["product"]["inventory_account_id"],"cost_account_id":f["cost"]["id"],"sales_account_id":f["revenue"]["id"]})
    lines=[{"inventory_item_id":f["product"]["id"],"quantity":"10","unit_price":"10"},{"inventory_item_id":second["id"],"quantity":"5","unit_price":"40"}]
    order=request(f,"purchase_orders",commercial(f,reference="PO-FLETE",lines=lines))
    order=request(f,"purchase_orders/"+order["id"]+"/issue",{},version=order["version"],expected=200)
    lines=[{**line,"purchase_order_line_id":source["id"]} for line,source in zip(lines,order["lines"],strict=True)]
    data=commercial(f,reference="P-FLETE",lines=lines,purchase_order_id=order["id"],physical_location_id=f["warehouse"]["id"],landed_costs=[{"description":"Flete","amount":"30","tax_code_id":f["tax_code"]["id"]}])
    doc=request(f,"purchase_invoices",data)
    assert len(doc["lines"])==2 and len(doc["landed_cost_allocations"])==2
    assert sum(Decimal(row["subtotal"]) for row in doc["landed_cost_allocations"])==30
    assert Decimal(doc["tax_total"])==Decimal("5.70")
    doc=request(f,"purchase_invoices/"+doc["id"]+"/post",{},version=doc["version"],expected=200)
    for item,value in ((f["product"],110),(second,220)):
        assert StockCostLayer.objects.filter(inventory_item_id=item["id"]).latest("ordinal").balance_value_base==value
    with pytest.raises(IntegrityError),transaction.atomic():
        PurchaseLandedCost.objects.filter(document_id=doc["id"]).update(amount=31)
    assert get(f,"ledger/trial_balance")["balanced"]
    reverse_invoice(f,"purchase_invoices",doc)
    assert StockCostLayer.objects.filter(inventory_item_id=second["id"]).latest("ordinal").balance_value_base==0


def test_native_landed_cost_and_cost_of_sales_reconcile():
    source=read_snapshot(Path(__file__).parent/"fixtures/legacy_landed_cost")
    actor=User.objects.create_superuser("landed_cost_etl",password="test-only-landed-cost")
    key=UUID("b59ea02e-4503-44e3-95cc-d89b846475ec")
    try:
        run=load_snapshot(source,key,actor)
    except MigrationError as exc:
        pytest.fail(f"{exc}: {ImportRun.objects.get(business_id=key).reconciliation}")
    charge=PurchaseLandedCost.objects.get(business=run.business)
    assert charge.amount==30 and charge.allocated_lines.count()==2
    balances={row.inventory_item.item_code:(row.balance_quantity,row.balance_value_base) for row in StockCostLayer.objects.filter(business=run.business).order_by("ordinal")}
    assert balances=={"F-A":(8,88),"F-B":(4,176)}
    report=reconcile(run,date(2026,12,19))
    assert report["matches"] and report["official_inventory_verified"],report["differences"]
    assert load_snapshot(source,key,actor).pk==run.pk
