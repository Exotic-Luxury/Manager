"""Read-only reconciliation of ownership quantities, cost layers and the general ledger."""
import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction


class Command(BaseCommand):
    help = "Verifica existencias propias, costo acumulado y conciliación diaria de cuentas de inventario."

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
                    WITH history AS (
                        SELECT ordinal,balance_quantity,balance_value_base,effective_date,
                            row_number() OVER w AS position,
                            sum(quantity) OVER w AS quantity,
                            sum(value_base) OVER w AS value,
                            lag(effective_date) OVER w AS previous_day
                        FROM inventory_items_stockcostlayer WHERE business_id=%s
                        WINDOW w AS (PARTITION BY inventory_item_id ORDER BY ordinal)
                    ) SELECT count(*) FILTER(WHERE ordinal<>position OR balance_quantity<>quantity OR balance_value_base<>value
                         OR quantity<0 OR value<0 OR (quantity=0 AND value<>0) OR effective_date<previous_day)
                         FROM history
                """, [key])
                invalid = cursor.fetchone()[0]
                cursor.execute("SELECT exotic_fifo_allocation_check(id) FROM inventory_items_stockcostlayer WHERE business_id=%s",[key])
                cursor.fetchall()
                cursor.execute("""
                    SELECT exotic_inventory_account_check(business_id,id) FROM ledger_account
                    WHERE business_id=%s AND role='inventory'
                """, [key])
                cursor.fetchall()
                cursor.execute("""
                    SELECT exotic_source_consistency(id) FROM ledger_accountingsource
                    WHERE business_id=%s AND kind IN ('purchase_invoice','sales_invoice','inventory_write_off','inventory_cost','inventory_adjustment','credit_note','debit_note','inventory_credit_return','production_order')
                """, [key])
                cursor.fetchall()
                cursor.execute("""
                    SELECT exotic_valuation_document_check('inventory_write_offs_inventorywriteoff','write_off_line',id)
                    FROM inventory_write_offs_inventorywriteoff WHERE business_id=%s
                """, [key])
                cursor.fetchall()
                cursor.execute("SELECT exotic_purchase_landed_check(id) FROM purchase_invoices_purchaseinvoice WHERE business_id=%s", [key])
                cursor.fetchall()
                cursor.execute("SELECT exotic_opening_inventory_check(id) FROM opening_balances_openingbalanceimport WHERE business_id=%s", [key])
                cursor.fetchall()
                cursor.execute("SELECT exotic_production_document_check(id) FROM production_orders_productionorder WHERE business_id=%s", [key])
                cursor.fetchall()
                cursor.execute("""
                    SELECT count(*),count(*) FILTER (WHERE reversal_of_id IS NOT NULL),
                           coalesce(sum(value_base),0)
                    FROM inventory_items_stockcostlayer WHERE business_id=%s
                """, [key])
                count, reversals, value = cursor.fetchone()
                cursor.execute("SELECT count(*) FROM inventory_items_unvaluedinventorysource WHERE business_id=%s", [key])
                legacy = cursor.fetchone()[0]
                cursor.execute("SELECT count(*) FROM inventory_items_stockcostallocation WHERE business_id=%s",[key])
                fifo_count=cursor.fetchone()[0]
                cursor.execute("SELECT count(*) FILTER(WHERE NOT legacy_reference_only),count(*) FILTER(WHERE legacy_reference_only) FROM inventory_items_inventoryunitcost WHERE business_id=%s", [key])
                manual_count, reference_count = cursor.fetchone()
                cursor.execute("SELECT count(*) FROM inventory_items_inventoryvalueadjustment WHERE business_id=%s", [key])
                adjustment_count = cursor.fetchone()[0]
                results.append({"business_id": str(key), "name": name, "layer_count": count, "reversal_count": reversals,
                                "inventory_value_base": str(value), "fifo_allocations": fifo_count, "manual_costs": manual_count, "legacy_unit_cost_references": reference_count, "value_adjustments": adjustment_count, "invalid_layers": invalid, "unvalued_sources": legacy})
        self.stdout.write(json.dumps({"businesses": results}, ensure_ascii=False))
        if any(row["invalid_layers"] or row["unvalued_sources"] for row in results):
            raise CommandError("La empresa tiene valoraciones inválidas o historial de inventario pendiente.")
