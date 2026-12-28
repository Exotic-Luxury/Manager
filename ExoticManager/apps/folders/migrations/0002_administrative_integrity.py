from importlib import import_module

from django.db import migrations

ATTACHMENTS = import_module("apps.attachments.migrations.0004_document_links")
TARGETS = {
    "customers": "customers_customer", "suppliers": "suppliers_supplier", "projects": "projects_project",
    "sales_quotes": "sales_quotes_salesquote", "purchase_quotes": "purchase_quotes_purchasequote",
    "sales_orders": "sales_orders_salesorder", "purchase_orders": "purchase_orders_purchaseorder",
    "sales_invoices": "sales_invoices_salesinvoice", "purchase_invoices": "purchase_invoices_purchaseinvoice",
    "credit_notes": "credit_notes_creditnote", "debit_notes": "debit_notes_debitnote",
    "payments": "payments_payment", "receipts": "receipts_receipt", "journal_entries": "journal_entries_journalentry",
    "inventory_items": "inventory_items_inventoryitem", "employees": "employees_employee",
    "fixed_assets": "fixed_assets_fixedasset", "intangible_assets": "intangible_assets_intangibleasset",
}
RECURRING = {key: TARGETS[key] for key in (
    "sales_quotes", "sales_orders", "sales_invoices", "purchase_quotes", "purchase_orders",
    "purchase_invoices", "receipts", "payments", "journal_entries",
)}
RECURRING.update({"inter_account_transfers": "inter_account_transfers_interaccounttransfer", "payslips": "payslips_payslip"})
FOREIGN = {
    "folders_folder": {},
    "folders_foldermembership": {"folder": "folders_folder"},
    "extensions_extensionregistration": {},
    "extensions_extensionconfiguration": {"extension": "extensions_extensionregistration"},
    "support_supportrequest": {},
    "support_supportmessage": {"request": "support_supportrequest"},
    "customer_portals_customerportal": {"customer": "customers_customer"},
    "customer_portals_portalaccessgrant": {"portal": "customer_portals_customerportal"},
    "recurring_transactions_recurringschedule": {},
    "recurring_transactions_recurringoccurrence": {"schedule": "recurring_transactions_recurringschedule"},
}


def cases(targets):
    return " ".join(f"WHEN '{resource}' THEN '{table}'" for resource, table in targets.items())


