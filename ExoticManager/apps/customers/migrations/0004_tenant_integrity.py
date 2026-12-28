from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('customers', '0003_customer_control_account_customer_currency_and_more'), ('ledger', '0002_integrity')]
    operations = [migrations.RunSQL("""
ALTER TABLE customers_customer ADD CONSTRAINT tenant_customer_control_account FOREIGN KEY (business_id, control_account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE customers_customer ADD CONSTRAINT tenant_customer_currency FOREIGN KEY (business_id, currency_id) REFERENCES currencies_businesscurrency (business_id, id);
ALTER TABLE customers_customer ADD CONSTRAINT tenant_customer_division FOREIGN KEY (business_id, division_id) REFERENCES divisions_division (business_id, id);
""", """
ALTER TABLE customers_customer DROP CONSTRAINT tenant_customer_control_account;
ALTER TABLE customers_customer DROP CONSTRAINT tenant_customer_currency;
ALTER TABLE customers_customer DROP CONSTRAINT tenant_customer_division;
""")]
