"""Staging, resumable loads, financial acceptance and cutover."""

from __future__ import annotations

import base64
from calendar import monthrange
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any
from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone

from apps.attachments.models import Attachment, StoredFile
from apps.attachments.services import MODEL_RESOURCES
from apps.audit.models import AuditEntry
from apps.businesses.models import Business, BusinessMembership, Role
from apps.businesses.services import initialize_business
from apps.document_templates.registry import MODELS
from apps.emails.models import EmailMessage
from apps.integrations.models import WebhookSettings
from apps.legacy_import.administrative import ADMIN_TYPES, AdministrativeLoader
from apps.legacy_import.assets import ASSET_DOCUMENTS, ASSET_TYPES
from apps.legacy_import.bank_rules import RULE_TYPES, BankRuleLoader
from apps.legacy_import.catalogs import CatalogLoader, persisted
from apps.legacy_import.charges import CHARGE_TYPES
from apps.legacy_import.context import migration_scope
from apps.legacy_import.dataset import ZERO_UUID, MigrationError, Snapshot, amount, sha, ticks_datetime
from apps.legacy_import.documents import CASH, COMMERCIAL, NOTES, OPENING, STOCK, DocumentLoader
from apps.legacy_import.metadata import FIELD_TYPES, REPORTS, MetadataLoader
from apps.legacy_import.models import ImportCheckpoint, ImportIssue, ImportRun, LegacyObjectMap
from apps.legacy_import.payroll import PARTY_TYPES, PAYROLL_DOCUMENTS, PAYROLL_ITEMS
from apps.legacy_import.presentation import EMAIL_TYPES, FOOTER_TYPES, PresentationLoader
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.subledgers import SUBLEDGER_TYPES
from apps.users.models import User

CREDENTIAL_TYPES = {"email_settings", "access_token"}
TECHNICAL = {"schema", "tabs", "lock_date", "business_details", "base_currency", "starting_exchange_rates", "withholding_tax", *CREDENTIAL_TYPES, *EMAIL_TYPES}
SUPPORTED = {
    *TECHNICAL,
    *FOOTER_TYPES,
    *RULE_TYPES,
    *ASSET_TYPES,
    *ASSET_DOCUMENTS,
    *PARTY_TYPES,
    *PAYROLL_DOCUMENTS,
    *PAYROLL_ITEMS,
    *SUBLEDGER_TYPES,
    "investment_market_price",
    *CHARGE_TYPES,
    *ADMIN_TYPES,
    *COMMERCIAL,
    *NOTES,
    *CASH,
    *OPENING,
    *STOCK,
    "production_order",
    "custom_inventory_location",
    "inventory_unit_cost",
    *FIELD_TYPES,
    *REPORTS,
    "user_permissions",
    "journal_entry",
    "customer",
    "supplier",
    "inventory_item",
    "inventory_kit",
    "non_inventory_item",
    "division",
    "project",
    "foreign_currency",
    "exchange_rate",
    "tax_code",
    "bank_or_cash_account",
    "inter_account_transfer",
    "bank_reconciliation",
    "balance_sheet_group",
    "profit_and_loss_statement_group",
    "attachment",
}


def safe_types(snapshot: Snapshot) -> set[str]:
    return SUPPORTED | {row["type"] for row in snapshot.data["accounts"]}


def record_payload(row: dict[str, Any], supported: set[str]) -> dict[str, Any]:
    preserved = {key: value for key, value in row.items() if key != "raw_content"}
    if row["type"] in CREDENTIAL_TYPES or row["type"] not in supported:
        preserved["data"] = None
    return preserved


