from datetime import date
from decimal import Decimal, localcontext
from typing import Any
from uuid import uuid5

from django.db.models import Q
from rest_framework.exceptions import ValidationError

from apps.common.money import checked_amount, quantize_amount
from apps.currencies.services import ensure_base_currency
from apps.ledger.models import AccountRole, Posting
from apps.specialized.asset_models import AssetCatalog, AssetMethod
from apps.specialized.models import DimensionAllocation
from apps.specialized.services import Entry, dimension_balance, post_specialized, reverse_specialized
from apps.users.models import User


def kind_for(asset: AssetCatalog) -> str:
    return "fixed_asset" if asset._meta.app_label == "fixed_assets" else "intangible_asset"


def balances(asset: AssetCatalog, as_of: date | None = None) -> dict[str, Decimal]:
    kind = kind_for(asset)
    cost = dimension_balance(asset.business, kind, asset.pk, asset.cost_account_id, as_of)
    accumulated = -dimension_balance(asset.business, kind, asset.pk, asset.accumulated_account_id, as_of)
    return {"cost_base": cost, "accumulated_base": accumulated, "carrying_base": cost - accumulated}


def _active_postings(asset: AssetCatalog):
    return Posting.objects.filter(
        business=asset.business,
        is_finalized=True,
        reversal_of__isnull=True,
        reversal__isnull=True,
        lines__specialized_dimensions__kind=kind_for(asset),
        lines__specialized_dimensions__object_id=asset.pk,
    ).distinct()


def _assert_chronology(asset: AssetCatalog, effective_date: date) -> None:
    if _active_postings(asset).filter(effective_date__gt=effective_date).exists():
        raise ValidationError(
            "El activo tiene movimientos posteriores. Registre el movimiento en orden cronológico."
        )


def _dimension(
    asset: AssetCatalog,
    account_id,
    *,
    debit=Decimal(0),
    credit=Decimal(0),
    division_id=None,
    source_line_id=None,
) -> Entry:
    return Entry(
        account_id=account_id,
        debit=debit,
        credit=credit,
        division_id=division_id,
        dimension_kind=kind_for(asset),
        dimension_id=asset.pk,
        source_line_id=source_line_id,
    )


def _lock_asset(asset: AssetCatalog) -> AssetCatalog:
    return type(asset)._default_manager.select_for_update().get(pk=asset.pk, business=asset.business)


def _disposed(asset: AssetCatalog) -> bool:
    return bool(getattr(asset, "disposals").filter(status="posted").exists())


def _valid_offset(asset, account) -> None:
    if (
        account.business_id != asset.business_id
        or not account.is_active
        or account.role not in (AccountRole.GENERAL, AccountRole.BANK_CASH)
        or account.pk in (asset.cost_account_id, asset.accumulated_account_id)
    ):
        raise ValidationError(
            "Seleccione una contrapartida activa distinta de las cuentas de valor del activo."
        )


def acquire(document: Any, actor: User, kind: str) -> Posting:
    asset = _lock_asset(document.asset)
    _assert_chronology(asset, document.document_date)
    if not asset.is_active or _disposed(asset):
        raise ValidationError("El activo está inactivo o dado de baja.")
    _valid_offset(asset, document.offset_account)
    base = ensure_base_currency(asset.business)
    value = checked_amount(document.amount_base, base.currency.decimal_places)
    if value <= 0:
        raise ValidationError("Ingrese el valor positivo de adquisición.")
    return post_specialized(
        document,
        actor,
        kind,
        [
            _dimension(asset, asset.cost_account_id, debit=value, division_id=asset.division_id),
            Entry(document.offset_account_id, credit=value),
        ],
    )


def dispose(document: Any, actor: User, kind: str) -> Posting:
    asset = _lock_asset(document.asset)
    _assert_chronology(asset, document.document_date)
    if _disposed(asset):
        raise ValidationError("El activo ya fue dado de baja.")
    values = balances(asset, document.document_date)
    cost = values["cost_base"]
    accumulated = values["accumulated_base"]
    carrying = values["carrying_base"]
    if cost <= 0 or accumulated < 0 or carrying < 0:
        raise ValidationError("El registro del activo no tiene un valor disponible coherente.")
    base = ensure_base_currency(asset.business)
    proceeds = checked_amount(document.proceeds_base, base.currency.decimal_places)
    if proceeds:
        if not document.proceeds_account:
            raise ValidationError("Seleccione la cuenta de ingreso de venta.")
        _valid_offset(asset, document.proceeds_account)
    lines = [_dimension(asset, asset.cost_account_id, credit=cost, division_id=asset.division_id)]
    if accumulated:
        lines.append(
            _dimension(asset, asset.accumulated_account_id, debit=accumulated, division_id=asset.division_id)
        )
    if proceeds:
        lines.append(Entry(document.proceeds_account_id, debit=proceeds))
    gain = proceeds - carrying
    if gain:
        lines.append(
            _dimension(
                asset,
                asset.disposal_account_id,
                debit=max(-gain, Decimal(0)),
                credit=max(gain, Decimal(0)),
                division_id=asset.division_id,
            )
        )
    document.cost_base = cost
    document.accumulated_base = accumulated
    return post_specialized(document, actor, kind, lines)


