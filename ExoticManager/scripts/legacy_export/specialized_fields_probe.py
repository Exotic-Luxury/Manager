"""Native custom fields on specialized catalogs, documents and accounting lines."""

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
    with tempfile.TemporaryDirectory(prefix="manager-specialized-fields-") as folder, (output / "manager.log").open("w") as log:
        origin = f"http://127.0.0.1:{free_port()}"
        server = subprocess.Popen(
            ["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"],
            stdout=log, stderr=log,
        )
        try:
            for _ in range(100):
                try:
                    request(origin, "/api4")
                    break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError("ManagerServer terminó.")
                    time.sleep(.2)
            else:
                raise RuntimeError("ManagerServer no inició.")
            assert request(origin, "/api4/business", {"name": BUSINESS}) is True
            set_singleton(origin, "base-currency", code="COP", name="Peso colombiano", decimalPlaces=2)
            tag = create(origin, "text-custom-field", name="Identificador interno", placement=[
                "dadb7f95-a5dd-45c0-945d-6ad4ee28776e", "00082353-9fca-4ab4-91ae-20505479cbda",
                "75cdc055-6dec-4381-bc40-b670366e6abc", "5d6fae1e-ff34-4870-80e9-8a755842d46e",
            ], displayOnView=True)
            note = create(origin, "text-custom-field", name="Justificación", placement=[
                "300d0043-fd85-405a-aee5-eaf2da7bd7fa",
            ], displayOnView=True)
            create(origin, "employee", name="Empleado con identificador", code="EMP-META",
                   customFields2={"strings": {tag: "EMP-88"}})
            fixed = create(origin, "fixed-asset", itemName="Máquina identificada", itemCode="AF-META",
                           depreciationRate=20, customFields2={"strings": {tag: "AF-99"}})
            create(origin, "fixed-asset-starting-balance", fixedAsset=fixed, startingBalance=1000)
            create(origin, "depreciation-entry", date="2026-12-19T00:00:00", reference="DEP-META",
                   customFields2={"strings": {tag: "DEP-11"}},
                   lines=[{"fixedAsset": fixed, "amount": 100, "customFields2": {"strings": {note: "Cierre"}}}])
            create(origin, "folder", description="Archivo de control", customFields2={"strings": {tag: "CAR-22"}})
            extract(Path(folder) / "Businesses" / (BUSINESS + ".manager"), dataset,
                    "ac48df4a-9551-4a08-85f0-3c88788633e0", "Piloto campos especializados Manager",
                    None, None, as_of=date(2026, 12, 19))
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    run(args.output, args.dataset)
