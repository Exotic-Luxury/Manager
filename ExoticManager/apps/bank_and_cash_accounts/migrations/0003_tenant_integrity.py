from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('bank_and_cash_accounts', '0002_initial'), ('ledger', '0002_integrity')]
    operations = [migrations.RunSQL("""
ALTER TABLE bank_and_cash_accounts_bankaccount ADD CONSTRAINT tenant_bankaccount_account FOREIGN KEY (business_id, account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE bank_and_cash_accounts_bankaccount ADD CONSTRAINT tenant_bankaccount_currency FOREIGN KEY (business_id, currency_id) REFERENCES currencies_businesscurrency (business_id, id);
""", """
ALTER TABLE bank_and_cash_accounts_bankaccount DROP CONSTRAINT tenant_bankaccount_account;
ALTER TABLE bank_and_cash_accounts_bankaccount DROP CONSTRAINT tenant_bankaccount_currency;
""")]
