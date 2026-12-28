from django.db import migrations

FOREIGN = {
    "inventory_kits_inventorykit": {"sales_account": "ledger_account", "tax_code": "taxes_taxcode"},
    "inventory_kits_inventorykitcomponent": {"kit": "inventory_kits_inventorykit", "inventory_item": "inventory_items_inventoryitem"},
}

SQL = "\n".join(
    f"ALTER TABLE {table} ADD CONSTRAINT kit_{field}_scope FOREIGN KEY (business_id,{field}_id) REFERENCES {target}(business_id,id);"
    for table, fields in FOREIGN.items() for field, target in fields.items()
) + "\n" + "\n".join(
    f"CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();"
    for table in FOREIGN
)

REVERSE = "\n".join(
    f"ALTER TABLE {table} DROP CONSTRAINT kit_{field}_scope;"
    for table, fields in FOREIGN.items() for field in fields
) + "\n" + "\n".join(f"DROP TRIGGER exotic_migration_guard ON {table};" for table in FOREIGN)


class Migration(migrations.Migration):
    dependencies = [("inventory_kits", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
