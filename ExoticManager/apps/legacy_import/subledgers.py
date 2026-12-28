"""Preserve specialized account identity, units and capital classifications."""

from collections import defaultdict
from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5

from apps.capital_accounts.models import CapitalAccount, CapitalAllocation, CapitalSubaccount
from apps.divisions.models import Division
from apps.investments.models import Investment, InvestmentMovement, InvestmentValuation
from apps.investments.services import investment_balance, investment_entry
from apps.ledger.models import Account, PostingLine
from apps.legacy_import.catalogs import CatalogLoader, day, persisted
from apps.legacy_import.dataset import MigrationError, amount
from apps.projects.models import Project
from apps.special_accounts.models import SpecialAccount
from apps.specialized.models import DimensionAllocation
from apps.specialized.services import post_specialized
from apps.taxes.models import TaxCode

SUBLEDGER_TYPES: dict[str, Any] = {
    "investment": Investment,
    "capital_account": CapitalAccount,
    "special_account": SpecialAccount,
    "sub_account": CapitalSubaccount,
}
POSTING_SUBLEDGERS: dict[str, Any] = {
    "investment": Investment,
    "capital_account": CapitalAccount,
    "special_account": SpecialAccount,
}


def historical_valuations(loader: Any) -> Iterator[tuple[dict[str, Any], Investment, UUID, Decimal]]:
    """Convert cumulative native market adjustments into dated changes in value."""
    prior: dict[str, Decimal] = defaultdict(Decimal)
    seen: set[tuple[str, str]] = set()
    for mark in sorted(loader.source.get("investment_values", []), key=lambda row: (row["date"], row["investment_id"])):
        key = mark["investment_id"]
        day_key = (key, mark["date"])
        if day_key in seen:
            raise MigrationError("Valoraciones históricas duplicadas para una inversión y fecha.")
        seen.add(day_key)
        investment = loader.ref(key, Investment)
        if investment is None:
            raise MigrationError("Valoración histórica sin inversión.")
        value = amount(mark["valuation"])
        delta = value - prior[key]
        prior[key] = value
        yield mark, investment, uuid5(investment.pk, f"manager-market-price:{mark['date']}"), delta


def load_historical_valuations(loader: Any) -> None:
    quotes = {str(row.source_object_id): row for row in loader.of_type("investment_market_price")}
    if not quotes:
        return
    mapped: dict[str, InvestmentValuation] = {}
    for mark, investment, document_id, delta in historical_valuations(loader):
        source_quote = quotes.get(mark["price_id"])
        if source_quote is None or loader.data(source_quote).get("investment") != mark["investment_id"]:
            raise MigrationError("La valoración histórica carece de cotización original.")
        cutoff = day(mark["date"])
        current = investment_balance(investment, cutoff)
        cost, quantity = amount(mark["cost"]), amount(mark["quantity"])
        market = cost + amount(mark["valuation"])
        if current["cost_base"] != cost or current["quantity"] != quantity:
            raise MigrationError("El costo o las unidades de la valoración difieren del Mayor original.")
        if market < 0 or quantity < 0:
            raise MigrationError("La valoración histórica de una posición corta requiere homologación.")
        if market - current["carrying_base"] != delta:
            raise MigrationError("La variación acumulada de inversión no concilia.")
        if not delta:
            continue
        document = persisted(
            InvestmentValuation, id=document_id, business=loader.business, investment=investment,
            document_date=cutoff, description="Valoración histórica de ManagerServer",
            market_price_base=amount(mark["market_price"]), market_value_base=market, variation_base=delta,
        )
        post_specialized(document, loader.actor, "investment_valuation", [
            investment_entry(investment, investment.valuation_account_id, delta),
            investment_entry(investment, investment.unrealized_account_id, -delta),
        ])
        mapped.setdefault(mark["price_id"], document)
    for key, row in quotes.items():
        investment = loader.ref(loader.data(row).get("investment"), Investment)
        if investment is None:
            raise MigrationError("Cotización histórica sin inversión.")
        # A quotation can have no accounting effect. Its original data is preserved in the mapping.
        loader.link(row, mapped.get(key) or investment)


class SubledgerLoader(CatalogLoader):
    def control(self, value, kind):
        key = value or next((key for key, info in self.account_info.items() if info["type"] == kind), None)
        if key is None or key not in self.accounts:
            raise MigrationError(f"Cuenta histórica especializada ausente: {kind}.")
        return self.accounts[key]

    def load_catalogs(self) -> None:
        self.restore_mappings()
        valuation_accounts = {}
        for row in self.of_type(*SUBLEDGER_TYPES):
            data = self.data(row)
            key = str(row.source_object_id)
            model = SUBLEDGER_TYPES[row.source_type]
            fields = {"business": self.business, "id": self.destination_id(model, key), "name": data["name"]}
            if model is CapitalSubaccount:
                self.link(row, persisted(model, **fields))
                continue
            fields.update({"code": data.get("code") or "", "is_active": not data.get("inactive")})
            if model is Investment:
                cost = self.control(data.get("control_account"), "balance_sheet_investments_account")
                if cost.pk not in valuation_accounts:
                    prefix = f"VAL-{str(cost.pk).replace('-', '')[:24]}"
                    valuation_accounts[cost.pk] = persisted(
                        Account,
                        business=self.business,
                        code=prefix,
                        name=f"Valoración · {cost.name}",
                        group=cost.group,
                    )
                gains = self.control(None, "profit_and_loss_statement_capital_gains_on_investments")
                fields.update(
                    {
                        "cost_account": cost,
                        "valuation_account": valuation_accounts[cost.pk],
                        "realized_account": gains,
                        "unrealized_account": gains,
                    }
                )
            else:
                default = (
                    "balance_sheet_capital_accounts_account"
                    if model is CapitalAccount
                    else "balance_sheet_special_accounts_account"
                )
                fields.update(
                    {
                        "control_account": self.control(data.get("control_account"), default),
                        "currency": self.currency(data.get("currency")),
                        "division": self.ref(data.get("division"), Division),
                    }
                )
                if model is SpecialAccount:
                    fields["tax_code"] = self.ref(data.get("tax_code"), TaxCode)
            self.link(row, persisted(model, **fields))


