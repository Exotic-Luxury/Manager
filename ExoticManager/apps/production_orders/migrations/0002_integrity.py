from django.db import migrations

DOC = "production_orders_productionorder"
LINE = "production_orders_productionorderline"
COST = "inventory_items_stockcostlayer"
MOVE = "inventory_items_stockmovement"
FOREIGN = {
    DOC: {"location": "inventory_locations_inventorylocation", "source": "ledger_accountingsource"},
    LINE: {"document": DOC, "inventory_item": "inventory_items_inventoryitem", "account": "ledger_account", "division": "divisions_division"},
    COST: {"production_line": LINE}, MOVE: {"production_line": LINE},
}

BASE_COST = "NEW.adjustment_id IS NULL AND NEW.credit_note_line_id IS NULL AND NEW.debit_note_line_id IS NULL"
BASE_MOVE = "NEW.write_off_line_id IS NULL AND NEW.credit_note_line_id IS NULL AND NEW.debit_note_line_id IS NULL"


def replace_guards(extra):
    return f"""
DROP TRIGGER stock_cost_guard ON {COST};
CREATE TRIGGER stock_cost_guard BEFORE INSERT ON {COST} FOR EACH ROW WHEN ({BASE_COST}{extra}) EXECUTE FUNCTION exotic_stock_cost_guard();
DROP TRIGGER stock_movement_guard ON {MOVE};
CREATE TRIGGER stock_movement_guard BEFORE INSERT ON {MOVE} FOR EACH ROW WHEN ({BASE_MOVE}{extra}) EXECUTE FUNCTION exotic_stock_movement_guard();
DROP TRIGGER cost_layer_check ON {COST};
CREATE CONSTRAINT TRIGGER cost_layer_check AFTER INSERT ON {COST} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN ({BASE_COST}{extra}) EXECUTE FUNCTION exotic_cost_layer_check();
"""

