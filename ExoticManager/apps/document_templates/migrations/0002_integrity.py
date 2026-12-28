from django.db import migrations

TABLES = {
    'sales_quotes':'sales_quotes_salesquote','purchase_quotes':'purchase_quotes_purchasequote',
    'sales_orders':'sales_orders_salesorder','purchase_orders':'purchase_orders_purchaseorder',
    'sales_invoices':'sales_invoices_salesinvoice','purchase_invoices':'purchase_invoices_purchaseinvoice',
    'credit_notes':'credit_notes_creditnote','debit_notes':'debit_notes_debitnote','payments':'payments_payment','receipts':'receipts_receipt',
    'goods_receipts':'goods_receipts_goodsreceipt','delivery_notes':'delivery_notes_deliverynote','inventory_transfers':'inventory_transfers_inventorytransfer',
    'inventory_write_offs':'inventory_write_offs_inventorywriteoff','journal_entries':'journal_entries_journalentry','inter_account_transfers':'inter_account_transfers_interaccounttransfer',
}
PRESENTATION='document_templates_documentpresentation'
FOOTER='document_templates_documentfooter'
TEMPLATE='document_templates_documenttemplate'
LINK='document_templates_presentationfooter'
CHOICES=' '.join(f"WHEN '{key}' THEN '{table}'" for key,table in TABLES.items())
SQL=f"""
ALTER TABLE {PRESENTATION} ADD CONSTRAINT presentation_scope_resource UNIQUE(business_id,resource,id);
ALTER TABLE {FOOTER} ADD CONSTRAINT footer_scope_resource UNIQUE(business_id,resource,id);
ALTER TABLE {TEMPLATE} ADD CONSTRAINT template_scope_resource UNIQUE(business_id,resource,id);
ALTER TABLE {PRESENTATION} ADD CONSTRAINT presentation_template_scope FOREIGN KEY(business_id,resource,template_id) REFERENCES {TEMPLATE}(business_id,resource,id);
ALTER TABLE {LINK} ADD CONSTRAINT presentation_link_scope FOREIGN KEY(business_id,resource,presentation_id) REFERENCES {PRESENTATION}(business_id,resource,id);
ALTER TABLE {LINK} ADD CONSTRAINT presentation_footer_scope FOREIGN KEY(business_id,resource,footer_id) REFERENCES {FOOTER}(business_id,resource,id);
CREATE FUNCTION exotic_document_resource_exists(p_business uuid,p_resource text,p_document uuid) RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE tab text; found_row uuid;
BEGIN
    tab:=CASE p_resource {CHOICES} ELSE NULL END;
    IF tab IS NULL THEN RETURN false; END IF;
    EXECUTE format('SELECT id FROM %I WHERE business_id=$1 AND id=$2 FOR KEY SHARE',tab) INTO found_row USING p_business,p_document;
    RETURN found_row IS NOT NULL;
END; $$;
CREATE FUNCTION exotic_presentation_document_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF NOT exotic_document_resource_exists(NEW.business_id,NEW.resource,NEW.document_id) THEN
        RAISE EXCEPTION 'Invalid presentation document' USING ERRCODE='23503';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER presentation_document_guard BEFORE INSERT OR UPDATE ON {PRESENTATION} FOR EACH ROW EXECUTE FUNCTION exotic_presentation_document_guard();
CREATE FUNCTION exotic_remove_presentation() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    DELETE FROM {LINK} WHERE presentation_id IN (SELECT id FROM {PRESENTATION} WHERE business_id=OLD.business_id AND resource=TG_ARGV[0] AND document_id=OLD.id);
    DELETE FROM {PRESENTATION} WHERE business_id=OLD.business_id AND resource=TG_ARGV[0] AND document_id=OLD.id;
    RETURN OLD;
END; $$;
"""+'\n'.join(f"CREATE TRIGGER remove_document_presentation BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_remove_presentation('{resource}');" for resource,table in TABLES.items())+'\n'+'\n'.join(f'CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();' for table in (PRESENTATION,FOOTER,TEMPLATE,LINK))
REVERSE='\n'.join(f'DROP TRIGGER exotic_migration_guard ON {table};' for table in (PRESENTATION,FOOTER,TEMPLATE,LINK))+'\n'+'\n'.join(f'DROP TRIGGER remove_document_presentation ON {table};' for table in TABLES.values())+f"""
DROP FUNCTION exotic_remove_presentation();
DROP TRIGGER presentation_document_guard ON {PRESENTATION};
DROP FUNCTION exotic_presentation_document_guard();
DROP FUNCTION exotic_document_resource_exists(uuid,text,uuid);
ALTER TABLE {LINK} DROP CONSTRAINT presentation_footer_scope;
ALTER TABLE {LINK} DROP CONSTRAINT presentation_link_scope;
ALTER TABLE {PRESENTATION} DROP CONSTRAINT presentation_template_scope;
ALTER TABLE {PRESENTATION} DROP CONSTRAINT presentation_scope_resource;
ALTER TABLE {FOOTER} DROP CONSTRAINT footer_scope_resource;
ALTER TABLE {TEMPLATE} DROP CONSTRAINT template_scope_resource;
"""


class Migration(migrations.Migration):
    dependencies=[('document_templates','0001_initial'),('legacy_import','0003_migration_scope_guard')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
