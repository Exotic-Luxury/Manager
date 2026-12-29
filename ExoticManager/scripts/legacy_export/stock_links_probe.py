"""Native autonomous stock movement with retrospective invoice links."""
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
    with tempfile.TemporaryDirectory(prefix="manager-stock-links-") as folder, (output / "manager.log").open("w") as log:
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
            supplier = create(origin, "supplier", name="Proveedor vínculo")
            customer = create(origin, "customer", name="Cliente vínculo")
            item = create(origin, "inventory-item", itemName="Producto vinculado", itemCode="VIN-01", valuationMethod=0)
            location = create(origin, "custom-inventory-location", name="Principal", code="A")
            purchase = create(origin, "purchase-invoice", supplier=supplier, reference="P-LINK", issueDate="2026-12-18T00:00:00", lines=[{"item": item, "qty": 10, "purchaseUnitPrice": 10}])
            create(origin, "goods-receipt", supplier=supplier, reference="R-LINK", date="2026-12-17T00:00:00", purchaseInvoice=purchase, inventoryLocation=location, lines=[{"item": item,"qty":10}])
            create(origin, "inventory-unit-cost", inventoryItem=item, date="2026-12-18T00:00:00", unitCost=10)
            sale = create(origin, "sales-invoice", customer=customer, reference="S-LINK", issueDate="2026-12-20T00:00:00", lines=[{"item":item,"qty":3,"salesUnitPrice":25}])
            create(origin, "delivery-note", customer=customer, reference="D-LINK", deliveryDate="2026-12-19T00:00:00", salesInvoice=sale, inventoryLocation=location, lines=[{"item":item,"qty":3}])
            extract(Path(folder) / "Businesses" / (BUSINESS + ".manager"), dataset,
                    "9a561c6d-d725-4b70-935c-5bfcc98751bc", "Piloto vínculos físicos Manager", None, None, as_of=date(2026,12,20))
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
    run(args.output,args.dataset)
