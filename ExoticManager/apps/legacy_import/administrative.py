"""Migration of organizational records and recurring transaction templates."""

from datetime import timedelta
from decimal import Decimal

from apps.common.cash_services import PAYMENT, RECEIPT, save_cash
from apps.common.document_services import PURCHASE_INVOICE, save_commercial
from apps.customer_portals.models import CustomerPortal
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.employees.models import Employee
from apps.extensions.models import ExtensionConfiguration, ExtensionRegistration
from apps.folders.models import Folder
from apps.inter_account_transfers.models import InterAccountTransfer
from apps.journal_entries.services import create_journal
from apps.legacy_import.catalogs import day, persisted
from apps.legacy_import.dataset import MigrationError, amount
from apps.legacy_import.documents import COMMERCIAL, DocumentLoader
from apps.payslips.models import Payslip, PayslipItem, PayslipLine
from apps.projects.models import Project
from apps.recurring_transactions.models import RecurringSchedule
from apps.suppliers.models import Supplier

RECURRING_TYPES = {
    "recurring_sales_invoice",
    "recurring_purchase_invoice",
    "recurring_sales_order",
    "recurring_purchase_order",
    "recurring_sales_quote",
    "recurring_journal_entry",
    "recurring_payment",
    "recurring_receipt",
    "recurring_inter_account_transfer",
    "recurring_payslip",
}
ADMIN_TYPES = {"folder", "customer_portal", "script_extension", *RECURRING_TYPES}


