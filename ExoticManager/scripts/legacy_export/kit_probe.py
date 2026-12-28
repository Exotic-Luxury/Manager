"""Export an isolated native ManagerServer kit sale with stock and accounting."""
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
    with tempfile.TemporaryDirectory(prefix="manager-kit-") as folder, (output / "manager.log").open("w") as log:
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
            supplier = create(origin, "supplier", name="Proveedor kit")
            customer = create(origin, "customer", name="Cliente kit")
            item_a = create(origin, "inventory-item", itemName="Componente A", itemCode="KIT-A", valuationMethod=1)
            item_b = create(origin, "inventory-item", itemName="Componente B", itemCode="KIT-B", valuationMethod=0)
            kit = create(origin, "inventory-kit", itemName="Kit multiproducto", itemCode="KIT-001", hasDefaultSalesUnitPrice=True, defaultSalesUnitPrice=65,
                         billOfMaterials=[{"inventoryItem": item_a, "qty": 2}, {"inventoryItem": item_b, "qty": 1}])
            location = create(origin, "custom-inventory-location", name="Principal kit", code="A")
            create(origin, "purchase-invoice", supplier=supplier, reference="PK1", issueDate="2026-12-17T00:00:00", alsoActsAsGoodsReceipt=True, purchaseInventoryLocation=location,
                   lines=[{"item": item_a, "qty": 10, "purchaseUnitPrice": 10}, {"item": item_b, "qty": 10, "purchaseUnitPrice": 15}])
            create(origin, "inventory-unit-cost", inventoryItem=item_a, date="2026-12-19T00:00:00", unitCost=10)
            create(origin, "inventory-unit-cost", inventoryItem=item_b, date="2026-12-19T00:00:00", unitCost=15)
            create(origin, "sales-invoice", customer=customer, reference="VK1", issueDate="2026-12-19T00:00:00", alsoActsAsDeliveryNote=True, salesInventoryLocation=location,
                   lines=[{"item": kit, "qty": 3, "salesUnitPrice": 65}])
            extract(Path(folder) / "Businesses" / (BUSINESS + ".manager"), dataset,
                    "b40961ed-b6f9-45ae-95de-2af80207014d", "Piloto kits Manager", None, None, as_of=date(2026, 12, 19))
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
