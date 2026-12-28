"""Extract a frozen ManagerServer SQLite backup and its content-addressed files."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import UUID

from probe import LEGACY_DLL
from reference import collect

DECODER = Path(__file__).parent / "decoder/bin/Debug/net10.0/Decoder.dll"
ZERO = str(UUID(int=0))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def encoded(value: bytes | None) -> str | None:
    return base64.b64encode(value).decode() if value is not None else None


def uuid(value: str | None) -> str:
    return str(UUID(value)) if value else ZERO


def put_blob(directory: Path, data: bytes) -> str:
    key = digest(data)
    path = directory / key
    if not path.exists():
        path.write_bytes(data)
    return key


def extract(
    source: Path,
    output: Path,
    business_id: str,
    name: str,
    base_code: str | None,
    blobs: Path | None,
    decoder: Path = DECODER,
    manager_dll: Path = LEGACY_DLL,
    as_of: date | None = None,
) -> None:
    if output.exists():
        raise ValueError("Use un directorio de exportación nuevo.")
    source = source.resolve(strict=True)
    output.mkdir(mode=0o700, parents=True)
    files = output / "blobs"
    files.mkdir(mode=0o700)
    try:
        with TemporaryDirectory(prefix="manager-extract-") as temporary:
            temp = Path(temporary)
            database = source
            if tarfile.is_tarfile(source):
                with tarfile.open(source) as archive:
                    members = [m for m in archive.getmembers() if m.isfile()]
                    databases = [m for m in members if m.name.lower().endswith((".manager", ".bak"))]
                    if len(databases) != 1:
                        raise ValueError("El backup debe contener una sola empresa SQLite.")
                    database = temp / "archive.manager"
                    with archive.extractfile(databases[0]) as stream, database.open("wb") as target:
                        shutil.copyfileobj(stream, target)
                    for member in members:
                        key = Path(member.name).name.lower()
                        if len(key) == 64 and all(x in "0123456789abcdef" for x in key):
                            with archive.extractfile(member) as stream:
                                content = stream.read()
                            if put_blob(files, content) != key:
                                raise ValueError("Hash inválido de archivo en backup.")
            backup = output / "snapshot.manager"
            with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as origin:
                with sqlite3.connect(backup) as target:
                    origin.backup(target)
            with sqlite3.connect(backup.resolve().as_uri() + "?mode=ro", uri=True) as db:
                db.row_factory = sqlite3.Row
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("SQLite corrupto.")
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                required = {"Objects", "Changes", "Emails", "Images", "Blobs"}
                if not required <= tables:
                    raise ValueError(f"Formato de Manager no compatible: faltan {sorted(required - tables)}")
                objects = [
                    {
                        "id": uuid(r["Key"]),
                        "type_id": uuid(r["ContentType"]),
                        "ticks": r["Timestamp"],
                        "content": encoded(r["Content"] or b""),
                    }
                    for r in db.execute("SELECT * FROM Objects ORDER BY Key")
                ]
                changes = [
                    {
                        "id": uuid(r["Key"]),
                        "object_id": uuid(r["Object"]),
                        "ticks": r["Timestamp"],
                        "commit_id": uuid(r["Commit"]),
                        "actor": r["User"] or "",
                        "before_type": uuid(r["ContentTypeBefore"]),
                        "after_type": uuid(r["ContentTypeAfter"]),
                        "before": encoded(r["ContentBefore"]),
                        "after": encoded(r["ContentAfter"]),
                    }
                    for r in db.execute("SELECT * FROM Changes ORDER BY Timestamp, Key")
                ]
                emails = [
                    {
                        "id": uuid(r["Key"]),
                        "object_id": uuid(r["Object"]),
                        "sender": r["Sender"] or "",
                        "recipient": r["Recipient"] or "",
                        "subject": r["Subject"] or "",
                        "body": r["Body"] or "",
                        "content": r["Content"] or "",
                        "filename": r["Filename"] or "",
                        "ticks": r["Timestamp"],
                        "seen_ticks": r["Seen"],
                        "actor": r["User"] or "",
                    }
                    for r in db.execute("SELECT * FROM Emails ORDER BY Key")
                ]
                media = []
                for table in ("Images", "Blobs"):
                    for r in db.execute(f"SELECT * FROM {table} ORDER BY Key"):
                        content = r["Content"] or b""
                        media.append(
                            {
                                "id": uuid(r["Key"]),
                                "kind": table.lower(),
                                "sha256": put_blob(files, content),
                                "size": len(content),
                                "content_type": r["ContentType"] or "",
                                "name": r["Name"] or "" if table == "Blobs" else "",
                                "ticks": r["Timestamp"] if table == "Images" else 0,
                            }
                        )
            raw = temp / "raw.json"
            raw.write_bytes(canonical({"objects": objects, "changes": changes}))
            decoded = temp / "decoded.json"
            subprocess.run(
                ["dotnet", str(decoder), str(raw), str(decoded)], check=True, stdout=subprocess.DEVNULL
            )
            payload = json.loads(decoded.read_bytes())
            result_records = {r["id"]: r for r in payload["records"]}
            for row in objects:
                result_records[row["id"]]["raw_content"] = row["content"]
            history = {r["id"]: r for r in payload.pop("history")}
            for row in changes:
                row["before_kind"] = history[row["id"]]["before_kind"]
                row["after_kind"] = history[row["id"]]["after_kind"]
                row["before_values"] = history[row["id"]]["before"]
                row["after_values"] = history[row["id"]]["after"]
            # Resolve external attachment hashes without trusting filenames from the source.
            for row in result_records.values():
                if row["type"] != "attachment" or not row["data"].get("sha256"):
                    continue
                key = base64.b64decode(row["data"]["sha256"], validate=True).hex()
                if len(key) != 64:
                    raise ValueError("SHA-256 inválido.")
                if not (files / key).is_file() and blobs is not None:
                    location = blobs / key[:2] / key
                    if location.is_file() and put_blob(files, location.read_bytes()) != key:
                        raise ValueError("Archivo externo corrupto.")
            if not payload["base_currency"]["code"]:
                if not base_code:
                    raise ValueError("Manager no declara código de moneda base; indique --base-currency.")
                payload["base_currency"]["code"] = base_code
            elif base_code and base_code != payload["base_currency"]["code"]:
                raise ValueError("La moneda indicada difiere del origen.")
            for row in result_records.values():
                row["checksum"] = digest(canonical(row))
            payload.update(
                {
                    "schema_version": 1,
                    "source_business_id": str(UUID(business_id)),
                    "source_business_name": name,
                    "snapshot_sha256": file_digest(backup),
                    "source_file_sha256": file_digest(source),
                    "exported_at": datetime.now(UTC).isoformat(),
                    "type_counts": [
                        {"type_id": key, "count": count}
                        for key, count in sorted(Counter(r["type_id"] for r in objects).items())
                    ],
                    "changes": changes,
                    "emails": emails,
                    "media": media,
                    "files": [{"sha256": p.name, "size": p.stat().st_size} for p in sorted(files.iterdir())],
                }
            )
            if not payload["failures"]:
                try:
                    payload.update(collect(backup, manager_dll, payload, as_of))
                except Exception as exc:
                    payload["failures"].append(
                        {"error": "official_report_extraction_failed", "detail": type(exc).__name__}
                    )
            payload["manager_binary_sha256"] = file_digest(manager_dll)
            payload["dataset_sha256"] = digest(canonical(payload))
            (output / "dataset.json").write_bytes(canonical(payload) + b"\n")
    except BaseException:
        shutil.rmtree(output)
        raise


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--business-id", required=True, help="UUID estable asignado a la empresa de origen")
    parser.add_argument("--name", required=True)
    parser.add_argument("--base-currency")
    parser.add_argument("--blobs", type=Path, help="Directorio Blobs de un backup congelado")
    parser.add_argument("--decoder", type=Path, default=DECODER)
    parser.add_argument("--manager-dll", type=Path, default=LEGACY_DLL)
    parser.add_argument("--as-of", type=date.fromisoformat)
    args = parser.parse_args()
    extract(
        args.source,
        args.output,
        args.business_id,
        args.name,
        args.base_currency,
        args.blobs,
        args.decoder,
        args.manager_dll,
        args.as_of,
    )
