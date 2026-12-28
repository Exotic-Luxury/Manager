from django.db import migrations

MODULES = ("folders", "support", "extensions", "customer_portals", "recurring_transactions")


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)]
            )
        for module in MODULES:
            modules.get_or_create(business_id=business.pk, code=module, defaults={"enabled": True})


class Migration(migrations.Migration):
    dependencies = [
        ("businesses", "0023_service_charge_modules"),
        ("folders", "0002_administrative_integrity"),
    ]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
