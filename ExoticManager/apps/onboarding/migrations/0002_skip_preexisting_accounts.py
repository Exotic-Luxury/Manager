from itertools import islice

from django.conf import settings
from django.db import migrations


def mark_existing_accounts(apps, schema_editor):
    alias = schema_editor.connection.alias
    user_model = apps.get_model(settings.AUTH_USER_MODEL)
    progress_model = apps.get_model("onboarding", "GuideProgress")
    users = user_model.objects.using(alias).filter(last_login__isnull=False).values_list("pk", flat=True).iterator()
    while batch := list(islice(users, 1000)):
        progress_model.objects.using(alias).bulk_create(
            [progress_model(user_id=user_id, guide_version=1, status="skipped", step="welcome")
             for user_id in batch], ignore_conflicts=True,
        )


class Migration(migrations.Migration):
    dependencies = [("onboarding", "0001_initial")]
    operations = [migrations.RunPython(mark_existing_accounts, migrations.RunPython.noop)]
