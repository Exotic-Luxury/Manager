from django.db import migrations


def enable(apps, schema_editor):
    alias = schema_editor.connection.alias
    modules = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        for code in ("reports", "integrations"):
            modules.get_or_create(business_id=business.pk, code=code, defaults={"enabled": True})


class Migration(migrations.Migration):
    dependencies = [("businesses","0004_document_defaults")]
    operations = [migrations.RunPython(enable,migrations.RunPython.noop)]
