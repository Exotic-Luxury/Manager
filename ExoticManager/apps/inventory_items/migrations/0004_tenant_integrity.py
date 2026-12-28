from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('inventory_items', '0003_inventoryitem_tax_code_inventoryitem_unit_name_and_more'), ('ledger', '0002_integrity')]
    operations = [migrations.RunSQL("""
ALTER TABLE inventory_items_inventoryitem ADD CONSTRAINT tenant_inventoryitem_inventory_account FOREIGN KEY (business_id, inventory_account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE inventory_items_inventoryitem ADD CONSTRAINT tenant_inventoryitem_sales_account FOREIGN KEY (business_id, sales_account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE inventory_items_inventoryitem ADD CONSTRAINT tenant_inventoryitem_tax_code FOREIGN KEY (business_id, tax_code_id) REFERENCES taxes_taxcode (business_id, id);
ALTER TABLE inventory_items_inventoryitem ADD CONSTRAINT inventoryitem_price_finite CHECK (sales_price <> 'NaN'::numeric AND purchase_price <> 'NaN'::numeric);
""", """
ALTER TABLE inventory_items_inventoryitem DROP CONSTRAINT tenant_inventoryitem_inventory_account;
ALTER TABLE inventory_items_inventoryitem DROP CONSTRAINT tenant_inventoryitem_sales_account;
ALTER TABLE inventory_items_inventoryitem DROP CONSTRAINT tenant_inventoryitem_tax_code;
ALTER TABLE inventory_items_inventoryitem DROP CONSTRAINT inventoryitem_price_finite;
""")]