ATTACHMENT_FUNCTION = ATTACHMENTS.SQL.split("CREATE TRIGGER attachment_link_guard", 1)[0].replace(
    "CREATE FUNCTION exotic_attachment_link_guard", "CREATE OR REPLACE FUNCTION exotic_attachment_link_guard"
)
SQL = "\n".join(
    f"ALTER TABLE {table} ADD CONSTRAINT {table[:27]}_{field}_scope FOREIGN KEY (business_id,{field}_id) REFERENCES {target}(business_id,id);"
    for table, fields in FOREIGN.items() for field, target in fields.items()
) + "\n" + "\n".join(
    f"CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();"
    for table in FOREIGN
) + ATTACHMENT_FUNCTION.replace(
    "ELSE NULL END;", "WHEN 'folders' THEN 'folders_folder' ELSE NULL END;", 1
) + f"""
CREATE TRIGGER attachment_parent_guard BEFORE DELETE ON folders_folder FOR EACH ROW EXECUTE FUNCTION exotic_attachment_parent_guard('folders');
CREATE FUNCTION exotic_administrative_target_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE tab text; target_id uuid; valid boolean; schedule recurring_transactions_recurringschedule%ROWTYPE;
BEGIN
    PERFORM exotic_lock_business(NEW.business_id);
    IF TG_TABLE_NAME='folders_foldermembership' THEN
        tab:=CASE NEW.resource {cases(TARGETS)} ELSE NULL END; target_id:=NEW.object_id;
    ELSIF TG_TABLE_NAME='recurring_transactions_recurringschedule' THEN
        tab:=CASE NEW.resource {cases(RECURRING)} ELSE NULL END; target_id:=NEW.template_id;
        IF TG_OP='UPDATE' AND (NEW.resource,NEW.template_id,NEW.created_by_id) IS DISTINCT FROM (OLD.resource,OLD.template_id,OLD.created_by_id)
           AND EXISTS(SELECT 1 FROM recurring_transactions_recurringoccurrence o WHERE o.schedule_id=OLD.id) THEN
            RAISE EXCEPTION 'Generated recurring series identity is immutable' USING ERRCODE='23514';
        END IF;
    ELSE
        SELECT * INTO schedule FROM recurring_transactions_recurringschedule WHERE business_id=NEW.business_id AND id=NEW.schedule_id;
        IF schedule.id IS NULL OR schedule.resource<>NEW.resource THEN RAISE EXCEPTION 'Occurrence resource disagrees with schedule' USING ERRCODE='23514'; END IF;
        tab:=CASE NEW.resource {cases(RECURRING)} ELSE NULL END; target_id:=NEW.document_id;
    END IF;
    IF tab IS NULL THEN RAISE EXCEPTION 'Invalid administrative resource' USING ERRCODE='23514'; END IF;
    EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I WHERE business_id=$1 AND id=$2)',tab) INTO valid USING NEW.business_id,target_id;
    IF NOT valid THEN RAISE EXCEPTION 'Administrative target outside company' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER folder_membership_target BEFORE INSERT OR UPDATE ON folders_foldermembership FOR EACH ROW EXECUTE FUNCTION exotic_administrative_target_guard();
CREATE TRIGGER recurring_template_target BEFORE INSERT OR UPDATE ON recurring_transactions_recurringschedule FOR EACH ROW EXECUTE FUNCTION exotic_administrative_target_guard();
CREATE TRIGGER recurring_occurrence_target BEFORE INSERT ON recurring_transactions_recurringoccurrence FOR EACH ROW EXECUTE FUNCTION exotic_administrative_target_guard();
CREATE TRIGGER recurring_occurrence_immutable BEFORE UPDATE OR DELETE ON recurring_transactions_recurringoccurrence FOR EACH ROW EXECUTE FUNCTION exotic_specialized_immutable();
CREATE TRIGGER support_message_immutable BEFORE UPDATE OR DELETE ON support_supportmessage FOR EACH ROW EXECUTE FUNCTION exotic_specialized_immutable();
CREATE FUNCTION exotic_administrative_parent_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    PERFORM exotic_lock_business(OLD.business_id);
    IF EXISTS(SELECT 1 FROM folders_foldermembership WHERE business_id=OLD.business_id AND resource=TG_ARGV[0] AND object_id=OLD.id) OR
       EXISTS(SELECT 1 FROM recurring_transactions_recurringschedule WHERE business_id=OLD.business_id AND resource=TG_ARGV[0] AND template_id=OLD.id) OR
       EXISTS(SELECT 1 FROM recurring_transactions_recurringoccurrence WHERE business_id=OLD.business_id AND resource=TG_ARGV[0] AND document_id=OLD.id) THEN
       RAISE EXCEPTION 'Record has folder or recurring references' USING ERRCODE='23514';
    END IF;
    RETURN OLD;
END; $$;
"""
for resource, table in {**TARGETS, **RECURRING}.items():
    SQL += f"CREATE TRIGGER administrative_parent_guard BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_administrative_parent_guard('{resource}');\n"

REVERSE = "\n".join(
    f"DROP TRIGGER administrative_parent_guard ON {table};" for table in {**TARGETS, **RECURRING}.values()
) + """
DROP FUNCTION exotic_administrative_parent_guard();
DROP TRIGGER support_message_immutable ON support_supportmessage;
DROP TRIGGER recurring_occurrence_immutable ON recurring_transactions_recurringoccurrence;
DROP TRIGGER recurring_occurrence_target ON recurring_transactions_recurringoccurrence;
DROP TRIGGER recurring_template_target ON recurring_transactions_recurringschedule;
DROP TRIGGER folder_membership_target ON folders_foldermembership;
DROP FUNCTION exotic_administrative_target_guard();
DROP TRIGGER attachment_parent_guard ON folders_folder;
""" + ATTACHMENT_FUNCTION + "\n" + "\n".join(
    f"DROP TRIGGER exotic_migration_guard ON {table};" for table in FOREIGN
) + "\n" + "\n".join(
    f"ALTER TABLE {table} DROP CONSTRAINT {table[:27]}_{field}_scope;" for table, fields in FOREIGN.items() for field in fields
)


class Migration(migrations.Migration):
    dependencies = [
        ("folders", "0001_initial"), ("extensions", "0001_initial"), ("support", "0001_initial"),
        ("customer_portals", "0001_initial"), ("recurring_transactions", "0001_initial"),
        ("specialized", "0006_service_charge_integrity"), ("attachments", "0005_file_integrity"),
    ]
    operations = [migrations.RunSQL(SQL, REVERSE)]
