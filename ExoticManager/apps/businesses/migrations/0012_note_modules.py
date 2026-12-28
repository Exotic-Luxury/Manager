from django.db import migrations


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model('businesses', 'BusinessModule').objects.using(alias)
    sequences = apps.get_model('ledger', 'DocumentSequence').objects.using(alias)
    for business in apps.get_model('businesses', 'Business').objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)])
        for code in ('credit_notes', 'debit_notes'):
            modules.get_or_create(business_id=business.pk, code=code, defaults={'enabled': True})
        reserved = set(sequences.filter(business_id=business.pk).values_list('prefix', flat=True))
        for kind, default in (('credit_note','NC-'), ('debit_note','ND-')):
            if sequences.filter(business_id=business.pk, kind=kind).exists():
                continue
            prefix, index = default, 2
            while prefix in reserved:
                prefix = f'{default[:-1]}{index}-'
                index += 1
            sequences.create(business_id=business.pk, kind=kind, prefix=prefix)
            reserved.add(prefix)


class Migration(migrations.Migration):
    dependencies = [('businesses','0011_treasury_modules'),('credit_notes','0002_note_integrity')]
    operations = [migrations.RunPython(initialize,migrations.RunPython.noop)]