def operational_manifest(snapshot: Snapshot) -> dict[str, Any]:
    manifest = {key: value for key, value in snapshot.data.items() if key not in ("records", "changes")}
    known = {row["type_id"]: row["type"] for row in snapshot.records}
    supported = safe_types(snapshot) - CREDENTIAL_TYPES
    history = []
    for row in snapshot.data["changes"]:
        values = {key: value for key, value in row.items() if key not in ("before", "after")}
        for side in ("before", "after"):
            raw = row[side]
            values[side + "_sha256"] = sha(base64.b64decode(raw)) if raw is not None else None
            kind = row.get(side + "_kind") or known.get(row[side + "_type"])
            if kind not in supported:
                values[side + "_values"] = None
        history.append(values)
    manifest["changes"] = history
    return manifest


def coverage(snapshot: Snapshot) -> list[dict[str, Any]]:
    result = []
    if not snapshot.data.get("official_reports") or not snapshot.data.get("source_as_of"):
        result.append(
            {
                "code": "official_reference_missing",
                "object_id": None,
                "detail": "Informes oficiales de ManagerServer",
            }
        )
    else:
        reports = snapshot.data["official_reports"]
        report_dates = [row["as_of"] for row in reports]
        source_date = snapshot.data["source_as_of"]
        expected_document_ids = {
            row["id"]
            for row in snapshot.records
            if row["type"] in set(COMMERCIAL) | set(CASH) | set(NOTES) and not row["prototype"]
            and not (row["type"] == "sales_order" and not (row["data"] or {}).get("lines"))
        }
        official_document_ids = [row["document_id"] for row in snapshot.data.get("official_documents", [])]
        if (
            len(report_dates) != len(set(report_dates))
            or source_date != max(report_dates)
            or not expected_document_ids <= set(official_document_ids)
            or set(official_document_ids) - expected_document_ids - {
                row["id"] for row in snapshot.records
                if row["type"] == "sales_order" and not row["prototype"] and not (row["data"] or {}).get("lines")
            }
            or len(official_document_ids) != len(expected_document_ids)
        ):
            result.append(
                {
                    "code": "official_reference_incomplete",
                    "object_id": None,
                    "detail": "Inventario de informes o vistas de documentos",
                }
            )
    for kind, official_key in (("inter_account_transfer", "official_transfers"),
                               ("bank_reconciliation", "official_bank_reconciliations")):
        expected = {row["id"] for row in snapshot.records if row["type"] == kind and not row["prototype"]}
        actual = [row["document_id"] for row in snapshot.data.get(official_key, [])]
        if expected != set(actual) or len(actual) != len(expected):
            result.append({"code": "official_treasury_reference_missing", "object_id": None, "detail": kind})
        if kind == "bank_reconciliation" and expected:
            if any("clear_date" not in line for line in snapshot.data["postings"] if line.get("bank_id")):
                result.append({"code": "bank_clearance_history_missing", "object_id": None, "detail": kind})
            for row in snapshot.data.get(official_key, []):
                if amount(row["difference"]):
                    result.append({"code": "bank_reconciliation_unresolved", "object_id": row["document_id"], "detail": row["difference"]})
    accounts = {row["id"] for row in snapshot.data["accounts"]}
    for row in snapshot.records:
        if row["type"] not in SUPPORTED and row["id"] not in accounts:
            result.append({"code": "unsupported_type", "object_id": row["id"], "detail": row["type"]})
        elif row["prototype"] and row["type"] not in TECHNICAL and row["id"] not in accounts:
            result.append({"code": "unsupported_prototype", "object_id": row["id"], "detail": row["type"]})
    if any(row['type'] in ASSET_TYPES and not row['prototype'] for row in snapshot.records):
        dates={report['as_of'] for report in snapshot.data.get('official_reports',[])}
        asset_dates=[report['as_of'] for report in snapshot.data.get('official_assets',[])]
        if dates!=set(asset_dates) or len(asset_dates)!=len(set(asset_dates)):
            result.append({'code':'official_asset_reference_missing','object_id':None,'detail':'Activos históricos'})
        source_documents = {document["id"] for document in snapshot.data["documents"]}
        for row in snapshot.records:
            data = row["data"] or {}
            if row["type"] in ASSET_TYPES and data.get("disposal_date") and (data.get("disposed_fixed_asset") or data.get("disposed_intangible_asset")) and row["id"] not in source_documents:
                result.append({"code":"asset_disposal_reference_missing","object_id":row["id"],"detail":"Se requiere la exportación contable de la disposición"})
    if any(row["type"] in PARTY_TYPES and not row["prototype"] for row in snapshot.records):
        dates={report["as_of"] for report in snapshot.data.get("official_reports",[])}
        payroll_dates=[report["as_of"] for report in snapshot.data.get("official_payroll",[])]
        if dates!=set(payroll_dates) or len(payroll_dates)!=len(set(payroll_dates)):
            result.append({"code":"official_payroll_reference_missing","object_id":None,"detail":"Nómina y acreedores históricos"})
    if any(row["type"] == "investment_market_price" and not row["prototype"] for row in snapshot.records):
        if "investment_values" not in snapshot.data:
            result.append({"code":"investment_valuation_reference_missing","object_id":None,"detail":"Se requiere exportar las valoraciones históricas con el motor original"})
    inventory_ids = {row["id"] for row in snapshot.records if row["type"] in ("inventory_item", "inventory_kit")}
    inventory_activity = False
    for row in snapshot.records:
        kind, data = row["type"], row["data"] or {}
        if row["prototype"]:
            continue
        items = any((line.get("item") or line.get("inventory_item")) in inventory_ids for line in data.get("lines") or [])
        if kind in STOCK or kind in ("inventory_unit_cost", "production_order", "inventory_item_starting_balance") or (kind in ("sales_invoice", "purchase_invoice", "payment", "receipt", "journal_entry", "credit_note", "debit_note") and items):
            inventory_activity = True
        if kind in ("payment", "receipt", "journal_entry") and items:
            result.append({"code": "inventory_movement_p1", "object_id": row["id"], "detail": kind})
        if kind in NOTES and items and not data.get("sales_invoice" if kind == "credit_note" else "purchase_invoice"):
            result.append({"code":"inventory_note_unlinked", "object_id":row["id"], "detail":kind})
        if kind in STOCK and (not data.get("reference") or
                              data.get("tax_code") or data.get("division") or data.get("fixed_asset")):
            result.append({"code": "inventory_stock_variant", "object_id": row["id"], "detail": kind})
    record_types = {row["id"]: row["type"] for row in snapshot.records}
    inventory_accounts = {row["id"] for row in snapshot.data["accounts"] if row["inventory"]}
    for line in snapshot.data["postings"]:
        if line.get("inventory_item_id") and line["account_id"] in inventory_accounts and record_types.get(line["document_id"]) not in (
            *STOCK, *NOTES, "production_order", "inventory_item_starting_balance", "purchase_invoice", "sales_invoice", "purchase_order", "sales_order", "purchase_quote", "sales_quote"
        ):
            inventory_activity = True
            if not any(issue["object_id"] == line["document_id"] and issue["code"] == "inventory_movement_p1" for issue in result):
                result.append({"code":"inventory_movement_p1", "object_id":line["document_id"], "detail":record_types.get(line["document_id"])})
    if inventory_activity:
        expected_dates = {report["as_of"] for report in snapshot.data.get("official_reports", [])}
        inventory_dates = [report["as_of"] for report in snapshot.data.get("official_inventory", [])]
        if (not expected_dates or set(inventory_dates) != expected_dates or len(inventory_dates) != len(expected_dates) or
                any("inventory_item_id" not in line or "quantity_on_hand" not in line or "quantity" not in line
                    for line in snapshot.data["postings"])):
            result.append({"code": "official_inventory_reference_missing", "object_id": None, "detail": "Inventario histórico"})
    project_ids = {row["id"] for row in snapshot.records if row["type"] == "project" and not row["prototype"]}
    if project_ids:
        actual = [row["project_id"] for row in snapshot.data.get("official_projects", [])]
        if set(actual) != project_ids or len(actual)!=len(project_ids) or any("project_id" not in line for line in snapshot.data["postings"]):
            result.append({"code":"official_project_reference_missing", "object_id":None, "detail":"Proyectos"})
        for line in snapshot.data["postings"]:
            if line.get("project_id") and record_types.get(line["document_id"]) not in (
                "sales_invoice", "purchase_invoice", "credit_note", "debit_note", "receipt", "payment", "journal_entry", "inventory_write_off", "payslip", "expense_claim"
            ):
                result.append({"code":"project_source_variant", "object_id":line["document_id"], "detail":record_types.get(line["document_id"])})
    for failure in snapshot.data["failures"]:
        result.append({"code": "decoder_failure", "object_id": failure.get("id"), "detail": failure["error"]})
    return result


