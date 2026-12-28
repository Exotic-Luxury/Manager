from django.db import migrations

PAIRS = (
    ("goods_receipts_goodsreceiptinvoicelink", "goods_receipts_goodsreceipt", "purchase_invoices_purchaseinvoice", "purchase_order_id"),
    ("delivery_notes_deliverynoteinvoicelink", "delivery_notes_deliverynote", "sales_invoices_salesinvoice", "sales_order_id"),
)

SQL = """
CREATE FUNCTION exotic_stock_invoice_link_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE stock_doc record; invoice_doc record; invalid boolean;
BEGIN
    IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Historical stock links cannot be removed' USING ERRCODE='23514'; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    IF TG_OP='UPDATE' THEN
        IF NOT OLD.is_active OR NEW.is_active OR NEW.version<>OLD.version+1 OR (to_jsonb(NEW)-ARRAY['is_active','version','updated_at']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['is_active','version','updated_at']) THEN RAISE EXCEPTION 'Only deactivation of a stock link is allowed' USING ERRCODE='23514'; END IF;
        RETURN NEW;
    END IF;
    IF NOT NEW.is_active THEN RAISE EXCEPTION 'A new stock link must be active' USING ERRCODE='23514'; END IF;
    EXECUTE format('SELECT id,status,party_id,order_id,invoice_id FROM %I WHERE id=$1 AND business_id=$2',TG_ARGV[0]) INTO stock_doc USING NEW.document_id,NEW.business_id;
    EXECUTE format('SELECT id,status,party_id,%I AS order_id FROM %I WHERE id=$1 AND business_id=$2',TG_ARGV[2],TG_ARGV[1]) INTO invoice_doc USING NEW.invoice_id,NEW.business_id;
    IF stock_doc.id IS NULL OR invoice_doc.id IS NULL OR stock_doc.status<>'posted' OR invoice_doc.status<>'posted' OR stock_doc.invoice_id IS NOT NULL OR stock_doc.party_id<>invoice_doc.party_id OR
      (stock_doc.order_id IS NOT NULL AND invoice_doc.order_id IS NOT NULL AND stock_doc.order_id<>invoice_doc.order_id) THEN RAISE EXCEPTION 'Stock and invoice relationship is inconsistent' USING ERRCODE='23514'; END IF;
    EXECUTE format('WITH stock AS (
        SELECT l.inventory_item_id,sum(l.quantity) qty FROM %I l JOIN %I d ON d.id=l.document_id WHERE d.business_id=$3 AND d.status=''posted'' AND
          (d.id=$1 OR d.invoice_id=$2 OR EXISTS(SELECT 1 FROM %I x WHERE x.document_id=d.id AND x.invoice_id=$2 AND x.is_active)) GROUP BY l.inventory_item_id),
        invoice AS (SELECT inventory_item_id,sum(quantity) qty FROM %I WHERE document_id=$2 AND inventory_item_id IS NOT NULL GROUP BY inventory_item_id)
        SELECT EXISTS(SELECT 1 FROM stock s LEFT JOIN invoice i USING(inventory_item_id) WHERE s.qty>coalesce(i.qty,0))',TG_ARGV[0]||'line',TG_ARGV[0],TG_TABLE_NAME,TG_ARGV[1]||'line') INTO invalid USING NEW.document_id,NEW.invoice_id,NEW.business_id;
    IF invalid THEN RAISE EXCEPTION 'Linked physical quantities exceed invoiced quantities' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
""" + "\n".join(f"""
ALTER TABLE {table} ADD CONSTRAINT {table.split('_')[0]}_link_document_scope FOREIGN KEY (business_id,document_id) REFERENCES {document}(business_id,id);
ALTER TABLE {table} ADD CONSTRAINT {table.split('_')[0]}_link_invoice_scope FOREIGN KEY (business_id,invoice_id) REFERENCES {invoice}(business_id,id);
CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER stock_invoice_link_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_stock_invoice_link_guard('{document}','{invoice}','{order}');
""" for table,document,invoice,order in PAIRS)

REVERSE = "\n".join(f"DROP TRIGGER stock_invoice_link_guard ON {table}; DROP TRIGGER exotic_migration_guard ON {table}; ALTER TABLE {table} DROP CONSTRAINT {table.split('_')[0]}_link_document_scope; ALTER TABLE {table} DROP CONSTRAINT {table.split('_')[0]}_link_invoice_scope;" for table,_,_,_ in PAIRS) + "\nDROP FUNCTION exotic_stock_invoice_link_guard();"


class Migration(migrations.Migration):
    dependencies = [("goods_receipts", "0004_goodsreceiptinvoicelink"), ("delivery_notes", "0004_deliverynoteinvoicelink")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
