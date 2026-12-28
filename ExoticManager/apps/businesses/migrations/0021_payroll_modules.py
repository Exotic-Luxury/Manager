from django.db import migrations

MODULES = ("employees", "payslips", "expense_claims")
SEQUENCES = {
    "payslip": "NOM-",
    "expense_claim": "RGE-",
    "employee_settlement": "PEM-",
    "expense_claim_reimbursement": "RGM-",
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
    dependencies = [("businesses", "0020_asset_modules"), ("specialized", "0003_party_integrity")]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
