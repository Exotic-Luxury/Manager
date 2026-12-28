from django.db import migrations

REPLACEMENTS = (
    ("exotic_stock_cost_guard()", "source_line_id=l.id AND account_id=NEW.inventory_account_id;",
     "(source_line_id=l.id OR source_line_id IN (SELECT id FROM purchase_invoices_purchaseinvoiceline WHERE landed_cost_for_id=l.id)) AND account_id=NEW.inventory_account_id;"),
    ("exotic_prevaluation_source_consistency(uuid)", "WHERE il.document_id=d.id AND ((d.purchase_order_id",
     "WHERE il.document_id=d.id AND il.landed_cost_for_id IS NULL AND ((d.purchase_order_id"),
)


def update_functions(apps, schema_editor, reverse=False):
    with schema_editor.connection.cursor() as cursor:
        for function, original, updated in REPLACEMENTS:
            cursor.execute("SELECT pg_get_functiondef(%s::regprocedure)", [function])
            definition = cursor.fetchone()[0]
            old, new = (updated, original) if reverse else (original, updated)
            if definition.count(old) != 1:
                raise RuntimeError(f"Unexpected function definition: {function}")
            cursor.execute(definition.replace(old, new, 1))


def reverse_functions(apps, schema_editor):
    update_functions(apps, schema_editor, reverse=True)

DOC = "purchase_invoices_purchaseinvoice"
LINE = "purchase_invoices_purchaseinvoiceline"
COST = "purchase_invoices_purchaselandedcost"
SQL = f"""
ALTER TABLE {COST} ADD CONSTRAINT purchase_landed_document_scope FOREIGN KEY(business_id,document_id) REFERENCES {DOC}(business_id,id);
ALTER TABLE {COST} ADD CONSTRAINT purchase_landed_tax_scope FOREIGN KEY(business_id,tax_code_id) REFERENCES taxes_taxcode(business_id,id);
ALTER TABLE {LINE} ADD CONSTRAINT purchase_landed_charge_scope FOREIGN KEY(business_id,landed_cost_id) REFERENCES {COST}(business_id,id);
ALTER TABLE {LINE} ADD CONSTRAINT purchase_landed_original_scope FOREIGN KEY(business_id,landed_cost_for_id) REFERENCES {LINE}(business_id,id);
CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {COST} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER landed_cost_immutable BEFORE INSERT OR UPDATE OR DELETE ON {COST} FOR EACH ROW EXECUTE FUNCTION exotic_trade_line_guard('{DOC}');
CREATE FUNCTION exotic_purchase_landed_check(doc_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE d {DOC}%ROWTYPE; charge {COST}%ROWTYPE; item {LINE}%ROWTYPE; allocated {LINE}%ROWTYPE;
    precision_value integer; residual numeric; remaining_weight numeric; share numeric;
BEGIN
    SELECT * INTO d FROM {DOC} WHERE id=doc_key;
    IF NOT FOUND OR d.status='draft' THEN RETURN; END IF;
    IF EXISTS(SELECT 1 FROM {LINE} l LEFT JOIN {LINE} original ON original.id=l.landed_cost_for_id LEFT JOIN {COST} c ON c.id=l.landed_cost_id WHERE l.document_id=d.id AND l.landed_cost_for_id IS NOT NULL AND (
        original.document_id IS DISTINCT FROM l.document_id OR c.document_id IS DISTINCT FROM l.document_id OR original.inventory_item_id IS NULL OR original.landed_cost_for_id IS NOT NULL OR original.subtotal<=0 OR l.account_id IS DISTINCT FROM original.account_id OR l.project_id IS DISTINCT FROM original.project_id OR l.tax_code_id IS DISTINCT FROM c.tax_code_id)) THEN
        RAISE EXCEPTION 'Landed cost allocation contradicts its purchase item' USING ERRCODE='23514';
    END IF;
    SELECT c.decimal_places INTO precision_value FROM currencies_businesscurrency bc JOIN currencies_currency c ON c.code=bc.currency_id WHERE bc.id=d.currency_id;
    FOR charge IN SELECT * FROM {COST} WHERE document_id=d.id ORDER BY position LOOP
        IF charge.amount<>round(charge.amount,precision_value) THEN RAISE EXCEPTION 'Landed cost currency precision mismatch' USING ERRCODE='23514'; END IF;
        SELECT coalesce(sum(subtotal),0) INTO remaining_weight FROM {LINE} WHERE document_id=d.id AND inventory_item_id IS NOT NULL AND subtotal>0;
        IF remaining_weight<=0 THEN RAISE EXCEPTION 'Landed cost requires positive inventory purchases' USING ERRCODE='23514'; END IF;
        residual:=charge.amount;
        FOR item IN SELECT * FROM {LINE} WHERE document_id=d.id AND inventory_item_id IS NOT NULL AND subtotal>0 ORDER BY position LOOP
            share:=CASE WHEN item.subtotal=remaining_weight THEN residual ELSE round(item.subtotal*residual/remaining_weight,precision_value) END;
            residual:=residual-share; remaining_weight:=remaining_weight-item.subtotal;
            SELECT * INTO allocated FROM {LINE} WHERE landed_cost_id=charge.id AND landed_cost_for_id=item.id;
            IF (share=0 AND allocated.id IS NOT NULL) OR (share>0 AND (allocated.id IS NULL OR allocated.unit_price<>share)) THEN RAISE EXCEPTION 'Landed cost must be apportioned by purchase value' USING ERRCODE='23514'; END IF;
        END LOOP;
        IF residual<>0 THEN RAISE EXCEPTION 'Incomplete landed cost allocation' USING ERRCODE='23514'; END IF;
    END LOOP;
END; $$;
CREATE FUNCTION exotic_purchase_landed_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE k uuid; BEGIN
    IF TG_TABLE_NAME='{DOC}' THEN k:=NEW.id; ELSE k:=COALESCE(NEW.document_id,OLD.document_id); END IF;
    PERFORM exotic_purchase_landed_check(k); RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER purchase_landed_header_check AFTER INSERT OR UPDATE ON {DOC} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_purchase_landed_trigger();
CREATE CONSTRAINT TRIGGER purchase_landed_charge_check AFTER INSERT OR UPDATE OR DELETE ON {COST} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_purchase_landed_trigger();
CREATE CONSTRAINT TRIGGER purchase_landed_line_check AFTER INSERT OR UPDATE OR DELETE ON {LINE} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_purchase_landed_trigger();
"""
REVERSE = f"""
DROP TRIGGER purchase_landed_line_check ON {LINE}; DROP TRIGGER purchase_landed_charge_check ON {COST}; DROP TRIGGER purchase_landed_header_check ON {DOC};
DROP FUNCTION exotic_purchase_landed_trigger(); DROP FUNCTION exotic_purchase_landed_check(uuid);
DROP TRIGGER landed_cost_immutable ON {COST}; DROP TRIGGER exotic_migration_guard ON {COST};
ALTER TABLE {LINE} DROP CONSTRAINT purchase_landed_original_scope, DROP CONSTRAINT purchase_landed_charge_scope;
ALTER TABLE {COST} DROP CONSTRAINT purchase_landed_document_scope, DROP CONSTRAINT purchase_landed_tax_scope;
"""


class Migration(migrations.Migration):
    dependencies = [("purchase_invoices", "0009_purchaseinvoiceline_landed_cost_for_and_more"), ("opening_balances", "0005_zero_value_stock")]
    operations = [migrations.RunPython(update_functions, reverse_functions), migrations.RunSQL(SQL, REVERSE)]
