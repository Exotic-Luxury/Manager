from django.db import migrations


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)])
        modules.get_or_create(business_id=business.pk, code="production_orders", defaults={"enabled": True})


class Migration(migrations.Migration):
    dependencies = [("businesses", "0025_inventory_kit_module"), ("production_orders", "0002_integrity")]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
