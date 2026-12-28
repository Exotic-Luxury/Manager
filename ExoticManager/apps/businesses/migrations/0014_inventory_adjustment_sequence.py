from django.db import migrations


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    sequences = apps.get_model('ledger', 'DocumentSequence').objects.using(alias)
    for business in apps.get_model('businesses', 'Business').objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)])
        existing = sequences.filter(business_id=business.pk)
        if existing.filter(kind='inventory_adjustment').exists():
            continue
        reserved = set(existing.values_list('prefix', flat=True))
        prefix, index = 'AVI-', 2
        while prefix in reserved:
            prefix = f'AVI{index}-'
            index += 1
        sequences.create(business_id=business.pk, kind='inventory_adjustment', prefix=prefix)


class Migration(migrations.Migration):
    dependencies = [('businesses', '0013_note_application_sequences'), ('inventory_items', '0016_manual_valuation_integrity')]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