class AdministrativeLoader(DocumentLoader):
    def load_administration(self) -> None:
        for row in self.of_type("folder"):
            data = self.data(row)
            key = str(row.source_object_id)
            self.link(
                row,
                persisted(
                    Folder,
                    id=self.destination_id(Folder, key),
                    business=self.business,
                    name=data.get("description") or "Carpeta",
                ),
            )
        for row in self.of_type("customer_portal"):
            data = self.data(row)
            key = str(row.source_object_id)
            customer = self.ref(data.get("customer"), Customer)
            if customer is None:
                raise MigrationError("Portal histórico sin cliente.")
            self.link(
                row,
                persisted(
                    CustomerPortal,
                    id=self.destination_id(CustomerPortal, key),
                    business=self.business,
                    customer=customer,
                    show_quotes=bool(data.get("sales_quotes")),
                    show_orders=bool(data.get("sales_orders")),
                    show_invoices=bool(data.get("sales_invoices")),
                    show_credit_notes=bool(data.get("credit_notes")),
                    show_delivery_notes=bool(data.get("delivery_notes")),
                    show_receipts=False,
                ),
            )
        for row in self.of_type("script_extension"):
            data = self.data(row)
            key = str(row.source_object_id)
            extension = persisted(
                ExtensionRegistration,
                id=self.destination_id(ExtensionRegistration, key),
                business=self.business,
                code=f"LEG-{key.replace('-', '')}",
                name=data.get("name") or "Extensión histórica",
                description="Extensión de ManagerServer archivada",
                is_active=False,
            )
            persisted(
                ExtensionConfiguration,
                business=self.business,
                extension=extension,
                manifest={
                    "legacy_script": data.get("script") or "",
                    "legacy_location": data.get("location"),
                    "legacy_custom_location": data.get("custom_location"),
                    "legacy_inactive": bool(data.get("inactive")),
                },
            )
            self.link(row, extension)
        for row in self.of_type(*RECURRING_TYPES):
            self.load_recurring(row)

    def load_recurring(self, row) -> None:
        data = self.data(row)
        key = str(row.source_object_id)
        source_kind = row.source_type.removeprefix("recurring_")
        active = bool(data.get("next_issue_date"))
        when = day(data.get("next_issue_date") or self.source["source_as_of"])
        end = day(data["until_date"]) if data.get("until_date") else None
        description = data.get("description") or data.get("narration") or ""
        if any(data.get(field) for field in ("rounding", "early_payment_discount", "late_payment_fees")):
            raise MigrationError("La plantilla recurrente requiere homologar ajustes documentales.")
        if source_kind in COMMERCIAL:
            spec = COMMERCIAL[source_kind]
            party = (
                self.ref(data.get("customer"), Customer)
                if spec.sale
                else self.ref(data.get("supplier"), Supplier)
            )
            if party is None:
                raise MigrationError("Plantilla recurrente sin tercero.")
            fields = {
                "party": party,
                "currency": party.currency or self.currency(None),
                "division": party.division,
                "description": description,
                "document_date": when,
                "amount_includes_tax": bool(data.get("amounts_include_tax")),
            }
            if not spec.order:
                fields["due_date"] = when + timedelta(days=data.get("due_date_days") or 0)
            elif data.get("expiry_date") is not None:
                fields["expected_date"] = when + timedelta(days=data["expiry_date"])
            if data.get("withholding_tax"):
                tax_type = data.get("withholding_tax_type")
                fields["withholding_percent" if tax_type == "rate" else "withholding_amount"] = amount(
                    data.get("withholding_tax_percentage") or data.get("withholding_tax_rate")
                    if tax_type == "rate"
                    else data.get("withholding_tax_amount")
                )
                if not spec.order:
                    kind = (
                        "balance_sheet_withholding_tax_receivable_account"
                        if spec.sale
                        else "balance_sheet_withholding_tax_payable_account"
                    )
                    account = next(
                        (
                            self.accounts[account_id]
                            for account_id, info in self.account_info.items()
                            if info["type"] == kind
                        ),
                        None,
                    )
                    if account is None:
                        raise MigrationError("Plantilla recurrente sin cuenta de retención.")
                    fields["withholding_account"] = account
            fields["lines"] = [expanded for line in data.get("lines") or [] for expanded in self.commercial_lines(line, spec, data)]
            if spec == PURCHASE_INVOICE and data.get("freight_in"):
                fields["landed_costs"] = self.landed_costs(data)
            template = save_commercial(spec=spec, business=self.business, actor=self.actor, data=fields)
            resource = spec.resource
        elif source_kind == "journal_entry":
            lines = []
            for line in data.get("lines") or []:
                if any(
                    line.get(field)
                    for field in (
                        "tax_code",
                        "item",
                        "customer",
                        "supplier",
                        "fixed_asset",
                        "employee",
                        "capital_account",
                        "special_account",
                        "investment",
                        "accounts_receivable_customer",
                        "accounts_payable_supplier",
                    )
                ):
                    raise MigrationError("Plantilla de asiento recurrente con submayor o impuesto.")
                bank = self.banks.get(line.get("bank_or_cash_account"))
                account = bank.account if bank else self.account(line.get("account"))
                if account is None:
                    raise MigrationError("Plantilla de asiento con cuenta ausente.")
                lines.append(
                    {
                        "account": account,
                        "currency": bank.currency if bank else self.currency(data.get("currency")),
                        "debit": amount(line.get("debit")),
                        "credit": amount(line.get("credit")),
                        "division": self.ref(line.get("division"), Division),
                        "project": self.ref(line.get("project"), Project),
                        "description": line.get("line_description") or "",
                    }
                )
            template = create_journal(
                business=self.business,
                actor=self.actor,
                entry_date=when,
                description=description,
                lines=lines,
            )
            resource = "journal_entries"
        elif source_kind == "inter_account_transfer":
            source = self.banks.get(data.get("paid_from") or "")
            destination = self.banks.get(data.get("received_in") or "")
            if source is None or destination is None:
                raise MigrationError("Plantilla de transferencia sin bancos.")
            template = persisted(
                InterAccountTransfer,
                business=self.business,
                document_date=when,
                from_bank=source,
                to_bank=destination,
                sent_amount=amount(data["credit_amount"]),
                received_amount=amount(data["debit_amount"]),
                description=description,
            )
            resource = "inter_account_transfers"
        elif source_kind in ("payment", "receipt"):
            spec = PAYMENT if source_kind == "payment" else RECEIPT
            bank = self.banks.get(data.get("paid_from" if source_kind == "payment" else "received_in") or "")
            if bank is None:
                raise MigrationError("Plantilla de tesorería sin banco.")
            party = (
                self.ref(data.get("supplier"), Supplier)
                if source_kind == "payment"
                else self.ref(data.get("customer"), Customer)
            )
            lines = []
            advance = Decimal(0)
            for line in data.get("lines") or []:
                if any(
                    line.get(field)
                    for field in (
                        "item",
                        "tax_code",
                        "capital_account",
                        "employee",
                        "fixed_asset",
                        "intangible_asset",
                        "special_account",
                        "investment",
                        "purchase_invoice",
                        "accounts_receivable_sales_invoice",
                        "billable_expense_customer",
                    )
                ):
                    raise MigrationError("Plantilla de tesorería requiere homologar líneas especializadas.")
                account = self.account(line.get("account"))
                if account is None:
                    raise MigrationError("Plantilla de tesorería sin cuenta.")
                qty = (
                    amount(line.get("qty"))
                    if line.get("qty") is not None and data.get("quantity_column")
                    else Decimal(1)
                )
                price = amount(
                    line.get("purchase_unit_price" if source_kind == "payment" else "sales_unit_price")
                )
                value = qty * price
                if data.get("discount"):
                    value -= (
                        value * amount(line.get("discount_percentage")) / 100
                        if data.get("discount_type") == "percentage"
                        else amount(line.get("discount_amount"))
                    )
                if account.role in ("receivable", "payable"):
                    if party is None or account.pk != party.control_account_id:
                        raise MigrationError("Plantilla de anticipo con tercero diferente.")
                    advance += value
                elif value:
                    lines.append(
                        {
                            "account": account,
                            "amount": value,
                            "description": line.get("line_description") or "",
                            "project": self.ref(line.get("project"), Project),
                        }
                    )
            template = save_cash(
                spec=spec,
                business=self.business,
                actor=self.actor,
                data={
                    "party": party,
                    "currency": bank.currency,
                    "division": party.division if party else None,
                    "description": description,
                    "document_date": when,
                    "bank_account": bank,
                    "advance_amount": advance,
                    "lines": lines,
                    "allocations": [],
                },
            )
            resource = spec.resource
        else:
            employee = self.ref(data.get("employee"), Employee)
            if employee is None:
                raise MigrationError("Plantilla de nómina sin empleado.")
            start = day(data["totals_period_start"]) if data.get("totals_period_start") else when
            template = persisted(
                Payslip,
                business=self.business,
                employee=employee,
                document_date=when,
                description=description,
                period_start=min(start, when),
                period_end=when,
            )
            position = 0
            for part, amount_field in (
                ("earnings", "unit_price"),
                ("deductions", "deduction_amount"),
                ("contributions", "contribution_amount"),
            ):
                for line in data.get(part) or []:
                    value = amount(line.get(amount_field))
                    if not value:
                        continue
                    item = self.ref(line.get("item"), PayslipItem)
                    if item is None:
                        raise MigrationError("Concepto recurrente de nómina inexistente.")
                    position += 1
                    persisted(
                        PayslipLine,
                        business=self.business,
                        document=template,
                        position=position,
                        item=item,
                        description=line.get("description") or "",
                        quantity=amount(line["units"]) if line.get("units") is not None else 1,
                        unit_price=value,
                        division=self.ref(line.get("division"), Division),
                        project=self.ref(line.get("project"), Project),
                    )
            resource = "payslips"
        frequency = {"day": "daily", "week": "weekly", "month": "monthly"}.get(data.get("period_type") or "")
        if frequency is None:
            raise MigrationError("Frecuencia recurrente desconocida.")
        schedule = persisted(
            RecurringSchedule,
            id=self.destination_id(RecurringSchedule, key),
            business=self.business,
            name=description or f"Serie {key[:8]}",
            resource=resource,
            template_id=template.pk,
            created_by=self.actor,
            frequency=frequency,
            interval=data.get("interval") or 1,
            anchor_day=31 if data.get("month_day") == "on_the_last_day" else when.day,
            next_date=when,
            end_date=end,
            is_active=active and (end is None or when <= end),
        )
        self.link(row, schedule)
