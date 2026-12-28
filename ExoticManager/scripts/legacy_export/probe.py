"""Create and export an isolated ManagerServer fixture for phase zero."""

import argparse
import hashlib
import json
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
LEGACY_DLL = ROOT.parent / "ManagerServer/bin/Debug/net10.0/ManagerServer.dll"
BUSINESS = "ExoticManager prueba de migración"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(origin: str, path: str, body: dict | None = None):
    payload = json.dumps(body).encode() if body is not None else None
    req = Request(origin + path, data=payload, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=15) as response:
        return json.loads(response.read(), parse_float=Decimal)


def get(origin: str, resource: str, **kwargs):
    return request(origin, "/api4/" + resource + "?" + urlencode({"business": BUSINESS, **kwargs}))


def create(origin: str, resource: str, **values) -> str:
    result = request(origin, "/api4/" + resource, {"business": BUSINESS, "value": values})
    if not isinstance(result, str):
        raise RuntimeError(f"No se creó {resource}: {result}")
    return result


def format_json(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(type(value))


def run(output: Path) -> None:
    if not LEGACY_DLL.is_file():
        raise RuntimeError("Compile ManagerServer antes del ensayo de extracción.")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="exoticmanager-legacy-") as tmp:
        directory = Path(tmp)
        origin = f"http://127.0.0.1:{free_port()}"
        with (output / "manager.log").open("w") as log:
            server = subprocess.Popen(
                ["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", tmp, "--edition=desktop"],
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(100):
                    try:
                        request(origin, "/api4")
                        break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("ManagerServer terminó antes de iniciar.")
                        time.sleep(0.2)
                else:
                    raise RuntimeError("ManagerServer no inició.")
                assert request(origin, "/api4/business", {"name": BUSINESS}) is True
                customer = create(origin, "customer", name="Cliente piloto", code="C-001")
                supplier = create(origin, "supplier", name="Proveedor piloto", code="P-001")
                inventory = create(origin, "inventory-item", itemName="Producto piloto", itemCode="INV-001")
                service = create(origin, "non-inventory-item", name="Servicio piloto", code="S-001")
                account = create(origin, "profit-and-loss-statement-account", name="Servicios")
                purchase_order = create(
                    origin,
                    "purchase-order",
                    supplier=supplier,
                    reference="PO-001",
                    date="2026-12-19T00:00:00",
                )
                sales_order = create(
                    origin, "sales-order", customer=customer, reference="SO-001", date="2026-12-19T00:00:00"
                )
                invoice = create(
                    origin,
                    "sales-invoice",
                    customer=customer,
                    reference="FV-001",
                    issueDate="2026-12-19T00:00:00",
                    lines=[{"account": account, "qty": 2, "salesUnitPrice": 150.25}],
                )
                purchase_invoice = create(
                    origin,
                    "purchase-invoice",
                    supplier=supplier,
                    reference="FC-001",
                    issueDate="2026-12-19T00:00:00",
                )
                records = []
                for resource, key, field, source_field in [
                    ("customer", customer, "code", "code"),
                    ("supplier", supplier, "code", "code"),
                    ("inventory-item", inventory, "item_code", "itemCode"),
                    ("non-inventory-item", service, "code", "code"),
                    ("purchase-order", purchase_order, "reference", "reference"),
                    ("sales-order", sales_order, "reference", "reference"),
                    ("sales-invoice", invoice, "reference", "reference"),
                    ("purchase-invoice", purchase_invoice, "reference", "reference"),
                ]:
                    item = get(origin, resource, key=key)
                    records.append(
                        {
                            "source_object_id": key,
                            "source_type": resource.replace("-", "_"),
                            field: item[source_field],
                            "name": item.get("itemName", item.get("name", item.get("description", ""))) or "",
                        }
                    )
                view = get(origin, "sales-invoice-view", key=invoice)
                total = next(entry["number"] for entry in view["table"]["totals"] if entry["key"] == "Total")
                assert total == Decimal("300.50"), total
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
        source = next(directory.rglob("*.manager"))
        target = output / "pilot.manager"
        shutil.copyfile(source, target)
        with sqlite3.connect(f"file:{target}?mode=ro", uri=True) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            counts = dict(db.execute("SELECT ContentType, COUNT(*) FROM Objects GROUP BY ContentType"))
            changes = db.execute("SELECT COUNT(*) FROM Changes").fetchone()[0]
        manifest = {
            "schema_version": 1,
            "source_business": BUSINESS,
            "snapshot_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "source_objects": sum(counts.values()),
            "source_type_counts": [{"type_id": key, "count": count} for key, count in counts.items()],
            "source_changes": changes,
            "records": records,
            "reconciliation": {"sales_invoice_total": str(total), "expected_total": "300.50"},
        }
        (output / "pilot.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, default=format_json) + "\n"
        )
        print(
            f"SQLite íntegro, {len(records)} identificadores, {sum(counts.values())} objetos, factura {total}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "var/legacy_probe")
    run(parser.parse_args().output)
