from django.db import migrations


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)])
        for code in ("inventory_locations", "goods_receipts", "delivery_notes", "inventory_transfers"):
            modules.get_or_create(business_id=business.pk, code=code, defaults={"enabled": True})


class Migration(migrations.Migration):
    dependencies = [
        ("businesses", "0008_commercial_modules"),
        ("inventory_items", "0008_stock_integrity"),
    ]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
