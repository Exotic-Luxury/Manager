"""Verify persisted physical inventory and historical order fulfillment."""
import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.common.stock_services import DELIVERY, RECEIPT, TRANSFER, WRITE_OFF
from apps.delivery_notes.models import DeliveryNoteInvoiceLink
from apps.goods_receipts.models import GoodsReceiptInvoiceLink
from apps.purchase_orders.models import PurchaseOrder
from apps.sales_orders.models import SalesOrder


class Command(BaseCommand):
    help = "Comprueba cantidades físicas, movimientos compensatorios y cumplimiento histórico de órdenes."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID)

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        scope = options["business_id"]
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute("SELECT id,name FROM businesses_business WHERE (%s::uuid IS NULL OR id=%s::uuid) ORDER BY name,id",
                           [scope, scope])
            companies = cursor.fetchall()
            if scope and not companies:
                raise CommandError("Empresa no encontrada.")
            results = []
            for key, name in companies:
                cursor.execute("""
                    SELECT exotic_stock_balance_check(business_id,location_id,inventory_item_id)
                    FROM inventory_items_stockmovement WHERE business_id=%s
                    GROUP BY business_id,location_id,inventory_item_id
                """, [key])
                cursor.fetchall()
                entry: dict[str, Any] = {"business_id": str(key), "name": name, "documents": {}}
                for spec in (RECEIPT, DELIVERY, TRANSFER, WRITE_OFF):
                    table = spec.model._meta.db_table
                    multiplier = 2 if spec == TRANSFER else 1
                    cursor.execute(f"SELECT exotic_stock_document_check(%s,%s,id,%s) FROM {table} WHERE business_id=%s",
                                   [table, spec.movement_field, multiplier, key])
                    cursor.fetchall()
                    cursor.execute(f"SELECT status,count(*) FROM {table} WHERE business_id=%s GROUP BY status", [key])
                    entry["documents"][spec.resource] = dict(cursor.fetchall())
                    if spec.order_resource:
                        order_table = (PurchaseOrder if spec == RECEIPT else SalesOrder)._meta.db_table
                        cursor.execute(f"SELECT exotic_{spec.movement_field}_order_check(id) FROM {order_table} WHERE business_id=%s",
                                       [key])
                        cursor.fetchall()
                for note_table in ("credit_notes_creditnote", "debit_notes_debitnote"):
                    cursor.execute(f"SELECT exotic_note_inventory_check(%s,id) FROM {note_table} WHERE business_id=%s", [note_table,key])
                    cursor.fetchall()
                for invoice_table, stock_table, order_column, movement_column in (
                    ("purchase_invoices_purchaseinvoice", "goods_receipts_goodsreceipt", "purchase_order_id", "receipt_line_id"),
                    ("sales_invoices_salesinvoice", "delivery_notes_deliverynote", "sales_order_id", "delivery_line_id"),
                ):
                    cursor.execute(f"SELECT exotic_invoice_physical_check(%s,%s,%s,%s,id) FROM {invoice_table} WHERE business_id=%s",
                                   [invoice_table, stock_table, order_column, movement_column, key])
                    cursor.fetchall()
                for link_model in (GoodsReceiptInvoiceLink, DeliveryNoteInvoiceLink):
                    for link in link_model.objects.filter(business_id=key,is_active=True,document__status="posted",invoice__status="posted"):
                        link.clean()
                cursor.execute("""
                    SELECT count(*),count(*) FILTER (WHERE reversal_of_id IS NOT NULL)
                    FROM inventory_items_stockmovement WHERE business_id=%s
                """, [key])
                entry["movement_count"], entry["reversal_count"] = cursor.fetchone()
                results.append(entry)
        self.stdout.write(json.dumps({"businesses": results}, ensure_ascii=False))