@contextmanager
def import_lock(source_id: UUID) -> Iterator[None]:
    # Keep an exclusive session lock across independently committed checkpoints.
    key = int.from_bytes(source_id.bytes[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        if not cursor.fetchone()[0]:
            raise MigrationError("Ya existe una carga de esta empresa en curso.")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


def permit_database_migration(business_id: UUID) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business_id)])


def stage(snapshot: Snapshot, target_id: UUID, actor: User) -> ImportRun:
    source = snapshot.data
    source_id = UUID(source["source_business_id"])
    manifest = operational_manifest(snapshot)
    supported = safe_types(snapshot)
    with transaction.atomic():
        permit_database_migration(target_id)
        existing = ImportRun.objects.filter(source_business_id=source_id).first()
        if existing:
            if existing.business_id != target_id:
                raise MigrationError("El origen ya tiene una empresa destino en esta base.")
            ignored = {
                "exported_at",
                "dataset_sha256",
                "source_file_sha256",
                "snapshot_sha256",
                "records",
                "account_mapping",
                "currency_mapping",
            }
            old_manifest = {k: v for k, v in existing.manifest.items() if k not in ignored}
            new_manifest = {k: v for k, v in manifest.items() if k not in ignored}
            if existing.dataset_sha256 != source["dataset_sha256"]:
                previous = {
                    str(row.source_object_id): row.source_checksum for row in existing.object_maps.all()
                }
                new = {r["id"]: r["checksum"] for r in snapshot.records}
                different = (
                    sum(previous[k] != new[k] for k in previous.keys() & new.keys()),
                    len(new.keys() - previous.keys()),
                    len(previous.keys() - new.keys()),
                )
                if not any(different) and old_manifest == new_manifest:
                    return existing
                raise MigrationError(
                    f"Snapshot diferente: {different[0]} cambios, {different[1]} altas, {different[2]} bajas. "
                    "Use una base de precarga aislada para la reconstrucción completa."
                )
            return existing
        if Business.objects.filter(pk=target_id).exists():
            raise MigrationError("El destino debe ser una empresa nueva para preservar su contabilidad.")
        business = Business.objects.create(
            id=target_id,
            name=source["source_business_name"],
            currency_code=source["base_currency"]["code"],
            migration_status="importing",
        )
        # The global currency catalogue may already contain the code; validate precision when loading.
        initialize_business(business)
        BusinessMembership.objects.create(business=business, user=actor, role=Role.OWNER)
        WebhookSettings.objects.filter(business=business).update(delivery_paused=True)
        run = ImportRun.objects.create(
            business=business,
            source_business_id=source_id,
            snapshot_sha256=source["snapshot_sha256"],
            dataset_sha256=source["dataset_sha256"],
            source_version=source["decoder_version"],
            actor=actor,
            manifest=manifest,
        )
        LegacyObjectMap.objects.bulk_create(
            [
                LegacyObjectMap(
                    run=run,
                    business=business,
                    source_business_id=source_id,
                    source_type_id=row["type_id"],
                    source_object_id=row["id"],
                    source_type=row["type"],
                    source_checksum=row["checksum"],
                    legacy_timestamp_ticks=row["ticks"],
                    payload=record_payload(row, supported),
                )
                for row in snapshot.records
            ],
            batch_size=1000,
        )
        ImportCheckpoint.objects.create(
            run=run, business=business, phase="staging", processed=len(snapshot.records)
        )
        return run


