"""Back up an isolated staging database, restore to a fresh database and verify every table."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

FINGERPRINT_SQL = r"""
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL TIME ZONE 'UTC';
SELECT format(
  'SELECT %L, count(*), encode(sha256(convert_to(coalesce(string_agg(row_digest, '''' ORDER BY row_digest), ''''), ''UTF8'')), ''hex'') FROM (SELECT encode(sha256(convert_to(row_to_json(t)::text, ''UTF8'')), ''hex'') AS row_digest FROM %I.%I AS t) AS d;',
  table_name, table_schema, table_name
)
FROM information_schema.tables
WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
ORDER BY table_name
\gexec
SELECT 'sequence.' || sequencename, coalesce(last_value::text, 'null'), increment_by
FROM pg_sequences WHERE schemaname = 'public' ORDER BY sequencename;
COMMIT;
"""


class Staging:
    def __init__(self, env: Path, qualification: bool):
        self.command = [
            "docker", "compose", "--env-file", str(env.resolve()), "-f", "infra/compose.staging.yaml"
        ]
        if qualification:
            self.command += ["-f", "infra/compose.qualification.yaml"]

    def run(self, *args: str, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([*self.command, *args], check=True, **kwargs)

    def postgres(self, *args: str, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        return self.run("exec", "-T", "postgres", *args, **kwargs)

    def database(self) -> str:
        source = self.postgres("printenv", "POSTGRES_DB", stdout=subprocess.PIPE).stdout.decode().strip()
        if source != "exoticmanager_staging":
            raise ValueError("Este ensayo requiere la base aislada exoticmanager_staging.")
        return source

    def fingerprint(self, database: str) -> dict[str, list[str]]:
        output = self.postgres(
            "sh", "-ec", 'psql -X -qAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"', "psql", database,
            input=FINGERPRINT_SQL.encode(), stdout=subprocess.PIPE,
        ).stdout.decode()
        return {key: [count, digest] for key, count, digest in (line.split("|") for line in output.splitlines())}

    def verify(self, database: str, business_id: str) -> dict[str, str]:
        last_posting = self.postgres(
            "sh", "-ec",
            'psql -X -qAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1" -c "SELECT COALESCE(MAX(effective_date), CURRENT_DATE)::text FROM ledger_posting"',
            "psql", database, stdout=subprocess.PIPE,
        ).stdout.decode().strip()
        checks = {
            "ledger": ["verify_ledger"],
            "trade": ["verify_trade"],
            "notes": ["verify_notes"],
            "treasury": ["verify_treasury"],
            "reports": ["verify_reports"],
            "reports_all_movements": ["verify_reports", "--date-to", last_posting],
            "stock": ["verify_stock"],
            "valuation": ["verify_inventory_valuation"],
            "projects": ["verify_projects"],
            "document_preferences": ["verify_document_preferences"],
            "email": ["verify_emails"],
            "bank_rules": ["verify_bank_rules"],
            "custom_fields": ["verify_custom_fields"],
            "specialized": ["verify_specialized"],
            "legacy": ["legacy_reconcile", "--business-id", business_id],
        }
        verified = {}
        for name, args in checks.items():
            result = self.run(
                "exec", "-T", "-e", f"POSTGRES_DB={database}", "web1",
                "python", "manage.py", *args, stdout=subprocess.PIPE,
            )
            verified[name] = result.stdout.decode().strip()
        return verified


def qualify(staging: Staging, target: str, backup: Path, business_id: str) -> dict[str, Any]:
    source = staging.database()
    if not re.fullmatch(r"exoticmanager_staging_restore_[a-z0-9_]{1,35}", target):
        raise ValueError("Seleccione una base nueva exoticmanager_staging_restore_<identificador>.")
    backup.parent.mkdir(parents=True, exist_ok=True)
    if backup.exists():
        raise FileExistsError(backup)
    running = set(staging.run("ps", "--services", "--status", "running", stdout=subprocess.PIPE).stdout.decode().splitlines())
    writers = sorted(running & {"web1", "web2", "worker", "email_worker", "backup_worker"})
    try:
        if writers:
            staging.run("stop", *writers)
        cutoff = datetime.now(UTC).isoformat()
        started = perf_counter()
        descriptor = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            staging.postgres("sh", "-ec", 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"', stdout=stream)
        backup_seconds = perf_counter() - started
        with backup.open("rb") as archive:
            staging.postgres("pg_restore", "--list", stdin=archive, stdout=subprocess.DEVNULL)
        with backup.open("rb") as archive:
            digest = hashlib.file_digest(archive, "sha256").hexdigest()
        original = staging.fingerprint(source)
        started = perf_counter()
        staging.postgres("sh", "-ec", 'createdb -U "$POSTGRES_USER" "$1"', "createdb", target)
        with backup.open("rb") as stream:
            staging.postgres(
                "sh", "-ec",
                'pg_restore --exit-on-error --no-owner --no-privileges -U "$POSTGRES_USER" -d "$1"',
                "pg_restore", target, stdin=stream,
            )
        restoration_seconds = perf_counter() - started
        restored = staging.fingerprint(target)
        if original != restored:
            unequal = sorted(name for name in original.keys() | restored.keys() if original.get(name) != restored.get(name))
            raise RuntimeError(f"Las siguientes tablas o secuencias difieren: {unequal}")
    finally:
        if writers:
            staging.run("start", *writers)
    started_verification = perf_counter()
    verification = staging.verify(target, business_id)
    source_verification = staging.verify(source, business_id)
    return {
        "source_database": source, "target_database": target, "cutoff_utc": cutoff,
        "backup_bytes": backup.stat().st_size, "backup_sha256": digest,
        "backup_seconds": round(backup_seconds, 2), "restore_seconds": round(restoration_seconds, 2),
        "verification_seconds": round(perf_counter() - started_verification, 2),
        "tables": sum(not name.startswith("sequence.") for name in original),
        "sequences": sum(name.startswith("sequence.") for name in original),
        "fingerprints": original, "fingerprints_match": True,
        "restored_verification": verification, "source_verification": source_verification,
        "passed": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, required=True)
    parser.add_argument("--qualification", action="store_true")
    parser.add_argument("--target", required=True)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--business-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = qualify(Staging(args.env, args.qualification), args.target, args.backup, args.business_id)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(f"Restauración verificada: {result['tables']} tablas; {result['backup_bytes']} bytes.")


if __name__ == "__main__":
    main()
