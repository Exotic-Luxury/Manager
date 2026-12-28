"""Qualify physical and valued stock in an isolated ManagerServer company."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path
from uuid import UUID

from pilot import set_singleton
from probe import BUSINESS, LEGACY_DLL, create, format_json, free_port, get, request


def run(output: Path, *, fifo: bool = False, manual: bool = False, dataset: Path | None = None, combined: bool = False, returns: bool = False) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manager-stock-value-") as folder:
        origin = f"http://127.0.0.1:{free_port()}"
        with (output / "manager.log").open("w") as log:
            process = subprocess.Popen(["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"],
                                       stdout=log, stderr=log)
            try:
                for _ in range(100):
                    try:
                        request(origin, "/api4")
                        break
                    except OSError:
                        if process.poll() is not None:
                            raise RuntimeError("ManagerServer terminó.")
                        time.sleep(.2)
                else:
                    raise RuntimeError("ManagerServer no inició.")
                assert request(origin, "/api4/business", {"name": BUSINESS}) is True
                set_singleton(origin, "base-currency", code="COP", name="Peso colombiano", decimalPlaces=2)
                supplier = create(origin, "supplier", name="Proveedor valoración")
                customer = create(origin, "customer", name="Cliente valoración")
                item = create(origin, "inventory-item", itemName="Mercancía de prueba", itemCode="SKU-VAL", valuationMethod=2 if manual else 0 if fifo else 1)
                location = create(origin, "custom-inventory-location", name="Principal", code="A")
                create(origin, "purchase-invoice", supplier=supplier, reference="P1", issueDate="2026-12-17T00:00:00",
                       alsoActsAsGoodsReceipt=combined, purchaseInventoryLocation=location if combined else None, lines=[{"item": item, "qty": 6, "purchaseUnitPrice": 10}])
                second_purchase = create(origin, "purchase-invoice", supplier=supplier, reference="P2", issueDate="2026-12-18T00:00:00",
                       alsoActsAsGoodsReceipt=combined, purchaseInventoryLocation=location if combined else None, lines=[{"item": item, "qty": 4, "purchaseUnitPrice": 20}])
                if not combined:
                    create(origin, "goods-receipt", supplier=supplier, reference="GR", date="2026-12-18T00:00:00",
                           inventoryLocation=location, lines=[{"item": item, "qty": 10}])
                create(origin, "inventory-unit-cost", inventoryItem=item, date="2026-12-19T00:00:00", unitCost=12 if manual else 10 if fifo else 14)
                sale = create(origin, "sales-invoice", customer=customer, reference="S1", issueDate="2026-12-19T00:00:00",
                              alsoActsAsDeliveryNote=combined, salesInventoryLocation=location if combined else None, lines=[{"item": item, "qty": 3, "salesUnitPrice": 35}])
                if not combined:
                    create(origin, "delivery-note", customer=customer, reference="DN", deliveryDate="2026-12-19T00:00:00",
                           inventoryLocation=location, lines=[{"item": item, "qty": 3}])
                loss = create(origin, "inventory-write-off", reference="BI", date="2026-12-19T00:00:00",
                              inventoryLocation=location, items=[{"inventoryItem": item, "qty": 2}])
                if returns:
                    create(origin, "credit-note", customer=customer, salesInvoice=sale, reference="NC", issueDate="2026-12-19T00:00:00",
                           alsoActsAsDeliveryNote=True, salesInventoryLocation=location, lines=[{"item":item,"qty":2,"salesUnitPrice":35}])
                    create(origin, "debit-note", supplier=supplier, purchaseInvoice=second_purchase, reference="ND", issueDate="2026-12-19T00:00:00",
                           alsoActsAsGoodsReceipt=True, purchaseInventoryLocation=location, lines=[{"item":item,"qty":2,"purchaseUnitPrice":20}])
                if dataset is not None:
                    from export import extract

                    second_location = create(origin, "custom-inventory-location", name="Secundario", code="B")
                    create(origin, "inventory-transfer", reference="TI", date="2026-12-19T00:00:00",
                           inventoryLocation=location, toInventoryLocation=second_location, lines=[{"item": item, "qty": 2}])
                    extract(Path(folder) / "Businesses" / (BUSINESS + ".manager"), dataset,
                            str(UUID("ba962e6a-229a-4147-9de6-7ec478a2df3b" if returns else "8ac1f345-81d1-4f81-ab25-92d70a2b5c8a" if combined else "7a1ce4e3-4498-4980-91ed-4d1527102fd0" if fifo else "4dd7a6ae-779e-4931-a1ef-7c16394a5536" if manual else "c90ce04e-0bae-4e4d-94f9-024449d4fd7e")),
                            "Piloto inventario Manager " + ("devoluciones" if returns else "facturas simultáneas" if combined else "FIFO" if fifo else "manual" if manual else "promedio"),
                            None, None, as_of=date(2026, 12, 19))
                value = create(origin, "inventory-value-summary", fromDate="2026-12-01T00:00:00", toDate="2026-12-19T00:00:00")
                quantity = create(origin, "inventory-quantity-by-location", date="2026-12-19T00:00:00")
                reports = {
                    "inventory_value_summary": get(origin, "inventory-value-summary-view", key=value, language="en"),
                    "inventory_quantity_by_location": get(origin, "inventory-quantity-by-location-view", key=quantity, language="en"),
                    "sales_invoice_journal": get(origin, "sales-invoice-transaction-journal", key=sale, language="en"),
                    "write_off_journal": get(origin, "inventory-write-off-transaction-journal", key=loss, language="en"),
                }
                if fifo:
                    worksheet = create(origin, "inventory-costing-calculation-worksheet", date="2026-12-19T00:00:00", valuationMethod=0)
                    reports["fifo_worksheet"] = get(origin, "inventory-costing-calculation-worksheet-view", key=worksheet, language="en")
                (output / "manager-valuation-reports.json").write_text(json.dumps(reports, default=format_json, indent=2))
                values = reports["inventory_value_summary"]["rows"]["items"][0]["cells"]
                quantities = reports["inventory_quantity_by_location"]["rows"]["items"][0]["cells"]
                summary = dict(zip(("opening_value", "purchases", "production", "cost_of_sales", "adjustments", "closing_value"),
                                   [str(cell["value"] or 0) for cell in values], strict=True))
                summary["physical_quantity"] = str(quantities[-1]["value"])
                if fifo:
                    worksheet_cells = reports["fifo_worksheet"]["rows"]["items"][0]["cells"]
                    summary["fifo_worksheet_value"] = str(worksheet_cells[-1]["value"])
                (output / "manager-valuation-summary.json").write_text(json.dumps(summary, indent=2))

            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    method = parser.add_mutually_exclusive_group()
    method.add_argument("--fifo", action="store_true")
    method.add_argument("--manual", action="store_true")
    parser.add_argument("--dataset", type=Path, help="Exportación histórica anterior a generar informes de prueba")
    parser.add_argument("--combined", action="store_true", help="Las facturas también reciben o entregan físicamente")
    parser.add_argument("--returns", action="store_true", help="Añadir una devolución de cliente y proveedor")
    args = parser.parse_args()
    run(args.output, fifo=args.fifo, manual=args.manual, dataset=args.dataset, combined=args.combined, returns=args.returns)