def archival(run: ImportRun, snapshot: Snapshot) -> None:
    loader = CatalogLoader(run, run.actor)
    business = run.business
    for row in run.manifest["changes"]:
        source_id = row["object_id"]
        mapped = loader.rows.get(source_id)
        before_type, after_type = row["before_type"], row["after_type"]
        action = (
            "legacy_created"
            if before_type == ZERO_UUID
            else "legacy_deleted"
            if after_type == ZERO_UUID
            else "legacy_updated"
        )
        resource = (
            mapped.destination_model.split(".")[0] if mapped and mapped.destination_model else "legacy_import"
        )
        historical = AuditEntry.objects.create(
            business=business,
            actor=None,
            resource=resource,
            action=action,
            object_id=mapped.destination_id if mapped and mapped.destination_id else UUID(source_id),
            legacy_commit_id=row["commit_id"],
            legacy_change_id=row["id"],
            legacy_timestamp_ticks=row["ticks"],
            legacy_actor=row["actor"],
            before=row["before_values"],
            after=row["after_values"],
        )
        if timestamp := ticks_datetime(row["ticks"]):
            AuditEntry.objects.filter(pk=historical.pk).update(created_at=timestamp)
    doc_resources={label.lower():resource for resource,label in MODELS.items()}
    for row in run.manifest["emails"]:
        mapped=loader.rows.get(row['object_id'])
        resource=doc_resources.get(mapped.destination_model,'') if mapped else ''
        EmailMessage.objects.create(
            document_resource=resource,
            document_id=mapped.destination_id if resource and mapped else None,
            business=business,
            legacy_id=row["id"],
            source_object_id=None if row["object_id"] == ZERO_UUID else row["object_id"],
            sender=row["sender"],
            recipient=row["recipient"],
            subject=row["subject"],
            body=row["body"],
            legacy_content=row["content"],
            filename=row["filename"],
            legacy_actor=row["actor"],
            legacy_timestamp_ticks=row["ticks"],
            sent_at=ticks_datetime(row["ticks"]),
            seen_ticks=row["seen_ticks"],
        )
    files = {}
    for row in run.manifest["files"]:
        content = snapshot.blob(row["sha256"], row["size"])
        files[row["sha256"]] = StoredFile.objects.create(
            business=business, sha256=row["sha256"], size=row["size"], content=content
        )
    for row in run.manifest["media"]:
        Attachment.objects.create(
            business=business,
            file=files[row["sha256"]],
            name=row["name"] or row["id"],
            kind=row["kind"],
            content_type=row["content_type"],
            legacy_id=row["id"],
            legacy_timestamp_ticks=row["ticks"],
        )
    for row in loader.of_type("attachment"):
        data = loader.data(row)
        key = base64.b64decode(data["sha256"], validate=True).hex()
        name = (data["name"] or "archivo").replace("\\", "/").split("/")[-1]
        original = loader.rows.get(data.get("object") or "")
        resource = MODEL_RESOURCES.get(original.destination_model, "") if original and original.destination_id else ""
        target = persisted(
            Attachment,
            id=loader.destination_id(Attachment, str(row.source_object_id)),
            business=business,
            file=files[key],
            name=name,
            kind="attachment",
            legacy_id=row.source_object_id,
            source_object_id=data.get("object"),
            document_resource=resource,
            document_id=original.destination_id if resource and original else None,
            legacy_timestamp_ticks=row.legacy_timestamp_ticks,
        )
        loader.link(row, target)
    for row in loader.rows.values():
        if row.status != "staged":
            continue
        if row.source_type in TECHNICAL:
            row.status = "archived"
            row.save(update_fields=["status", "updated_at"])


