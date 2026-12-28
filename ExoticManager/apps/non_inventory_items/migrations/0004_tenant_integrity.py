from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('non_inventory_items', '0003_noninventoryitem_tax_code_noninventoryitem_unit_name_and_more'), ('ledger', '0002_integrity')]
    operations = [migrations.RunSQL("""
ALTER TABLE non_inventory_items_noninventoryitem ADD CONSTRAINT tenant_noninventoryitem_purchase_account FOREIGN KEY (business_id, purchase_account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE non_inventory_items_noninventoryitem ADD CONSTRAINT tenant_noninventoryitem_sales_account FOREIGN KEY (business_id, sales_account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE non_inventory_items_noninventoryitem ADD CONSTRAINT tenant_noninventoryitem_tax_code FOREIGN KEY (business_id, tax_code_id) REFERENCES taxes_taxcode (business_id, id);
ALTER TABLE non_inventory_items_noninventoryitem ADD CONSTRAINT noninventoryitem_price_finite CHECK (sales_price <> 'NaN'::numeric AND purchase_price <> 'NaN'::numeric);
""", """
ALTER TABLE non_inventory_items_noninventoryitem DROP CONSTRAINT tenant_noninventoryitem_purchase_account;
ALTER TABLE non_inventory_items_noninventoryitem DROP CONSTRAINT tenant_noninventoryitem_sales_account;
ALTER TABLE non_inventory_items_noninventoryitem DROP CONSTRAINT tenant_noninventoryitem_tax_code;
ALTER TABLE non_inventory_items_noninventoryitem DROP CONSTRAINT noninventoryitem_price_finite;
""")]
