"""Create a multi-year, isolated ManagerServer company for repeatable ETL qualification."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen

from export import extract
from probe import BUSINESS, LEGACY_DLL, create, free_port, get, request
from trade_probe import balance, total

PILOT_ID = "369a4b09-e853-4a47-90af-6d802edbfb80"
INCOME = "95713fac-30d3-42e4-b536-dd7bc4f7a80e"
EXPENSE = "fd003045-876e-439e-b923-1904453f5c30"
EQUITY = "9275ff4c-4cff-41d0-b7b5-f31c783f03d8"


def set_singleton(origin: str, resource: str, **values) -> None:
    body = json.dumps({"business": BUSINESS, "value": values}).encode()
    with urlopen(
        Request(
            origin + "/api4/" + resource,
            method="PUT",
            data=body,
            headers={"Content-Type": "application/json"},
        ),
        timeout=15,
    ) as response:
        assert json.loads(response.read()) is True


def run(output: Path, *, commercial_p1: bool = False) -> None:
    output.mkdir(mode=0o700, parents=True)
    with tempfile.TemporaryDirectory(prefix="exoticmanager-pilot-") as temp:
        origin = f"http://127.0.0.1:{free_port()}"
        with (output / "manager.log").open("w") as log:
            process = subprocess.Popen(
                ["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", temp, "--edition=desktop"],
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(100):
                    try:
                        request(origin, "/api4")
                        break
                    except OSError:
                        if process.poll() is not None:
                            raise RuntimeError("ManagerServer terminó.")
                        time.sleep(0.2)
                else:
                    raise RuntimeError("ManagerServer no inició.")
                assert request(origin, "/api4/business", {"name": BUSINESS}) is True
                set_singleton(origin, "base-currency", code="COP", name="Peso colombiano", decimalPlaces=2)
                set_singleton(
                    origin,
                    "business-details",
                    name="Empresa piloto histórica SAS",
                    address="Calle de prueba 10",
                )
                custom = create(
                    origin,
                    "text-custom-field",
                    name="Segmento",
                    placement=["ec37c11e-2b67-49c6-8a58-6eccb7dd75ee"],
                )
                customer = create(
                    origin,
                    "customer",
                    name="Cliente histórico",
                    code="CLI-2024",
                    customFields2={"strings": {custom: "Mayorista"}},
                )
                create(origin, "user-permissions", username="piloto_legacy_owner", accessType=1)
                usd = create(origin, "foreign-currency", code="USD", name="Dólar", decimalPlaces=2)
                create(
                    origin, "exchange-rate", currency=usd, date="2026-01-01T00:00:00", exchangeRateValue=4000
                )
                foreign_customer = create(
                    origin, "customer", name="Cliente dólar", code="CLI-USD", currency=usd
                )

                supplier = create(origin, "supplier", name="Proveedor histórico", code="PRO-2024")
                revenue = create(
                    origin, "profit-and-loss-statement-account", name="Ventas", code="4100", group=INCOME
                )
                expense = create(
                    origin, "profit-and-loss-statement-account", name="Compras", code="5100", group=EXPENSE
                )
                capital = create(origin, "balance-sheet-account", name="Capital", code="3100", group=EQUITY)
                ar = get(origin, "balance-sheet-accounts-receivable-account")["key"]
                ap = get(origin, "balance-sheet-accounts-payable-account")["key"]
                bank_gl = get(origin, "balance-sheet-cash-at-bank-account")["key"]
                bank = create(origin, "bank-or-cash-account", name="Banco histórico", code="BAN-01")
                create(
                    origin,
                    "bank-or-cash-account-starting-balance",
                    bankOrCashAccount=bank,
                    startingBalance=50,
                )
                tax = create(origin, "tax-code", name="IVA 19%", taxRate=2, type=0, rate=19)
                item = create(
                    origin,
                    "non-inventory-item",
                    name="Servicio",
                    code="SERV-01",
                    whenSold=revenue,
                    whenPurchased=expense,
                )
                create(origin, "inventory-item", itemName="Producto de catálogo", itemCode="INV-01")
                opening = create(
                    origin,
                    "journal-entry",
                    date="2024-01-02T00:00:00",
                    reference="AS-000014",
                    narration="Aporte de capital histórico",
                    lines=[
                        {"account": bank_gl, "bankOrCashAccount": bank, "debit": 1000},
                        {"account": capital, "credit": 1000},
                    ],
                )
                purchase_quote_fields = {}
                sales_order_fields = {}
                if commercial_p1:
                    purchase_quote = create(
                        origin, "purchase-quote", supplier=supplier, reference="CC-000010",
                        date="2024-05-28T00:00:00",
                        lines=[{"item": item, "qty": 2, "purchaseUnitPrice": 100, "taxCode": tax}],
                    )
                    sales_quote = create(
                        origin, "sales-quote", customer=customer, reference="CV-000020",
                        issueDate="2024-07-25T00:00:00", expiryDate=30,
                        lines=[{"item": item, "qty": 3, "salesUnitPrice": 150, "taxCode": tax}],
                    )
                    sales_order = create(
                        origin, "sales-order", customer=customer, reference="OV-000020",
                        date="2024-07-30T00:00:00", salesQuote=sales_quote,
                        lines=[{"item": item, "qty": 3, "salesUnitPrice": 150, "taxCode": tax}],
                    )
                    purchase_quote_fields["purchaseQuote"] = purchase_quote
                    sales_order_fields["salesOrder"] = sales_order
                order = create(
                    origin,
                    "purchase-order",
                    supplier=supplier,
                    reference="OC-000012",
                    date="2024-06-01T00:00:00",
                    **purchase_quote_fields,
                    lines=[{"item": item, "qty": 2, "purchaseUnitPrice": 100, "taxCode": tax}],
                )
                purchase = create(
                    origin,
                    "purchase-invoice",
                    supplier=supplier,
                    reference="FC-000019",
                    issueDate="2024-06-03T00:00:00",
                    purchaseOrder=order,
                    lines=[
                        {"item": item, "account": expense, "qty": 1, "purchaseUnitPrice": 100, "taxCode": tax}
                    ],
                )
                sale = create(
                    origin,
                    "sales-invoice",
                    customer=customer,
                    reference="FV-000028",
                    issueDate="2024-08-02T00:00:00",
                    **sales_order_fields,
                    lines=[
                        {"item": item, "account": revenue, "qty": 2, "salesUnitPrice": 150, "taxCode": tax}
                    ],
                )
                payment = create(
                    origin,
                    "payment",
                    date="2025-02-01T00:00:00",
                    reference="PG-000023",
                    paidFrom=bank,
                    payee=2,
                    supplier=supplier,
                    lines=[
                        {
                            "account": ap,
                            "accountsPayableSupplier": supplier,
                            "purchaseInvoice": purchase,
                            "amount": 60,
                        }
                    ],
                )
                receipt = create(
                    origin,
                    "receipt",
                    date="2025-03-01T00:00:00",
                    reference="RC-000045",
                    receivedIn=bank,
                    paidBy=1,
                    customer=customer,
                    lines=[
                        {
                            "account": ar,
                            "accountsReceivableCustomer": customer,
                            "accountsReceivableSalesInvoice": sale,
                            "amount": 200,
                        }
                    ],
                )
                sale2 = create(
                    origin,
                    "sales-invoice",
                    customer=customer,
                    reference="FV-000029",
                    issueDate="2026-05-03T00:00:00",
                    lines=[
                        {"item": item, "account": revenue, "qty": 1, "salesUnitPrice": 50, "taxCode": tax}
                    ],
                )
                foreign_sale = create(
                    origin,
                    "sales-invoice",
                    customer=foreign_customer,
                    reference="FV-000030",
                    issueDate="2026-06-03T00:00:00",
                    exchangeRate=4000,
                    lines=[
                        {"item": item, "account": revenue, "qty": 1, "salesUnitPrice": 10, "taxCode": tax}
                    ],
                )
                support = b"Adjunto externo de prueba"
                support_hash = hashlib.sha256(support).digest()
                blob_root = output / "external"
                blob_file = blob_root / support_hash.hex()[:2] / support_hash.hex()
                blob_file.parent.mkdir(parents=True)
                blob_file.write_bytes(support)
                attachment = create(
                    origin,
                    "attachment",
                    date="2026-06-03T00:00:00",
                    name="soporte-externo.txt",
                    size=len(support),
                    object=sale,
                    sha256=base64.b64encode(support_hash).decode(),
                )
                set_singleton(origin, "lock-date", lockAccountingPeriods=True, date="2024-12-31T00:00:00")
                values = []
                commercial_views = (
                    (("purchase-quote", purchase_quote), ("sales-quote", sales_quote), ("sales-order", sales_order))
                    if commercial_p1 else ()
                )
                for resource, key in (
                    *commercial_views,
                    ("purchase-order", order),
                    ("purchase-invoice", purchase),
                    ("sales-invoice", sale),
                    ("sales-invoice", sale2),
                    ("sales-invoice", foreign_sale),
                    ("payment", payment),
                    ("receipt", receipt),
                ):
                    view = get(origin, resource + "-view", key=key)
                    row = {"document_id": key, "type": resource.replace("-", "_"), "total": str(total(view))}
                    if "invoice" in resource:
                        row["outstanding"] = (
                            str(balance(view))
                            if any(value.get("label") == "Balance due" for value in view["table"]["totals"])
                            else row["total"]
                        )
                    values.append(row)
                (output / "manager-views.json").write_text(json.dumps(values, indent=2) + "\n")
                (output / "ids.json").write_text(
                    json.dumps(
                        {
                            "customer": customer,
                            "supplier": supplier,
                            "bank": bank,
                            "opening": opening,
                            "sales_invoice": sale,
                            "purchase_invoice": purchase,
                            "attachment": attachment,
                            "foreign_sale": foreign_sale,
                        }
                    )
                    + "\n"
                )
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        source = output / "pilot.manager"
        shutil.copyfile(next(Path(temp).rglob("*.manager")), source)
    # Seed archival rows only; accounting documents and changes originate in ManagerServer.
    with sqlite3.connect(source) as db:
        from uuid import uuid4

        ticks = 638700000000000000
        db.execute(
            "INSERT INTO Emails (Key, Object, Sender, Recipient, Subject, Body, Content, Filename, "
            "Timestamp, Seen, User) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid4()),
                sale,
                "piloto@example.invalid",
                "cliente@example.invalid",
                "Factura histórica",
                "Mensaje de prueba",
                "",
                "",
                ticks,
                0,
                "piloto",
            ),
        )
        db.execute(
            "INSERT INTO Images (Key, ContentType, Content, Timestamp) VALUES (?, ?, ?, ?)",
            (str(uuid4()), "application/octet-stream", b"pilot-image", ticks),
        )
        db.execute(
            "INSERT INTO Blobs (Key, Name, ContentType, Content) VALUES (?, ?, ?, ?)",
            (str(uuid4()), "soporte.txt", "text/plain", b"soporte historico"),
        )
    extract(source, output / "bundle", PILOT_ID, "Empresa piloto histórica", "COP", blob_root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--commercial-p1", action="store_true")
    args = parser.parse_args()
    run(args.output, commercial_p1=args.commercial_p1)
