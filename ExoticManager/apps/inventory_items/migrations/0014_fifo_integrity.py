from django.db import migrations

SQL = r'''
ALTER TABLE inventory_items_stockcostallocation
    ADD CONSTRAINT fifo_scope_lot FOREIGN KEY(business_id,lot_layer_id) REFERENCES inventory_items_stockcostlayer(business_id,id),
    ADD CONSTRAINT fifo_scope_outgoing FOREIGN KEY(business_id,outgoing_layer_id) REFERENCES inventory_items_stockcostlayer(business_id,id),
    ADD CONSTRAINT fifo_allocation_finite CHECK(quantity::text NOT IN ('NaN','Infinity','-Infinity') AND value_base::text NOT IN ('NaN','Infinity','-Infinity'));
CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_stockcostallocation
   FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
DROP TRIGGER stock_cost_guard ON inventory_items_stockcostlayer;
ALTER FUNCTION exotic_stock_cost_guard() RENAME TO exotic_pre_fifo_stock_cost_guard;
CREATE FUNCTION exotic_stock_cost_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last_layer inventory_items_stockcostlayer%ROWTYPE; original inventory_items_stockcostlayer%ROWTYPE;
        item inventory_items_inventoryitem%ROWTYPE; l record; d record; p ledger_posting%ROWTYPE; s ledger_accountingsource%ROWTYPE;
        header text; line_key uuid; previous_qty numeric; previous_value numeric; precision_value integer;
        expected_value numeric; expected_account uuid; expected_posting uuid; reversal_day date; scale numeric;
BEGIN
    IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Cost layers are immutable' USING ERRCODE='23514'; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    SELECT * INTO item FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id AND business_id=NEW.business_id;
    IF item.id IS NULL OR item.valuation_method NOT IN ('weighted_average_cost','first_in_first_out') OR exotic_inventory_legacy_blocked(item.id) OR item.inventory_account_id IS DISTINCT FROM NEW.inventory_account_id THEN
        RAISE EXCEPTION 'Inventory item requires a reconciled account and historical baseline' USING ERRCODE='23514';
    END IF;
    SELECT * INTO last_layer FROM inventory_items_stockcostlayer WHERE inventory_item_id=item.id ORDER BY ordinal DESC LIMIT 1;
    previous_qty:=coalesce(last_layer.balance_quantity,0); previous_value:=coalesce(last_layer.balance_value_base,0);
    IF NEW.ordinal<>coalesce(last_layer.ordinal,0)+1 OR NEW.effective_date<last_layer.effective_date OR
       (NEW.balance_quantity,NEW.balance_value_base) IS DISTINCT FROM (previous_qty+NEW.quantity,previous_value+NEW.value_base)
       OR NOT EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='open'
                    AND NEW.effective_date BETWEEN start_date AND end_date)
       OR EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='closed' AND end_date>=NEW.effective_date) THEN
        RAISE EXCEPTION 'Invalid valuation sequence, date or carrying balance' USING ERRCODE='23514';
    END IF;
    SELECT c.decimal_places INTO precision_value FROM businesses_business b JOIN currencies_currency c ON c.code=b.currency_code
       WHERE b.id=NEW.business_id;
    IF NEW.value_base<>round(NEW.value_base,precision_value) THEN
        RAISE EXCEPTION 'Cost layer must respect base currency precision' USING ERRCODE='23514';
    END IF;
    IF NEW.purchase_line_id IS NOT NULL THEN header:='purchase_invoices_purchaseinvoice'; line_key:=NEW.purchase_line_id;
    ELSIF NEW.sales_line_id IS NOT NULL THEN header:='sales_invoices_salesinvoice'; line_key:=NEW.sales_line_id;
    ELSE header:='inventory_write_offs_inventorywriteoff'; line_key:=NEW.write_off_line_id;
    END IF;
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2',header||'line') INTO l USING line_key,NEW.business_id;
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2',header) INTO d USING l.document_id,NEW.business_id;
    IF l.id IS NULL OR d.id IS NULL OR l.inventory_item_id IS DISTINCT FROM NEW.inventory_item_id THEN
        RAISE EXCEPTION 'Cost source must belong to the item and company' USING ERRCODE='23514';
    END IF;
    IF NEW.reversal_of_id IS NOT NULL THEN
        SELECT * INTO original FROM inventory_items_stockcostlayer WHERE id=NEW.reversal_of_id;
        IF d.status<>'reversed' OR original.id IS NULL OR original.reversal_of_id IS NOT NULL OR
           (NEW.business_id,NEW.inventory_item_id,NEW.inventory_account_id,NEW.expense_account_id,
            NEW.purchase_line_id,NEW.sales_line_id,NEW.write_off_line_id,NEW.quantity,NEW.value_base) IS DISTINCT FROM
           (original.business_id,original.inventory_item_id,original.inventory_account_id,original.expense_account_id,
            original.purchase_line_id,original.sales_line_id,original.write_off_line_id,-original.quantity,-original.value_base)
           OR EXISTS (SELECT 1 FROM inventory_items_stockcostlayer x WHERE x.inventory_item_id=item.id AND x.ordinal>original.ordinal
                AND x.reversal_of_id IS NULL AND NOT EXISTS(SELECT 1 FROM inventory_items_stockcostlayer r WHERE r.reversal_of_id=x.id)) THEN
            RAISE EXCEPTION 'Reversal must undo the latest active cost layer' USING ERRCODE='23514';
        END IF;
        IF original.posting_id IS NOT NULL THEN
            SELECT id INTO expected_posting FROM ledger_posting WHERE reversal_of_id=original.posting_id AND is_finalized
              AND effective_date=NEW.effective_date;
            IF expected_posting IS NULL THEN RAISE EXCEPTION 'Valuation reversal requires the original accounting reversal' USING ERRCODE='23514'; END IF;
        END IF;
        IF NEW.posting_id IS DISTINCT FROM expected_posting THEN
            RAISE EXCEPTION 'Invalid cost reversal posting' USING ERRCODE='23514';
        END IF;
        IF NEW.write_off_line_id IS NOT NULL THEN
            SELECT effective_date INTO reversal_day FROM inventory_items_stockmovement WHERE write_off_line_id=l.id AND reversal_of_id IS NOT NULL;
        ELSE
            SELECT effective_date INTO reversal_day FROM ledger_posting WHERE source_id=d.source_id AND reversal_of_id IS NOT NULL AND is_finalized;
        END IF;
        IF reversal_day IS DISTINCT FROM NEW.effective_date THEN
            RAISE EXCEPTION 'Valuation reversal date differs from its document' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    END IF;
    IF d.status<>'posted' OR NEW.effective_date<>d.document_date OR NOT item.is_active
      OR NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=NEW.inventory_account_id AND role='inventory' AND is_active) THEN
        RAISE EXCEPTION 'Cost layer requires a confirmed document and active inventory account' USING ERRCODE='23514';
    END IF;
    IF NEW.posting_id IS NOT NULL THEN
        SELECT * INTO p FROM ledger_posting WHERE id=NEW.posting_id AND is_finalized AND reversal_of_id IS NULL AND effective_date=NEW.effective_date;
        SELECT * INTO s FROM ledger_accountingsource WHERE id=p.source_id AND business_id=NEW.business_id;
        IF p.id IS NULL OR s.id IS NULL OR s.document_id<>d.id THEN
            RAISE EXCEPTION 'Cost posting disagrees with document' USING ERRCODE='23514';
        END IF;
    END IF;
    IF NEW.purchase_line_id IS NOT NULL THEN
        SELECT coalesce(sum(debit_base),0) INTO expected_value FROM ledger_postingline
            WHERE posting_id=NEW.posting_id AND source_line_id=l.id AND account_id=NEW.inventory_account_id;
        IF NEW.posting_id IS NULL OR s.kind<>'purchase_invoice' OR d.source_id<>s.id
           OR l.account_id IS DISTINCT FROM NEW.inventory_account_id OR NEW.quantity<>l.quantity OR NEW.value_base<>expected_value THEN
            RAISE EXCEPTION 'Purchase cost layer must match the actual inventory debit' USING ERRCODE='23514';
        END IF;
    ELSE
        IF l.quantity>previous_qty OR previous_qty<=0 OR NEW.quantity<>-l.quantity THEN
            RAISE EXCEPTION 'Insufficient owned stock' USING ERRCODE='23514';
        END IF;
        scale:=power(10::numeric,precision_value);
        IF item.valuation_method='weighted_average_cost' THEN
            expected_value:=CASE WHEN l.quantity=previous_qty THEN previous_value
                ELSE div(2*previous_value*l.quantity*scale+previous_qty,2*previous_qty)/scale END;
        ELSE
            -- The deferred FIFO check validates every allocated lot and its carrying value.
            expected_value:=-NEW.value_base;
        END IF;
        IF NEW.sales_line_id IS NOT NULL THEN
            expected_account:=item.cost_account_id;
            IF NEW.posting_id IS NOT NULL AND s.kind<>'inventory_cost' THEN
                RAISE EXCEPTION 'Invalid sales cost source' USING ERRCODE='23514';
            END IF;
        ELSE
            expected_account:=d.expense_account_id;
            IF NEW.posting_id IS NOT NULL AND (s.kind<>'inventory_write_off' OR d.source_id<>s.id) THEN
                RAISE EXCEPTION 'Invalid write-off cost source' USING ERRCODE='23514';
            END IF;
        END IF;
        IF NEW.value_base<>-expected_value OR (expected_value<>0 AND NEW.posting_id IS NULL) OR
            NEW.expense_account_id IS DISTINCT FROM expected_account OR NOT EXISTS(
                SELECT 1 FROM ledger_account a JOIN ledger_accountgroup g ON g.id=a.group_id
                  WHERE a.id=NEW.expense_account_id AND a.role='general' AND g.kind='expense' AND a.is_active
            ) THEN RAISE EXCEPTION 'Outgoing valuation must use the configured method and valid expense account' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER stock_cost_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_stockcostlayer
    FOR EACH ROW EXECUTE FUNCTION exotic_stock_cost_guard();

CREATE FUNCTION exotic_fifo_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE lot inventory_items_stockcostlayer%ROWTYPE; outgoing inventory_items_stockcostlayer%ROWTYPE;
BEGIN
    IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'FIFO allocations are immutable' USING ERRCODE='23514'; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    SELECT * INTO lot FROM inventory_items_stockcostlayer WHERE id=NEW.lot_layer_id AND business_id=NEW.business_id;
    SELECT * INTO outgoing FROM inventory_items_stockcostlayer WHERE id=NEW.outgoing_layer_id AND business_id=NEW.business_id;
    IF lot.id IS NULL OR outgoing.id IS NULL OR lot.inventory_item_id<>outgoing.inventory_item_id OR lot.ordinal>=outgoing.ordinal
        OR lot.quantity<=0 OR lot.reversal_of_id IS NOT NULL OR outgoing.quantity>=0 OR outgoing.reversal_of_id IS NOT NULL
        OR NOT EXISTS(SELECT 1 FROM inventory_items_inventoryitem WHERE id=lot.inventory_item_id AND valuation_method='first_in_first_out') THEN
        RAISE EXCEPTION 'Invalid FIFO lot and outgoing movement' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER fifo_allocation_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_stockcostallocation
    FOR EACH ROW EXECUTE FUNCTION exotic_fifo_allocation_guard();

CREATE FUNCTION exotic_fifo_allocation_check(layer_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE v inventory_items_stockcostlayer%ROWTYPE; lot record; a inventory_items_stockcostallocation%ROWTYPE;
    method text; remaining numeric; lot_qty numeric; lot_value numeric; expected_qty numeric; expected_cost numeric;
    precision_value integer; scale numeric; totals record;
BEGIN
    SELECT * INTO v FROM inventory_items_stockcostlayer WHERE id=layer_key;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT valuation_method INTO method FROM inventory_items_inventoryitem WHERE id=v.inventory_item_id;
    IF method<>'first_in_first_out' OR v.quantity>=0 OR v.reversal_of_id IS NOT NULL THEN
        IF EXISTS(SELECT 1 FROM inventory_items_stockcostallocation WHERE outgoing_layer_id=v.id) THEN
            RAISE EXCEPTION 'Only original FIFO outgoing layers allocate lots' USING ERRCODE='23514';
        END IF;
        RETURN;
    END IF;
    SELECT c.decimal_places INTO precision_value FROM businesses_business b JOIN currencies_currency c ON c.code=b.currency_code WHERE b.id=v.business_id;
    scale:=power(10::numeric,precision_value);
    remaining:=-v.quantity;
    FOR lot IN SELECT l.id,l.quantity,l.value_base,coalesce(used.quantity,0) used_qty,coalesce(used.value,0) used_value
        FROM inventory_items_stockcostlayer l
        LEFT JOIN LATERAL (SELECT sum(x.quantity) quantity,sum(x.value_base) value FROM inventory_items_stockcostallocation x
            JOIN inventory_items_stockcostlayer o ON o.id=x.outgoing_layer_id WHERE x.lot_layer_id=l.id AND o.ordinal<v.ordinal
              AND NOT EXISTS(SELECT 1 FROM inventory_items_stockcostlayer r WHERE r.reversal_of_id=o.id AND r.ordinal<v.ordinal)) used ON true
        WHERE l.business_id=v.business_id AND l.inventory_item_id=v.inventory_item_id AND l.quantity>0 AND l.reversal_of_id IS NULL
          AND l.ordinal<v.ordinal AND NOT EXISTS(SELECT 1 FROM inventory_items_stockcostlayer r WHERE r.reversal_of_id=l.id AND r.ordinal<v.ordinal)
        ORDER BY l.ordinal
    LOOP
        lot_qty:=lot.quantity-lot.used_qty;
        lot_value:=lot.value_base-lot.used_value;
        IF lot_qty<0 OR lot_value<0 OR (lot_qty=0 AND lot_value<>0) THEN
            RAISE EXCEPTION 'FIFO lot has invalid remaining value' USING ERRCODE='23514';
        END IF;
        IF lot_qty=0 THEN CONTINUE; END IF;
        expected_qty:=least(remaining,lot_qty);
        expected_cost:=CASE WHEN expected_qty=lot_qty THEN lot_value
            ELSE div(2*lot_value*expected_qty*scale+lot_qty,2*lot_qty)/scale END;
        SELECT * INTO a FROM inventory_items_stockcostallocation WHERE outgoing_layer_id=v.id AND lot_layer_id=lot.id;
        IF a.id IS NULL OR (a.quantity,a.value_base) IS DISTINCT FROM (expected_qty,expected_cost) THEN
            RAISE EXCEPTION 'FIFO consumption must use the oldest available lot and its exact residual cost' USING ERRCODE='23514';
        END IF;
        remaining:=remaining-expected_qty;
        EXIT WHEN remaining=0;
    END LOOP;
    SELECT coalesce(sum(quantity),0) quantity,coalesce(sum(value_base),0) value INTO totals FROM inventory_items_stockcostallocation WHERE outgoing_layer_id=v.id;
    IF remaining<>0 OR totals.quantity<>-v.quantity OR totals.value<>-v.value_base THEN
        RAISE EXCEPTION 'FIFO allocations do not reconcile with the outgoing cost layer' USING ERRCODE='23514';
    END IF;
END; $$;
CREATE FUNCTION exotic_fifo_layer_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM exotic_fifo_allocation_check(NEW.id); RETURN NULL; END; $$;
CREATE CONSTRAINT TRIGGER fifo_layer_check AFTER INSERT ON inventory_items_stockcostlayer
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_fifo_layer_trigger();
CREATE FUNCTION exotic_fifo_allocation_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM exotic_fifo_allocation_check(NEW.outgoing_layer_id); RETURN NULL; END; $$;
CREATE CONSTRAINT TRIGGER fifo_allocation_check AFTER INSERT ON inventory_items_stockcostallocation
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_fifo_allocation_trigger();
'''

