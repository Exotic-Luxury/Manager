from datetime import date
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business
from apps.businesses.models import Business
from apps.common.catalog import get_locked_record, validate_instance
from apps.journal_entries.models import JournalEntry, JournalEntryLine, JournalStatus
from apps.ledger.models import SourceKind
from apps.ledger.services import LineInput, post_document, reverse_posting
from apps.users.models import User


def snapshot(entry: JournalEntry) -> dict[str, Any]:
    return {**model_snapshot(entry), "lines": [model_snapshot(line) for line in entry.lines.all()]}


def audit_journal(
    entry: JournalEntry, actor: User, action: str, before: dict[str, Any] | None = None
) -> None:
    record_change(
        business=entry.business,
        actor=actor,
        resource="journal_entries",
        object_id=entry.pk,
        version=entry.version,
        action=action,
        before=before,
        after=None if action == "deleted" else snapshot(entry),
        event_type=f"journal_entry_{action}",
    )


def replace_lines(entry: JournalEntry, lines: list[dict[str, Any]]) -> None:
    if len(lines) > 200:
        raise ValidationError("El asiento admite un máximo de 200 partidas.")
    from apps.custom_fields.extended_values import restore_line_fields, snapshot_line_fields
    preserved = snapshot_line_fields(entry, lines)
    entry.lines.all().delete()
    for position, payload in enumerate(lines, 1):
        data = dict(payload)
        source_id = data.pop("line_id", None)
        line = JournalEntryLine(business=entry.business, journal_entry=entry, position=position, **data)
        validate_instance(line)
        line.save()
        restore_line_fields(line, source_id, preserved)


@transaction.atomic
def create_journal(
    *, business: Business, actor: User, entry_date: date, description: str, lines: list[dict[str, Any]]
) -> JournalEntry:
    business = lock_business(actor, business, "journal_entries")
    entry = JournalEntry.objects.create(
        business=business, entry_date=entry_date, description=description, created_by=actor
    )
    replace_lines(entry, lines)
    audit_journal(entry, actor, "created")
    return entry


def draft(entry: JournalEntry) -> None:
    if entry.status != JournalStatus.DRAFT:
        raise ValidationError("Solo los borradores pueden modificarse o eliminarse.")


@transaction.atomic
def update_journal(
    *, business: Business, actor: User, entry_id: UUID, version: int, data: dict[str, Any]
) -> JournalEntry:
    business = lock_business(actor, business, "journal_entries")
    entry = get_locked_record(JournalEntry, business, entry_id, version)
    draft(entry)
    before = snapshot(entry)
    lines = data.get("lines")
    fields = {key: value for key, value in data.items() if key != "lines" and getattr(entry, key) != value}
    if lines is not None:
        current = list(entry.lines.all())
        if len(current) == len(lines) and all(
            all(getattr(existing, key) == value for key, value in incoming.items())
            for existing, incoming in zip(current, lines, strict=True)
        ):
            lines = None
    if not fields and lines is None:
        return entry
    for field, value in fields.items():
        setattr(entry, field, value)
    entry.version += 1
    validate_instance(entry)
    entry.save(update_fields=[*fields, "version", "updated_at"])
    if lines is not None:
        replace_lines(entry, lines)
    audit_journal(entry, actor, "updated", before)
    return entry


@transaction.atomic
def delete_journal(*, business: Business, actor: User, entry_id: UUID, version: int) -> None:
    business = lock_business(actor, business, "journal_entries")
    entry = get_locked_record(JournalEntry, business, entry_id, version)
    draft(entry)
    before = snapshot(entry)
    entry.version += 1
    audit_journal(entry, actor, "deleted", before)
    entry.delete()


def ledger_input(line: Any) -> LineInput:
    return LineInput(
        source_line_id=line.pk,
        account_id=line.account_id,
        currency_id=line.currency_id,
        debit=line.debit,
        credit=line.credit,
        division_id=line.division_id,
        project_id=getattr(line, "project_id", None),
        description=line.description,
        position=line.position,
    )


@transaction.atomic
def post_journal(
    *, business: Business, actor: User, entry_id: UUID, version: int, legacy_reference: str | None = None
) -> JournalEntry:
    business = lock_business(actor, business, "journal_entries")
    entry = get_locked_record(JournalEntry, business, entry_id, version)
    draft(entry)
    before = snapshot(entry)
    posting = post_document(
        business=business,
        actor=actor,
        resource="journal_entries",
        source_kind=SourceKind.JOURNAL_ENTRY,
        document_id=entry.pk,
        effective_date=entry.entry_date,
        description=entry.description,
        lines=[ledger_input(line) for line in entry.lines.all()],
        legacy_reference=legacy_reference,
    )
    entry.status = JournalStatus.POSTED
    entry.source = posting.source
    entry.reference = posting.reference
    entry.posted_at = timezone.now()
    entry.version += 1
    entry.save(update_fields=["status", "source", "reference", "posted_at", "version", "updated_at"])
    audit_journal(entry, actor, "posted", before)
    return entry


@transaction.atomic
def reverse_journal(
    *, business: Business, actor: User, entry_id: UUID, version: int, effective_date: date, reason: str
) -> JournalEntry:
    business = lock_business(actor, business, "journal_entries")
    entry = get_locked_record(JournalEntry, business, entry_id, version)
    if entry.status != JournalStatus.POSTED or entry.source is None:
        raise ValidationError("Solo un asiento contabilizado puede revertirse.")
    before = snapshot(entry)
    reverse_posting(
        business=business,
        actor=actor,
        resource="journal_entries",
        source=entry.source,
        effective_date=effective_date,
        description=reason,
    )
    entry.status = JournalStatus.REVERSED
    entry.version += 1
    entry.save(update_fields=["status", "version", "updated_at"])
    audit_journal(entry, actor, "reversed", before)
    return entry
