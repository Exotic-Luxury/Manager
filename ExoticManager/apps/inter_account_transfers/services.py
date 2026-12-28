from datetime import date
from decimal import Decimal
from uuid import UUID, uuid5

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot
from apps.business_settings.models import BusinessSettings
from apps.businesses.access import lock_business, require_module
from apps.businesses.models import Business
from apps.common.catalog import audit_catalog, get_locked_record
from apps.common.document_models import DocumentStatus
from apps.common.money import checked_amount, convert_amount
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.inter_account_transfers.models import InterAccountTransfer
from apps.ledger.models import AccountKind, AccountRole, SourceKind
from apps.ledger.services import LineInput, check_historical_date, post_document, reverse_posting
from apps.legacy_import.context import migration_business
from apps.users.models import User

RESOURCE = "inter_account_transfers"
ZERO = Decimal(0)


@transaction.atomic
def post_transfer(*, business: Business, actor: User, key: UUID, version: int) -> InterAccountTransfer:
    business = lock_business(actor, business, RESOURCE)
    require_module(actor, business, "bank_and_cash_accounts")
    doc = get_locked_record(InterAccountTransfer, business, key, version)
    if doc.status != DocumentStatus.DRAFT:
        raise ValidationError("Solo puede contabilizar borradores.")
    before = model_snapshot(doc)
    check_historical_date(business, doc.document_date)
    base = ensure_base_currency(business)
    for bank in (doc.from_bank, doc.to_bank):
        if not (bank.is_active and bank.account.is_active and bank.currency.is_active):
            raise ValidationError("Las dos cuentas y sus monedas deben estar activas.")
    sent = checked_amount(doc.sent_amount, doc.from_bank.currency.currency.decimal_places)
    received = checked_amount(doc.received_amount, doc.to_bank.currency.currency.decimal_places)
    if (
        sent <= ZERO
        or received <= ZERO
        or (doc.from_bank.currency_id == doc.to_bank.currency_id and sent != received)
    ):
        raise ValidationError("Revise los importes de la transferencia.")
    sent_rate, _ = effective_rate(doc.from_bank.currency, doc.document_date)
    received_rate, _ = effective_rate(doc.to_bank.currency, doc.document_date)
    doc.sent_base = convert_amount(sent, sent_rate, base.currency.decimal_places)
    doc.received_base = convert_amount(received, received_rate, base.currency.decimal_places)
    difference = doc.sent_base - doc.received_base
    description = doc.description or "Transferencia entre cuentas"
    lines = [
        LineInput(
            uuid5(doc.pk, "sent"),
            doc.from_bank.account_id,
            doc.from_bank.currency_id,
            ZERO,
            sent,
            None,
            description,
            1,
        ),
        LineInput(
            uuid5(doc.pk, "received"),
            doc.to_bank.account_id,
            doc.to_bank.currency_id,
            received,
            ZERO,
            None,
            description,
            2,
        ),
    ]
    if difference:
        account = BusinessSettings.objects.get(business=business).exchange_difference_account
        if (
            not account
            or not account.is_active
            or account.role != AccountRole.GENERAL
            or account.group.kind not in (AccountKind.INCOME, AccountKind.EXPENSE)
        ):
            raise ValidationError("Configure la cuenta de diferencias de cambio en Preferencias de empresa.")
        doc.exchange_difference_account = account
        lines.append(
            LineInput(
                uuid5(doc.pk, "exchange"),
                account.pk,
                base.pk,
                max(difference, ZERO),
                max(-difference, ZERO),
                None,
                description,
                3,
            )
        )
    posting = post_document(
        business=business,
        actor=actor,
        resource=RESOURCE,
        source_kind=SourceKind.INTER_ACCOUNT_TRANSFER,
        document_id=doc.pk,
        effective_date=doc.document_date,
        description=description,
        lines=lines,
        legacy_reference=doc.reference,
    )
    doc.source = posting.source
    if migration_business.get() != business.pk:
        doc.reference = doc.reference or posting.reference
    doc.status = DocumentStatus.POSTED
    doc.version += 1
    doc.save()
    audit_catalog(doc, actor, RESOURCE, "posted", before)
    return doc


@transaction.atomic
def reverse_transfer(
    *, business: Business, actor: User, key: UUID, version: int, effective_date: date, reason: str
) -> InterAccountTransfer:
    business = lock_business(actor, business, RESOURCE)
    doc = get_locked_record(InterAccountTransfer, business, key, version)
    if doc.status != DocumentStatus.POSTED or doc.source is None:
        raise ValidationError("Solo puede revertir transferencias contabilizadas.")
    before = model_snapshot(doc)
    check_historical_date(business, effective_date)
    reverse_posting(
        business=business,
        actor=actor,
        resource=RESOURCE,
        source=doc.source,
        effective_date=effective_date,
        description=reason,
    )
    doc.status = DocumentStatus.REVERSED
    doc.version += 1
    doc.save(update_fields=["status", "version", "updated_at"])
    audit_catalog(doc, actor, RESOURCE, "reversed", before)
    return doc
