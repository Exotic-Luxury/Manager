"""PostgreSQL archive creation and isolated recovery with snapshot fingerprints."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import psycopg
from django.conf import settings
from psycopg import sql


class RecoveryError(Exception):
    pass


def connection_parameters(database: str | None = None) -> dict[str, Any]:
    config = settings.DATABASES["default"]
    return {
        "dbname": database or config["NAME"],
        "host": config["HOST"],
        "port": config["PORT"],
        "user": config["USER"],
        "password": config["PASSWORD"],
    }


def command_environment(database: str | None = None) -> dict[str, str]:
    values = connection_parameters(database)
    env = os.environ.copy()
    env.update(
        {
            "PGDATABASE": str(values["dbname"]),
            "PGHOST": str(values["host"]),
            "PGPORT": str(values["port"]),
            "PGUSER": str(values["user"]),
            "PGPASSWORD": str(values["password"]),
            "PGCONNECT_TIMEOUT": "10",
        }
    )
    return env


def call_pg(command: str, arguments: list[str], database: str | None = None) -> None:
    try:
        subprocess.run(
            [command, *arguments],
            env=command_environment(database),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=True,
            timeout=settings.BACKUP_COMMAND_TIMEOUT,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise RecoveryError(f"La ejecución de {command} no pudo completarse.") from exc


def fingerprints(connection: psycopg.Connection) -> dict[str, dict[str, str | int]]:
    """Stable row hashes within the transaction, using bounded Python memory."""
    connection.execute("SET LOCAL TIME ZONE 'UTC'")
    tables = connection.execute(
        "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname='public' ORDER BY tablename"
    ).fetchall()
    result: dict[str, dict[str, str | int]] = {}
    for index, (table,) in enumerate(tables):
        digest = hashlib.sha256()
        count = 0
        with connection.cursor(name=f"backup_fingerprint_{index}") as cursor:
            cursor.execute(
                sql.SQL(
                    "SELECT encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') FROM {} t ORDER BY 1"
                ).format(sql.Identifier("public", table))
            )
            while rows := cursor.fetchmany(5000):
                for (row_hash,) in rows:
                    digest.update(bytes.fromhex(row_hash))
                    count += 1
        result[table] = {"rows": count, "sha256": digest.hexdigest()}
    return result


def archive_checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def make_archive(path: Path) -> tuple[str, int, dict[str, dict[str, str | int]]]:
    """Use the same MVCC snapshot for both pg_dump and table fingerprints."""
    partial = path.with_suffix(".partial")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial.unlink(missing_ok=True)
    descriptor = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    try:
        with psycopg.connect(**connection_parameters()) as connection, connection.transaction():
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            snapshot = connection.execute("SELECT pg_export_snapshot()").fetchone()
            assert snapshot is not None
            call_pg(
                "pg_dump",
                [
                    "--format=custom",
                    "--no-owner",
                    "--no-acl",
                    f"--snapshot={snapshot[0]}",
                    f"--file={partial}",
                ],
            )
            fingerprint = fingerprints(connection)
        call_pg("pg_restore", ["--list", str(partial)])
        checksum = archive_checksum(partial)
        size = partial.stat().st_size
        if not size:
            raise RecoveryError("La copia generada está vacía.")
        os.replace(partial, path)
        return checksum, size, fingerprint
    finally:
        partial.unlink(missing_ok=True)


def assert_recovery_database(target: str) -> None:
    if (
        not re.fullmatch(r"exotic_recovery_[a-f0-9]{24}_[0-9]{1,5}", target)
        or target == connection_parameters()["dbname"]
    ):
        raise RecoveryError("El destino debe ser una nueva base de recuperación aislada.")


def create_recovery_database(target: str) -> None:
    assert_recovery_database(target)
    with psycopg.connect(**connection_parameters("postgres"), autocommit=True) as connection:
        if connection.execute("SELECT 1 FROM pg_database WHERE datname=%s", [target]).fetchone():
            raise RecoveryError("La base de recuperación ya existe.")
        connection.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(target)))


def drop_failed_database(target: str) -> None:
    assert_recovery_database(target)
    with psycopg.connect(**connection_parameters("postgres"), autocommit=True) as connection:
        connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(target)))


def restored_fingerprint(target: str) -> dict[str, dict[str, str | int]]:
    with psycopg.connect(**connection_parameters(target)) as connection, connection.transaction():
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return fingerprints(connection)


def upgrade_recovered_database(target: str) -> bool:
    """Upgrade only the isolated restored schema after its original data was fingerprinted."""
    assert_recovery_database(target)
    env = os.environ.copy()
    env["POSTGRES_DB"] = target
    try:
        result = subprocess.run(
            [sys.executable, "manage.py", "migrate", "--check"],
            cwd=settings.BASE_DIR,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=settings.BACKUP_COMMAND_TIMEOUT,
        )
        if result.returncode == 0:
            return False
        subprocess.run(
            [sys.executable, "manage.py", "migrate", "--noinput"],
            cwd=settings.BASE_DIR,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=True,
            timeout=settings.BACKUP_COMMAND_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RecoveryError("No se pudo actualizar el esquema de la copia recuperada.") from exc
    return True


def verify_recovered_database(target: str) -> dict[str, bool]:
    env = os.environ.copy()
    env["POSTGRES_DB"] = target
    checks = [
        "verify_ledger",
        "verify_trade",
        "verify_notes",
        "verify_treasury",
        "verify_stock",
        "verify_inventory_valuation",
        "verify_projects",
        "verify_reports",
        "verify_document_preferences",
        "verify_emails",
        "verify_bank_rules",
        "verify_custom_fields",
        "verify_specialized",
    ]
    results = {}
    for check in checks:
        try:
            subprocess.run(
                [sys.executable, "manage.py", check],
                cwd=settings.BASE_DIR,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                check=True,
                timeout=settings.BACKUP_COMMAND_TIMEOUT,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise RecoveryError(f"La verificación {check} de la base recuperada falló.") from exc
        results[check] = True
    return results


def recover_archive(path: Path, target: str, sha256: str, expected: dict) -> dict[str, Any]:
    if not path.is_file() or archive_checksum(path) != sha256:
        raise RecoveryError("La copia no coincide con el hash registrado.")
    create_recovery_database(target)
    try:
        call_pg(
            "pg_restore",
            [
                "--exit-on-error",
                "--single-transaction",
                "--no-owner",
                "--no-privileges",
                f"--dbname={target}",
                str(path),
            ],
            target,
        )
        actual = restored_fingerprint(target)
        if actual != expected:
            raise RecoveryError("La huella de las tablas restauradas difiere de la copia original.")
        return {
            "fingerprints_match": True,
            "table_count": len(actual),
            "schema_upgraded": upgrade_recovered_database(target),
            "checks": verify_recovered_database(target),
        }
    except BaseException:
        try:
            drop_failed_database(target)
        except Exception:
            pass
        raise
