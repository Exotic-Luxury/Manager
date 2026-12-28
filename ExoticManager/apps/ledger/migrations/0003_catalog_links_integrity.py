from django.db import migrations

SQL = """
CREATE FUNCTION exotic_account_catalog_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.group_id, NEW.role) IS DISTINCT FROM (OLD.group_id, OLD.role) AND (
        EXISTS(SELECT 1 FROM bank_and_cash_accounts_bankaccount WHERE account_id=OLD.id) OR
        EXISTS(SELECT 1 FROM customers_customer WHERE control_account_id=OLD.id) OR
        EXISTS(SELECT 1 FROM suppliers_supplier WHERE control_account_id=OLD.id) OR
        EXISTS(SELECT 1 FROM inventory_items_inventoryitem WHERE inventory_account_id=OLD.id OR sales_account_id=OLD.id) OR
        EXISTS(SELECT 1 FROM non_inventory_items_noninventoryitem WHERE purchase_account_id=OLD.id OR sales_account_id=OLD.id) OR
        EXISTS(SELECT 1 FROM taxes_taxcomponent WHERE account_id=OLD.id)
    ) THEN
        RAISE EXCEPTION 'Account classification is referenced by a catalogue' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER account_catalog_guard BEFORE UPDATE ON ledger_account
FOR EACH ROW EXECUTE FUNCTION exotic_account_catalog_guard();
"""
REVERSE = """
DROP TRIGGER account_catalog_guard ON ledger_account;
DROP FUNCTION exotic_account_catalog_guard();
"""

class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0002_integrity"),
        ("bank_and_cash_accounts", "0004_bank_integrity"),
        ("customers", "0004_tenant_integrity"),
        ("suppliers", "0003_tenant_integrity"),
        ("inventory_items", "0004_tenant_integrity"),
        ("non_inventory_items", "0004_tenant_integrity"),
        ("taxes", "0003_integrity"),
    ]
    operations = [migrations.RunSQL(SQL, REVERSE)]
