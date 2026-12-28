from django.db import migrations


def preserve_methods(apps, schema_editor):
    alias = schema_editor.connection.alias
    mapping = apps.get_model("legacy_import", "LegacyObjectMap").objects.using(alias)
    inventory = apps.get_model("inventory_items", "InventoryItem").objects.using(alias)
    for row in mapping.filter(source_type="inventory_item", destination_model="inventory_items.inventoryitem",
                              destination_id__isnull=False).iterator():
        data = row.payload.get("data") or {}
        method = data.get("valuation_method") or "first_in_first_out"
        if method not in {"first_in_first_out", "weighted_average_cost", "manual"}:
            method = "manual"
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(row.business_id)])
        inventory.filter(pk=row.destination_id, business_id=row.business_id).update(valuation_method=method)


class Migration(migrations.Migration):
    dependencies = [("inventory_items", "0011_valuation_integrity"), ("legacy_import", "0003_migration_scope_guard")]
    operations = [migrations.RunPython(preserve_methods, migrations.RunPython.noop)]
