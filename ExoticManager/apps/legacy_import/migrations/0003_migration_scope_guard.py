from django.db import migrations

TABLES = (
    "attachments_attachment", "attachments_storedfile", "audit_auditentry", "bank_and_cash_accounts_bankaccount",
    "business_settings_businesssettings", "businesses_businessmembership", "businesses_businessmodule",
    "common_documentcreaterequest", "currencies_businesscurrency", "currencies_exchangerate",
    "custom_fields_customfielddefinition", "custom_fields_customfieldvalue", "customers_customer",
    "customers_customercreaterequest", "divisions_division", "emails_emailmessage",
    "integrations_domainevent", "integrations_webhooksettings", "integrations_webhooksubscription",
    "inventory_items_inventoryitem", "journal_entries_journalentry", "journal_entries_journalentryline",
    "ledger_account", "ledger_accountgroup", "ledger_accountingperiod", "ledger_accountingsource",
    "ledger_documentsequence", "ledger_posting", "ledger_postingline", "non_inventory_items_noninventoryitem",
    "opening_balances_openingbalanceimport", "opening_balances_openingbalanceline", "payments_payment",
    "payments_paymentallocation", "payments_paymentline", "purchase_invoices_purchaseinvoice",
    "purchase_invoices_purchaseinvoiceline", "purchase_orders_purchaseorder", "purchase_orders_purchaseorderline",
    "receipts_receipt", "receipts_receiptallocation", "receipts_receiptline", "reports_savedreport",
    "sales_invoices_salesinvoice", "sales_invoices_salesinvoiceline", "sales_orders_salesorder",
    "summary_dashboardpreference", "suppliers_supplier", "taxes_taxcode", "taxes_taxcomponent", "taxes_taxrate",
    "users_servicecredential",
)
SQL = """
CREATE FUNCTION exotic_assert_migration_scope(scope uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM businesses_business WHERE id = scope AND migration_status <> 'active')
       AND current_setting('exoticmanager.migration_business', true) IS DISTINCT FROM scope::text THEN
        RAISE EXCEPTION 'Company is isolated for legacy migration' USING ERRCODE='23514';
    END IF;
END;
$$;

CREATE FUNCTION exotic_migration_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN PERFORM exotic_assert_migration_scope(OLD.business_id); END IF;
    IF TG_OP <> 'DELETE' THEN PERFORM exotic_assert_migration_scope(NEW.business_id); RETURN NEW; END IF;
    RETURN OLD;
END;
$$;

CREATE FUNCTION exotic_migration_business_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND OLD.migration_status <> 'active'
       AND current_setting('exoticmanager.migration_business', true) IS DISTINCT FROM OLD.id::text THEN
        RAISE EXCEPTION 'Company is isolated for legacy migration' USING ERRCODE='23514';
    END IF;
    IF TG_OP <> 'DELETE' AND NEW.migration_status <> 'active'
       AND current_setting('exoticmanager.migration_business', true) IS DISTINCT FROM NEW.id::text THEN
        RAISE EXCEPTION 'Company is isolated for legacy migration' USING ERRCODE='23514';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER exotic_migration_business BEFORE INSERT OR UPDATE OR DELETE ON businesses_business
    FOR EACH ROW EXECUTE FUNCTION exotic_migration_business_guard();

CREATE FUNCTION exotic_migration_membership_grant_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
       PERFORM exotic_assert_migration_scope(business_id) FROM businesses_businessmembership WHERE id=OLD.membership_id;
    END IF;
    IF TG_OP <> 'DELETE' THEN
       PERFORM exotic_assert_migration_scope(business_id) FROM businesses_businessmembership WHERE id=NEW.membership_id;
       RETURN NEW;
    END IF;
    RETURN OLD;
END;
$$;
CREATE TRIGGER exotic_migration_membership_grant BEFORE INSERT OR UPDATE OR DELETE ON businesses_membershipmodule
    FOR EACH ROW EXECUTE FUNCTION exotic_migration_membership_grant_guard();
"""
SQL += "\n".join(
    f"CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
    f"FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();"
    for table in TABLES
)
SQL += """
ALTER TABLE attachments_attachment ADD CONSTRAINT attachment_file_scope
    FOREIGN KEY (business_id,file_id) REFERENCES attachments_storedfile(business_id,id);
"""
for table in ("legacy_import_legacyobjectmap", "legacy_import_importcheckpoint", "legacy_import_importissue"):
    SQL += f"ALTER TABLE {table} ADD CONSTRAINT {table}_run_scope FOREIGN KEY (business_id,run_id) REFERENCES legacy_import_importrun(business_id,id);\n"

REVERSE = """
ALTER TABLE attachments_attachment DROP CONSTRAINT attachment_file_scope;
DROP TRIGGER exotic_migration_membership_grant ON businesses_membershipmodule;
DROP FUNCTION exotic_migration_membership_grant_guard();
DROP TRIGGER exotic_migration_business ON businesses_business;
DROP FUNCTION exotic_migration_business_guard();
"""
for table in ("legacy_import_legacyobjectmap", "legacy_import_importcheckpoint", "legacy_import_importissue"):
    REVERSE += f"ALTER TABLE {table} DROP CONSTRAINT {table}_run_scope;\n"
REVERSE += "\n".join(f"DROP TRIGGER exotic_migration_guard ON {table};" for table in TABLES)
REVERSE += "\nDROP FUNCTION exotic_migration_scope_guard(); DROP FUNCTION exotic_assert_migration_scope(uuid);"


class Migration(migrations.Migration):
    dependencies = [
        ("legacy_import", "0002_importrun_legacy_one_source_run_and_more"),
        ("businesses", "0007_business_business_migration_status_valid"),
        ("attachments", "0001_initial"), ("audit", "0005_auditentry_audit_legacy_change_unique"),
        ("bank_and_cash_accounts", "0004_bank_integrity"), ("business_settings", "0003_businesssettings_reverse_charge_account"),
        ("common", "0001_initial"), ("currencies", "0001_initial"), ("custom_fields", "0003_tenant_integrity"),
        ("customers", "0004_tenant_integrity"), ("divisions", "0001_initial"), ("emails", "0001_initial"),
        ("integrations", "0004_delivery_integrity"), ("inventory_items", "0004_tenant_integrity"),
        ("journal_entries", "0003_integrity"), ("ledger", "0005_document_integrity"),
        ("non_inventory_items", "0004_tenant_integrity"), ("opening_balances", "0002_integrity"),
        ("payments", "0002_payment_exchange_difference_account_and_more"),
        ("purchase_invoices", "0005_purchaseinvoice_withholding_account_and_more"),
        ("purchase_orders", "0004_purchaseorder_withholding_account_and_more"),
        ("receipts", "0002_receipt_exchange_difference_account_and_more"), ("reports", "0001_initial"),
        ("sales_invoices", "0004_salesinvoice_withholding_account_and_more"), ("sales_orders", "0001_initial"),
        ("summary", "0002_initial"), ("suppliers", "0003_tenant_integrity"), ("taxes", "0003_integrity"),
        ("users", "0002_servicecredential"),
    ]
    operations = [migrations.RunSQL(SQL, REVERSE)]
