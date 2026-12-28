from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('suppliers', '0002_supplier_billing_address_supplier_control_account_and_more'), ('ledger', '0002_integrity')]
    operations = [migrations.RunSQL("""
ALTER TABLE suppliers_supplier ADD CONSTRAINT tenant_supplier_control_account FOREIGN KEY (business_id, control_account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE suppliers_supplier ADD CONSTRAINT tenant_supplier_currency FOREIGN KEY (business_id, currency_id) REFERENCES currencies_businesscurrency (business_id, id);
ALTER TABLE suppliers_supplier ADD CONSTRAINT tenant_supplier_division FOREIGN KEY (business_id, division_id) REFERENCES divisions_division (business_id, id);
""", """
ALTER TABLE suppliers_supplier DROP CONSTRAINT tenant_supplier_control_account;
ALTER TABLE suppliers_supplier DROP CONSTRAINT tenant_supplier_currency;
ALTER TABLE suppliers_supplier DROP CONSTRAINT tenant_supplier_division;
""")]
