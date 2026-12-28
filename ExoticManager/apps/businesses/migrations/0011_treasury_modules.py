from django.db import migrations


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model('businesses', 'BusinessModule').objects.using(alias)
    sequences = apps.get_model('ledger', 'DocumentSequence').objects.using(alias)
    for business in apps.get_model('businesses', 'Business').objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)])
        for code in ('inter_account_transfers', 'bank_reconciliations'):
            modules.get_or_create(business_id=business.pk, code=code, defaults={'enabled': True})
        if not sequences.filter(business_id=business.pk, kind='inter_account_transfer').exists():
            reserved = set(sequences.filter(business_id=business.pk).values_list('prefix', flat=True))
            prefix = 'TR-'
            index = 2
            while prefix in reserved:
                prefix = f'TR{index}-'
                index += 1
            sequences.create(business_id=business.pk, kind='inter_account_transfer', prefix=prefix)


class Migration(migrations.Migration):
    dependencies = [('businesses', '0010_inventory_valuation_modules'), ('bank_reconciliations', '0002_reconciliation_integrity'),
                    ('inter_account_transfers', '0002_transfer_integrity')]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