def finalize_catalogs(run: ImportRun) -> None:
    from django.apps import apps

    loader = CatalogLoader(run, run.actor)
    for row in loader.rows.values():
        data = row.payload["data"]
        disposed = data and data.get("disposal_date") and (data.get("disposed_fixed_asset") or data.get("disposed_intangible_asset"))
        if row.destination_id and data and (data.get("inactive") or disposed):
            model = apps.get_model(row.destination_model)
            if any(field.name == "is_active" for field in model._meta.fields):
                model._default_manager.filter(business=run.business, pk=row.destination_id).update(
                    is_active=False
                )


def run_phase(run: ImportRun, phase: str, work: Callable[[], None]) -> None:
    with transaction.atomic():
        Business.objects.select_for_update().get(pk=run.business_id)
        permit_database_migration(run.business_id)
        if run.checkpoints.filter(phase=phase).exists():
            return
        work()
        ImportCheckpoint.objects.create(
            run=run,
            business=run.business,
            phase=phase,
            processed=run.object_maps.filter(status__in=["loaded", "archived"]).count(),
        )
        # Execute all deferred posting constraints before recording the committed checkpoint.
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def cutoffs(run: ImportRun) -> list[date]:
    if run.manifest.get("official_reports"):
        return sorted(date.fromisoformat(row["as_of"]) for row in run.manifest["official_reports"])
    days = [date.fromisoformat(row["date"]) for row in run.manifest["postings"]]
    years = {day.year for day in days if day.year > 1}
    latest = max([timezone.localdate(), *days])
    selected = {date(year, 12, 31) for year in years if year < latest.year} | {latest}
    base_id = run.manifest["base_currency"]["id"]
    for line in run.manifest["postings"]:
        if line["transaction_currency_id"] and line["transaction_currency_id"] != base_id:
            day = date.fromisoformat(line["date"])
            if day.year > 1:
                selected.add(min(latest, date(day.year, day.month, monthrange(day.year, day.month)[1])))
    if lock_date := CatalogLoader(run, run.actor).lock_date():
        selected.add(lock_date)
    return sorted(selected)


