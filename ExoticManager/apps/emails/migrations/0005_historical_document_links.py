from django.db import migrations


def backfill(apps,schema_editor):
    alias=schema_editor.connection.alias
    email=apps.get_model('emails','EmailMessage').objects.using(alias)
    maps=apps.get_model('legacy_import','LegacyObjectMap').objects.using(alias)
    resources={'sales_quotes','purchase_quotes','sales_orders','purchase_orders','sales_invoices','purchase_invoices','credit_notes','debit_notes','payments','receipts','goods_receipts','delivery_notes','inventory_transfers','inventory_write_offs','journal_entries','inter_account_transfers'}
    for message in email.filter(legacy_id__isnull=False,source_object_id__isnull=False).iterator():
        row=maps.filter(business_id=message.business_id,source_object_id=message.source_object_id,destination_id__isnull=False).first()
        if row and row.destination_model.split('.')[0] in resources:
            with schema_editor.connection.cursor() as cursor:
                cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)",[str(message.business_id)])
            email.filter(pk=message.pk).update(document_resource=row.destination_model.split('.')[0],document_id=row.destination_id)


class Migration(migrations.Migration):
    dependencies=[('emails','0004_alter_emailtemplate_body_alter_emailtemplate_subject'),('legacy_import','0003_migration_scope_guard')]
    operations=[migrations.RunPython(backfill,migrations.RunPython.noop)]
