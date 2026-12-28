from django.db import migrations

TABLES = {'projects': 'projects_project', 'bank_and_cash_accounts': 'bank_and_cash_accounts_bankaccount', 'divisions': 'divisions_division', 'inventory_locations': 'inventory_locations_inventorylocation', 'sales_quotes': 'sales_quotes_salesquote', 'purchase_quotes': 'purchase_quotes_purchasequote', 'sales_orders': 'sales_orders_salesorder', 'purchase_orders': 'purchase_orders_purchaseorder', 'sales_invoices': 'sales_invoices_salesinvoice', 'purchase_invoices': 'purchase_invoices_purchaseinvoice', 'credit_notes': 'credit_notes_creditnote', 'debit_notes': 'debit_notes_debitnote', 'receipts': 'receipts_receipt', 'payments': 'payments_payment', 'goods_receipts': 'goods_receipts_goodsreceipt', 'delivery_notes': 'delivery_notes_deliverynote', 'inventory_transfers': 'inventory_transfers_inventorytransfer', 'inventory_write_offs': 'inventory_write_offs_inventorywriteoff', 'inter_account_transfers': 'inter_account_transfers_interaccounttransfer', 'bank_reconciliations': 'bank_reconciliations_bankreconciliation', 'journal_entries': 'journal_entries_journalentry', 'sales_quote_lines': 'sales_quotes_salesquoteline', 'purchase_quote_lines': 'purchase_quotes_purchasequoteline', 'sales_order_lines': 'sales_orders_salesorderline', 'purchase_order_lines': 'purchase_orders_purchaseorderline', 'sales_invoice_lines': 'sales_invoices_salesinvoiceline', 'purchase_invoice_lines': 'purchase_invoices_purchaseinvoiceline', 'credit_note_lines': 'credit_notes_creditnoteline', 'debit_note_lines': 'debit_notes_debitnoteline', 'receipt_lines': 'receipts_receiptline', 'payment_lines': 'payments_paymentline', 'goods_receipt_lines': 'goods_receipts_goodsreceiptline', 'delivery_note_lines': 'delivery_notes_deliverynoteline', 'inventory_transfer_lines': 'inventory_transfers_inventorytransferline', 'inventory_write_off_lines': 'inventory_write_offs_inventorywriteoffline', 'journal_entry_lines': 'journal_entries_journalentryline'}