def load_snapshot(snapshot: Snapshot, target: UUID, actor: User) -> ImportRun:
    if not actor.is_superuser or not actor.is_active:
        raise MigrationError("El actor ETL debe ser un superusuario activo.")
    with import_lock(UUID(snapshot.data["source_business_id"])):
        run = stage(snapshot, target, actor)
        if run.status in ("reconciled", "activated", "frozen"):
            return run
        issues = coverage(snapshot)
        if issues:
            for issue in issues:
                ImportIssue.objects.get_or_create(run=run, business=run.business, **issue)
            ImportRun.objects.filter(pk=run.pk).update(status="blocked")
            raise MigrationError(f"Cobertura incompleta: {len(issues)} incidencias. Ejecución {run.pk}.")
        run.actor = actor
        run.status = "loading"
        run.save(update_fields=["status", "actor", "updated_at"])
        with migration_scope(run.business_id):
            try:
                run_phase(run, "catalogs", lambda: CatalogLoader(run, actor).load())
                run.refresh_from_db()
                run_phase(run, "metadata", lambda: MetadataLoader(run, actor).load_metadata())
                run_phase(run, "documents", lambda: DocumentLoader(run, actor).load_documents())
                run_phase(run, "administration", lambda: AdministrativeLoader(run, actor).load_administration())
                run_phase(run, "document_preferences", lambda: PresentationLoader(run, actor).load_preferences())
                run_phase(run, "bank_rules", lambda: BankRuleLoader(run, actor).load_bank_rules())
                run_phase(run, "archive", lambda: archival(run, snapshot))
                run_phase(run, "extended_custom_fields", lambda: MetadataLoader(run, actor).load_extended_fields())
                run_phase(run, "catalog_status", lambda: finalize_catalogs(run))
                run_phase(run, "modules", lambda: MetadataLoader(run, actor).apply_modules())
                with transaction.atomic():
                    Business.objects.select_for_update().get(pk=run.business_id)
                    permit_database_migration(run.business_id)
                    results = [reconcile(run, cutoff) for cutoff in cutoffs(run)]
                    run.reconciliation = {"periods": results, "matches": all(r["matches"] for r in results)}
                    if not run.reconciliation["matches"]:
                        run.status = "blocked"
                        run.save(update_fields=["reconciliation", "status", "updated_at"])
                    else:
                        run.status = "reconciled"
                        run.save(update_fields=["reconciliation", "status", "updated_at"])
                        run.checkpoints.get_or_create(
                            business=run.business,
                            phase="reconciliation",
                            defaults={"processed": run.object_maps.count()},
                        )
                        Business.objects.filter(pk=run.business_id).update(migration_status="ready")
                if run.status != "reconciled":
                    raise MigrationError("La conciliación histórica no es exacta.")
            except Exception as exc:
                ImportRun.objects.filter(pk=run.pk).update(status="blocked")
                ImportIssue.objects.create(
                    run=run, business=run.business, code="load_failed", detail=str(exc)[:2000]
                )
                raise
            else:
                run.issues.update(resolved=True)
        return run


