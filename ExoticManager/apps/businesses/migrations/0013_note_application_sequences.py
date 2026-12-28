from django.db import migrations


def initialize(apps,schema_editor):
    alias=schema_editor.connection.alias
    sequences=apps.get_model('ledger','DocumentSequence').objects.using(alias)
    for business in apps.get_model('businesses','Business').objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)",[str(business.pk)])
        reserved=set(sequences.filter(business_id=business.pk).values_list('prefix',flat=True))
        for kind,default in (('credit_note_application','ANC-'),('debit_note_application','AND-')):
            if sequences.filter(business_id=business.pk,kind=kind).exists(): continue
            prefix,index=default,2
            while prefix in reserved:
                prefix=f'{default[:-1]}{index}-';index+=1
            sequences.create(business_id=business.pk,kind=kind,prefix=prefix)
            reserved.add(prefix)


class Migration(migrations.Migration):
    dependencies=[('businesses','0012_note_modules'),('credit_notes','0004_application_integrity')]
    operations=[migrations.RunPython(initialize,migrations.RunPython.noop)]
