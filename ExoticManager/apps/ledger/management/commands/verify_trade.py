"""Reconcile commercial subledgers and cash movements against the immutable ledger."""

import json
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

ZERO = Decimal(0)

PARTIES = (
    ("receivable", "sales_invoices_salesinvoice", "receipts_receipt", "sales_invoice", "receipt", 1),
    ("payable", "purchase_invoices_purchaseinvoice", "payments_payment", "purchase_invoice", "payment", -1),
)


def verify_control(
    cursor: Any, business_id: UUID, config: tuple[str, str, str, str, str, int]
) -> dict[str, str]:
    role, invoices, cash, invoice_kind, cash_kind, sign = config
    fees = "+coalesce((SELECT sum(total_base) FROM late_payment_fees_latepaymentfee f WHERE f.invoice_id=i.id AND f.status='posted'),0)" if role=="receivable" else ""
    fee_kind = "OR s.kind='late_payment_fee'" if role=="receivable" else ""
    cursor.execute(
        f"""
        WITH outstanding AS (
          SELECT i.control_account_id account_id,
            i.total_base{fees}-coalesce((SELECT sum(a.base_amount) FROM {cash}allocation a
                JOIN {cash} m ON m.id=a.document_id AND m.status='posted'
                WHERE a.invoice_id=i.id),0) amount
          FROM {invoices} i WHERE i.business_id=%s AND i.status='posted'
        ), advances AS (
          SELECT m.control_account_id account_id,
            m.advance_base-coalesce((SELECT sum(x.applied_base) FROM {cash} x
                WHERE x.advance_from_id=m.id AND x.status='posted'),0) amount
          FROM {cash} m WHERE m.business_id=%s AND m.status='posted' AND m.advance_amount>0
        ), expected AS (
          SELECT account_id,sum(value) balance FROM (
            SELECT account_id,amount*%s value FROM outstanding
            UNION ALL SELECT account_id,-amount*%s FROM advances
          ) records GROUP BY account_id
        ), actual AS (
          SELECT l.account_id,sum(l.debit_base-l.credit_base) balance
          FROM ledger_postingline l JOIN ledger_posting p ON p.id=l.posting_id AND p.is_finalized
            JOIN ledger_accountingsource s ON s.id=p.source_id JOIN ledger_account a ON a.id=l.account_id
          WHERE p.business_id=%s AND (s.kind IN (%s,%s) {fee_kind}) AND a.role=%s GROUP BY l.account_id
        )
        SELECT coalesce((SELECT sum(amount) FROM outstanding),0),
               coalesce((SELECT sum(amount) FROM advances),0),
               coalesce((SELECT sum(balance) FROM actual),0),
               EXISTS(SELECT 1 FROM expected e FULL JOIN actual a USING(account_id)
                 WHERE coalesce(e.balance,0)<>coalesce(a.balance,0))
        """,
        [business_id, business_id, sign, sign, business_id, invoice_kind, cash_kind, role],
    )
    outstanding, advances, actual, invalid = cursor.fetchone()
    if invalid:
        raise CommandError(
            f"El auxiliar {role} no concilia con las cuentas contables de la empresa {business_id}."
        )
    return {
        "outstanding_base": str(outstanding),
        "available_advance_base": str(advances),
        "ledger_balance_base": str(actual),
    }


def verify_banks(cursor: Any, business_id: UUID) -> str:
    cursor.execute(
        """
        WITH expected AS (
          SELECT bank_account_id,sum(total) amount,sum(total_base) base FROM (
            SELECT bank_account_id,total,total_base FROM receipts_receipt
              WHERE business_id=%s AND status='posted' AND bank_account_id IS NOT NULL
            UNION ALL
            SELECT bank_account_id,-total,-total_base FROM payments_payment
              WHERE business_id=%s AND status='posted' AND bank_account_id IS NOT NULL
          ) documents GROUP BY bank_account_id
        ), actual AS (
          SELECT b.id bank_account_id,sum(l.debit-l.credit) amount,sum(l.debit_base-l.credit_base) base
          FROM bank_and_cash_accounts_bankaccount b JOIN ledger_postingline l ON l.account_id=b.account_id
            JOIN ledger_posting p ON p.id=l.posting_id AND p.is_finalized JOIN ledger_accountingsource s ON s.id=p.source_id
          WHERE b.business_id=%s AND s.kind IN ('receipt','payment') GROUP BY b.id
        )
        SELECT coalesce((SELECT sum(base) FROM actual),0),
            EXISTS(SELECT 1 FROM expected e FULL JOIN actual a USING(bank_account_id)
                WHERE coalesce(e.amount,0)<>coalesce(a.amount,0) OR coalesce(e.base,0)<>coalesce(a.base,0))
        """,
        [business_id, business_id, business_id],
    )
    net, invalid = cursor.fetchone()
    if invalid:
        raise CommandError(
            f"Los movimientos de tesorería no concilian con bancos y caja de la empresa {business_id}."
        )
    return str(net)


class Command(BaseCommand):
    help = "Concilia cotizaciones, órdenes, facturas, asignaciones, anticipos y movimientos bancarios."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID)

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        business = options.get("business_id")
        reports = []
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute(
                "SELECT id,name FROM businesses_business WHERE (%s::uuid IS NULL OR id=%s::uuid) ORDER BY name,id",
                [business, business],
            )
            companies = cursor.fetchall()
            if business and not companies:
                raise CommandError("Empresa no encontrada.")
            for key, name in companies:
                cursor.execute(
                    "SELECT exotic_source_consistency(id) FROM ledger_accountingsource WHERE business_id=%s AND kind IN ('sales_invoice','purchase_invoice','receipt','payment')",
                    [key],
                )
                source_count = len(cursor.fetchall())
                cursor.execute(
                    "SELECT exotic_order_check(id) FROM purchase_orders_purchaseorder WHERE business_id=%s",
                    [key],
                )
                order_count = len(cursor.fetchall())
                cursor.execute(
                    "SELECT exotic_p1_sales_order_check(id) FROM sales_orders_salesorder WHERE business_id=%s",
                    [key],
                )
                sales_order_count = len(cursor.fetchall())
                quote_counts = {}
                for side in ("sales", "purchase"):
                    cursor.execute(
                        f"SELECT exotic_p1_quote_check(%s,id) FROM {side}_quotes_{side}quote WHERE business_id=%s",
                        [side, key],
                    )
                    quote_counts[side + "_quote_count"] = len(cursor.fetchall())
                counts = {}
                for resource, table in (
                    ("sales_invoices", "sales_invoices_salesinvoice"),
                    ("purchase_invoices", "purchase_invoices_purchaseinvoice"),
                    ("receipts", "receipts_receipt"),
                    ("payments", "payments_payment"),
                ):
                    cursor.execute(
                        f"SELECT count(*) FILTER(WHERE status='posted'),count(*) FILTER(WHERE status='reversed') FROM {table} WHERE business_id=%s",
                        [key],
                    )
                    posted, reversed_count = cursor.fetchone()
                    counts[resource] = {"posted": posted, "reversed": reversed_count}
                reports.append(
                    {
                        "business_id": str(key),
                        "name": name,
                        "purchase_order_count": order_count,
                        "sales_order_count": sales_order_count,
                        **quote_counts,
                        "accounting_source_count": source_count,
                        "documents": counts,
                        "receivable": verify_control(cursor, key, PARTIES[0]),
                        "payable": verify_control(cursor, key, PARTIES[1]),
                        "cash_document_net_base": verify_banks(cursor, key),
                        "reconciled": True,
                    }
                )
        self.stdout.write(json.dumps({"businesses": reports}, ensure_ascii=False))