def activate(run: ImportRun, actor: User, approval_reference: str) -> None:
    if not actor.is_superuser or not actor.is_active or not approval_reference.strip():
        raise MigrationError("Se requiere un administrador y referencia de aprobación de corte.")
    with import_lock(run.source_business_id), transaction.atomic():
        business = Business.objects.select_for_update().get(pk=run.business_id)
        permit_database_migration(run.business_id)
        run.refresh_from_db()
        if run.status != "reconciled" or business.migration_status != "ready":
            raise MigrationError("La empresa debe estar conciliada y pendiente de corte.")
        results = [reconcile(run, cutoff) for cutoff in cutoffs(run)]
        if not all(row["matches"] for row in results):
            raise MigrationError("La conciliación cambió desde la aprobación.")
        from apps.recurring_transactions.models import RecurringSchedule

        owner = BusinessMembership.objects.filter(business=business, role=Role.OWNER, user__is_active=True).select_related("user").first()
        RecurringSchedule.objects.filter(business=business, occurrences__isnull=True).update(created_by=owner.user if owner else actor)
        business.migration_status = "active"
        business.save(update_fields=["migration_status", "updated_at"])
        run.status = "activated"
        run.reconciliation = {"periods": results, "matches": True, "approval_reference": approval_reference}
        run.save(update_fields=["status", "reconciliation", "updated_at"])
        AuditEntry.objects.create(
            business=business,
            actor=actor,
            resource="audit",
            action="legacy_cutover",
            object_id=run.pk,
            after={"approval_reference": approval_reference},
        )


def freeze(run: ImportRun, actor: User, reason: str) -> None:
    """Close the operational write window without deleting data or replaying documents."""
    if not actor.is_superuser or not actor.is_active or not reason.strip():
        raise MigrationError("Se requiere un administrador y motivo de congelación.")
    with import_lock(run.source_business_id), transaction.atomic():
        business = Business.objects.select_for_update().get(pk=run.business_id)
        permit_database_migration(run.business_id)
        run.refresh_from_db()
        if run.status != "activated" or business.migration_status != "active":
            raise MigrationError("Solo se congela una empresa que haya completado el corte.")
        WebhookSettings.objects.filter(business=business).update(delivery_paused=True)
        business.migration_status = "importing"
        business.save(update_fields=["migration_status", "updated_at"])
        run.status = "frozen"
        run.save(update_fields=["status", "updated_at"])
        AuditEntry.objects.create(
            business=business,
            actor=actor,
            resource="audit",
            action="legacy_frozen",
            object_id=run.pk,
            after={"reason": reason},
        )