SQL = "\n".join(f"ALTER TABLE {table} ADD CONSTRAINT production_{table.split('_')[-1]}_{field}_scope FOREIGN KEY(business_id,{field}_id) REFERENCES {target}(business_id,id);" for table,fields in FOREIGN.items() for field,target in fields.items()) + replace_guards(" AND NEW.production_line_id IS NULL") + f"""
CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {DOC} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {LINE} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER production_document_immutable BEFORE UPDATE OR DELETE ON {DOC} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_document_immutable();
CREATE TRIGGER production_line_immutable BEFORE INSERT OR UPDATE OR DELETE ON {LINE} FOR EACH ROW EXECUTE FUNCTION exotic_asset_entry_line_guard('{DOC}');
CREATE FUNCTION exotic_production_day(company uuid, event_day date) RETURNS void LANGUAGE plpgsql AS $$ BEGIN
    PERFORM exotic_lock_business(company);
    IF event_day>(now() AT TIME ZONE 'America/Bogota')::date OR NOT EXISTS(
        SELECT 1 FROM ledger_accountingperiod WHERE business_id=company AND status='open' AND event_day BETWEEN start_date AND end_date
    ) OR EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=company AND status='closed' AND end_date>=event_day) THEN
        RAISE EXCEPTION 'Production requires an open historical period' USING ERRCODE='23514';
    END IF;
END; $$;
CREATE FUNCTION exotic_production_movement_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE l {LINE}%ROWTYPE; d {DOC}%ROWTYPE; original {MOVE}%ROWTYPE;
BEGIN
    PERFORM exotic_production_day(NEW.business_id,NEW.effective_date);
    SELECT * INTO l FROM {LINE} WHERE id=NEW.production_line_id;
    SELECT * INTO d FROM {DOC} WHERE id=l.document_id;
    IF l.inventory_item_id IS DISTINCT FROM NEW.inventory_item_id OR l.kind NOT IN ('material','finished') OR d.location_id IS DISTINCT FROM NEW.location_id THEN
        RAISE EXCEPTION 'Production stock line disagrees with order' USING ERRCODE='23514';
    END IF;
    IF NEW.reversal_of_id IS NULL THEN
        IF d.status<>'posted' OR d.document_date<>NEW.effective_date OR NEW.quantity<>(CASE WHEN l.kind='material' THEN -l.quantity ELSE l.quantity END)
          OR NOT EXISTS(SELECT 1 FROM inventory_items_inventoryitem WHERE id=l.inventory_item_id AND is_active)
          OR NOT EXISTS(SELECT 1 FROM inventory_locations_inventorylocation WHERE id=d.location_id AND is_active) THEN
            RAISE EXCEPTION 'Invalid original production movement' USING ERRCODE='23514';
        END IF;
    ELSE
        SELECT * INTO original FROM {MOVE} WHERE id=NEW.reversal_of_id;
        IF d.status<>'reversed' OR original.reversal_of_id IS NOT NULL OR NEW.effective_date<original.effective_date OR
            (NEW.production_line_id,NEW.inventory_item_id,NEW.location_id,NEW.quantity) IS DISTINCT FROM (original.production_line_id,original.inventory_item_id,original.location_id,-original.quantity) THEN
            RAISE EXCEPTION 'Invalid production stock reversal' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER production_movement_guard BEFORE INSERT ON {MOVE} FOR EACH ROW WHEN (NEW.production_line_id IS NOT NULL) EXECUTE FUNCTION exotic_production_movement_guard();
CREATE FUNCTION exotic_production_layer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE l {LINE}%ROWTYPE; d {DOC}%ROWTYPE; item inventory_items_inventoryitem%ROWTYPE; prev {COST}%ROWTYPE; original {COST}%ROWTYPE;
    precision_value integer; previous_qty numeric; previous_value numeric; expected numeric; expected_posting uuid; manual inventory_items_inventoryunitcost%ROWTYPE;
BEGIN
    PERFORM exotic_production_day(NEW.business_id,NEW.effective_date);
    SELECT * INTO l FROM {LINE} WHERE id=NEW.production_line_id;
    SELECT * INTO d FROM {DOC} WHERE id=l.document_id;
    SELECT * INTO item FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id;
    SELECT * INTO prev FROM {COST} WHERE inventory_item_id=item.id ORDER BY ordinal DESC LIMIT 1;
    SELECT c.decimal_places INTO precision_value FROM businesses_business b JOIN currencies_currency c ON c.code=b.currency_code WHERE b.id=NEW.business_id;
    previous_qty:=coalesce(prev.balance_quantity,0); previous_value:=coalesce(prev.balance_value_base,0);
    IF l.inventory_item_id IS DISTINCT FROM item.id OR l.kind NOT IN ('material','finished') OR item.inventory_account_id IS DISTINCT FROM NEW.inventory_account_id
       OR exotic_inventory_legacy_blocked(item.id) OR NEW.ordinal<>coalesce(prev.ordinal,0)+1 OR NEW.effective_date<prev.effective_date
       OR (NEW.balance_quantity,NEW.balance_value_base) IS DISTINCT FROM (previous_qty+NEW.quantity,previous_value+NEW.value_base)
       OR NEW.value_base<>round(NEW.value_base,precision_value) THEN RAISE EXCEPTION 'Invalid production carrying layer' USING ERRCODE='23514'; END IF;
    IF NEW.reversal_of_id IS NOT NULL THEN
        SELECT * INTO original FROM {COST} WHERE id=NEW.reversal_of_id;
        SELECT id INTO expected_posting FROM ledger_posting WHERE reversal_of_id=original.posting_id AND effective_date=NEW.effective_date AND is_finalized;
        IF d.status<>'reversed' OR original.reversal_of_id IS NOT NULL OR
          (NEW.production_line_id,NEW.inventory_item_id,NEW.inventory_account_id,NEW.quantity,NEW.value_base,NEW.manual_unit_cost_id) IS DISTINCT FROM
          (original.production_line_id,original.inventory_item_id,original.inventory_account_id,-original.quantity,-original.value_base,original.manual_unit_cost_id)
          OR (original.posting_id IS NOT NULL AND expected_posting IS NULL) OR NEW.posting_id IS DISTINCT FROM expected_posting
          OR EXISTS(SELECT 1 FROM {COST} x WHERE x.inventory_item_id=item.id AND x.ordinal>original.ordinal AND x.reversal_of_id IS NULL AND NOT EXISTS(SELECT 1 FROM {COST} r WHERE r.reversal_of_id=x.id))
          OR NOT EXISTS(SELECT 1 FROM {MOVE} WHERE production_line_id=l.id AND reversal_of_id IS NOT NULL AND effective_date=NEW.effective_date) THEN
            RAISE EXCEPTION 'Invalid production valuation reversal' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    END IF;
    SELECT id INTO expected_posting FROM ledger_posting WHERE source_id=d.source_id AND reversal_of_id IS NULL AND is_finalized AND effective_date=NEW.effective_date;
    IF d.status<>'posted' OR d.document_date<>NEW.effective_date OR (d.source_id IS NOT NULL AND expected_posting IS NULL)
       OR NEW.posting_id IS DISTINCT FROM expected_posting OR NOT item.is_active OR NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=NEW.inventory_account_id AND role='inventory' AND is_active)
       OR NEW.quantity<>(CASE WHEN l.kind='material' THEN -l.quantity ELSE l.quantity END) THEN
        RAISE EXCEPTION 'Invalid production layer source' USING ERRCODE='23514';
    END IF;
    IF l.kind='finished' THEN
        IF NEW.manual_unit_cost_id IS NOT NULL THEN RAISE EXCEPTION 'Production output uses actual batch cost' USING ERRCODE='23514'; END IF;
    ELSE
        IF previous_qty<l.quantity THEN RAISE EXCEPTION 'Insufficient owned materials' USING ERRCODE='23514'; END IF;
        IF item.valuation_method='manual' THEN
            SELECT * INTO manual FROM inventory_items_inventoryunitcost WHERE inventory_item_id=item.id AND effective_date<=NEW.effective_date AND NOT legacy_reference_only ORDER BY effective_date DESC LIMIT 1;
            IF manual.id IS NULL OR manual.id IS DISTINCT FROM NEW.manual_unit_cost_id THEN RAISE EXCEPTION 'Missing effective manual cost' USING ERRCODE='23514'; END IF;
            expected:=round(l.quantity*manual.unit_cost_base,precision_value);
        ELSIF NEW.manual_unit_cost_id IS NOT NULL THEN RAISE EXCEPTION 'Unexpected manual cost' USING ERRCODE='23514';
        ELSIF item.valuation_method='weighted_average_cost' THEN
            expected:=CASE WHEN l.quantity=previous_qty THEN previous_value ELSE round(previous_value*l.quantity/previous_qty,precision_value) END;
        ELSE expected:=-NEW.value_base;
        END IF;
        IF NEW.value_base<>-expected THEN RAISE EXCEPTION 'Material value differs from its valuation method' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER production_layer_guard BEFORE INSERT ON {COST} FOR EACH ROW WHEN (NEW.production_line_id IS NOT NULL) EXECUTE FUNCTION exotic_production_layer_guard();
CREATE FUNCTION exotic_production_document_check(doc_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE d {DOC}%ROWTYPE; p uuid; finished_cost numeric; material_cost numeric; overhead numeric;
BEGIN
    SELECT * INTO d FROM {DOC} WHERE id=doc_key;
    IF NOT FOUND OR d.status='draft' THEN RETURN; END IF;
    IF (SELECT count(*) FROM {LINE} WHERE document_id=d.id AND kind='finished')<>1 OR NOT EXISTS(SELECT 1 FROM {LINE} WHERE document_id=d.id AND kind IN ('material','overhead')) THEN RAISE EXCEPTION 'Incomplete production batch' USING ERRCODE='23514'; END IF;
    IF EXISTS(SELECT 1 FROM {LINE} l WHERE l.document_id=d.id AND l.kind IN ('material','finished') AND (
      (SELECT count(*) FROM {COST} v WHERE v.production_line_id=l.id AND v.reversal_of_id IS NULL)<>1 OR
      (SELECT count(*) FROM {MOVE} m WHERE m.production_line_id=l.id AND m.reversal_of_id IS NULL)<>1 OR
      (SELECT count(*) FROM {COST} v WHERE v.production_line_id=l.id AND v.reversal_of_id IS NOT NULL)<>(CASE WHEN d.status='reversed' THEN 1 ELSE 0 END) OR
      (SELECT count(*) FROM {MOVE} m WHERE m.production_line_id=l.id AND m.reversal_of_id IS NOT NULL)<>(CASE WHEN d.status='reversed' THEN 1 ELSE 0 END))) THEN
      RAISE EXCEPTION 'Production requires matching cost and physical movements' USING ERRCODE='23514'; END IF;
    SELECT coalesce(sum(v.value_base) FILTER(WHERE l.kind='finished'),0),-coalesce(sum(v.value_base) FILTER(WHERE l.kind='material'),0) INTO finished_cost,material_cost FROM {COST} v JOIN {LINE} l ON l.id=v.production_line_id WHERE l.document_id=d.id AND v.reversal_of_id IS NULL;
    SELECT coalesce(sum(amount_base),0) INTO overhead FROM {LINE} WHERE document_id=d.id AND kind='overhead';
    IF finished_cost<>material_cost+overhead OR d.total_base<>finished_cost THEN RAISE EXCEPTION 'Production costs do not balance' USING ERRCODE='23514'; END IF;
    IF d.source_id IS NOT NULL THEN
        PERFORM exotic_source_consistency(d.source_id);
        SELECT id INTO p FROM ledger_posting WHERE source_id=d.source_id AND reversal_of_id IS NULL AND is_finalized;
        IF EXISTS(
          WITH expected AS (
            SELECT l.id, v.inventory_account_id account_id, greatest(v.value_base,0) debit, greatest(-v.value_base,0) credit, NULL::uuid division_id
            FROM {LINE} l JOIN {COST} v ON v.production_line_id=l.id AND v.reversal_of_id IS NULL WHERE l.document_id=d.id AND v.value_base<>0
            UNION ALL SELECT l.id,l.account_id,0,l.amount_base,l.division_id FROM {LINE} l WHERE l.document_id=d.id AND l.kind='overhead'),
          actual AS(SELECT source_line_id id,account_id,debit_base debit,credit_base credit,division_id FROM ledger_postingline WHERE posting_id=p)
          (SELECT * FROM expected EXCEPT ALL SELECT * FROM actual) UNION ALL (SELECT * FROM actual EXCEPT ALL SELECT * FROM expected)
        ) THEN RAISE EXCEPTION 'Production ledger lines disagree with batch' USING ERRCODE='23514'; END IF;
    END IF;
    PERFORM exotic_inventory_account_check(d.business_id,a) FROM (SELECT DISTINCT v.inventory_account_id a FROM {COST} v JOIN {LINE} l ON l.id=v.production_line_id WHERE l.document_id=d.id) accounts;
END; $$;
CREATE FUNCTION exotic_production_check_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE doc_key uuid; BEGIN
    IF TG_TABLE_NAME='{DOC}' THEN doc_key:=COALESCE(NEW.id,OLD.id);
    ELSE SELECT document_id INTO doc_key FROM {LINE} WHERE id=NEW.production_line_id; END IF;
    PERFORM exotic_production_document_check(doc_key); RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER production_document_check AFTER INSERT OR UPDATE ON {DOC} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_production_check_trigger();
CREATE CONSTRAINT TRIGGER production_layer_check AFTER INSERT ON {COST} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.production_line_id IS NOT NULL) EXECUTE FUNCTION exotic_production_check_trigger();
CREATE CONSTRAINT TRIGGER production_movement_check AFTER INSERT ON {MOVE} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.production_line_id IS NOT NULL) EXECUTE FUNCTION exotic_production_check_trigger();
"""

REVERSE = f"""
DROP TRIGGER production_movement_check ON {MOVE}; DROP TRIGGER production_layer_check ON {COST}; DROP TRIGGER production_document_check ON {DOC};
DROP TRIGGER production_layer_guard ON {COST}; DROP TRIGGER production_movement_guard ON {MOVE};
DROP FUNCTION exotic_production_check_trigger(); DROP FUNCTION exotic_production_document_check(uuid); DROP FUNCTION exotic_production_layer_guard(); DROP FUNCTION exotic_production_movement_guard(); DROP FUNCTION exotic_production_day(uuid,date);
DROP TRIGGER production_line_immutable ON {LINE}; DROP TRIGGER production_document_immutable ON {DOC}; DROP TRIGGER exotic_migration_guard ON {DOC}; DROP TRIGGER exotic_migration_guard ON {LINE};
""" + replace_guards("") + "\n".join(f"ALTER TABLE {table} DROP CONSTRAINT production_{table.split('_')[-1]}_{field}_scope;" for table,fields in FOREIGN.items() for field in fields)


class Migration(migrations.Migration):
    dependencies = [("production_orders", "0001_initial"), ("inventory_items", "0022_production_layers"), ("specialized", "0006_service_charge_integrity")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
