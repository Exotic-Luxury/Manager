"""Export native starting balances, depreciation and dated asset disposals."""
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
    with tempfile.TemporaryDirectory(prefix="manager-asset-disposal-") as folder, (output / "manager.log").open("w") as log:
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
            fixed = create(origin, "fixed-asset", itemName="Máquina histórica", itemCode="AF-INI", depreciationRate=20,
                           disposedFixedAsset=True, disposalDate="2026-12-20T00:00:00")
            intangible = create(origin, "intangible-asset", itemName="Licencia histórica", itemCode="AI-INI", amortizationRate=25,
                                disposedIntangibleAsset=True, disposalDate="2026-12-20T00:00:00")
            create(origin, "fixed-asset-starting-balance", fixedAsset=fixed, startingBalance=1000, startingBalanceAccumulatedDepreciation=100)
            create(origin, "intangible-asset-starting-balance", intangibleAsset=intangible, startingBalance=600, startingBalanceAccumulatedAmortization=50)
            create(origin, "depreciation-entry", date="2026-12-19T00:00:00", reference="DEP-1", lines=[{"fixedAsset": fixed, "amount": 100}])
            create(origin, "amortization-entry", date="2026-12-19T00:00:00", reference="AMO-1", lines=[{"intangibleAsset": intangible, "amount": 50}])
            extract(Path(folder) / "Businesses" / (BUSINESS + ".manager"), dataset,
                    "1d2e5ed9-946c-45fd-ad52-4db7ee39c405", "Piloto disposición de activos Manager", None, None, as_of=date(2026, 12, 21))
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
