from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from rest_framework.exceptions import ValidationError

from apps.businesses.access import lock_business
from apps.common.money import checked_amount, quantize_amount
from apps.currencies.services import ensure_base_currency
from apps.investments.models import (
    Investment,
    InvestmentMovement,
    InvestmentOperation,
    InvestmentTransaction,
    InvestmentValuation,
)
from apps.ledger.models import AccountRole, Posting
from apps.specialized.models import DimensionAllocation
from apps.specialized.services import Entry, dimension_balance, post_specialized, reverse_specialized
from apps.users.models import User


def investment_balance(investment: Investment, as_of: date | None = None) -> dict[str, Decimal]:
    movements = investment.movements.filter(posting_line__posting__is_finalized=True)
    if as_of:
        movements = movements.filter(posting_line__posting__effective_date__lte=as_of)
    qty = movements.aggregate(total=Sum("quantity", default=Decimal(0)))["total"]
    cost = dimension_balance(
        investment.business, "investment", investment.pk, investment.cost_account_id, as_of
    )
    valuation = dimension_balance(
        investment.business, "investment", investment.pk, investment.valuation_account_id, as_of
    )
    return {
        "quantity": qty,
        "cost_base": cost,
        "valuation_base": valuation,
        "carrying_base": cost + valuation,
    }


def chronological(investment: Investment, day: date) -> None:
    if DimensionAllocation.objects.filter(
        business=investment.business,
        kind="investment",
        object_id=investment.pk,
        posting_line__posting__effective_date__gt=day,
    ).exists():
        raise ValidationError(
            "La inversión contiene movimientos posteriores. Registre la operación en orden cronológico."
        )


def investment_entry(investment: Investment, account_id, value: Decimal) -> Entry:
    return Entry(
        account_id,
        debit=max(value, Decimal(0)),
        credit=max(-value, Decimal(0)),
        division_id=investment.division_id,
        dimension_kind="investment"
        if account_id in (investment.cost_account_id, investment.valuation_account_id)
        else "",
        dimension_id=investment.pk
        if account_id in (investment.cost_account_id, investment.valuation_account_id)
        else None,
    )


@transaction.atomic
def post_investment(document: InvestmentTransaction, actor: User, kind: str) -> Posting:
    business = lock_business(actor, document.business, "investments")
    investment = Investment.objects.select_for_update().get(pk=document.investment_id, business=business)
    chronological(investment, document.document_date)
    if (
        not investment.is_active
        or not document.offset_account.is_active
        or document.offset_account.role not in (AccountRole.BANK_CASH, AccountRole.GENERAL)
        or document.offset_account_id in (investment.cost_account_id, investment.valuation_account_id)
    ):
        raise ValidationError("Seleccione una inversión activa y una contrapartida válida.")
    base = ensure_base_currency(business)
    precision = base.currency.decimal_places
    amount = checked_amount(document.amount_base, precision)
    entries = []
    quantity = document.quantity
    if document.operation == InvestmentOperation.BUY:
        document.historical_cost_base = amount
        entries = [
            investment_entry(investment, investment.cost_account_id, amount),
            investment_entry(investment, document.offset_account_id, -amount),
        ]
    else:
        current = investment_balance(investment, document.document_date)
        if quantity > current["quantity"]:
            raise ValidationError("La venta supera las unidades de inversión disponibles.")
        cost = quantize_amount(current["cost_base"] * quantity / current["quantity"], precision)
        valuation = quantize_amount(current["valuation_base"] * quantity / current["quantity"], precision)
        document.historical_cost_base = cost
        document.released_valuation_base = valuation
        entries = [
            investment_entry(investment, investment.cost_account_id, -cost),
            investment_entry(investment, document.offset_account_id, amount),
            investment_entry(investment, investment.realized_account_id, cost - amount),
            investment_entry(investment, investment.valuation_account_id, -valuation),
            investment_entry(investment, investment.unrealized_account_id, valuation),
        ]
        quantity = -quantity
    posting = post_specialized(document, actor, kind, entries)
    line = posting.lines.filter(account_id=investment.cost_account_id).first()
    if line is None:
        raise ValidationError("La venta debe conservar una partida de costo trazable.")
    InvestmentMovement.objects.create(
        business=business, investment=investment, posting_line=line, quantity=quantity
    )
    return posting


@transaction.atomic
def post_valuation(document: InvestmentValuation, actor: User, kind: str) -> Posting:
    business = lock_business(actor, document.business, "investments")
    investment = Investment.objects.select_for_update().get(pk=document.investment_id, business=business)
    chronological(investment, document.document_date)
    base = ensure_base_currency(business)
    current = investment_balance(investment, document.document_date)
    if not investment.is_active or current["quantity"] <= 0:
        raise ValidationError("La valoración requiere unidades disponibles.")
    document.market_value_base = checked_amount(
        quantize_amount(current["quantity"] * document.market_price_base, base.currency.decimal_places),
        base.currency.decimal_places,
    )
    document.variation_base = document.market_value_base - current["carrying_base"]
    if not document.variation_base:
        raise ValidationError("El valor de mercado coincide con el valor en libros.")
    return post_specialized(
        document,
        actor,
        kind,
        [
            investment_entry(investment, investment.valuation_account_id, document.variation_base),
            investment_entry(investment, investment.unrealized_account_id, -document.variation_base),
        ],
    )


@transaction.atomic
def reverse_investment(
    document: InvestmentTransaction | InvestmentValuation,
    actor: User,
    kind: str,
    effective_date: date,
    reason: str,
) -> Posting:
    lock_business(actor, document.business, "investments")
    investment = document.investment
    chronological(investment, effective_date)
    if document.source is None:
        raise ValidationError("La inversión carece de asiento contabilizado.")
    original = document.source.postings.get(reversal_of__isnull=True)
    later = DimensionAllocation.objects.filter(
        business=document.business,
        kind="investment",
        object_id=investment.pk,
        posting_line__posting__reversal_of__isnull=True,
        posting_line__posting__reversal__isnull=True,
    ).filter(
        Q(posting_line__posting__effective_date__gt=document.document_date)
        | Q(
            posting_line__posting__effective_date=document.document_date,
            posting_line__posting__created_at__gt=original.created_at,
        )
    )
    if later.exists():
        raise ValidationError("Revierta primero las operaciones posteriores de la inversión.")
    return reverse_specialized(document, actor, kind, effective_date, reason)
