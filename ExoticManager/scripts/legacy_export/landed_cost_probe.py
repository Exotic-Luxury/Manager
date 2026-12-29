"""Export native purchase freight allocated by item value and later cost of sales."""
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
    with tempfile.TemporaryDirectory(prefix="manager-landed-cost-") as folder, (output / "manager.log").open("w") as log:
        origin = f"http://127.0.0.1:{free_port()}"
        process = subprocess.Popen(["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"], stdout=log, stderr=log)
        try:
            for _ in range(100):
                try:
                    request(origin,"/api4")
                    break
                except OSError:
                    if process.poll() is not None:
                        raise RuntimeError("ManagerServer terminó.")
                    time.sleep(.2)
            else:
                raise RuntimeError("ManagerServer no inició.")
            assert request(origin,"/api4/business",{"name":BUSINESS}) is True
            set_singleton(origin,"base-currency",code="COP",name="Peso colombiano",decimalPlaces=2)
            supplier=create(origin,"supplier",name="Proveedor flete")
            customer=create(origin,"customer",name="Cliente flete")
            first=create(origin,"inventory-item",itemName="Mercancía A",itemCode="F-A",valuationMethod=0)
            second=create(origin,"inventory-item",itemName="Mercancía B",itemCode="F-B",valuationMethod=1)
            location=create(origin,"custom-inventory-location",name="Principal",code="A")
            create(origin,"purchase-invoice",supplier=supplier,reference="FLETE-1",issueDate="2026-12-17T00:00:00",alsoActsAsGoodsReceipt=True,purchaseInventoryLocation=location,
                lines=[{"item":first,"qty":10,"purchaseUnitPrice":10},{"item":second,"qty":5,"purchaseUnitPrice":40}],freightIn=True,
                landedCostLines=[{"landedCostDescription":"Flete","landedCostAmount":30}])
            create(origin,"inventory-unit-cost",inventoryItem=first,date="2026-12-18T00:00:00",unitCost=11)
            create(origin,"inventory-unit-cost",inventoryItem=second,date="2026-12-18T00:00:00",unitCost=44)
            create(origin,"sales-invoice",customer=customer,reference="FV-FLETE",issueDate="2026-12-19T00:00:00",alsoActsAsDeliveryNote=True,salesInventoryLocation=location,
                lines=[{"item":first,"qty":2,"salesUnitPrice":25},{"item":second,"qty":1,"salesUnitPrice":75}])
            extract(Path(folder)/"Businesses"/(BUSINESS+".manager"),dataset,"b59ea02e-4503-44e3-95cc-d89b846475ec","Piloto costos de adquisición Manager",None,None,as_of=date(2026,12,19))
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("dataset",type=Path)
    args=parser.parse_args()
    run(args.output,args.dataset)
