from django.db import migrations


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    module = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    sequence = apps.get_model("ledger", "DocumentSequence").objects.using(alias)
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)])
        module.get_or_create(business_id=business.pk, code="inventory_write_offs", defaults={"enabled": True})
        reserved = set(sequence.filter(business_id=business.pk).values_list("prefix", flat=True))
        for kind, default in (("inventory_cost", "CST-"), ("inventory_write_off", "BI-")):
            if sequence.filter(business_id=business.pk, kind=kind).exists():
                continue
            prefix = default
            index = 2
            while prefix in reserved:
                prefix = f"{default[:-1]}{index}-"
                index += 1
            sequence.create(business_id=business.pk, kind=kind, prefix=prefix)
            reserved.add(prefix)


class Migration(migrations.Migration):
    dependencies = [("businesses", "0009_stock_modules"), ("inventory_items", "0012_preserve_legacy_valuation_method")]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
