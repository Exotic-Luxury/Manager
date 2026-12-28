"""Translate original fees, accrued time and tax certificates to specialized documents."""

from uuid import uuid5

from apps.billable_time.models import BillableTimeEntry, BillableTimeSettlement
from apps.billable_time.services import post_time, settle_time
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.late_payment_fees.models import LatePaymentFee
from apps.late_payment_fees.services import post_fee
from apps.legacy_import.catalogs import CatalogLoader, day, persisted
from apps.legacy_import.dataset import MigrationError, amount
from apps.sales_invoices.models import SalesInvoice
from apps.withholding_tax_receipts.models import WithholdingTaxReceipt
from apps.withholding_tax_receipts.services import post_receipt

CHARGE_TYPES = {"late_payment_fee", "billable_time", "withholding_tax_receipt"}


class ChargeLoader(CatalogLoader):
    def control(self, kind):
        key = next((key for key, record in self.account_info.items() if record["type"] == kind), None)
        if key is None:
            raise MigrationError(f"Cuenta histórica de servicios ausente: {kind}.")
        return self.accounts[key]

    def invoice(self, key):
        if key:
            self.rows[key].refresh_from_db()
            return self.ref(key, SalesInvoice)
        return None

    def load_charge(self, row) -> None:
        data = self.data(row)
        key = str(row.source_object_id)
        customer = self.ref(data.get("customer"), Customer)
        if customer is None:
            raise MigrationError("Cargo histórico sin cliente.")
        fields = {
            "business": self.business,
            "document_date": day(data["date"]),
            "description": data.get("description") or "",
            "reference": data.get("reference") or "",
        }
        if row.source_type == "late_payment_fee":
            invoice = self.invoice(data.get("sales_invoice"))
            if invoice is None or invoice.party_id != customer.pk:
                raise MigrationError("Recargo histórico sin factura del cliente.")
            fee = persisted(
                LatePaymentFee,
                id=self.destination_id(LatePaymentFee, key),
                invoice=invoice,
                income_account=self.control("profit_and_loss_statement_account_late_payment_fees"),
                amount=amount(data["amount"]),
                **fields,
            )
            post_fee(fee, self.actor, "late_payment_fee")
            self.link(row, fee)
        elif row.source_type == "billable_time":
            entry = persisted(
                BillableTimeEntry,
                id=self.destination_id(BillableTimeEntry, key),
                customer=customer,
                currency=customer.currency or self.currency(None),
                hours=data.get("time_spent") or 0,
                minutes=data.get("time_spent_minutes") or 0,
                hourly_rate=amount(data["hourly_rate"]),
                accrued_account=self.control("balance_sheet_billable_time_account"),
                income_account=self.control("profit_and_loss_statement_account_billable_time_movement"),
                division=self.ref(data.get("division"), Division),
                **fields,
            )
            post_time(entry, self.actor, "billable_time")
            self.link(row, entry)
        else:
            receipt = persisted(
                WithholdingTaxReceipt,
                id=self.destination_id(WithholdingTaxReceipt, key),
                customer=customer,
                currency=customer.currency or self.currency(None),
                receivable_account=self.control("balance_sheet_withholding_tax_receivable_account"),
                recognized_account=self.control("balance_sheet_withholding_tax_account"),
                amount=amount(data["amount"]),
                **fields,
            )
            post_receipt(receipt, self.actor, "withholding_tax_receipt")
            self.link(row, receipt)

    def load_settlements(self) -> None:
        for row in self.of_type("billable_time"):
            data = self.data(row)
            if data.get("status") not in ("invoiced", "written_off"):
                continue
            row.refresh_from_db()
            if row.destination_id is None:
                raise MigrationError("El tiempo facturable histórico no se ha contabilizado.")
            entry = BillableTimeEntry.objects.get(pk=row.destination_id, business=self.business)
            invoice = self.invoice(data.get("sales_invoice")) if data["status"] == "invoiced" else None
            if data["status"] == "invoiced":
                if invoice is None or invoice.document_date is None:
                    raise MigrationError("Tiempo facturable histórico sin factura.")
                day_of = max(entry.document_date, invoice.document_date)
                mode = "invoice"
            else:
                if not data.get("written_off_date"):
                    raise MigrationError("Tiempo histórico dado de baja sin fecha.")
                day_of = max(entry.document_date, day(data["written_off_date"]))
                mode = "write_off"
            settlement = persisted(
                BillableTimeSettlement,
                id=uuid5(entry.pk, "legacy-settlement"),
                business=self.business,
                entry=entry,
                invoice=invoice,
                mode=mode,
                document_date=day_of,
                description="Liquidación histórica de tiempo",
            )
            settle_time(settlement, self.actor, "billable_time_settlement")