def attach_subledger_line(
    loader: Any, line: dict[str, Any], target: PostingLine, kind: str, entity: Any
) -> None:
    DimensionAllocation.objects.create(
        business=loader.business, posting_line=target, kind=kind, object_id=entity.pk
    )
    if kind == "investment":
        qty = amount(line.get("quantity"))
        if qty:
            InvestmentMovement.objects.create(
                business=loader.business, posting_line=target, investment=entity, quantity=qty
            )
    if kind == "capital_account":
        category = (
            loader.ref(line.get("capital_subaccount_id"), CapitalSubaccount)
            if line.get("capital_subaccount_id") in loader.rows
            else None
        )
        if category is None:
            category, _ = CapitalSubaccount.objects.get_or_create(
                business=loader.business, name="Sin categoría"
            )
        CapitalAllocation.objects.create(
            business=loader.business, posting_line=target, subaccount=category
        )


def attach_subledgers(loader: Any, row: Any) -> None:
    source = loader.lines.get(str(row.source_object_id), [])
    if not any(
        line.get("investment_id") or line.get("capital_account_id") or line.get("special_account_id")
        for line in source
    ):
        return
    posted = list(
        PostingLine.objects.filter(business=loader.business, posting__source__document_id=row.destination_id)
        .select_related("posting")
        .order_by("position")
    )
    used = set()
    for line in source:
        value = amount(line["base_amount"])
        if not value:
            if line.get("investment_id") and amount(line.get("quantity")):
                raise MigrationError("Movimiento histórico de unidades sin costo requiere homologación.")
            continue
        for kind, model in POSTING_SUBLEDGERS.items():
            key = line.get(kind + "_id")
            if not key:
                continue
            entity = loader.ref(key, model)
            if entity is None:
                raise MigrationError("Dimensión histórica especializada sin catálogo.")
            account = loader.source_account(line)
            control = entity.cost_account if model is Investment else entity.control_account
            if account.pk != control.pk:
                continue
            division = loader.ref(line.get("division_id"), Division)
            project = loader.ref(line.get("project_id"), Project)
            target = next(
                (
                    candidate
                    for candidate in posted
                    if candidate.pk not in used
                    and candidate.account_id == account.pk
                    and candidate.posting.effective_date == day(line["date"])
                    and candidate.debit_base - candidate.credit_base == value
                    and candidate.division_id == (division.pk if division else None)
                    and candidate.project_id == (project.pk if project else None)
                ),
                None,
            )
            if target is None:
                raise MigrationError("Partida especializada histórica sin correspondencia contable.")
            used.add(target.pk)
            attach_subledger_line(loader, line, target, kind, entity)


def verify_subledgers(loader: Any, cutoff, differences: list[dict[str, Any]]) -> bool:
    from apps.specialized.subledger_services import balance

    values = {}
    for mark, investment, _, _ in historical_valuations(loader):
        if day(mark["date"]) <= cutoff:
            values[investment.pk] = amount(mark["valuation"])
    records = loader.of_type("investment", "capital_account", "special_account")
    for row in records:
        kind = row.source_type
        key = str(row.source_object_id)
        entity = loader.ref(key, SUBLEDGER_TYPES[kind])
        account = entity.cost_account if kind == "investment" else entity.control_account
        original = [
            line
            for line in loader.source["postings"]
            if not line["cash_basis_adjustment"]
            and day(line["date"]) <= cutoff
            and line.get(kind + "_id") == key
            and loader.source_account(line).pk == account.pk
        ]
        value = sum((amount(line["base_amount"]) for line in original), Decimal(0))
        if kind == "investment":
            expected = {
                "cost_base": value,
                "quantity": sum((amount(line.get("quantity")) for line in original), Decimal(0)),
                "valuation_base": values.get(entity.pk, Decimal(0)),
            }
            actual = investment_balance(entity, cutoff)
        else:
            expected = {
                "balance_base": value,
                "balance": sum((amount(line["account_amount"]) for line in original), Decimal(0)),
            }
            actual = balance(entity, cutoff)
        for field, value in expected.items():
            if actual[field] != value:
                differences.append(
                    {
                        "code": "specialized_subledger_difference",
                        "source_id": key,
                        "field": field,
                        "manager": str(value),
                        "exoticmanager": str(actual[field]),
                    }
                )
    return bool(records)
