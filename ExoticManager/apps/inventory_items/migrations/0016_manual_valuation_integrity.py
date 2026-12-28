from django.db import migrations

SQL = r'''
ALTER TABLE inventory_items_inventoryunitcost
    ADD CONSTRAINT unit_cost_scope_item FOREIGN KEY(business_id,inventory_item_id) REFERENCES inventory_items_inventoryitem(business_id,id),
    ADD CONSTRAINT unit_cost_finite CHECK(unit_cost_base::text NOT IN ('NaN','Infinity','-Infinity'));
ALTER TABLE inventory_items_inventoryvalueadjustment
    ADD CONSTRAINT adjustment_scope_item FOREIGN KEY(business_id,inventory_item_id) REFERENCES inventory_items_inventoryitem(business_id,id),
    ADD CONSTRAINT adjustment_scope_account FOREIGN KEY(business_id,expense_account_id) REFERENCES ledger_account(business_id,id),
    ADD CONSTRAINT adjustment_finite CHECK(previous_value_base::text NOT IN ('NaN','Infinity','-Infinity') AND target_value_base::text NOT IN ('NaN','Infinity','-Infinity'));
ALTER TABLE inventory_items_stockcostlayer
    ADD CONSTRAINT layer_scope_manual_cost FOREIGN KEY(business_id,manual_unit_cost_id) REFERENCES inventory_items_inventoryunitcost(business_id,id),
    ADD CONSTRAINT layer_scope_adjustment FOREIGN KEY(business_id,adjustment_id) REFERENCES inventory_items_inventoryvalueadjustment(business_id,id);
CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_inventoryunitcost
    FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_inventoryvalueadjustment
    FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE FUNCTION exotic_manual_inventory_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE item inventory_items_inventoryitem%ROWTYPE;
BEGIN
    IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Manual inventory records are immutable' USING ERRCODE='23514'; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    SELECT * INTO item FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id AND business_id=NEW.business_id;
    IF item.id IS NULL OR item.valuation_method<>'manual' OR NOT item.is_active OR
       EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='closed' AND end_date>=NEW.effective_date) THEN
       RAISE EXCEPTION 'Manual inventory record requires an active manual item and valid date' USING ERRCODE='23514';
    END IF;
    IF TG_TABLE_NAME='inventory_items_inventoryunitcost' AND EXISTS(
       SELECT 1 FROM inventory_items_stockcostlayer WHERE inventory_item_id=item.id AND effective_date>=NEW.effective_date
          AND quantity<0 AND reversal_of_id IS NULL) THEN
       RAISE EXCEPTION 'Unit cost cannot change a posted outgoing valuation' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER manual_unit_cost_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_inventoryunitcost
    FOR EACH ROW EXECUTE FUNCTION exotic_manual_inventory_guard();
CREATE TRIGGER manual_adjustment_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_inventoryvalueadjustment
    FOR EACH ROW EXECUTE FUNCTION exotic_manual_inventory_guard();
CREATE OR REPLACE FUNCTION exotic_inventory_item_valuation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(OLD.business_id);
    IF (NEW.inventory_account_id,NEW.valuation_method) IS DISTINCT FROM (OLD.inventory_account_id,OLD.valuation_method) AND EXISTS (
        SELECT 1 FROM inventory_items_stockcostlayer WHERE inventory_item_id=OLD.id
    ) THEN RAISE EXCEPTION 'Inventory account with cost layers is immutable' USING ERRCODE='23514'; END IF;
    IF NEW.valuation_method IS DISTINCT FROM OLD.valuation_method AND EXISTS(
        SELECT 1 FROM inventory_items_inventoryunitcost WHERE inventory_item_id=OLD.id
    ) THEN RAISE EXCEPTION 'Method with configured unit costs is immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER stock_cost_guard ON inventory_items_stockcostlayer;
ALTER FUNCTION exotic_stock_cost_guard() RENAME TO exotic_pre_manual_stock_cost_guard;
CREATE FUNCTION exotic_stock_cost_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last_layer inventory_items_stockcostlayer%ROWTYPE; original inventory_items_stockcostlayer%ROWTYPE;
        item inventory_items_inventoryitem%ROWTYPE; l record; d record; p ledger_posting%ROWTYPE; s ledger_accountingsource%ROWTYPE;
        header text; line_key uuid; previous_qty numeric; previous_value numeric; precision_value integer;
        expected_value numeric; expected_account uuid; expected_posting uuid; reversal_day date; scale numeric;
        manual_cost inventory_items_inventoryunitcost%ROWTYPE;
BEGIN
    IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Cost layers are immutable' USING ERRCODE='23514'; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    SELECT * INTO item FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id AND business_id=NEW.business_id;
    IF item.id IS NULL OR exotic_inventory_legacy_blocked(item.id) OR item.inventory_account_id IS DISTINCT FROM NEW.inventory_account_id THEN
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
            NEW.purchase_line_id,NEW.sales_line_id,NEW.write_off_line_id,NEW.manual_unit_cost_id,NEW.quantity,NEW.value_base) IS DISTINCT FROM
           (original.business_id,original.inventory_item_id,original.inventory_account_id,original.expense_account_id,
            original.purchase_line_id,original.sales_line_id,original.write_off_line_id,original.manual_unit_cost_id,-original.quantity,-original.value_base)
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
        IF item.valuation_method='manual' THEN
            SELECT * INTO manual_cost FROM inventory_items_inventoryunitcost WHERE inventory_item_id=item.id
              AND effective_date<=NEW.effective_date ORDER BY effective_date DESC LIMIT 1;
            IF manual_cost.id IS NULL OR manual_cost.id IS DISTINCT FROM NEW.manual_unit_cost_id THEN
                RAISE EXCEPTION 'Outgoing manual valuation requires its effective unit cost' USING ERRCODE='23514';
            END IF;
            expected_value:=round(l.quantity*manual_cost.unit_cost_base,precision_value);
        ELSIF NEW.manual_unit_cost_id IS NOT NULL THEN
            RAISE EXCEPTION 'Only manual valuation can reference a unit cost' USING ERRCODE='23514';
        ELSIF item.valuation_method='weighted_average_cost' THEN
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
CREATE TRIGGER stock_cost_guard BEFORE INSERT ON inventory_items_stockcostlayer
    FOR EACH ROW WHEN (NEW.adjustment_id IS NULL) EXECUTE FUNCTION exotic_stock_cost_guard();
CREATE TRIGGER stock_cost_mutation_guard BEFORE UPDATE OR DELETE ON inventory_items_stockcostlayer
    FOR EACH ROW EXECUTE FUNCTION exotic_stock_cost_guard();
CREATE FUNCTION exotic_adjustment_layer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE item inventory_items_inventoryitem%ROWTYPE; d inventory_items_inventoryvalueadjustment%ROWTYPE;
        previous inventory_items_stockcostlayer%ROWTYPE; original inventory_items_stockcostlayer%ROWTYPE;
        p ledger_posting%ROWTYPE; s ledger_accountingsource%ROWTYPE; precision_value integer;
BEGIN
    PERFORM exotic_lock_business(NEW.business_id);
    SELECT * INTO item FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id AND business_id=NEW.business_id;
    SELECT * INTO d FROM inventory_items_inventoryvalueadjustment WHERE id=NEW.adjustment_id AND business_id=NEW.business_id;
    SELECT * INTO previous FROM inventory_items_stockcostlayer WHERE inventory_item_id=item.id ORDER BY ordinal DESC LIMIT 1;
    SELECT * INTO p FROM ledger_posting WHERE id=NEW.posting_id AND business_id=NEW.business_id AND is_finalized;
    SELECT * INTO s FROM ledger_accountingsource WHERE id=p.source_id AND business_id=NEW.business_id;
    SELECT c.decimal_places INTO precision_value FROM businesses_business b JOIN currencies_currency c ON c.code=b.currency_code WHERE b.id=NEW.business_id;
    IF item.id IS NULL OR d.id IS NULL OR NOT item.is_active OR item.valuation_method<>'manual' OR
       exotic_inventory_legacy_blocked(item.id) OR previous.id IS NULL OR previous.balance_quantity<=0 OR
       (d.inventory_item_id,d.expense_account_id,item.inventory_account_id) IS DISTINCT FROM
           (NEW.inventory_item_id,NEW.expense_account_id,NEW.inventory_account_id) OR
       NEW.ordinal<>previous.ordinal+1 OR NEW.effective_date<previous.effective_date OR NEW.quantity<>0 OR
       NEW.value_base<>round(NEW.value_base,precision_value) OR
       (NEW.balance_quantity,NEW.balance_value_base) IS DISTINCT FROM (previous.balance_quantity,previous.balance_value_base+NEW.value_base) OR
       p.id IS NULL OR s.id IS NULL OR s.kind<>'inventory_adjustment' OR s.document_id<>d.id OR p.effective_date<>NEW.effective_date OR
       NOT EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='open'
          AND NEW.effective_date BETWEEN start_date AND end_date) OR
       EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='closed' AND end_date>=NEW.effective_date) THEN
        RAISE EXCEPTION 'Adjustment layer requires a reconciled manual item, chronological carrying balance and posting' USING ERRCODE='23514';
    END IF;
    IF NEW.reversal_of_id IS NULL THEN
        IF p.reversal_of_id IS NOT NULL OR NEW.effective_date<>d.effective_date OR d.reason='' OR
           (previous.balance_value_base,NEW.balance_value_base) IS DISTINCT FROM (d.previous_value_base,d.target_value_base) OR
           NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=NEW.inventory_account_id AND role='inventory' AND is_active) OR
           NOT EXISTS(SELECT 1 FROM ledger_account a JOIN ledger_accountgroup g ON g.id=a.group_id
                        WHERE a.id=NEW.expense_account_id AND a.role='general' AND a.is_active AND g.kind='expense') THEN
            RAISE EXCEPTION 'Adjustment must record the exact value difference and valid accounts' USING ERRCODE='23514';
        END IF;
    ELSE
        SELECT * INTO original FROM inventory_items_stockcostlayer WHERE id=NEW.reversal_of_id;
        IF original.id IS NULL OR original.reversal_of_id IS NOT NULL OR
           (original.business_id,original.inventory_item_id,original.inventory_account_id,original.expense_account_id,
            original.adjustment_id,original.value_base,original.posting_id) IS DISTINCT FROM
           (NEW.business_id,NEW.inventory_item_id,NEW.inventory_account_id,NEW.expense_account_id,
            NEW.adjustment_id,-NEW.value_base,p.reversal_of_id) OR
           EXISTS(SELECT 1 FROM inventory_items_stockcostlayer x WHERE x.inventory_item_id=item.id AND x.ordinal>original.ordinal
                AND x.reversal_of_id IS NULL AND NOT EXISTS(SELECT 1 FROM inventory_items_stockcostlayer r WHERE r.reversal_of_id=x.id)) THEN
            RAISE EXCEPTION 'Adjustment reversal must undo the latest active valuation' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER adjustment_layer_guard BEFORE INSERT ON inventory_items_stockcostlayer FOR EACH ROW
    WHEN (NEW.adjustment_id IS NOT NULL) EXECUTE FUNCTION exotic_adjustment_layer_guard();
CREATE FUNCTION exotic_inventory_adjustment_check(adjustment_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE d inventory_items_inventoryvalueadjustment%ROWTYPE; v inventory_items_stockcostlayer%ROWTYPE;
    p ledger_posting%ROWTYPE; r ledger_posting%ROWTYPE; source ledger_accountingsource%ROWTYPE; layer_reversal uuid;
BEGIN
    SELECT * INTO d FROM inventory_items_inventoryvalueadjustment WHERE id=adjustment_key;
    IF NOT FOUND THEN RAISE EXCEPTION 'Missing inventory adjustment' USING ERRCODE='23514'; END IF;
    SELECT * INTO v FROM inventory_items_stockcostlayer WHERE adjustment_id=d.id AND reversal_of_id IS NULL;
    SELECT * INTO source FROM ledger_accountingsource WHERE kind='inventory_adjustment' AND document_id=d.id AND business_id=d.business_id;
    SELECT * INTO p FROM ledger_posting WHERE source_id=source.id AND reversal_of_id IS NULL AND is_finalized;
    SELECT * INTO r FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized;
    SELECT posting_id INTO layer_reversal FROM inventory_items_stockcostlayer WHERE reversal_of_id=v.id;
    IF v.id IS NULL OR p.id IS NULL OR v.posting_id IS DISTINCT FROM p.id OR r.id IS DISTINCT FROM layer_reversal OR
       p.description<>d.reason OR p.effective_date<>d.effective_date OR v.value_base<>d.target_value_base-d.previous_value_base OR
       (SELECT count(*) FROM ledger_postingline WHERE posting_id=p.id)<>2 OR
       NOT EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND source_line_id=v.id AND account_id=v.inventory_account_id
           AND (debit_base,credit_base)=(greatest(v.value_base,0),greatest(-v.value_base,0))) OR
       NOT EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND account_id=v.expense_account_id
           AND (debit_base,credit_base)=(greatest(-v.value_base,0),greatest(v.value_base,0))) OR
       EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND (currency_id<>p.base_currency_id OR exchange_rate<>1 OR division_id IS NOT NULL)) THEN
        RAISE EXCEPTION 'Inventory adjustment posting does not reconcile with the original and reversal layers' USING ERRCODE='23514';
    END IF;
    PERFORM exotic_inventory_account_check(d.business_id,v.inventory_account_id);
END; $$;
ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_preadjustment_source_consistency;
CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE;
BEGIN
    IF source_key IS NULL THEN RETURN; END IF;
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF s.kind='inventory_adjustment' THEN PERFORM exotic_inventory_adjustment_check(s.document_id);
    ELSE PERFORM exotic_preadjustment_source_consistency(source_key); END IF;
END; $$;
CREATE FUNCTION exotic_adjustment_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME='inventory_items_inventoryvalueadjustment' THEN PERFORM exotic_inventory_adjustment_check(NEW.id);
    ELSE PERFORM exotic_inventory_adjustment_check(NEW.adjustment_id); END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER inventory_adjustment_check AFTER INSERT ON inventory_items_inventoryvalueadjustment
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_adjustment_trigger();
CREATE CONSTRAINT TRIGGER adjustment_layer_check AFTER INSERT ON inventory_items_stockcostlayer
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.adjustment_id IS NOT NULL) EXECUTE FUNCTION exotic_adjustment_trigger();
DROP TRIGGER cost_layer_check ON inventory_items_stockcostlayer;
CREATE CONSTRAINT TRIGGER cost_layer_check AFTER INSERT ON inventory_items_stockcostlayer
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.adjustment_id IS NULL) EXECUTE FUNCTION exotic_cost_layer_check();
'''

