from django.db import migrations

MODULES = ("sales_quotes", "purchase_quotes")
SEQUENCES = {"sales_order": "OV-", "sales_quote": "CV-", "purchase_quote": "CC-"}


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    sequences = apps.get_model("ledger", "DocumentSequence").objects.using(alias)
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)])
        for code in MODULES:
            modules.get_or_create(business_id=business.pk, code=code, defaults={"enabled": True})
        reserved = set(sequences.filter(business_id=business.pk).values_list("prefix", flat=True))
        for kind, default in SEQUENCES.items():
            if sequences.filter(business_id=business.pk, kind=kind).exists():
                continue
            prefix = default
            index = 2
            while prefix in reserved:
                prefix = f"{default[:-1]}{index}-"
                index += 1
            sequences.create(business_id=business.pk, kind=kind, prefix=prefix)
            reserved.add(prefix)


class Migration(migrations.Migration):
    dependencies = [
        ("businesses", "0007_business_business_migration_status_valid"),
        ("sales_orders", "0004_commercial_integrity"),
    ]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