REVERSE = '''
DROP TRIGGER fifo_allocation_check ON inventory_items_stockcostallocation;
DROP FUNCTION exotic_fifo_allocation_trigger();
DROP TRIGGER fifo_layer_check ON inventory_items_stockcostlayer;
DROP FUNCTION exotic_fifo_layer_trigger();
DROP FUNCTION exotic_fifo_allocation_check(uuid);
DROP TRIGGER fifo_allocation_guard ON inventory_items_stockcostallocation;
DROP FUNCTION exotic_fifo_allocation_guard();
DROP TRIGGER stock_cost_guard ON inventory_items_stockcostlayer;
DROP FUNCTION exotic_stock_cost_guard();
ALTER FUNCTION exotic_pre_fifo_stock_cost_guard RENAME TO exotic_stock_cost_guard;
CREATE TRIGGER stock_cost_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_stockcostlayer FOR EACH ROW EXECUTE FUNCTION exotic_stock_cost_guard();
DROP TRIGGER exotic_migration_scope ON inventory_items_stockcostallocation;
ALTER TABLE inventory_items_stockcostallocation DROP CONSTRAINT fifo_scope_lot,DROP CONSTRAINT fifo_scope_outgoing,DROP CONSTRAINT fifo_allocation_finite;
'''


class Migration(migrations.Migration):
    dependencies = [('inventory_items','0013_stockcostallocation')]
    operations = [migrations.RunSQL(SQL,REVERSE)]
