from django.db import migrations

MODULES = ("investments", "capital_accounts", "special_accounts")
SEQUENCES = {
    "investment_transaction": "IMV-",
    "investment_valuation": "IVL-",
    "capital_transaction": "CAP-",
    "special_account_transaction": "CES-",
}


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    sequences = apps.get_model("ledger", "DocumentSequence").objects.using(alias)
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)]
            )
        for module in MODULES:
            modules.get_or_create(business_id=business.pk, code=module, defaults={"enabled": True})
        for kind, prefix in SEQUENCES.items():
            while sequences.filter(business_id=business.pk, prefix=prefix).exists():
                prefix = "X" + prefix
            sequences.get_or_create(business_id=business.pk, kind=kind, defaults={"prefix": prefix})


class Migration(migrations.Migration):
    dependencies = [("businesses", "0021_payroll_modules"), ("specialized", "0004_subledger_integrity")]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
