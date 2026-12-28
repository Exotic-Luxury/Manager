"""Compare synthetic purchase, sale and settlement cycles with the local ManagerServer binary."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

from probe import BUSINESS, LEGACY_DLL, ROOT, create, free_port, get, request


def total(view: dict) -> Decimal:
    return Decimal(next(row["number"] for row in view["table"]["totals"] if row["key"] == "Total"))


def balance(view: dict) -> Decimal:
    row = next(row for row in view["table"]["totals"] if row.get("label") == "Balance due")
    return Decimal(re.sub(r"[^0-9.\-]", "", row["text"]))


def run(output: Path) -> dict[str, Decimal]:
    if not LEGACY_DLL.is_file():
        raise RuntimeError("Compile ManagerServer antes de la comparación.")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="exoticmanager-trade-") as folder:
        origin = f"http://127.0.0.1:{free_port()}"
        with (output / "manager.log").open("w") as log:
            server = subprocess.Popen(
                ["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"],
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(100):
                    try:
                        request(origin, "/api4")
                        break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("ManagerServer terminó antes de iniciar.")
                        time.sleep(0.2)
                else:
                    raise RuntimeError("ManagerServer no inició.")
                assert request(origin, "/api4/business", {"name": BUSINESS}) is True
                customer = create(origin, "customer", name="Cliente prueba")
                supplier = create(origin, "supplier", name="Proveedor prueba")
                revenue = create(origin, "profit-and-loss-statement-account", name="Ventas")
                expense = create(origin, "profit-and-loss-statement-account", name="Compras")
                account = get(origin, "balance-sheet-accounts-receivable-account")
                accounts_receivable = account["key"]
                accounts_payable = get(origin, "balance-sheet-accounts-payable-account")["key"]
                bank = create(origin, "bank-or-cash-account", name="Banco prueba")
                tax = create(origin, "tax-code", name="IVA", taxRate=2, type=0, rate=19)
                item = create(
                    origin, "non-inventory-item", name="Servicio", whenSold=revenue, whenPurchased=expense
                )
                day = "2026-12-19T00:00:00"
                order = create(
                    origin,
                    "purchase-order",
                    supplier=supplier,
                    reference="PO",
                    date=day,
                    lines=[{"item": item, "qty": 2, "purchaseUnitPrice": 100, "taxCode": tax}],
                )
                purchase = create(
                    origin,
                    "purchase-invoice",
                    supplier=supplier,
                    reference="PI",
                    issueDate=day,
                    purchaseOrder=order,
                    lines=[
                        {"item": item, "account": expense, "qty": 1, "purchaseUnitPrice": 100, "taxCode": tax}
                    ],
                )
                sale = create(
                    origin,
                    "sales-invoice",
                    customer=customer,
                    reference="SI",
                    issueDate=day,
                    lines=[
                        {"item": item, "account": revenue, "qty": 1, "salesUnitPrice": 100, "taxCode": tax}
                    ],
                )
                payment = create(
                    origin,
                    "payment",
                    date=day,
                    reference="PG",
                    paidFrom=bank,
                    payee=2,
                    supplier=supplier,
                    lines=[
                        {
                            "account": accounts_payable,
                            "accountsPayableSupplier": supplier,
                            "purchaseInvoice": purchase,
                            "amount": 60,
                        }
                    ],
                )
                receipt = create(
                    origin,
                    "receipt",
                    date=day,
                    reference="RC",
                    receivedIn=bank,
                    paidBy=1,
                    customer=customer,
                    lines=[
                        {
                            "account": accounts_receivable,
                            "accountsReceivableCustomer": customer,
                            "accountsReceivableSalesInvoice": sale,
                            "amount": 119,
                        }
                    ],
                )
                order_view = get(origin, "purchase-order-view", key=order)
                purchase_view = get(origin, "purchase-invoice-view", key=purchase)
                sale_view = get(origin, "sales-invoice-view", key=sale)
                payment_view = get(origin, "payment-view", key=payment)
                receipt_view = get(origin, "receipt-view", key=receipt)
                values = {
                    "purchase_order_total": total(order_view),
                    "purchase_invoice_total": total(purchase_view),
                    "purchase_invoice_outstanding": balance(purchase_view),
                    "sales_invoice_total": total(sale_view),
                    "sales_invoice_outstanding": balance(sale_view),
                    "payment_total": total(payment_view),
                    "receipt_total": total(receipt_view),
                }
                expected = {
                    "purchase_order_total": 238,
                    "purchase_invoice_total": 119,
                    "purchase_invoice_outstanding": 59,
                    "sales_invoice_total": 119,
                    "sales_invoice_outstanding": 0,
                    "payment_total": 60,
                    "receipt_total": 119,
                }
                assert values == expected, values
                result = {
                    "source": "ManagerServer local, datos sintéticos",
                    "values": {k: format(v, "f") for k, v in values.items()},
                }
                (output / "comparison.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2) + "\n"
                )
                print(json.dumps(result, ensure_ascii=False))
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
    return values


def compare_exotic(database: str, manager: dict[str, Decimal], output: Path) -> None:
    # The browser fixture must contain exactly one completed cycle. This opens it read-only.
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")
    os.environ["POSTGRES_DB"] = database
    import django

    django.setup()
    from django.db import connection, transaction

    from apps.common.document_services import active_allocations
    from apps.payments.models import Payment
    from apps.purchase_invoices.models import PurchaseInvoice
    from apps.purchase_orders.models import PurchaseOrder
    from apps.receipts.models import Receipt
    from apps.sales_invoices.models import SalesInvoice

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        order = PurchaseOrder.objects.get(status="issued")
        purchase = PurchaseInvoice.objects.get(status="posted", business=order.business)
        sale = SalesInvoice.objects.get(status="posted", business=order.business)
        payment = Payment.objects.get(status="posted", business=order.business)
        receipt = Receipt.objects.get(status="posted", business=order.business)
        values = {
            "purchase_order_total": order.total,
            "purchase_invoice_total": purchase.total,
            "purchase_invoice_outstanding": purchase.total - active_allocations(purchase)[0],
            "sales_invoice_total": sale.total,
            "sales_invoice_outstanding": sale.total - active_allocations(sale)[0],
            "payment_total": payment.total,
            "receipt_total": receipt.total,
        }
    assert values == manager, {"manager": manager, "exoticmanager": values}
    comparison = {
        "manager": {k: format(v, "f") for k, v in manager.items()},
        "exoticmanager": {k: format(v, "f") for k, v in values.items()},
        "matches": True,
    }
    (output / "comparison-with-exotic.json").write_text(json.dumps(comparison, indent=2) + "\n")
    print(json.dumps(comparison))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "var/phase3-manager")
    parser.add_argument("--exotic-fixture-db", help="Base PostgreSQL aislada con el ciclo de Playwright.")
    options = parser.parse_args()
    values = run(options.output)
    if options.exotic_fixture_db:
        compare_exotic(options.exotic_fixture_db, values, options.output)
