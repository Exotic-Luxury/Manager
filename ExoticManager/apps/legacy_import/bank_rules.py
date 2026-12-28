"""Map ManagerServer bank classification rules into explicit staged allocations."""

from decimal import Decimal

from apps.bank_and_cash_accounts.models import BankAccount
from apps.bank_rules.models import AllocationMode, AmountMatcher, BankRule, BankRuleLine, Direction
from apps.bank_rules.services import validate_allocation_lines
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.ledger.models import AccountRole
from apps.legacy_import.catalogs import CatalogLoader, persisted
from apps.legacy_import.dataset import MigrationError, amount
from apps.suppliers.models import Supplier

RULE_TYPES = {"receipt_rule", "payment_rule"}
MATCHERS = {
    "any_amount": AmountMatcher.ANY,
    "exactly": AmountMatcher.EXACT,
    "more_than": AmountMatcher.MORE_THAN,
    "less_than": AmountMatcher.LESS_THAN,
}
UNSUPPORTED_LINE_FIELDS = {
    "item",
    "tax_code",
    "employee",
    "inventory_item",
    "capital_account",
    "fixed_asset",
    "intangible_asset",
    "expense_claims_payer",
    "investment",
    "special_account",
    "sub_account",
    "withholding_tax_payable_supplier",
    "billable_expense_customer",
    "inter_account_transfer_account",
}


class BankRuleLoader(CatalogLoader):
    def load_bank_rules(self) -> None:
        self.restore_mappings()
        for priority, row in enumerate(
            sorted(self.of_type(*RULE_TYPES), key=lambda item: str(item.source_object_id)), 100
        ):
            data = self.data(row)
            key = str(row.source_object_id)
            receipt = row.source_type == "receipt_rule"
            condition_terms = [
                line.get("and_description_contains")
                for line in data.get("conditions") or []
                if (line.get("and_description_contains") or "").strip()
            ]
            sources = data.get("lines") or []
            if not condition_terms or not sources:
                raise MigrationError(f"Regla bancaria sin condiciones o imputación: {key}")
            contact_type = data.get("paid_by" if receipt else "payee")
            if (receipt and contact_type == "supplier") or (not receipt and contact_type == "customer"):
                raise MigrationError(f"Tercero de reembolso sin equivalencia: {key}")
            customer = (
                self.ref(data.get("customer"), Customer) if receipt and contact_type == "customer" else None
            )
            supplier = (
                self.ref(data.get("supplier"), Supplier)
                if not receipt and contact_type == "supplier"
                else None
            )
            division_ids = {line.get("division") for line in sources}
            if len(division_ids) > 1:
                raise MigrationError(f"Regla bancaria con divisiones por línea: {key}")
            division = self.ref(next(iter(division_ids)), Division)
            matcher = MATCHERS.get(str(data.get("and_amount_is") or ""))
            if matcher is None:
                raise MigrationError(f"Condición monetaria no disponible: {key}")
            name = f"{'Recibo' if receipt else 'Pago'} · {' / '.join(condition_terms)}"
            if BankRule.objects.filter(business=self.business, name=name[:255]).exists():
                name = f"{name[:210]} ({key})"
            rule = persisted(
                BankRule,
                id=self.destination_id(BankRule, key),
                business=self.business,
                name=name[:255],
                direction=Direction.RECEIPT if receipt else Direction.PAYMENT,
                bank_account=self.ref(data.get("if_bank_account_is"), BankAccount),
                customer=customer,
                supplier=supplier,
                division=division,
                other_contact=data.get("other_contact") or "",
                conditions=condition_terms,
                amount_matcher=matcher,
                amount=amount(data.get("and_amount_is_amount"))
                if matcher != AmountMatcher.ANY
                else Decimal(0),
                priority=priority,
            )
            lines = []
            for line in sources:
                if any(line.get(field) for field in UNSUPPORTED_LINE_FIELDS) or line.get("qty") not in (
                    None,
                    "1",
                    1,
                ):
                    raise MigrationError(f"Regla bancaria con imputación especializada: {key}")
                account = self.accounts.get(str(line.get("account") or ""))
                if not account:
                    raise MigrationError(f"Cuenta de regla no disponible: {key}")
                if account.role in (AccountRole.RECEIVABLE, AccountRole.PAYABLE):
                    party = customer if receipt else supplier
                    if not party or account.pk != party.control_account_id:
                        raise MigrationError(f"Subcuenta de regla sin equivalencia: {key}")
                    account = None
                fixed = line.get("amount") == "exact_amount" and len(sources) > 1
                value = (
                    Decimal(100)
                    if len(sources) == 1
                    else amount(line.get("exact_amount" if fixed else "percentage"))
                )
                lines.append(
                    {
                        "account": account,
                        "description": line.get("line_description") or "",
                        "mode": AllocationMode.FIXED if fixed else AllocationMode.PERCENT,
                        "amount": value,
                    }
                )
            validate_allocation_lines(lines)
            for position, fields in enumerate(lines, 1):
                persisted(BankRuleLine, business=self.business, rule=rule, position=position, **fields)
            self.link(row, rule)
