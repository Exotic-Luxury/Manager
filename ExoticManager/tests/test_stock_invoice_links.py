from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from django.db import IntegrityError, transaction
from test_documents import request, url
from test_documents import trade as trade_fixture  # noqa: F401
from test_finance import finance  # noqa: F401
from test_stock import confirm, draft, stock  # noqa: F401
from test_valuation import invoice, valued  # noqa: F401

from apps.delivery_notes.models import DeliveryNoteInvoiceLink
from apps.goods_receipts.models import GoodsReceiptInvoiceLink
from apps.legacy_import.dataset import MigrationError, read_snapshot
from apps.legacy_import.models import ImportRun
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.services import load_snapshot
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_manual_invoice_stock_links_validate_quantity_and_retain_history(valued):  # noqa: F811
    f = valued
    purchase = invoice(f, "P-LINK", "10", "10", day="2026-12-19")
    receipt = confirm(f, "goods_receipts", draft(f, "goods_receipts", "R-LINK", "10"))
    link = request(f,"goods_receipts/invoice_links",{"document_id":receipt["id"],"invoice_id":purchase["id"]})
    assert link["is_active"] and link["invoice_reference"]=="P-LINK"
    second=confirm(f,"goods_receipts",draft(f,"goods_receipts","R-OTHER","1"))
    request(f,"goods_receipts/invoice_links",{"document_id":second["id"],"invoice_id":purchase["id"]},expected=400)
    with pytest.raises(IntegrityError), transaction.atomic():
        GoodsReceiptInvoiceLink.objects.create(business=f["business"],document_id=second["id"],invoice_id=purchase["id"])
    link=request(f,"goods_receipts/invoice_links/"+link["id"],{"is_active":False},method="patch",version=link["version"],expected=200)
    assert not link["is_active"]
    request(f,"goods_receipts/invoice_links",{"document_id":second["id"],"invoice_id":purchase["id"]})
    response=f["client"].get(url(f,"goods_receipts/invoice_links"),{"invoice_id":purchase["id"]})
    assert response.json()["count"]==2


def test_native_retrospective_receipt_and_delivery_links():
    source=read_snapshot(Path(__file__).parent/"fixtures/legacy_stock_links")
    actor=User.objects.create_superuser("stock_links_etl",password="test-only-stock-links")
    key=UUID("9a561c6d-d725-4b70-935c-5bfcc98751bc")
    try:
        run=load_snapshot(source,key,actor)
    except MigrationError as exc:
        pytest.fail(f"{exc}: {ImportRun.objects.get(business_id=key).reconciliation}")
    receipt=GoodsReceiptInvoiceLink.objects.get(business=run.business)
    delivery=DeliveryNoteInvoiceLink.objects.get(business=run.business)
    assert receipt.document.document_date < receipt.invoice.document_date
    assert delivery.document.document_date < delivery.invoice.document_date
    assert receipt.document.reference=="R-LINK" and delivery.document.reference=="D-LINK"
    report=reconcile(run,date(2026,12,20))
    assert report["matches"] and report["official_inventory_verified"],report["differences"]
    assert load_snapshot(source,key,actor).pk==run.pk