def periodic_expense(document: Any, actor: User, kind: str) -> Posting:
    entries = []
    base = ensure_base_currency(document.business)
    lines = list(document.lines.select_related("asset").all())
    if not lines:
        raise ValidationError("Agregue activos a la entrada.")
    for line in lines:
        asset = _lock_asset(line.asset)
        _assert_chronology(asset, document.document_date)
        if not asset.is_active or _disposed(asset):
            raise ValidationError("El activo se encuentra inactivo o dado de baja.")
        value = checked_amount(line.amount_base, base.currency.decimal_places)
        available = max(
            Decimal(0), balances(asset, document.document_date)["carrying_base"] - asset.residual_base
        )
        if value <= 0 or value > available:
            raise ValidationError(f"El valor de {asset.name} supera su saldo depreciable de {available}.")
        entries.extend(
            [
                _dimension(
                    asset,
                    asset.expense_account_id,
                    debit=value,
                    division_id=line.division_id,
                    source_line_id=uuid5(line.pk, "expense"),
                ),
                _dimension(
                    asset,
                    asset.accumulated_account_id,
                    credit=value,
                    division_id=asset.division_id,
                    source_line_id=uuid5(line.pk, "accumulated"),
                ),
            ]
        )
    return post_specialized(document, actor, kind, entries)


def reverse_asset_document(
    document: Any, actor: User, kind: str, effective_date: date, reason: str
) -> Posting:
    if document.source_id is None:
        raise ValidationError("El documento no está contabilizado.")
    original = Posting.objects.get(source=document.source, reversal_of__isnull=True)
    assets = [document.asset] if hasattr(document, "asset") else [line.asset for line in document.lines.all()]
    for candidate in assets:
        asset = _lock_asset(candidate)
        if (
            _active_postings(asset)
            .exclude(pk=original.pk)
            .filter(
                Q(effective_date__gt=original.effective_date)
                | Q(effective_date=original.effective_date, created_at__gt=original.created_at)
            )
            .exists()
        ):
            raise ValidationError("Revierta primero los movimientos posteriores del activo.")
    return reverse_specialized(document, actor, kind, effective_date, reason)


def depreciation_suggestion(asset: AssetCatalog, start: date, end: date) -> Decimal:
    if end < start:
        raise ValidationError("La fecha inicial debe preceder a la final.")
    if asset.method == AssetMethod.MANUAL or not asset.annual_rate or _disposed(asset):
        return Decimal(0)
    from calendar import isleap
    from datetime import timedelta

    base = ensure_base_currency(asset.business)
    rows = (
        DimensionAllocation.objects.filter(
            business=asset.business,
            kind=kind_for(asset),
            object_id=asset.pk,
            posting_line__posting__effective_date__range=(start, end),
            posting_line__posting__is_finalized=True,
            posting_line__account_id__in=(asset.cost_account_id, asset.accumulated_account_id),
        )
        .select_related("posting_line__posting")
        .order_by("posting_line__posting__effective_date")
    )
    opening = balances(asset, start - timedelta(days=1))
    cost = opening["cost_base"]
    accumulated = opening["accumulated_base"]
    elapsed = start
    amount = Decimal(0)
    actual = Decimal(0)

    def accrue(first, last):
        with localcontext() as context:
            context.prec = 64
            value = max(
                Decimal(0),
                (
                    cost - asset.residual_base
                    if asset.method == AssetMethod.STRAIGHT_LINE
                    else cost - accumulated
                ),
            )
            current = first
            result = Decimal(0)
            while current <= last:
                boundary = min(last, date(current.year, 12, 31))
                days = (boundary - current).days + 1
                result += (
                    value
                    * asset.annual_rate
                    * Decimal(days)
                    / (100 * Decimal(366 if isleap(current.year) else 365))
                )
                current = boundary + timedelta(days=1)
            return result

    for row in rows:
        line = row.posting_line
        day = line.posting.effective_date
        amount += accrue(elapsed, day - timedelta(days=1))
        elapsed = day
        if line.account_id == asset.cost_account_id:
            cost += line.debit_base - line.credit_base
        else:
            delta = line.credit_base - line.debit_base
            accumulated += delta
            actual += delta
    amount += accrue(elapsed, end)
    remaining = max(Decimal(0), balances(asset, end)["carrying_base"] - asset.residual_base)
    return min(remaining, max(Decimal(0), quantize_amount(amount - actual, base.currency.decimal_places)))
