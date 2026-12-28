"""Qualify opening inventory including owned stock and location differences."""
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
    with tempfile.TemporaryDirectory(prefix="manager-opening-inventory-") as folder, (output / "manager.log").open("w") as log:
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
            supplier = create(origin, "supplier", name="Proveedor inicial")
            customer = create(origin, "customer", name="Cliente inicial")
            item = create(origin, "inventory-item", itemName="Inventario inicial", itemCode="INI-01", valuationMethod=0)
            location = create(origin, "custom-inventory-location", name="Principal", code="A")
            other = create(origin, "custom-inventory-location", name="Secundario", code="B")
            create(origin, "inventory-item-starting-balance", inventoryItem=item, hasQtyToOnHand=True,
                   qtyOnHandLines=[{"inventoryLocation": location, "qtyOnHand": 8}, {"inventoryLocation": other, "qtyOnHand": 2}],
                   hasQtyToReceive=True, qtyToReceiveLines=[{"supplier": supplier, "qtyToReceive": 3}],
                   hasQtyToDeliver=True, qtyToDeliverLines=[{"customer": customer, "qtyToDeliver": 1}], averageCost=10)
            create(origin, "inventory-unit-cost", inventoryItem=item, date="2026-12-18T00:00:00", unitCost=10)
            create(origin, "sales-invoice", customer=customer, reference="SI1", issueDate="2026-12-19T00:00:00", alsoActsAsDeliveryNote=True, salesInventoryLocation=location,
                   lines=[{"item": item, "qty": 2, "salesUnitPrice": 25}])
            extract(Path(folder) / "Businesses" / (BUSINESS + ".manager"), dataset,
                    "e4b65405-dea6-4fcc-9644-cfb0ce7388dd", "Piloto inventario inicial Manager", None, None, as_of=date(2026, 12, 19))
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
