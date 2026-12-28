"""Independent historical reconciliation of stock ownership, valuation and locations."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import uuid5

from apps.inventory_items.models import InventoryItem, StockCostLayer, StockMovement
from apps.inventory_locations.models import InventoryLocation
from apps.legacy_import.catalogs import day
from apps.legacy_import.dataset import MigrationError, amount
from apps.legacy_import.documents import STOCK, DocumentLoader

ZERO = Decimal(0)
INVOICE_TYPES = {"purchase_invoice", "sales_invoice", "credit_note", "debit_note"}


def location_id(loader: DocumentLoader, key: str | None) -> str:
    if key:
        mapping = loader.rows.get(key)
        if mapping is None or mapping.destination_model != InventoryLocation._meta.label_lower or not mapping.destination_id:
            raise MigrationError(f"Almacén sin relación de destino: {key}")
        return str(mapping.destination_id)
    return str(uuid5(loader.business.pk, "manager-unspecified-location"))


def item_id(loader: DocumentLoader, key: str) -> str:
    mapping = loader.rows.get(key)
    if mapping is None or mapping.destination_model != InventoryItem._meta.label_lower or not mapping.destination_id:
        raise MigrationError(f"Artículo sin relación de destino: {key}")
    return str(mapping.destination_id)


def compare_values(expected: dict, actual: dict, code: str, differences: list[dict[str, Any]]) -> None:
    for key in sorted(expected.keys() | actual.keys()):
        if expected.get(key, ZERO) != actual.get(key, ZERO):
            differences.append({"code": code, "key": list(key) if isinstance(key, tuple) else key,
                                "manager": str(expected.get(key, ZERO)), "exoticmanager": str(actual.get(key, ZERO))})


def reconcile_inventory(loader: DocumentLoader, cutoff: date, differences: list[dict[str, Any]]) -> bool:
    report = next((report for report in loader.source.get("official_inventory", []) if report["as_of"] == cutoff.isoformat()), None)
    if report is None:
        return False
    expected_qty: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    expected_value: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    expected_physical: dict[tuple[str, str, str, str], Decimal] = defaultdict(Decimal)
    for line in loader.source["postings"]:
        key = line.get("inventory_item_id")
        if not key or day(line["date"]) > cutoff or line["cash_basis_adjustment"] or not loader.account_info[line["account_id"]]["inventory"]:
            continue
        mapping = loader.rows[line["document_id"]]
        if mapping.source_type not in INVOICE_TYPES | STOCK.keys() | {"production_order", "inventory_item_starting_balance"}:
            continue
        if mapping.destination_id is None:
            differences.append({"code": "inventory_unmapped_source", "source_id": line["document_id"]})
            continue
        target_item = item_id(loader, key)
        movement_key = (str(mapping.destination_id), target_item, line["date"])
        if mapping.source_type in INVOICE_TYPES | {"inventory_write_off", "production_order", "inventory_item_starting_balance"}:
            expected_qty[movement_key] += amount(line["quantity"])
            expected_value[movement_key] += amount(line["base_amount"])
        if amount(line["quantity_on_hand"]):
            expected_physical[(*movement_key, location_id(loader, line["inventory_location_id"]))] += amount(line["quantity_on_hand"])

    actual_qty: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    actual_value: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    actual_physical: dict[tuple[str, str, str, str], Decimal] = defaultdict(Decimal)
    owned: dict[str, Decimal] = defaultdict(Decimal)
    values: dict[str, Decimal] = defaultdict(Decimal)
    physical: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    layers = StockCostLayer.objects.filter(business=loader.business, effective_date__lte=cutoff).select_related(
        "purchase_line", "sales_line", "write_off_line", "credit_note_line", "debit_note_line", "production_line", "opening_item")
    for layer in layers:
        source = layer.purchase_line or layer.sales_line or layer.write_off_line or layer.credit_note_line or layer.debit_note_line or layer.production_line
        document_id = str(source.document_id) if source is not None else str(layer.opening_item.opening_balance_id if layer.opening_item else layer.adjustment_id)
        key = (document_id, str(layer.inventory_item_id), layer.effective_date.isoformat())
        actual_qty[key] += layer.quantity
        actual_value[key] += layer.value_base
        owned[key[1]] += layer.quantity
        values[key[1]] += layer.value_base
    movements = StockMovement.objects.filter(business=loader.business, effective_date__lte=cutoff).select_related(
        "receipt_line__document", "delivery_line__document", "transfer_line", "write_off_line", "credit_note_line", "debit_note_line", "production_line", "opening_location__opening_item")
    for movement in movements:
        physical_source = movement.receipt_line or movement.delivery_line or movement.transfer_line or movement.write_off_line or movement.credit_note_line or movement.debit_note_line or movement.production_line
        original_document_id = (movement.receipt_line.document.invoice_id if movement.receipt_line else
                                movement.delivery_line.document.invoice_id if movement.delivery_line else None)
        if movement.opening_location is not None:
            source_document_id = movement.opening_location.opening_item.opening_balance_id
        else:
            assert physical_source is not None
            source_document_id = physical_source.document_id
        key = (str(original_document_id or source_document_id), str(movement.inventory_item_id), movement.effective_date.isoformat(), str(movement.location_id))
        actual_physical[key] += movement.quantity
        physical[(key[1], key[3])] += movement.quantity
    compare_values(expected_qty, actual_qty, "inventory_document_quantity_difference", differences)
    compare_values(expected_value, actual_value, "inventory_document_value_difference", differences)
    compare_values(expected_physical, actual_physical, "inventory_document_physical_difference", differences)
    compare_values({item_id(loader, row["item_id"]): amount(row["quantity"]) for row in report["owned_quantities"]},
                   owned, "manager_inventory_owned_difference", differences)
    compare_values({item_id(loader, row["item_id"]): amount(row["value_base"]) for row in report["values"]},
                   values, "manager_inventory_value_difference", differences)
    compare_values({(item_id(loader, row["item_id"]), location_id(loader, row["location_id"])): amount(row["quantity"])
                    for row in report["physical_quantities"]}, physical, "manager_inventory_physical_difference", differences)
    return True
