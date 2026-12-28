"""Rebuild historical documents through the same atomic posting services used by the API."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from apps.bank_reconciliations.models import BankReconciliation
from apps.bank_reconciliations.services import candidates, change_status, select_movements
from apps.common.cash_services import PAYMENT, RECEIPT, post_cash, save_cash
from apps.common.document_services import (
    CREDIT_NOTE,
    DEBIT_NOTE,
    PURCHASE_INVOICE,
    PURCHASE_ORDER,
    PURCHASE_QUOTE,
    SALES_INVOICE,
    SALES_ORDER,
    SALES_QUOTE,
    DocumentSpec,
    change_order,
    post_invoice,
    save_commercial,
)
from apps.common.note_services import post_note
from apps.common.stock_services import DELIVERY, WRITE_OFF, confirm_stock, save_stock
from apps.common.stock_services import RECEIPT as STOCK_RECEIPT
from apps.common.stock_services import TRANSFER as STOCK_TRANSFER
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.inter_account_transfers.models import InterAccountTransfer
from apps.inter_account_transfers.services import post_transfer
from apps.inventory_items.models import InventoryItem
from apps.inventory_kits.models import InventoryKit
from apps.inventory_kits.services import expand_kit
from apps.journal_entries.models import JournalEntry
from apps.journal_entries.services import post_journal, replace_lines
from apps.ledger.models import Account, AccountingPeriod, DocumentSequence
from apps.ledger.services import close_period
from apps.legacy_import.catalogs import CatalogLoader, day, persisted
from apps.legacy_import.dataset import MigrationError, amount
from apps.legacy_import.models import LegacyObjectMap
from apps.non_inventory_items.models import NonInventoryItem
from apps.opening_balances.services import create_opening_balance
from apps.production_orders.models import LineKind, ProductionOrder, ProductionOrderLine
from apps.production_orders.services import post as post_production
from apps.projects.models import Project
from apps.purchase_invoices.models import PurchaseInvoice
from apps.purchase_orders.models import PurchaseOrder
from apps.purchase_quotes.models import PurchaseQuote
from apps.sales_invoices.models import SalesInvoice
from apps.sales_orders.models import SalesOrder
from apps.sales_quotes.models import SalesQuote
from apps.suppliers.models import Supplier
from apps.taxes.models import TaxCode

COMMERCIAL = {
    "sales_quote": SALES_QUOTE,
    "purchase_quote": PURCHASE_QUOTE,
    "sales_order": SALES_ORDER,
    "purchase_order": PURCHASE_ORDER,
    "sales_invoice": SALES_INVOICE,
    "purchase_invoice": PURCHASE_INVOICE,
}
NOTES = {"credit_note": CREDIT_NOTE, "debit_note": DEBIT_NOTE}
CASH = {"payment": PAYMENT, "receipt": RECEIPT}
OPENING = (
    "balance_sheet_account_starting_balance", "bank_or_cash_account_starting_balance",
    "inventory_item_starting_balance", "fixed_asset_starting_balance", "intangible_asset_starting_balance",
    "employee_starting_balance", "investment_starting_balance", "capital_account_starting_balance",
    "special_account_starting_balance",
)
STOCK = {"goods_receipt": STOCK_RECEIPT, "delivery_note": DELIVERY, "inventory_transfer": STOCK_TRANSFER, "inventory_write_off": WRITE_OFF}
ZERO = Decimal(0)


class DocumentLoader(CatalogLoader):
    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.restore_mappings()
        self.references = {row["id"]: row for row in self.source["documents"]}
        self.lines: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.source["postings"]:
            if not row["cash_basis_adjustment"]:
                self.lines[row["document_id"]].append(row)

    def source_account(self, row: dict[str, Any]) -> Account:
        key = row["account_id"]
        if row.get("bank_id") and self.account_info[key]["bank"]:
            return self.banks[row["bank_id"]].account
        if row.get("bank_id") and self.account_info[key]["type"] == "control_account_for_bank_accounts":
            return self.banks[row["bank_id"]].account
        account = self.account(key)
        if not account:
            raise MigrationError("Partida sin cuenta.")
        return account

    def opening(self) -> None:
        rows = self.of_type(*OPENING)
        if not rows:
            return
        all_lines = [line for row in rows for line in self.lines[str(row.source_object_id)]]
        if any(line.get("investment_id") and amount(line.get("quantity")) and not amount(line["base_amount"]) for line in all_lines):
            raise MigrationError("Unidades históricas de inversión sin valor requieren homologación.")
        source_lines = [line for line in all_lines if amount(line["base_amount"])]
        lines = [self.journal_line(line) for line in source_lines]
        inventory: list[dict[str, Any]] = []
        for row in self.of_type("inventory_item_starting_balance"):
            data = self.data(row)
            item_key = data.get("inventory_item")
            item = self.ref(item_key, InventoryItem)
            if item is None or not isinstance(item_key, str):
                raise MigrationError("Saldo de inventario inicial sin artículo.")
            positions: dict[Any, Decimal] = defaultdict(Decimal)
            suppliers: dict[Any, Decimal] = defaultdict(Decimal)
            customers: dict[Any, Decimal] = defaultdict(Decimal)
            for raw in data.get("qty_on_hand_lines") or []:
                positions[self.location(raw.get("inventory_location"))] += amount(raw["qty_on_hand"])
            for raw in data.get("qty_to_receive_lines") or []:
                supplier = self.ref(raw.get("supplier"), Supplier)
                if supplier is None:
                    raise MigrationError("Cantidad inicial a recibir sin proveedor.")
                suppliers[supplier] += amount(raw["qty_to_receive"])
            for raw in data.get("qty_to_deliver_lines") or []:
                customer = self.ref(raw.get("customer"), Customer)
                if customer is None:
                    raise MigrationError("Cantidad inicial a entregar sin cliente.")
                customers[customer] += amount(raw["qty_to_deliver"])
            source_value = sum((amount(line["base_amount"]) for line in self.lines[str(row.source_object_id)]
                                if self.account_info[line["account_id"]]["inventory"]), ZERO)
            inventory.append({"inventory_item": item, "value_base": source_value,
                "division": self.ref(self.data(self.rows[item_key]).get("division"), Division),
                "locations": [{"location": location, "quantity": quantity} for location, quantity in positions.items() if quantity],
                "commitments": [{"supplier": supplier, "quantity": quantity} for supplier, quantity in suppliers.items() if quantity]
                  + [{"customer": customer, "quantity": quantity} for customer, quantity in customers.items() if quantity],
            })
        target = create_opening_balance(
            business=self.business,
            actor=self.actor,
            effective_date=date.min,
            description="Saldos iniciales originales de Manager",
            lines=lines, inventory=inventory,
        )
        if target.source is not None:
            from apps.employees.models import Employee
            from apps.legacy_import.assets import ASSET_TYPES
            from apps.legacy_import.subledgers import POSTING_SUBLEDGERS, attach_subledger_line
            from apps.specialized.models import DimensionAllocation

            posting = target.source.postings.get(reversal_of__isnull=True, is_finalized=True)
            for source_line, posted_line in zip(source_lines, posting.lines.order_by("position"), strict=True):
                for kind, model in ASSET_TYPES.items():
                    if source_line.get(kind + "_id"):
                        asset = self.ref(source_line[kind + "_id"], model)
                        assert asset is not None
                        DimensionAllocation.objects.create(business=self.business, posting_line=posted_line, kind=kind, object_id=asset.pk)
                employee = self.ref(source_line.get("employee_id"), Employee)
                if employee is not None and posted_line.account_id == employee.control_account_id:
                    if posted_line.currency_id != employee.currency_id:
                        raise MigrationError("Saldo inicial de empleado requiere conversión de su moneda original.")
                    DimensionAllocation.objects.create(
                        business=self.business, posting_line=posted_line, kind="employee", object_id=employee.pk
                    )
                for kind, model in POSTING_SUBLEDGERS.items():
                    entity = self.ref(source_line.get(kind + "_id"), model)
                    if entity is None:
                        continue
                    account_id = entity.cost_account_id if kind == "investment" else entity.control_account_id
                    if posted_line.account_id != account_id:
                        continue
                    if kind != "investment" and posted_line.currency_id != entity.currency_id:
                        raise MigrationError("Saldo inicial especializado requiere conversión de su moneda original.")
                    attach_subledger_line(self, source_line, posted_line, kind, entity)
        for row in rows:
            self.link(row, target)

    def commercial(self, row: LegacyObjectMap) -> None:
        data = self.data(row)
        key = str(row.source_object_id)
        spec = (COMMERCIAL | NOTES)[row.source_type]
        party = self.ref(data["customer"], Customer) if spec.sale else self.ref(data["supplier"], Supplier)
        if not party:
            # Older P0 snapshots preserved header-only sales orders as references.
            if spec == SALES_ORDER and not data.get("lines"):
                self.link(row, persisted(
                    SalesOrder, id=self.destination_id(SalesOrder, key), business=self.business,
                    reference=data.get("reference") or "", description=data.get("description") or "",
                ))
                return
            raise MigrationError(f"Documento sin tercero: {key}")
        fields: dict[str, Any] = {
            "id": self.destination_id(spec.model, key),
            "party": party,
            "reference": data["reference"] or "",
            "description": data.get("description") or "",
            "document_date": day(data.get("issue_date") or data["date"]),
            "currency": party.currency,
            "division": party.division,
            "amount_includes_tax": data["amounts_include_tax"],
        }
        if data.get("withholding_tax"):
            fields[
                "withholding_percent" if data["withholding_tax_type"] == "rate" else "withholding_amount"
            ] = amount(
                data.get("withholding_tax_percentage", data.get("withholding_tax_rate"))
                if data["withholding_tax_type"] == "rate"
                else data["withholding_tax_amount"]
            )
            if not spec.order:
                withholding = [
                    line
                    for line in self.lines[key]
                    if (line["is_tax"] and not line["tax_code_id"] or self.account_info[line["account_id"]]["type"] in ("balance_sheet_withholding_tax_receivable_account","balance_sheet_withholding_tax_payable_account")) and amount(line["base_amount"])
                ]
                if len({line["account_id"] for line in withholding}) != 1:
                    raise MigrationError(f"Cuenta de retención ambigua: {key}")
                fields["withholding_account"] = self.source_account(withholding[0])
        if not spec.order and not spec.note:
            fields["due_date"] = day(self.references[key]["due_date"])
            flag = "also_acts_as_delivery_note" if spec.sale else "also_acts_as_goods_receipt"
            if data.get(flag) and any(item.get("item") and self.rows[item["item"]].source_type in ("inventory_item", "inventory_kit") for item in data.get("lines") or []):
                fields["physical_location"] = self.location(data.get("sales_inventory_location" if spec.sale else "purchase_inventory_location"))
        if spec == SALES_QUOTE and data.get("expiry_date") is not None:
            fields["expected_date"] = fields["document_date"] + timedelta(days=int(data["expiry_date"]))
        if spec.note:
            invoice_model = SalesInvoice if spec.sale else PurchaseInvoice
            invoice_field = "sales_invoice" if spec.sale else "purchase_invoice"
            fields["invoice"] = self.ref(data.get(invoice_field), invoice_model)
            flag = "also_acts_as_delivery_note" if spec.sale else "also_acts_as_goods_receipt"
            if data.get(flag) and any(line.get("item") and self.rows[line["item"]].source_type == "inventory_item" for line in data.get("lines") or []):
                fields["physical_location"] = self.location(data.get("sales_inventory_location" if spec.sale else "purchase_inventory_location"))
        elif not spec.quote:
            quote_field = "sales_quote" if spec.sale else "purchase_quote"
            quote_model = SalesQuote if spec.sale else PurchaseQuote
            fields["quote"] = self.ref(data.get(quote_field), quote_model)
        order: PurchaseOrder | SalesOrder | None = None
        order_field = "sales_order" if spec.sale else "purchase_order"
        if not spec.order and not spec.note and data.get(order_field):
            order = self.ref(data[order_field], SalesOrder) if spec.sale else self.ref(data[order_field], PurchaseOrder)
            fields[order_field] = order
        lines = [expanded for line in data.get("lines") or [] for expanded in self.commercial_lines(line, spec, data)]
        if spec.note:
            for line in lines:
                if line.get("inventory_item"):
                    invoice = fields["invoice"]
                    candidates = list(invoice.lines.filter(inventory_item=line["inventory_item"])) if invoice else []
                    if len(candidates) != 1:
                        raise MigrationError(f"Línea original de devolución ambigua: {key}")
                    line["return_invoice_line"] = candidates[0]
        if order:
            for line in lines:
                candidates = list(
                    order.lines.filter(
                        inventory_item=line.get("inventory_item"),
                        non_inventory_item=line.get("non_inventory_item"),
                    )
                )
                if len(candidates) != 1:
                    raise MigrationError(f"Vínculo a línea de orden ambiguo: {key}")
                line[order_field + "_line"] = candidates[0]
        fields["lines"] = lines
        if spec == PURCHASE_INVOICE and data.get("freight_in"):
            fields["landed_costs"] = self.landed_costs(data)
        target = save_commercial(spec=spec, business=self.business, actor=self.actor, data=fields)
        if spec.order:
            if lines:
                target = change_order(
                    spec=spec, business=self.business, actor=self.actor, key=target.pk, version=target.version
                )
            if data.get("cancelled"):
                target = change_order(
                    spec=spec,
                    business=self.business,
                    actor=self.actor,
                    key=target.pk,
                    version=target.version,
                    cancel=True,
                )
        else:
            if data.get("closed_invoice"):
                raise MigrationError(f"Factura marcada cerrada manualmente: {key}")
            service = post_note if spec.note else post_invoice
            target = service(
                spec=spec, business=self.business, actor=self.actor, key=target.pk, version=target.version
            )
        source_total = amount(self.references[key]["total"])
        if data.get("withholding_tax") and not spec.order:
            source_total -= target.withholding_total
        if target.total != source_total:
            raise MigrationError(f"Total documental no conciliado: {key}")
        self.link(row, target)

    def landed_costs(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {
                "amount": amount(charge["landed_cost_amount"]),
                "description": charge.get("landed_cost_description") or "",
                "tax_code": self.ref(charge.get("landed_cost_tax_code"), TaxCode),
            }
            for charge in data.get("landed_cost_lines") or []
            if amount(charge["landed_cost_amount"])
        ]

    def commercial_lines(self, raw: dict[str, Any], spec: DocumentSpec, data: dict[str, Any]) -> list[dict[str, Any]]:
        item_id = raw.get("item")
        mapping = self.rows.get(item_id) if item_id else None
        if mapping is None or mapping.source_type != "inventory_kit":
            return [self.commercial_line(raw, spec, data)]
        if not spec.sale or spec.note:
            raise MigrationError(f"Variante de documento con kit sin equivalencia conciliada: {item_id}")
        kit = self.ref(item_id, InventoryKit)
        assert kit is not None
        raw_line = dict(raw, item=None)
        revenue = self.commercial_line(raw_line, spec, data)
        lines = expand_kit(kit, revenue["quantity"], revenue["unit_price"], historical=True)
        lines[0].update({key: value for key, value in revenue.items() if value is not None and value != ""})
        if raw.get("tax_code") is None:
            lines[0]["tax_code"] = None
        for line in lines[1:]:
            line["project"] = revenue.get("project")
        return lines

    def commercial_line(
        self, line: dict[str, Any], spec: DocumentSpec, data: dict[str, Any]
    ) -> dict[str, Any]:
        item_id = line.get("item")
        item = self.rows.get(item_id) if item_id else None
        fields: dict[str, Any] = {
            "account": self.account(line.get("account")),
            "tax_code": self.ref(line.get("tax_code"), TaxCode),
            "description": line.get("line_description") or "",
            "project": self.ref(line.get("project"), Project),
            "quantity": amount(line.get("qty")) if line.get("qty") is not None else Decimal(1),
            "unit_price": amount(line["sales_unit_price"] if spec.sale else line["purchase_unit_price"]),
        }
        if item:
            if item.source_type == "inventory_item":
                fields["inventory_item"] = self.ref(item_id, InventoryItem)
            elif item.source_type == "non_inventory_item":
                fields["non_inventory_item"] = self.ref(item_id, NonInventoryItem)
            else:
                raise MigrationError(f"Tipo de artículo no mapeado: {item_id}")
        elif item_id:
            raise MigrationError(f"Artículo huérfano: {item_id}")
        if not item and not fields["description"] and fields["account"]:
            fields["description"] = fields["account"].name
        if data.get("discount"):
            field = "discount_percent" if data["discount_type"] == "percentage" else "discount_amount"
            fields[field] = amount(
                line["discount_percentage"] if field == "discount_percent" else line[field]
            )
        if line.get("division"):
            # Commercial lines do not yet support divisions other than their document's division.
            raise MigrationError("División individual de línea requiere mapeo adicional.")
        return fields

    def journal_line(self, line: dict[str, Any]) -> dict[str, Any]:
        account = self.source_account(line)
        native_currency = account.role == "bank_cash" or (
            day(line["date"]) == date.min and line.get("account_currency_id") != self.source["base_currency"]["id"]
        )
        currency = self.currency(line["account_currency_id"]) if native_currency else self.currency(None)
        value = amount(line["account_amount"] if native_currency else line["base_amount"])
        fields = {
            "account": account,
            "currency": currency,
            "debit": max(value, ZERO),
            "credit": max(-value, ZERO),
            "division": self.ref(line.get("division_id"), Division),
            "description": "",
        }
        if line.get("project_id"):
            fields["project"] = self.ref(line["project_id"], Project)
        return fields

    def journal(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        lines = [self.journal_line(line) for line in self.lines[key] if amount(line["base_amount"])]
        if any(line.get("sales_invoice_id") or line.get("purchase_invoice_id") for line in self.lines[key]):
            raise MigrationError("Asiento con asignación de cartera requiere mapeo adicional.")
        target = persisted(
            JournalEntry,
            id=self.destination_id(JournalEntry, key),
            business=self.business,
            entry_date=day(data["date"]),
            description=data.get("description") or data.get("narration") or "",
            created_by=self.actor,
        )
        replace_lines(target, lines)
        target = post_journal(
            business=self.business,
            actor=self.actor,
            entry_id=target.pk,
            version=target.version,
            legacy_reference=data["reference"] or None,
        )
        self.link(row, target)

    def cash(self, row: LegacyObjectMap) -> None:
        spec = CASH[row.source_type]
        data, key = self.data(row), str(row.source_object_id)
        invoice_model = SalesInvoice if spec.sale else PurchaseInvoice
        party = self.ref(data["customer"], Customer) if spec.sale else self.ref(data["supplier"], Supplier)
        bank_key = data["received_in"] if spec.sale else data["paid_from"]
        bank = self.banks.get(bank_key)
        if not bank:
            raise MigrationError(f"Movimiento sin banco válido: {key}")
        if data.get("cleared") not in (None, "on_the_same_date"):
            raise MigrationError(f"Fecha de compensación bancaria requiere mapeo: {key}")
        direct_lines: list[dict[str, Any]] = []
        allocations: dict[UUID, dict[str, Any]] = {}
        advance = ZERO
        for line in data.get("lines") or []:
            invoice_id = line.get("accounts_receivable_sales_invoice" if spec.sale else "purchase_invoice")
            invoice = self.ref(invoice_id, invoice_model)
            value = amount(line["amount"])
            if invoice:
                proposed = amount(line.get("currency_amount"))
                if bank.currency_id != invoice.currency_id and not proposed:
                    raise MigrationError(f"Asignación multimoneda sin importe de factura explícito: {key}")
                invoice_amount = proposed if bank.currency_id != invoice.currency_id else value
                allocation = allocations.setdefault(
                    invoice.pk, {"invoice": invoice, "amount": ZERO, "invoice_amount": ZERO}
                )
                allocation["amount"] += value
                allocation["invoice_amount"] += invoice_amount
            else:
                account = self.account(line.get("account"))
                if account and account.role in ("receivable", "payable"):
                    if not party or account.pk != party.control_account_id:
                        raise MigrationError(f"Anticipo con tercero o cuenta incongruente: {key}")
                    advance += value
                elif account:
                    if line.get("tax_code") or line.get("item"):
                        raise MigrationError(
                            f"Tesorería con impuesto o artículo requiere mapeo adicional: {key}"
                        )
                    direct_lines.append(
                        {
                            "account": account,
                            "amount": value,
                            "description": line.get("line_description") or "",
                            "project": self.ref(line.get("project"), Project),
                        }
                    )
                else:
                    raise MigrationError(f"Línea de tesorería sin cuenta: {key}")
        fields = {
            "id": self.destination_id(spec.model, key),
            "party": party,
            "bank_account": bank,
            "reference": data["reference"] or "",
            "description": data.get("description") or "",
            "document_date": day(data["date"]),
            "currency": bank.currency,
            "division": party.division if party else None,
            "advance_amount": advance,
            "lines": direct_lines,
            "allocations": list(allocations.values()),
        }
        target = save_cash(spec=spec, business=self.business, actor=self.actor, data=fields)
        target = post_cash(
            spec=spec, business=self.business, actor=self.actor, key=target.pk, version=target.version
        )
        source_total = amount(self.references[key]["total"])
        if data.get("withholding_tax") and not spec.order:
            source_total -= target.withholding_total
        if target.total != source_total:
            raise MigrationError(f"Importe de tesorería no conciliado: {key}")
        self.link(row, target)

    def transfer(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        origin, destination = self.banks.get(data["paid_from"]), self.banks.get(data["received_in"])
        if not origin or not destination:
            raise MigrationError(f"Transferencia sin banco válido: {key}")
        sent = amount(data["credit_amount"])
        received = sent if origin.currency_id == destination.currency_id else amount(data["debit_amount"])
        target = persisted(InterAccountTransfer, id=self.destination_id(InterAccountTransfer, key), business=self.business,
                           reference=data.get("reference") or "", description=data.get("description") or "",
                           document_date=day(data["date"]), from_bank=origin, to_bank=destination,
                           sent_amount=sent, received_amount=received)
        target = post_transfer(business=self.business, actor=self.actor, key=target.pk, version=target.version)
        original = [line for line in self.lines[key] if amount(line["base_amount"])]
        source_sent = sum((-amount(line["base_amount"]) for line in original if line["bank_id"] == data["paid_from"]), ZERO)
        source_received = sum((amount(line["base_amount"]) for line in original if line["bank_id"] == data["received_in"]), ZERO)
        if len(original) != 2 or source_sent != target.sent_base or source_received != target.received_base:
            raise MigrationError(f"Transferencia no conciliada con tasas históricas: {key}")
        self.link(row, target)

    def bank_reconciliation(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        bank = self.banks.get(data["bank_account"])
        if not bank:
            raise MigrationError(f"Conciliación sin banco válido: {key}")
        cutoff = day(data["date"])
        target = persisted(BankReconciliation, id=self.destination_id(BankReconciliation, key), business=self.business,
            reference=f"CB-{bank.code}-{cutoff.isoformat()}", bank_account=bank, statement_date=cutoff, statement_balance=amount(data["statement_balance"]))
        expected: dict[tuple[str, str, Decimal], list[bool]] = defaultdict(list)
        for source in self.source["postings"]:
            if source["bank_id"] != data["bank_account"] or source["cash_basis_adjustment"] or day(source["date"]) > cutoff or not amount(source["base_amount"]):
                continue
            mapping = self.rows[source["document_id"]]
            if not mapping.destination_id or "clear_date" not in source:
                raise MigrationError(f"Movimiento bancario sin trazabilidad o compensación: {key}")
            movement = (str(mapping.destination_id), source["date"], amount(source["account_amount"]))
            expected[movement].append(bool(source["clear_date"] and day(source["clear_date"]) <= cutoff))
        selected = []
        for line in candidates(target).select_related("posting__source"):
            movement = (str(line.posting.source.document_id), line.posting.effective_date.isoformat(), line.debit - line.credit)
            matches = expected.get(movement, [])
            if not matches or len(set(matches)) > 1:
                raise MigrationError(f"Compensación bancaria ambigua o ausente: {key}")
            if matches.pop():
                selected.append(line.pk)
        if any(expected.values()):
            raise MigrationError(f"Movimientos sin reconciliar en destino: {key}")
        for offset in range(0, len(selected), 500):
            target = select_movements(business=self.business, actor=self.actor, key=target.pk, version=target.version,
                                      ids=selected[offset:offset + 500], cleared=True)
        target = change_status(business=self.business, actor=self.actor, key=target.pk, version=target.version)
        self.link(row, target)

    def stock(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        spec = STOCK[row.source_type]
        fields: dict[str, Any] = {
            "id": self.destination_id(spec.model, key),
            "reference": data.get("reference") or "",
            "description": data.get("description") or "",
            "document_date": day(data.get("delivery_date") or data["date"]),
            "location": self.location(data.get("inventory_location")),
        }
        if spec == STOCK_TRANSFER:
            fields["destination"] = self.location(data.get("to_inventory_location"))
        elif spec == WRITE_OFF:
            expense = {line["account_id"] for line in self.lines[key]
                       if not self.account_info[line["account_id"]]["inventory"] and amount(line["base_amount"])}
            account_key = next(iter(expense)) if len(expense) == 1 else data.get("allocation")
            if not expense and not account_key:
                account_key = next((account for account, info in self.account_info.items()
                                    if info["type"] == "profit_and_loss_statement_account_inventory_write_offs"), None)
            account = self.account(account_key)
            if len(expense) > 1 or account is None or account.role != "general" or account.group.kind != "expense":
                raise MigrationError(f"La baja tiene una cuenta de gasto sin equivalencia: {key}")
            fields["expense_account"] = account
            fields["project"] = self.ref(data.get("project"), Project)
        elif spec == STOCK_RECEIPT:
            fields["party"] = self.ref(data.get("supplier"), Supplier)
            fields["order"] = self.ref(data.get("purchase_order"), PurchaseOrder)
        else:
            fields["party"] = self.ref(data.get("customer"), Customer)
            fields["order"] = self.ref(data.get("sales_order"), SalesOrder)
        order = fields.get("order")
        lines = []
        for raw in data.get("items" if spec == WRITE_OFF else "lines") or []:
            item = self.ref(raw.get("inventory_item" if spec == WRITE_OFF else "item"), InventoryItem)
            if not item or amount(raw.get("qty")) <= 0:
                raise MigrationError(f"Línea de inventario sin equivalencia: {key}")
            line = {"inventory_item": item, "quantity": amount(raw["qty"]), "description": raw.get("line_description") or ""}
            if order:
                candidates = list(order.lines.filter(inventory_item=item))
                if len(candidates) != 1:
                    raise MigrationError(f"Vínculo físico a línea de orden ambiguo: {key}")
                line["order_line"] = candidates[0]
            lines.append(line)
        fields["lines"] = lines
        target = save_stock(spec, business=self.business, actor=self.actor, data=fields)
        target = confirm_stock(spec, business=self.business, actor=self.actor, key=target.pk, version=target.version)
        self.link(row, target)

    def production(self, row: LegacyObjectMap) -> None:
        data, key = self.data(row), str(row.source_object_id)
        finished = self.ref(data.get("finished_inventory_item"), InventoryItem)
        if finished is None:
            raise MigrationError(f"Orden de producción sin producto terminado: {key}")
        quantity = amount(data["qty"])
        materials: dict[InventoryItem, Decimal] = defaultdict(Decimal)
        for raw in data.get("bill_of_materials") or []:
            item = self.ref(raw.get("bill_of_materials"), InventoryItem)
            if item is None:
                raise MigrationError(f"Material de producción sin artículo: {key}")
            units = amount(raw["qty"])
            if item.pk == finished.pk:
                quantity -= units
            else:
                materials[item] += units
        target = persisted(ProductionOrder, id=self.destination_id(ProductionOrder, key), business=self.business,
                           reference=data.get("reference") or "", description=data.get("description") or "",
                           document_date=day(data["date"]), location=self.location(data.get("inventory_location")))
        lines: list[dict[str, Any]] = [{"kind": LineKind.FINISHED, "inventory_item": finished, "quantity": quantity}]
        lines.extend({"kind": LineKind.MATERIAL, "inventory_item": item, "quantity": units} for item, units in materials.items())
        if data.get("add_non_inventory_cost_into_production"):
            for raw in data.get("expense_items") or []:
                value = amount(raw["amount"])
                if value:
                    lines.append({"kind": LineKind.OVERHEAD, "account": self.account(raw.get("account")), "amount_base": value,
                                  "division": self.ref(raw.get("division"), Division)})
        for position, fields in enumerate(lines, 1):
            persisted(ProductionOrderLine, business=self.business, document=target, position=position, **fields)
        post_production(target, self.actor, "production_order")
        self.link(row, target)

    def link_stock_invoices(self) -> None:
        from apps.delivery_notes.models import DeliveryNote, DeliveryNoteInvoiceLink
        from apps.goods_receipts.models import GoodsReceipt, GoodsReceiptInvoiceLink

        for kind, document_model, invoice_model, link_model, field in (
            ("goods_receipt", GoodsReceipt, PurchaseInvoice, GoodsReceiptInvoiceLink, "purchase_invoice"),
            ("delivery_note", DeliveryNote, SalesInvoice, DeliveryNoteInvoiceLink, "sales_invoice"),
        ):
            for row in self.of_type(kind):
                invoice_key = self.data(row).get(field)
                if invoice_key:
                    document = self.ref(str(row.source_object_id), document_model)
                    invoice = self.ref(invoice_key, invoice_model)
                    if document is None or invoice is None:
                        raise MigrationError("Vínculo físico a factura sin documento de destino.")
                    persisted(link_model, business=self.business, document=document, invoice=invoice)

    def load_documents(self) -> None:
        from apps.legacy_import.assets import (
            ASSET_DOCUMENTS,
            ASSET_TYPES,
            AssetLoader,
            attach_asset_dimensions,
            disposal_date,
        )
        asset_loader=AssetLoader(self.run,self.actor)
        from apps.legacy_import.payroll import PAYROLL_DOCUMENTS, PayrollLoader, attach_party_dimensions
        payroll_loader=PayrollLoader(self.run,self.actor)
        payroll_loader.restore_mappings()
        from apps.legacy_import.charges import CHARGE_TYPES, ChargeLoader
        from apps.legacy_import.subledgers import attach_subledgers, load_historical_valuations
        charge_loader=ChargeLoader(self.run,self.actor)
        charge_loader.restore_mappings()
        self.opening()
        for kind in ("sales_quote", "purchase_quote", "sales_order", "purchase_order"):
            for row in self.of_type(kind):
                self.commercial(row)
        documents = self.of_type("sales_invoice", "purchase_invoice", "journal_entry", "payment", "receipt", "inter_account_transfer", "credit_note", "debit_note", "production_order", *STOCK, *ASSET_DOCUMENTS, *PAYROLL_DOCUMENTS, *CHARGE_TYPES)
        documents.extend(row for row in self.of_type(*ASSET_TYPES) if disposal_date(row) is not None)
        documents.sort(
            key=lambda r: (
                disposal_date(r) if r.source_type in ASSET_TYPES else day(self.data(r).get("issue_date") or self.data(r).get("delivery_date") or self.data(r)["date"]),
                4 if r.source_type in ASSET_TYPES else 3 if r.source_type in ASSET_DOCUMENTS or r.source_type in CHARGE_TYPES else 2 if r.source_type in CASH else 1 if r.source_type in NOTES else 0,
                r.legacy_timestamp_ticks,
                str(r.source_object_id),
            )
        )
        for row in documents:
            if row.source_type in ASSET_TYPES:
                asset_loader.load_disposal(row)
                continue
            if row.source_type in CHARGE_TYPES:
                charge_loader.load_charge(row)
                row.refresh_from_db()
                continue
            if row.source_type in PAYROLL_DOCUMENTS:
                payroll_loader.load_document(row)
                row.refresh_from_db()
                continue
            if row.source_type in ASSET_DOCUMENTS:
                asset_loader.load_periodic(row)
                row.refresh_from_db()
                continue
            if row.source_type in CASH:
                self.cash(row)
            elif row.source_type in COMMERCIAL or row.source_type in NOTES:
                self.commercial(row)
            elif row.source_type == "inter_account_transfer":
                self.transfer(row)
            elif row.source_type in STOCK:
                self.stock(row)
            elif row.source_type == "production_order":
                self.production(row)
            else:
                self.journal(row)
            attach_asset_dimensions(self,row)
            attach_party_dimensions(self,row)
            attach_subledgers(self,row)
        load_historical_valuations(self)
        self.link_stock_invoices()
        charge_loader.load_settlements()
        for row in sorted(self.of_type("bank_reconciliation"), key=lambda row: (day(self.data(row)["date"]), str(row.source_object_id))):
            self.bank_reconciliation(row)
        self.sequences()
        if close_date := self.lock_date():
            for period in AccountingPeriod.objects.filter(business=self.business, end_date__lte=close_date):
                close_period(
                    business=self.business, actor=self.actor, period_id=period.pk, version=period.version
                )

    def sequences(self) -> None:
        for sequence in DocumentSequence.objects.filter(business=self.business):
            maximum = 0
            for row in self.of_type(sequence.kind):
                reference = self.data(row).get("reference") or ""
                if reference.startswith(sequence.prefix) and reference[len(sequence.prefix) :].isascii():
                    suffix = reference[len(sequence.prefix) :]
                    if suffix.isdecimal():
                        maximum = max(maximum, int(suffix))
            if maximum >= sequence.next_value:
                sequence.next_value = maximum + 1
                sequence.save(update_fields=["next_value", "updated_at"])
