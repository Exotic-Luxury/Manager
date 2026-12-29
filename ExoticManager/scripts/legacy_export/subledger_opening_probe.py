"""Export opening balances for employee, investment, equity and special accounts."""
from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

from export import extract
from pilot import set_singleton
from probe import BUSINESS, LEGACY_DLL, create, free_port, request


def set_starting_rates(origin: str, items: list[dict]) -> None:
    # The native settings form is not exposed as an API4 singleton. Its server-generated link
    # accepts a PUT with the persisted model's JSON, preserving the original application's history.
    business = BUSINESS.encode()
    query = base64.urlsafe_b64encode(bytes([0xA2, 0x06, len(business)]) + business).decode().rstrip("=")
    with urlopen(f"{origin}/starting-balances?{query}", timeout=15) as response:
        page = response.read().decode()
    match = re.search(r'href="(/starting-exchange-rates-form\?[A-Za-z0-9_-]+)"', page)
    if match is None:
        raise RuntimeError("No se encontró el formulario nativo de tasas iniciales.")
    with urlopen(Request(origin + match.group(1), data=json.dumps({"items": items}).encode(),
                         method="PUT", headers={"Content-Type": "application/json"}), timeout=15) as response:
        assert response.read().decode() == "OK"


def run(output: Path, dataset: Path, foreign: bool = False) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manager-subledger-opening-") as folder, (output/"manager.log").open("w") as log:
        origin=f"http://127.0.0.1:{free_port()}"
        process=subprocess.Popen(["dotnet",str(LEGACY_DLL),"--urls",origin,"--path",folder,"--edition=desktop"],stdout=log,stderr=log)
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
            employee_fields = {}
            special_fields = {}
            if foreign:
                usd = create(origin, "foreign-currency", code="USD", name="Dólar", decimalPlaces=2)
                eur = create(origin, "foreign-currency", code="EUR", name="Euro", decimalPlaces=2)
                set_starting_rates(origin, [
                    {"foreignCurrency": usd, "exchangeRate": 2},
                    {"foreignCurrency": eur, "exchangeRate": 0.25, "exchangeRateIsInverse": True},
                ])
                employee_fields = {"currency": usd}
                special_fields = {"currency": eur}
            employee=create(origin,"employee",name="Persona inicial",code="EMP-INI",**employee_fields)
            investment=create(origin,"investment",name="Fondo inicial",code="INV-INI")
            capital=create(origin,"capital-account",name="Socio inicial",code="CAP-INI")
            special=create(origin,"special-account",name="Cuenta inicial",code="ESP-INI",**special_fields)
            create(origin,"employee-starting-balance",employee=employee,debitCredit=1,startingBalance=400)
            create(origin,"investment-starting-balance",investment=investment,startingBalance=10,marketPrice=50)
            create(origin,"capital-account-starting-balance",capitalAccount=capital,debitCredit=1,startingBalance=200)
            create(origin,"special-account-starting-balance",specialAccount=special,debitCredit=0,startingBalance=100)
            business_id = "e3f53966-e98c-4ae5-bb71-acd1f17c46f5" if foreign else "e3f53966-e98c-4ae5-bb71-acd1f17c46f4"
            name = "Piloto apertura multimoneda Manager" if foreign else "Piloto apertura submayores Manager"
            extract(Path(folder)/"Businesses"/(BUSINESS+".manager"),dataset,business_id,name,None,None,as_of=date(2026,12,19))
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
    parser.add_argument("--foreign",action="store_true")
    args=parser.parse_args()
    run(args.output,args.dataset,args.foreign)
