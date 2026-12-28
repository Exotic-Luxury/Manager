"""Manager's account and catalogue mappings used by the historical loader."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5

from django.db import models

from apps.bank_and_cash_accounts.models import BankAccount
from apps.common.catalog import validate_instance
from apps.currencies.models import BusinessCurrency, Currency, ExchangeRate
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.inventory_items.models import InventoryItem, InventoryUnitCost, ValuationMethod
from apps.inventory_kits.models import InventoryKit, InventoryKitComponent
from apps.inventory_locations.models import InventoryLocation
from apps.ledger.models import Account, AccountGroup, AccountingPeriod
from apps.legacy_import.dataset import MigrationError, amount
from apps.legacy_import.models import ImportRun, LegacyObjectMap
from apps.non_inventory_items.models import NonInventoryItem
from apps.projects.models import Project
from apps.suppliers.models import Supplier
from apps.taxes.models import TaxCode
from apps.taxes.services import publish_rate
from apps.users.models import User

GROUPS = {
    "4c05c221-ca57-4c7c-be62-115669302ed4": "asset",
    "ed5a19f6-12c5-45cc-b4b7-4e79f7ef50bc": "liability",
    "9275ff4c-4cff-41d0-b7b5-f31c783f03d8": "equity",
    "95713fac-30d3-42e4-b536-dd7bc4f7a80e": "income",
    "fd003045-876e-439e-b923-1904453f5c30": "expense",
}
AR = "d1489e95-bb28-4f5d-b42e-67d3291b3893"
AP = "dac7ba37-0ccd-45e5-906e-548e6c50df37"
TAX = "30c697fa-4196-438a-ab5a-1957478034b1"
DEFAULT_ACCOUNT_KINDS = {
    "balance_sheet_account": "equity",
    "balance_sheet_cash_at_bank_account": "asset",
    "balance_sheet_accounts_receivable_account": "asset",
    "balance_sheet_accounts_payable_account": "liability",
    "balance_sheet_tax_payable_account": "liability",
    "balance_sheet_retained_earnings_account": "equity",
    "balance_sheet_suspense_account": "equity",
    "balance_sheet_inventory_on_hand_account": "asset",
    "profit_and_loss_statement_account_inventory_sales": "income",
    "profit_and_loss_statement_account_inventory_purchases": "expense",
    "profit_and_loss_statement_account_inventory_write_offs": "expense",
    "profit_and_loss_statement_account_currency_gains_losses": "expense",
    "balance_sheet_employee_clearing_account": "liability",
    "balance_sheet_billable_time_account": "asset",
    "profit_and_loss_statement_account_billable_time_movement": "income",
    "profit_and_loss_statement_account_late_payment_fees": "income",
    "balance_sheet_withholding_tax_receivable_account": "asset",
    "balance_sheet_withholding_tax_payable_account": "liability",
    "balance_sheet_withholding_tax_account": "asset",
    "balance_sheet_investments_account": "asset",
    "control_account_for_investments": "asset",
    "profit_and_loss_statement_capital_gains_on_investments": "income",
    "balance_sheet_capital_accounts_account": "equity",
    "control_account_for_capital_accounts": "equity",
    "balance_sheet_special_accounts_account": "asset",
    "control_account_for_special_accounts": "asset",
    "control_account_for_employees": "liability",
    "balance_sheet_expense_claims_account": "liability",
    "control_account_for_customers": "asset",
    "control_account_for_suppliers": "liability",
    "control_account_for_bank_accounts": "asset",
    "control_account_for_inventory_items": "asset",
    "balance_sheet_inter_account_transfers": "equity",
    "balance_sheet_fixed_assets_at_cost_account": "asset",
    "balance_sheet_fixed_assets_accumulated_depreciation_account": "asset",
    "balance_sheet_intangible_assets_at_cost_account": "asset",
    "balance_sheet_intangible_assets_accumulated_amortization_account": "asset",
    "control_account_for_fixed_assets": "asset",
    "control_account_for_fixed_assets_accumulated_depreciation": "asset",
    "control_account_for_intangible_assets": "asset",
    "control_account_for_intangible_assets_accumulated_amortization": "asset",
    "profit_and_loss_statement_account_fixed_asset_depreciation": "expense",
    "profit_and_loss_statement_account_fixed_asset_loss_on_disposal": "expense",
    "profit_and_loss_statement_account_intangible_assets_amortization": "expense",
    "profit_and_loss_statement_account_intangible_assets_gains_loss_on_disposal": "expense",
}
PARTIES: dict[str, type[Customer] | type[Supplier]] = {"customer": Customer, "supplier": Supplier}
ITEMS: dict[str, type[InventoryItem] | type[NonInventoryItem]] = {
    "inventory_item": InventoryItem,
    "non_inventory_item": NonInventoryItem,
}


def day(value: str) -> date:
    return date.fromisoformat(value[:10])


def code(value: str | None, key: str) -> str:
    return value or f"L-{key.replace('-', '')[:26]}"


def persisted[Record: models.Model](model: type[Record], **fields: Any) -> Record:
    row = model(**fields)
    validate_instance(row)
    row.save(force_insert=True)
    return row


class CatalogLoader:
    def __init__(self, run: ImportRun, actor: User):
        self.run = run
        self.business = run.business
        self.actor = actor
        self.rows = {str(r.source_object_id): r for r in run.object_maps.all()}
        self.source = run.manifest
        self.accounts: dict[str, Account] = {}
        self.groups: dict[str, AccountGroup] = {}
        self.currencies: dict[str, BusinessCurrency] = {}
        self.banks: dict[str, BankAccount] = {}
        self.account_info = {r["id"]: r for r in self.source["accounts"]}
        self.tax_accounts = {TAX}
        for row in self.of_type("tax_code"):
            data = self.data(row)
            if data.get("account"):
                self.tax_accounts.add(data["account"])
            for component in data.get("components") or []:
                if component.get("component_account"):
                    self.tax_accounts.add(component["component_account"])

    def of_type(self, *types: str) -> list[LegacyObjectMap]:
        return [
            row for row in self.rows.values() if row.source_type in types and not row.payload["prototype"]
        ]

    @staticmethod
    def data(row: LegacyObjectMap) -> dict[str, Any]:
        return row.payload["data"]

    def destination_id(self, model: type[models.Model], key: str) -> UUID:
        original = UUID(key)
        if model._default_manager.filter(pk=original).exists():
            original = uuid5(self.business.pk, f"{model._meta.label_lower}:{key}")
            if model._default_manager.filter(pk=original).exists():
                raise MigrationError(f"Colisión de destino {key}.")
        return original

    def link(self, row: LegacyObjectMap, target: models.Model) -> None:
        row.destination_model = target._meta.label_lower
        row.destination_id = target.pk
        row.status = "loaded"
        row.save(update_fields=["destination_model", "destination_id", "status", "updated_at"])

    def ref[Record: models.Model](self, key: str | None, model: type[Record]) -> Record | None:
        if not key:
            return None
        row = self.rows.get(key)
        if not row or row.destination_model != model._meta.label_lower or row.destination_id is None:
            raise MigrationError(f"Relación de {model._meta.label_lower} sin resolver: {key}")
        return model._default_manager.get(pk=row.destination_id, business=self.business)

    def group(self, key: str, visiting: frozenset[str] = frozenset()) -> AccountGroup:
        if key in self.groups:
            return self.groups[key]
        if key in visiting:
            raise MigrationError(f"Ciclo de grupos: {key}")
        if key in GROUPS:
            kind = GROUPS[key]
            name, parent = kind, None
        else:
            row = self.rows.get(key)
            if not row or row.source_type not in ("balance_sheet_group", "profit_and_loss_statement_group"):
                raise MigrationError(f"Grupo contable no disponible: {key}")
            data = self.data(row)
            name = data["name"]
            parent_id = data.get("group")
            if row.source_type == "profit_and_loss_statement_group":
                if data["type"] in ("income_group", "expense_group"):
                    parent_id = next(k for k, v in GROUPS.items() if v == data["type"].split("_")[0])
            if not parent_id:
                raise MigrationError(f"Grupo contable sin clasificación: {key}")
            parent = self.group(parent_id, visiting | {key})
            kind = parent.kind
        target = persisted(
            AccountGroup,
            id=self.destination_id(AccountGroup, key),
            business=self.business,
            code=code(None, key),
            name=name,
            kind=kind,
            parent=parent,
        )
        self.groups[key] = target
        if key in self.rows:
            self.link(self.rows[key], target)
        return target

    def account(self, key: str | None) -> Account | None:
        if not key:
            return None
        if key in self.accounts:
            return self.accounts[key]
        info = self.account_info.get(key)
        if not info:
            raise MigrationError(f"Cuenta de origen inexistente: {key}")
        group_id = info["group"]
        if not group_id:
            kind = DEFAULT_ACCOUNT_KINDS.get(info["type"])
            if kind is None:
                raise MigrationError(f"Cuenta sin clasificación contable: {key}")
            group_id = next(k for k, v in GROUPS.items() if v == kind)
        role = (
            "receivable"
            if info["receivable"] or info["type"] == "control_account_for_customers"
            else "payable"
            if info["payable"] or info["type"] == "control_account_for_suppliers"
            else "tax"
            if key in self.tax_accounts or info["type"] in ("balance_sheet_withholding_tax_receivable_account","balance_sheet_withholding_tax_payable_account","balance_sheet_withholding_tax_account")
            else "inventory"
            if info["inventory"] or info["type"] == "control_account_for_inventory_items"
            else "general"
        )
        target = persisted(
            Account,
            id=self.destination_id(Account, key),
            business=self.business,
            code=code(info["code"], key),
            name=info["name"] or info["type"],
            group=self.group(group_id),
            role=role,
        )
        self.accounts[key] = target
        if key in self.rows:
            self.link(self.rows[key], target)
        return target

    def currency(self, key: str | None) -> BusinessCurrency:
        key = key or self.source["base_currency"]["id"]
        if key in self.currencies:
            return self.currencies[key]
        if key == self.source["base_currency"]["id"]:
            data = self.source["base_currency"]
        else:
            row = self.rows.get(key)
            if not row or row.source_type != "foreign_currency":
                raise MigrationError(f"Moneda desconocida: {key}")
            data = self.data(row)
        precision = data["decimal_places"] if data["decimal_places"] is not None else 2
        currency, _ = Currency.objects.get_or_create(
            code=data["code"], defaults={"name": data["name"] or data["code"], "decimal_places": precision}
        )
        if currency.decimal_places != precision:
            raise MigrationError(f"Precisión incompatible de moneda: {data['code']}")
        target, _ = BusinessCurrency.objects.get_or_create(business=self.business, currency=currency)
        self.currencies[key] = target
        if key in self.rows:
            self.link(self.rows[key], target)
        return target

    def load_starting_exchange_rates(self) -> None:
        rates: dict[str, Decimal] = {}
        for row in self.rows.values():
            if row.source_type != "starting_exchange_rates":
                continue
            for item in self.data(row).get("items") or []:
                key = item.get("foreign_currency")
                value = amount(item.get("exchange_rate"))
                if key and value > 0 and key not in rates:
                    rates[key] = Decimal(1) / value if item.get("exchange_rate_is_inverse") else value
        base_id = self.source["base_currency"]["id"]
        for line in self.source["postings"]:
            key = line.get("account_currency_id")
            if key and key != base_id and day(line["date"]) == date.min and amount(line["base_amount"]):
                # Manager uses a starting exchange rate of one in the absence of an explicit entry.
                rates.setdefault(key, Decimal(1))
        for key, rate in rates.items():
            if key == base_id:
                continue
            persisted(
                ExchangeRate, business=self.business, currency=self.currency(key), effective_date=date.min,
                rate_to_base=rate.quantize(Decimal("0.000000000001")),
            )

    def load(self) -> None:
        self.currency(None)
        for row in self.of_type("foreign_currency"):
            self.currency(str(row.source_object_id))
        self.load_starting_exchange_rates()
        for row in self.of_type("exchange_rate"):
            data = self.data(row)
            value = amount(data["exchange_rate_value"])
            if value <= 0:
                raise MigrationError("Tasa de cambio no positiva.")
            if data["exchange_rate_is_inverse"]:
                value = Decimal(1) / value
            currency = self.currency(data["currency"])
            effective_date = day(data["date"])
            rate = value.quantize(Decimal("0.000000000001"))
            target = ExchangeRate.objects.filter(business=self.business, currency=currency, effective_date=effective_date).first()
            if target is None:
                target = persisted(
                    ExchangeRate, id=self.destination_id(ExchangeRate, str(row.source_object_id)),
                    business=self.business, currency=currency, effective_date=effective_date, rate_to_base=rate,
                )
            elif target.rate_to_base != rate:
                raise MigrationError("Tasas históricas incompatibles para una moneda y fecha.")
            self.link(row, target)
        self.load_periods()
        for key in GROUPS:
            self.group(key)
        for row in self.of_type("balance_sheet_group", "profit_and_loss_statement_group"):
            self.group(str(row.source_object_id))
        for key in self.account_info:
            self.account(key)
        for row in self.of_type("division"):
            data = self.data(row)
            key = str(row.source_object_id)
            self.link(
                row,
                persisted(
                    Division,
                    id=self.destination_id(Division, key),
                    business=self.business,
                    name=data["name"],
                    code=code(data.get("code"), key),
                ),
            )
        for row in self.of_type("tax_code"):
            self.load_tax(row)
        for row in self.of_type(*PARTIES):
            self.load_party(row)
        for row in self.of_type(*ITEMS):
            self.load_item(row)
        for row in self.of_type("inventory_kit"):
            self.load_kit(row)
        for row in self.of_type("project"):
            data = self.data(row)
            self.link(row,persisted(Project,id=self.destination_id(Project,str(row.source_object_id)),business=self.business,name=data["name"]))
        for row in self.of_type("custom_inventory_location"):
            self.load_location(row)
        for row in self.of_type("inventory_unit_cost"):
            self.load_unit_cost(row)
        for row in self.of_type("bank_or_cash_account"):
            self.load_bank(row)
        self.save_mappings()
        from apps.legacy_import.assets import ASSET_TYPES, AssetLoader
        if self.of_type(*ASSET_TYPES):
            AssetLoader(self.run,self.actor).load_assets()
        from apps.legacy_import.payroll import PARTY_TYPES, PAYROLL_ITEMS, PayrollLoader
        if self.of_type(*PARTY_TYPES,*PAYROLL_ITEMS):
            PayrollLoader(self.run,self.actor).load_catalogs()
        from apps.legacy_import.subledgers import SUBLEDGER_TYPES, SubledgerLoader
        if self.of_type(*SUBLEDGER_TYPES):
            SubledgerLoader(self.run,self.actor).load_catalogs()

    def load_periods(self) -> None:
        dates = {day(line["date"]) for line in self.source["postings"] if amount(line["base_amount"])}
        for row in self.of_type(
            "sales_invoice", "purchase_invoice", "sales_order", "purchase_order", "sales_quote", "purchase_quote", "journal_entry", "receipt", "payment", "credit_note", "debit_note", "goods_receipt", "delivery_note", "inventory_transfer", "inventory_write_off", "production_order", "investment_market_price"
        ):
            data = self.data(row)
            effective_date = data.get("issue_date") or data.get("delivery_date") or data.get("date")
            if effective_date:
                dates.add(day(effective_date))
        if self.of_type("inventory_item_starting_balance"):
            dates.add(date.min)
        dates.add(date.today())
        close_date = self.lock_date()
        if close_date:
            dates.add(close_date)
        earliest = min(d for d in dates if d.year > 1)
        latest = max(dates)
        if date.min in dates:
            persisted(
                AccountingPeriod,
                business=self.business,
                name="Saldos iniciales históricos",
                start_date=date.min,
                end_date=date.min,
            )
        for year in range(earliest.year, latest.year + 1):
            start, end = date(year, 1, 1), date(year, 12, 31)
            if close_date and start <= close_date < end:
                persisted(
                    AccountingPeriod,
                    business=self.business,
                    name=f"{year} - histórico cerrado",
                    start_date=start,
                    end_date=close_date,
                )
                from datetime import timedelta

                start = close_date + timedelta(days=1)
            persisted(
                AccountingPeriod, business=self.business, name=str(year), start_date=start, end_date=end
            )

    def lock_date(self) -> date | None:
        for row in self.rows.values():
            if row.source_type == "lock_date":
                data = self.data(row)
                if data.get("lock_accounting_periods") and data.get("date"):
                    return day(data["date"])
        return None

    def load_tax(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        tax = persisted(
            TaxCode,
            id=self.destination_id(TaxCode, key),
            business=self.business,
            name=data["name"],
            code=code(data.get("label"), key),
        )
        mode = {"zero_rate": "zero", "total_rate": "total", "custom_rate": "standard"}[data["tax_rate"]]
        components = []
        if mode != "zero":
            if data.get("type") == "multiple_rates":
                components = [
                    {
                        "name": x["name"],
                        "percentage": amount(x["component_rate"]),
                        "account": self.account(x["component_account"] or TAX),
                    }
                    for x in data["components"] or []
                ]
            else:
                components = [
                    {
                        "name": data["name"],
                        "percentage": Decimal(100) if mode == "total" else amount(data["rate"]),
                        "account": self.account(data["account"] or TAX),
                    }
                ]
        publish_rate(
            business=self.business,
            actor=self.actor,
            tax_code=tax,
            effective_date=date.min,
            mode=mode,
            reverse_charge=data["reverse_charged"],
            components=components,
        )
        self.link(row, tax)

    def load_party(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        model = PARTIES[row.source_type]
        default = AR if model is Customer else AP
        target = persisted(
            model,
            id=self.destination_id(model, key),
            business=self.business,
            code=data["code"] or "",
            name=data["name"],
            email=data["email"] or "",
            billing_address=data.get("billing_address") or data.get("address") or "",
            payment_terms_days=data.get("default_due_date_days") or 0,
            currency=self.currency(data["currency"]),
            control_account=self.account(data["control_account"] or default),
            division=self.ref(data.get("division"), Division),
        )
        self.link(row, target)

    def load_item(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        model = ITEMS[row.source_type]
        fields = {
            "name": data.get("item_name") or data.get("name"),
            "unit_name": data.get("unit_name") or "",
            "sales_price": amount(data.get("default_sales_unit_price")),
            "purchase_price": amount(data.get("default_purchase_unit_price")),
            "tax_code": self.ref(data.get("default_tax_code"), TaxCode),
        }
        if model is InventoryItem:
            def default_account(kind: str) -> str | None:
                return next((key for key, info in self.account_info.items() if info["type"] == kind), None)

            fields.update(
                item_code=data["item_code"] or "",
                valuation_method=data.get("valuation_method") or ValuationMethod.FIFO,
                inventory_account=self.account(data.get("control_account") or default_account("balance_sheet_inventory_on_hand_account")),
                sales_account=self.account(data.get("income_account") or default_account("profit_and_loss_statement_account_inventory_sales")),
                cost_account=self.account(data.get("expense_account") or default_account("profit_and_loss_statement_account_inventory_purchases")),
            )
        else:
            fields.update(
                code=data["code"] or "",
                sales_account=self.account(data.get("when_sold")),
                purchase_account=self.account(data.get("when_purchased")),
            )
        self.link(row, persisted(model, id=self.destination_id(model, key), business=self.business, **fields))

    def load_kit(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        default_income = next((key for key, info in self.account_info.items() if info["type"] == "profit_and_loss_statement_account_inventory_sales"), None)
        target = persisted(
            InventoryKit, id=self.destination_id(InventoryKit, key), business=self.business,
            name=data["item_name"], item_code=data.get("item_code") or "", unit_name=data.get("unit_name") or "",
            description=data.get("default_line_description") or "" if data.get("has_default_line_description") else "",
            sales_price=amount(data.get("default_sales_unit_price")),
            sales_account=self.account(data.get("income_account") if data.get("custom_income_account") else default_income),
            tax_code=self.ref(data.get("default_tax_code"), TaxCode), is_active=not data.get("inactive", False),
        )
        quantities: dict[InventoryItem, Decimal] = {}
        for component in data.get("bill_of_materials") or []:
            item = self.ref(component.get("inventory_item"), InventoryItem)
            if item is None:
                raise MigrationError(f"Componente de kit sin artículo: {key}")
            quantities[item] = quantities.get(item, Decimal(0)) + amount(component["qty"])
        for item, quantity in quantities.items():
            persisted(InventoryKitComponent, id=uuid5(target.pk, str(item.pk)), business=self.business,
                      kit=target, inventory_item=item, quantity=quantity)
        self.link(row, target)

    def load_location(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        target = persisted(InventoryLocation, id=self.destination_id(InventoryLocation, key), business=self.business,
                           code=code(data.get("code"), key), name=data["name"])
        self.link(row, target)

    def location(self, key: str | None) -> InventoryLocation:
        if key:
            target = self.ref(key, InventoryLocation)
            assert target is not None
            return target
        # Manager supports an unspecified location, which must be represented explicitly in ExoticManager.
        target, _ = InventoryLocation.objects.get_or_create(
            pk=uuid5(self.business.pk, "manager-unspecified-location"), business=self.business,
            defaults={"code": "SIN-" + self.business.pk.hex[:12], "name": "Sin especificar (Manager)"},
        )
        return target

    def load_unit_cost(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        item = self.ref(data.get("inventory_item"), InventoryItem)
        if item is None:
            raise MigrationError(f"Costo unitario sin artículo: {key}")
        target = persisted(InventoryUnitCost, id=self.destination_id(InventoryUnitCost, key), business=self.business,
                           inventory_item=item, effective_date=day(data["date"]), unit_cost_base=amount(data["unit_cost"]),
                           legacy_reference_only=item.valuation_method != ValuationMethod.MANUAL, created_by=self.actor)
        self.link(row, target)

    def load_bank(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        currency = self.currency(data.get("currency"))
        control = data.get("control_account") or next(
            key
            for key, info in self.account_info.items()
            if info["type"] == "balance_sheet_cash_at_bank_account"
        )
        assert control
        control_account = self.account(control)
        if control_account is None:
            raise MigrationError("Cuenta de control de banco faltante.")
        account = persisted(
            Account,
            id=uuid5(self.business.pk, f"bank:{key}"),
            business=self.business,
            name=data["name"],
            code=code(data.get("code"), key),
            group=control_account.group,
            role="bank_cash",
        )
        target = persisted(
            BankAccount,
            id=self.destination_id(BankAccount, key),
            business=self.business,
            name=data["name"],
            code=code(data.get("code"), key),
            account=account,
            currency=currency,
            account_number=data.get("international_bank_account_number") or "",
        )
        self.banks[key] = target
        self.link(row, target)

    def save_mappings(self) -> None:
        self.source["account_mapping"] = [
            {"source_id": key, "target_id": str(value.pk)} for key, value in self.accounts.items()
        ]
        self.source["currency_mapping"] = [
            {"source_id": key, "target_id": str(value.pk)} for key, value in self.currencies.items()
        ]
        self.run.manifest = self.source
        self.run.save(update_fields=["manifest", "updated_at"])

    def restore_mappings(self) -> None:
        self.accounts = {
            row["source_id"]: Account.objects.get(business=self.business, pk=row["target_id"])
            for row in self.source["account_mapping"]
        }
        self.currencies = {
            row["source_id"]: BusinessCurrency.objects.get(business=self.business, pk=row["target_id"])
            for row in self.source["currency_mapping"]
        }
        for row in self.of_type("bank_or_cash_account"):
            bank = self.ref(str(row.source_object_id), BankAccount)
            assert bank
            self.banks[str(row.source_object_id)] = bank
