"""Export a native manufacturing batch with raw materials and absorbed overhead."""
from __future__ import annotations

import argparse
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path

from export import extract
from pilot import set_singleton
from probe import BUSINESS, LEGACY_DLL, create, free_port, request


def run(output: Path, dataset: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manager-production-") as folder, (output / "manager.log").open("w") as log:
        origin = f"http://127.0.0.1:{free_port()}"
        process = subprocess.Popen(["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"], stdout=log, stderr=log)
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
            supplier = create(origin, "supplier", name="Proveedor producción")
            raw = create(origin, "inventory-item", itemName="Materia prima", itemCode="MP-01", valuationMethod=0)
            finished = create(origin, "inventory-item", itemName="Producto terminado", itemCode="PT-01", valuationMethod=1)
            location = create(origin, "custom-inventory-location", name="Fábrica", code="F")
            expense = create(origin, "profit-and-loss-statement-account", name="Mano de obra", group="fd003045-876e-439e-b923-1904453f5c30")
            create(origin, "purchase-invoice", supplier=supplier, reference="CP-1", issueDate="2026-12-17T00:00:00", alsoActsAsGoodsReceipt=True, purchaseInventoryLocation=location,
                   lines=[{"item": raw, "qty": 10, "purchaseUnitPrice": 10}])
            create(origin, "inventory-unit-cost", inventoryItem=raw, date="2026-12-18T00:00:00", unitCost=10)
            create(origin, "production-order", reference="FAB-1", date="2026-12-19T00:00:00", inventoryLocation=location,
                   finishedInventoryItem=finished, qty=3, billOfMaterials=[{"billOfMaterials": raw, "qty": 6}],
                   addNonInventoryCostIntoProduction=True, expenseItems=[{"account": expense, "amount": 15}])
            extract(Path(folder) / "Businesses" / (BUSINESS + ".manager"), dataset,
                    "0dbe5524-a4f3-4c0a-8b26-883383dcfff1", "Piloto producción Manager", None, None, as_of=date(2026, 12, 19))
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
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    run(args.output, args.dataset)