RECORD='custom_fields_extendedfieldrecord';VALUE='custom_fields_extendedfieldvalue';DEFINITION='custom_fields_customfielddefinition'
CHOICES=' '.join(f"WHEN '{resource}' THEN '{table}'" for resource,table in TABLES.items())
SQL=f"""
ALTER TABLE {VALUE} ADD CONSTRAINT extended_cf_record_scope FOREIGN KEY(business_id,record_id) REFERENCES {RECORD}(business_id,id);
ALTER TABLE {VALUE} ADD CONSTRAINT extended_cf_definition_scope FOREIGN KEY(business_id,definition_id) REFERENCES {DEFINITION}(business_id,id);
CREATE FUNCTION exotic_extended_custom_record_guard() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE tab text; found_id uuid; BEGIN
    tab:=CASE NEW.resource {CHOICES} ELSE NULL END;
    IF tab IS NULL THEN RAISE EXCEPTION 'Unknown custom field resource' USING ERRCODE='23503'; END IF;
    EXECUTE format('SELECT id FROM %I WHERE business_id=$1 AND id=$2 FOR KEY SHARE',tab) INTO found_id USING NEW.business_id,NEW.record_id;
    IF found_id IS NULL THEN RAISE EXCEPTION 'Custom field target outside company' USING ERRCODE='23503'; END IF;
    IF TG_OP='UPDATE' AND ROW(OLD.business_id,OLD.resource,OLD.record_id) IS DISTINCT FROM ROW(NEW.business_id,NEW.resource,NEW.record_id) THEN RAISE EXCEPTION 'Immutable custom field target' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER extended_custom_record_guard BEFORE INSERT OR UPDATE ON {RECORD} FOR EACH ROW EXECUTE FUNCTION exotic_extended_custom_record_guard();
CREATE FUNCTION exotic_custom_field_json_guard() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE field_kind text; field_options jsonb; BEGIN
    SELECT field_type,options INTO field_kind,field_options FROM {DEFINITION} WHERE id=NEW.definition_id AND business_id=NEW.business_id;
    IF field_kind IS NULL THEN RAISE EXCEPTION 'Invalid custom field definition' USING ERRCODE='23503'; END IF;
    IF field_kind IN ('text','paragraph','qr_code','number','date','select','image') AND jsonb_typeof(NEW.value)<>'string' OR field_kind='checkbox' AND jsonb_typeof(NEW.value)<>'boolean' OR field_kind='multi_select' AND jsonb_typeof(NEW.value)<>'array' THEN RAISE EXCEPTION 'Invalid custom field JSON type' USING ERRCODE='23514'; END IF;
    IF field_kind='select' AND NOT field_options @> jsonb_build_array(NEW.value) OR field_kind='multi_select' AND NOT field_options @> NEW.value THEN RAISE EXCEPTION 'Invalid custom field options' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER custom_value_json_guard BEFORE INSERT OR UPDATE ON custom_fields_customfieldvalue FOR EACH ROW EXECUTE FUNCTION exotic_custom_field_json_guard();
CREATE TRIGGER extended_value_json_guard BEFORE INSERT OR UPDATE ON {VALUE} FOR EACH ROW EXECUTE FUNCTION exotic_custom_field_json_guard();
CREATE FUNCTION exotic_extended_custom_value_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF NOT EXISTS(SELECT 1 FROM {DEFINITION} d JOIN {RECORD} r ON r.business_id=d.business_id AND r.resource=d.resource WHERE d.id=NEW.definition_id AND r.id=NEW.record_id AND r.business_id=NEW.business_id) THEN RAISE EXCEPTION 'Invalid custom field placement' USING ERRCODE='23503'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER extended_custom_value_guard BEFORE INSERT OR UPDATE ON {VALUE} FOR EACH ROW EXECUTE FUNCTION exotic_extended_custom_value_guard();
CREATE FUNCTION exotic_custom_definition_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF (OLD.resource<>NEW.resource OR OLD.field_type<>NEW.field_type OR NOT OLD.options <@ NEW.options) AND (EXISTS(SELECT 1 FROM custom_fields_customfieldvalue WHERE definition_id=OLD.id) OR EXISTS(SELECT 1 FROM {VALUE} WHERE definition_id=OLD.id)) THEN RAISE EXCEPTION 'Custom field has incompatible existing values' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER custom_definition_guard BEFORE UPDATE ON {DEFINITION} FOR EACH ROW EXECUTE FUNCTION exotic_custom_definition_guard();
CREATE FUNCTION exotic_remove_extended_custom_fields() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    DELETE FROM {VALUE} WHERE record_id IN (SELECT id FROM {RECORD} WHERE business_id=OLD.business_id AND resource=TG_ARGV[0] AND record_id=OLD.id);
    DELETE FROM {RECORD} WHERE business_id=OLD.business_id AND resource=TG_ARGV[0] AND record_id=OLD.id;
    RETURN OLD;
END; $$;
"""+'\n'.join(f"CREATE TRIGGER remove_extended_custom_fields BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_remove_extended_custom_fields('{resource}');" for resource,table in TABLES.items())+'\n'+'\n'.join(f'CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();' for table in (RECORD,VALUE))
REVERSE='\n'.join(f'DROP TRIGGER exotic_migration_guard ON {table};' for table in (RECORD,VALUE))+'\n'+'\n'.join(f'DROP TRIGGER remove_extended_custom_fields ON {table};' for table in TABLES.values())+f"""
DROP FUNCTION exotic_remove_extended_custom_fields();
DROP TRIGGER custom_definition_guard ON {DEFINITION}; DROP FUNCTION exotic_custom_definition_guard();
DROP TRIGGER extended_custom_value_guard ON {VALUE}; DROP FUNCTION exotic_extended_custom_value_guard();
DROP TRIGGER custom_value_json_guard ON custom_fields_customfieldvalue; DROP TRIGGER extended_value_json_guard ON {VALUE}; DROP FUNCTION exotic_custom_field_json_guard();
DROP TRIGGER extended_custom_record_guard ON {RECORD}; DROP FUNCTION exotic_extended_custom_record_guard();
ALTER TABLE {VALUE} DROP CONSTRAINT extended_cf_record_scope; ALTER TABLE {VALUE} DROP CONSTRAINT extended_cf_definition_scope;
"""


class Migration(migrations.Migration):
    dependencies=[('custom_fields','0004_alter_customfielddefinition_options_and_more'),('businesses','0019_bank_rules_module'),('legacy_import','0003_migration_scope_guard')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
