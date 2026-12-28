from django.db import migrations

SEQUENCES = {"purchase_order":"OC-", "purchase_invoice":"FC-", "sales_invoice":"FV-", "payment":"PG-", "receipt":"RC-"}


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model("businesses","BusinessModule").objects.using(alias)
    sequences = apps.get_model("ledger","DocumentSequence").objects.using(alias)
    for business in apps.get_model("businesses","Business").objects.using(alias).iterator():
        for code in ("payments","receipts"):
            modules.get_or_create(business_id=business.pk,code=code,defaults={"enabled":True})
        reserved = set(sequences.filter(business_id=business.pk).values_list("prefix",flat=True))
        for kind,default in SEQUENCES.items():
            if sequences.filter(business_id=business.pk,kind=kind).exists():
                continue
            prefix = default
            index = 2
            while prefix in reserved:
                prefix = f"{default[:-1]}{index}-"
                index += 1
            sequences.create(business_id=business.pk,kind=kind,prefix=prefix)
            reserved.add(prefix)


class Migration(migrations.Migration):
    dependencies = [("businesses","0003_financial_defaults"),("ledger","0005_document_integrity")]
    operations = [migrations.RunPython(initialize,migrations.RunPython.noop)]