REVERSE = '''
DROP TRIGGER cost_layer_check ON inventory_items_stockcostlayer;
CREATE CONSTRAINT TRIGGER cost_layer_check AFTER INSERT ON inventory_items_stockcostlayer
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_cost_layer_check();
DROP TRIGGER adjustment_layer_check ON inventory_items_stockcostlayer;
DROP TRIGGER inventory_adjustment_check ON inventory_items_inventoryvalueadjustment;
DROP FUNCTION exotic_adjustment_trigger();
DROP FUNCTION exotic_source_consistency(uuid);
ALTER FUNCTION exotic_preadjustment_source_consistency RENAME TO exotic_source_consistency;
DROP FUNCTION exotic_inventory_adjustment_check(uuid);
DROP TRIGGER adjustment_layer_guard ON inventory_items_stockcostlayer;
DROP FUNCTION exotic_adjustment_layer_guard();
DROP TRIGGER stock_cost_mutation_guard ON inventory_items_stockcostlayer;
DROP TRIGGER stock_cost_guard ON inventory_items_stockcostlayer;
DROP FUNCTION exotic_stock_cost_guard();
ALTER FUNCTION exotic_pre_manual_stock_cost_guard RENAME TO exotic_stock_cost_guard;
CREATE TRIGGER stock_cost_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_stockcostlayer FOR EACH ROW EXECUTE FUNCTION exotic_stock_cost_guard();
CREATE OR REPLACE FUNCTION exotic_inventory_item_valuation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(OLD.business_id);
    IF (NEW.inventory_account_id,NEW.valuation_method) IS DISTINCT FROM (OLD.inventory_account_id,OLD.valuation_method) AND EXISTS (
        SELECT 1 FROM inventory_items_stockcostlayer WHERE inventory_item_id=OLD.id
    ) THEN RAISE EXCEPTION 'Inventory account with cost layers is immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
DROP TRIGGER manual_unit_cost_guard ON inventory_items_inventoryunitcost;
DROP TRIGGER manual_adjustment_guard ON inventory_items_inventoryvalueadjustment;
DROP FUNCTION exotic_manual_inventory_guard();
DROP TRIGGER exotic_migration_scope ON inventory_items_inventoryunitcost;
DROP TRIGGER exotic_migration_scope ON inventory_items_inventoryvalueadjustment;
ALTER TABLE inventory_items_stockcostlayer DROP CONSTRAINT layer_scope_manual_cost,DROP CONSTRAINT layer_scope_adjustment;
ALTER TABLE inventory_items_inventoryunitcost DROP CONSTRAINT unit_cost_scope_item,DROP CONSTRAINT unit_cost_finite;
ALTER TABLE inventory_items_inventoryvalueadjustment DROP CONSTRAINT adjustment_scope_item,DROP CONSTRAINT adjustment_scope_account,DROP CONSTRAINT adjustment_finite;
'''


class Migration(migrations.Migration):
    dependencies = [('inventory_items', '0015_inventoryunitcost_inventoryvalueadjustment_and_more')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
