from django.db import migrations

# Keep this whitelist aligned with apps.attachments.services, including its
# model labels and physical tables. Historical rows without an eligible target
# remain in the company archive.
TARGETS = {
    "customers": ("customers.customer", "customers_customer"),
    "suppliers": ("suppliers.supplier", "suppliers_supplier"),
    "sales_quotes": ("sales_quotes.salesquote", "sales_quotes_salesquote"),
    "purchase_quotes": ("purchase_quotes.purchasequote", "purchase_quotes_purchasequote"),
    "sales_orders": ("sales_orders.salesorder", "sales_orders_salesorder"),
    "purchase_orders": ("purchase_orders.purchaseorder", "purchase_orders_purchaseorder"),
    "sales_invoices": ("sales_invoices.salesinvoice", "sales_invoices_salesinvoice"),
    "purchase_invoices": ("purchase_invoices.purchaseinvoice", "purchase_invoices_purchaseinvoice"),
    "payments": ("payments.payment", "payments_payment"),
    "receipts": ("receipts.receipt", "receipts_receipt"),
    "journal_entries": ("journal_entries.journalentry", "journal_entries_journalentry"),
}


def backfill(apps, schema_editor):
    alias = schema_editor.connection.alias
    attachments = apps.get_model("attachments", "Attachment").objects.using(alias)
    maps = apps.get_model("legacy_import", "LegacyObjectMap").objects.using(alias)
    modules = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    resources = {model: resource for resource, (model, table) in TARGETS.items()}
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('exoticmanager.migration_business', %s, true)", [str(business.pk)])
        modules.get_or_create(business_id=business.pk, code="attachments", defaults={"enabled": True})
        links = {
            row.source_object_id: (resources[row.destination_model], row.destination_id)
            for row in maps.filter(business_id=business.pk, destination_id__isnull=False,
                                   destination_model__in=resources)
        }
        for attachment in attachments.filter(business_id=business.pk, source_object_id__in=links):
            attachment.document_resource, attachment.document_id = links[attachment.source_object_id]
            attachment.save(update_fields=["document_resource", "document_id"])


CASES = "\n".join(f"WHEN '{resource}' THEN '{table}'" for resource, (_, table) in TARGETS.items())
SQL = f"""
CREATE FUNCTION exotic_attachment_link_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE tab text; found_target boolean;
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='DELETE' THEN OLD.business_id ELSE NEW.business_id END);
    IF TG_OP<>'INSERT' AND OLD.kind<>'upload'
       AND current_setting('exoticmanager.migration_business', true) IS DISTINCT FROM OLD.business_id::text THEN
        RAISE EXCEPTION 'Historical attachment is immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    IF TG_OP='UPDATE' AND (NEW.business_id,NEW.id,NEW.kind) IS DISTINCT FROM (OLD.business_id,OLD.id,OLD.kind) THEN
        RAISE EXCEPTION 'Attachment identity is immutable' USING ERRCODE='23514';
    END IF;
    IF NEW.document_id IS NOT NULL THEN
        tab:=CASE NEW.document_resource {CASES} ELSE NULL END;
        IF tab IS NULL THEN RAISE EXCEPTION 'Unsupported attachment target' USING ERRCODE='23514'; END IF;
        EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I WHERE id=$1 AND business_id=$2)',tab)
            INTO found_target USING NEW.document_id,NEW.business_id;
        IF NOT found_target THEN RAISE EXCEPTION 'Attachment target outside company' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER attachment_link_guard BEFORE INSERT OR UPDATE OR DELETE ON attachments_attachment
  FOR EACH ROW EXECUTE FUNCTION exotic_attachment_link_guard();

CREATE FUNCTION exotic_attachment_parent_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(OLD.business_id);
    IF EXISTS(SELECT 1 FROM attachments_attachment WHERE business_id=OLD.business_id
      AND document_resource=TG_ARGV[0] AND document_id=OLD.id) THEN
        RAISE EXCEPTION 'Document has attachments' USING ERRCODE='23514';
    END IF;
    RETURN OLD;
END;
$$;
"""
REVERSE = "DROP TRIGGER attachment_link_guard ON attachments_attachment; DROP FUNCTION exotic_attachment_link_guard();\n"
for resource, (_, table) in TARGETS.items():
    SQL += f"CREATE TRIGGER attachment_parent_guard BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_attachment_parent_guard('{resource}');\n"
    REVERSE += f"DROP TRIGGER attachment_parent_guard ON {table};\n"
REVERSE += "DROP FUNCTION exotic_attachment_parent_guard();"


class Migration(migrations.Migration):
    dependencies = [
        ("attachments", "0003_attachment_attachment_upload_identity"),
        ("businesses", "0008_commercial_modules"),
        ("sales_orders", "0004_commercial_integrity"),
        ("legacy_import", "0003_migration_scope_guard"),
    ]
    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
        migrations.RunSQL(SQL, REVERSE),
    ]
