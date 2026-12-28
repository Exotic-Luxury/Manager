"""Versioned, checksum-verified migration input. Financial numbers travel as decimal strings."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from apps.common.json_contract import invalid_constant, unique_pairs, validate_keys

ZERO_UUID = str(UUID(int=0))
SHA_PATTERN = re.compile(r"[a-f0-9]{64}")


class MigrationError(ValueError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checksum(value: dict[str, Any], field: str) -> str:
    return sha(canonical({k: v for k, v in value.items() if k != field}))


def amount(value: Any) -> Decimal:
    if value is None:
        return Decimal(0)
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise MigrationError("Importe financiero inválido.")
    result = Decimal(value)
    if not result.is_finite():
        raise MigrationError("Importe financiero no finito.")
    return result


def ticks_datetime(ticks: int) -> datetime | None:
    if not ticks:
        return None
    return datetime(1, 1, 1, tzinfo=UTC) + timedelta(microseconds=ticks // 10)


def reject_float(value: str) -> Any:
    raise MigrationError("Los decimales del dataset deben ser cadenas exactas.")


@dataclass(frozen=True)
class Snapshot:
    directory: Path
    data: dict[str, Any]

    @property
    def records(self) -> list[dict[str, Any]]:
        return self.data["records"]

    def blob(self, key: str, expected_size: int | None = None) -> bytes:
        if not SHA_PATTERN.fullmatch(key):
            raise MigrationError("SHA-256 inválido.")
        path = self.directory / "blobs" / key
        if path.is_symlink() or not path.is_file():
            raise MigrationError(f"Archivo faltante: {key}")
        content = path.read_bytes()
        if sha(content) != key or (expected_size is not None and len(content) != expected_size):
            raise MigrationError(f"Archivo corrupto: {key}")
        return content


def read_snapshot(directory: Path) -> Snapshot:
    data = json.loads(
        (directory / "dataset.json").read_bytes(),
        object_pairs_hook=unique_pairs,
        parse_constant=invalid_constant,
        parse_float=reject_float,
    )
    validate_keys(data)
    if data["schema_version"] != 1 or checksum(data, "dataset_sha256") != data["dataset_sha256"]:
        raise MigrationError("Versión o hash de dataset inválido.")
    UUID(data["source_business_id"])
    if data.get("source_schema_version") != data.get("supported_schema_version"):
        raise MigrationError(
            "La versión del esquema requiere restauración y actualización con ManagerServer."
        )
    currency = data["base_currency"]
    if not re.fullmatch("[A-Z]{3}", currency["code"]) or not 0 <= currency["decimal_places"] <= 8:
        raise MigrationError("Moneda base inválida.")
    dbpath = directory / "snapshot.manager"
    if file_sha(dbpath) != data["snapshot_sha256"]:
        raise MigrationError("Hash de SQLite inválido.")
    snapshot = Snapshot(directory, data)
    records = snapshot.records
    counts = Counter(row["type_id"] for row in records)
    if counts != {row["type_id"]: row["count"] for row in data["type_counts"]}:
        raise MigrationError("Inventario de tipos inconsistente.")
    by_id = {row["id"]: row for row in records}
    if len(by_id) != len(records):
        raise MigrationError("Identificadores de origen duplicados.")
    with sqlite3.connect(dbpath.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise MigrationError("SQLite corrupto.")
        rows = db.execute("SELECT Key, ContentType, Timestamp, Content FROM Objects")
        checked = 0
        for key, type_id, ticks, content in rows:
            row = by_id.get(str(UUID(key)))
            if row is None or (
                row["type_id"] != str(UUID(type_id))
                or row["ticks"] != ticks
                or base64.b64decode(row["raw_content"], validate=True) != (content or b"")
                or checksum(row, "checksum") != row["checksum"]
            ):
                raise MigrationError(f"El objeto {key} difiere del snapshot.")
            checked += 1
        if checked != len(records):
            raise MigrationError("Conteo de objetos no coincide con SQLite.")
        changes = {row["id"]: row for row in data["changes"]}
        emails = {row["id"]: row for row in data["emails"]}

        def guid(value: str | None) -> str:
            return str(UUID(value)) if value else ZERO_UUID

        def binary(value: bytes | None) -> str | None:
            return base64.b64encode(value).decode() if value is not None else None

        for row in db.execute("SELECT * FROM Changes"):
            key = guid(row["Key"])
            expected_change = {
                "id": key,
                "object_id": guid(row["Object"]),
                "ticks": row["Timestamp"],
                "commit_id": guid(row["Commit"]),
                "actor": row["User"] or "",
                "before_type": guid(row["ContentTypeBefore"]),
                "after_type": guid(row["ContentTypeAfter"]),
                "before": binary(row["ContentBefore"]),
                "after": binary(row["ContentAfter"]),
            }
            actual_change = changes.get(key, {})
            if any(actual_change.get(field) != value for field, value in expected_change.items()):
                raise MigrationError(f"Cambio histórico difiere de SQLite: {key}")
        for row in db.execute("SELECT * FROM Emails"):
            key = guid(row["Key"])
            expected_email = {
                "id": key,
                "object_id": guid(row["Object"]),
                "sender": row["Sender"] or "",
                "recipient": row["Recipient"] or "",
                "subject": row["Subject"] or "",
                "body": row["Body"] or "",
                "content": row["Content"] or "",
                "filename": row["Filename"] or "",
                "ticks": row["Timestamp"],
                "seen_ticks": row["Seen"],
                "actor": row["User"] or "",
            }
            if emails.get(key) != expected_email:
                raise MigrationError(f"Correo histórico difiere de SQLite: {key}")
        for table, field in (("Changes", "changes"), ("Emails", "emails")):
            expected_ids = {guid(r[0]) for r in db.execute(f'SELECT Key FROM "{table}"')}
            actual_ids = [r["id"] for r in data[field]]
            if expected_ids != set(actual_ids) or len(actual_ids) != len(expected_ids):
                raise MigrationError(f"Inventario de {table} inconsistente.")
        media = {(r["kind"], r["id"]): r for r in data["media"]}
        media_count = 0
        for table in ("Images", "Blobs"):
            for row in db.execute(f'SELECT * FROM "{table}"'):
                content = row["Content"] or b""
                expected_media = {
                    "id": guid(row["Key"]),
                    "kind": table.lower(),
                    "sha256": sha(content),
                    "size": len(content),
                    "content_type": row["ContentType"] or "",
                    "name": row["Name"] or "" if table == "Blobs" else "",
                    "ticks": row["Timestamp"] if table == "Images" else 0,
                }
                if media.get((table.lower(), guid(row["Key"]))) != expected_media:
                    raise MigrationError("Metadatos o contenido multimedia difieren de SQLite.")
                media_count += 1
        if media_count != len(media) or len(media) != len(data["media"]):
            raise MigrationError("Inventario multimedia inconsistente.")
    inventory = {row["sha256"]: row["size"] for row in data["files"]}
    if len(inventory) != len(data["files"]):
        raise MigrationError("Archivos duplicados.")
    for key, size in inventory.items():
        snapshot.blob(key, size)
    for row in data["media"]:
        if inventory.get(row["sha256"]) != row["size"]:
            raise MigrationError("Referencia multimedia huérfana.")
    for row in records:
        if row["type"] == "attachment":
            key = base64.b64decode(row["data"]["sha256"] or "", validate=True).hex()
            if inventory.get(key) != row["data"]["size"]:
                raise MigrationError(f"Adjunto faltante o tamaño incorrecto: {row['id']}")
    return snapshot
