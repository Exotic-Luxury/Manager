from django.db import migrations

SQL = r'''
CREATE FUNCTION exotic_invoice_physical_check(invoice_table text, stock_table text, order_column text,
                                            movement_column text, invoice_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE i record; d record; order_key uuid; totals record; expected_count integer; reversal_day date; mismatch boolean;
BEGIN
    IF invoice_key IS NULL THEN RETURN; END IF;
    EXECUTE format('SELECT * FROM %I WHERE id=$1',invoice_table) INTO i USING invoice_key;
    IF i.id IS NULL THEN RETURN; END IF;
    EXECUTE format('SELECT * FROM %I WHERE invoice_id=$1',stock_table) INTO d USING invoice_key;
    IF i.physical_location_id IS NULL OR i.status='draft' THEN
        IF d.id IS NOT NULL THEN RAISE EXCEPTION 'Unexpected automatic inventory document' USING ERRCODE='23514'; END IF;
        RETURN;
    END IF;
    EXECUTE format('SELECT %I FROM %I WHERE id=$1',order_column,invoice_table) INTO order_key USING invoice_key;
    IF d.id IS NULL OR (d.business_id,d.party_id,d.location_id,d.document_date,d.status,d.order_id) IS DISTINCT FROM
       (i.business_id,i.party_id,i.physical_location_id,i.document_date,i.status,order_key) OR i.status NOT IN ('posted','reversed') THEN
        RAISE EXCEPTION 'Automatic inventory document must match the finalized invoice' USING ERRCODE='23514';
    END IF;
    EXECUTE format('SELECT count(*) FROM %I WHERE document_id=$1 AND inventory_item_id IS NOT NULL',invoice_table||'line')
        INTO expected_count USING i.id;
    EXECUTE format('SELECT count(*) n,count(*) FILTER(WHERE l.id IS NULL OR l.document_id<>$2 OR l.inventory_item_id IS NULL
          OR (s.inventory_item_id,s.quantity,s.order_line_id) IS DISTINCT FROM (l.inventory_item_id,l.quantity,l.%I)) invalid
          FROM %I s LEFT JOIN %I l ON l.id=s.invoice_line_id WHERE s.document_id=$1',
          replace(order_column,'_id','_line_id'),stock_table||'line',invoice_table||'line') INTO totals USING d.id,i.id;
    IF expected_count=0 OR totals.n<>expected_count OR totals.invalid<>0 THEN
        RAISE EXCEPTION 'Automatic inventory lines do not cover the invoice quantities' USING ERRCODE='23514';
    END IF;
    IF i.status='reversed' THEN
        SELECT effective_date INTO reversal_day FROM ledger_posting WHERE source_id=i.source_id AND reversal_of_id IS NOT NULL AND is_finalized;
        EXECUTE format('SELECT EXISTS(SELECT 1 FROM inventory_items_stockmovement m JOIN %I l ON l.id=m.%I
            WHERE l.document_id=$1 AND m.reversal_of_id IS NOT NULL AND m.effective_date IS DISTINCT FROM $2)',
            stock_table||'line',movement_column) INTO mismatch USING d.id,reversal_day;
        IF reversal_day IS NULL OR mismatch THEN RAISE EXCEPTION 'Automatic stock and invoice reversal dates differ' USING ERRCODE='23514'; END IF;
    END IF;
END; $$;

CREATE FUNCTION exotic_auto_invoice_check_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_invoice_physical_check(TG_TABLE_NAME,TG_ARGV[0],TG_ARGV[1],TG_ARGV[2],NEW.id);
    RETURN NULL;
END; $$;
CREATE FUNCTION exotic_auto_stock_check_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE document_key uuid; invoice_key uuid; invalid boolean; header text:=TG_ARGV[0];
BEGIN
    IF TG_TABLE_NAME=header THEN document_key:=NEW.id;
    ELSIF TG_OP='DELETE' THEN document_key:=OLD.document_id;
    ELSE document_key:=NEW.document_id; END IF;
    EXECUTE format('SELECT invoice_id FROM %I WHERE id=$1',header) INTO invoice_key USING document_key;
    IF invoice_key IS NULL THEN
        EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I WHERE document_id=$1 AND invoice_line_id IS NOT NULL)',header||'line') INTO invalid USING document_key;
        IF invalid THEN RAISE EXCEPTION 'Automatic stock invoice line requires an invoice' USING ERRCODE='23514'; END IF;
    ELSE PERFORM exotic_invoice_physical_check(TG_ARGV[1],header,TG_ARGV[2],TG_ARGV[3],invoice_key); END IF;
    RETURN NULL;
END; $$;
'''

REVERSE = '''
DROP FUNCTION exotic_auto_stock_check_trigger();
DROP FUNCTION exotic_auto_invoice_check_trigger();
DROP FUNCTION exotic_invoice_physical_check(text,text,text,text,uuid);
'''

for invoice, stock, order, movement in (
    ('purchase_invoices_purchaseinvoice','goods_receipts_goodsreceipt','purchase_order_id','receipt_line_id'),
    ('sales_invoices_salesinvoice','delivery_notes_deliverynote','sales_order_id','delivery_line_id'),
):
    SQL += f'''
ALTER TABLE {invoice} ADD CONSTRAINT physical_location_scope FOREIGN KEY(business_id,physical_location_id) REFERENCES inventory_locations_inventorylocation(business_id,id);
ALTER TABLE {stock} ADD CONSTRAINT physical_invoice_scope FOREIGN KEY(business_id,invoice_id) REFERENCES {invoice}(business_id,id);
ALTER TABLE {stock}line ADD CONSTRAINT physical_invoice_line_scope FOREIGN KEY(business_id,invoice_line_id) REFERENCES {invoice}line(business_id,id);
CREATE CONSTRAINT TRIGGER auto_invoice_check AFTER INSERT OR UPDATE ON {invoice} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    EXECUTE FUNCTION exotic_auto_invoice_check_trigger('{stock}','{order}','{movement}');
CREATE CONSTRAINT TRIGGER auto_stock_header_check AFTER INSERT OR UPDATE ON {stock} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    EXECUTE FUNCTION exotic_auto_stock_check_trigger('{stock}','{invoice}','{order}','{movement}');
CREATE CONSTRAINT TRIGGER auto_stock_line_check AFTER INSERT OR UPDATE OR DELETE ON {stock}line DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    EXECUTE FUNCTION exotic_auto_stock_check_trigger('{stock}','{invoice}','{order}','{movement}');
'''
    REVERSE = f'''
DROP TRIGGER auto_stock_line_check ON {stock}line;
DROP TRIGGER auto_stock_header_check ON {stock};
DROP TRIGGER auto_invoice_check ON {invoice};
ALTER TABLE {stock}line DROP CONSTRAINT physical_invoice_line_scope;
ALTER TABLE {stock} DROP CONSTRAINT physical_invoice_scope;
ALTER TABLE {invoice} DROP CONSTRAINT physical_location_scope;
''' + REVERSE


class Migration(migrations.Migration):
    dependencies = [('inventory_items','0018_legacy_unit_cost_guard'),
                    ('purchase_invoices','0007_purchaseinvoice_physical_location'),
                    ('sales_invoices','0006_salesinvoice_physical_location'),
                    ('goods_receipts','0003_goodsreceipt_invoice_goodsreceiptline_invoice_line'),
                    ('delivery_notes','0003_deliverynote_invoice_deliverynoteline_invoice_line')]
    operations = [migrations.RunSQL(SQL,REVERSE)]
