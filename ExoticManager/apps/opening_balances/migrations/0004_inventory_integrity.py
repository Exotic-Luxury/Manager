from django.db import migrations

HEADER = "opening_balances_openingbalanceimport"
ITEM = "opening_balances_openinginventoryitem"
LOCATION = "opening_balances_openinginventorylocation"
COMMITMENT = "opening_balances_openinginventorycommitment"
COST = "inventory_items_stockcostlayer"
MOVE = "inventory_items_stockmovement"
FOREIGN = {
    ITEM: {"opening_balance": HEADER,"inventory_item":"inventory_items_inventoryitem","inventory_account":"ledger_account","division":"divisions_division"},
    LOCATION: {"opening_item":ITEM,"location":"inventory_locations_inventorylocation"},
    COMMITMENT: {"opening_item":ITEM,"supplier":"suppliers_supplier","customer":"customers_customer"},
    COST:{"opening_item":ITEM}, MOVE:{"opening_location":LOCATION},
}


def replace_guards(extra):
    cost = "NEW.adjustment_id IS NULL AND NEW.credit_note_line_id IS NULL AND NEW.debit_note_line_id IS NULL AND NEW.production_line_id IS NULL"
    move = "NEW.write_off_line_id IS NULL AND NEW.credit_note_line_id IS NULL AND NEW.debit_note_line_id IS NULL AND NEW.production_line_id IS NULL"
    return f"""
DROP TRIGGER stock_cost_guard ON {COST};
CREATE TRIGGER stock_cost_guard BEFORE INSERT ON {COST} FOR EACH ROW WHEN ({cost}{extra[0]}) EXECUTE FUNCTION exotic_stock_cost_guard();
DROP TRIGGER cost_layer_check ON {COST};
CREATE CONSTRAINT TRIGGER cost_layer_check AFTER INSERT ON {COST} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN ({cost}{extra[0]}) EXECUTE FUNCTION exotic_cost_layer_check();
DROP TRIGGER stock_movement_guard ON {MOVE};
CREATE TRIGGER stock_movement_guard BEFORE INSERT ON {MOVE} FOR EACH ROW WHEN ({move}{extra[1]}) EXECUTE FUNCTION exotic_stock_movement_guard();
"""

SQL = "\n".join(f"ALTER TABLE {table} ADD CONSTRAINT op_{table.split('_')[-1]}_{field}_scope FOREIGN KEY(business_id,{field}_id) REFERENCES {target}(business_id,id);" for table,fields in FOREIGN.items() for field,target in fields.items()) + replace_guards((" AND NEW.opening_item_id IS NULL", " AND NEW.opening_location_id IS NULL")) + "\n" + "\n".join(f"CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();" for table in (ITEM,LOCATION,COMMITMENT)) + f"""
CREATE FUNCTION exotic_opening_inventory_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE h {HEADER}%ROWTYPE; target uuid;
BEGIN
    IF TG_TABLE_NAME='{ITEM}' THEN target:=CASE WHEN TG_OP='DELETE' THEN OLD.opening_balance_id ELSE NEW.opening_balance_id END;
    ELSE SELECT opening_balance_id INTO target FROM {ITEM} WHERE id=COALESCE(NEW.opening_item_id, OLD.opening_item_id); END IF;
    SELECT * INTO h FROM {HEADER} WHERE id=target;
    PERFORM exotic_lock_business(h.business_id);
    IF h.source_id IS NOT NULL OR h.stock_finalized OR TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Opening inventory evidence is immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER opening_item_immutable BEFORE INSERT OR UPDATE OR DELETE ON {ITEM} FOR EACH ROW EXECUTE FUNCTION exotic_opening_inventory_guard();
CREATE TRIGGER opening_location_immutable BEFORE INSERT OR UPDATE OR DELETE ON {LOCATION} FOR EACH ROW EXECUTE FUNCTION exotic_opening_inventory_guard();
CREATE TRIGGER opening_commitment_immutable BEFORE INSERT OR UPDATE OR DELETE ON {COMMITMENT} FOR EACH ROW EXECUTE FUNCTION exotic_opening_inventory_guard();
ALTER FUNCTION exotic_opening_guard() RENAME TO exotic_opening_financial_guard;
-- Keep the original trigger bound to the original function OID and replace it with the extended rule.
DROP TRIGGER opening_guard ON {HEADER};
CREATE FUNCTION exotic_opening_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='INSERT' THEN NEW.business_id ELSE OLD.business_id END);
    IF TG_OP='INSERT' THEN
        IF NEW.source_id IS NOT NULL OR NEW.stock_finalized OR NEW.stock_reversal_date IS NOT NULL OR EXISTS(SELECT 1 FROM ledger_posting WHERE business_id=NEW.business_id AND is_finalized) THEN
            RAISE EXCEPTION 'Opening balance must precede postings' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP='DELETE' THEN
        IF OLD.source_id IS NOT NULL OR OLD.stock_finalized THEN RAISE EXCEPTION 'Opening balance is immutable' USING ERRCODE='23514'; END IF;
        RETURN OLD;
    END IF;
    IF OLD.business_id<>NEW.business_id OR ((OLD.source_id IS NOT NULL OR OLD.stock_finalized) AND
      (NEW.version<>OLD.version+1 OR (to_jsonb(NEW)-ARRAY['version','updated_at','stock_reversal_date']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['version','updated_at','stock_reversal_date']))) OR
      (NEW.stock_reversal_date IS DISTINCT FROM OLD.stock_reversal_date AND (NOT OLD.stock_finalized OR OLD.stock_reversal_date IS NOT NULL OR NEW.stock_reversal_date IS NULL)) THEN
        RAISE EXCEPTION 'Opening balance is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER opening_guard BEFORE INSERT OR UPDATE OR DELETE ON {HEADER} FOR EACH ROW EXECUTE FUNCTION exotic_opening_guard();
CREATE FUNCTION exotic_opening_line_stock_guard() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE header_key uuid; BEGIN
    header_key:=COALESCE(NEW.opening_balance_id,OLD.opening_balance_id);
    IF EXISTS(SELECT 1 FROM {HEADER} WHERE id=header_key AND stock_finalized) THEN RAISE EXCEPTION 'Opening financial lines are immutable after stock finalization' USING ERRCODE='23514'; END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
END; $$;
CREATE TRIGGER opening_line_stock_guard BEFORE INSERT OR UPDATE OR DELETE ON opening_balances_openingbalanceline FOR EACH ROW EXECUTE FUNCTION exotic_opening_line_stock_guard();
CREATE FUNCTION exotic_opening_stock_movement_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE loc {LOCATION}%ROWTYPE; item {ITEM}%ROWTYPE; h {HEADER}%ROWTYPE; original {MOVE}%ROWTYPE;
BEGIN
    PERFORM exotic_production_day(NEW.business_id,NEW.effective_date);
    SELECT * INTO loc FROM {LOCATION} WHERE id=NEW.opening_location_id;
    SELECT * INTO item FROM {ITEM} WHERE id=loc.opening_item_id;
    SELECT * INTO h FROM {HEADER} WHERE id=item.opening_balance_id;
    IF NOT h.stock_finalized OR item.inventory_item_id IS DISTINCT FROM NEW.inventory_item_id OR loc.location_id IS DISTINCT FROM NEW.location_id THEN RAISE EXCEPTION 'Opening physical location mismatch' USING ERRCODE='23514'; END IF;
    IF NEW.reversal_of_id IS NULL THEN
        IF h.stock_reversal_date IS NOT NULL OR NEW.effective_date<>h.effective_date OR NEW.quantity<>loc.quantity OR NOT EXISTS(SELECT 1 FROM inventory_locations_inventorylocation WHERE id=loc.location_id AND is_active) THEN RAISE EXCEPTION 'Invalid opening physical movement' USING ERRCODE='23514'; END IF;
    ELSE
        SELECT * INTO original FROM {MOVE} WHERE id=NEW.reversal_of_id;
        IF h.stock_reversal_date IS DISTINCT FROM NEW.effective_date OR original.reversal_of_id IS NOT NULL OR
            (NEW.opening_location_id,NEW.inventory_item_id,NEW.location_id,NEW.quantity) IS DISTINCT FROM (original.opening_location_id,original.inventory_item_id,original.location_id,-original.quantity) THEN RAISE EXCEPTION 'Invalid opening physical reversal' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER opening_stock_movement_guard BEFORE INSERT ON {MOVE} FOR EACH ROW WHEN (NEW.opening_location_id IS NOT NULL) EXECUTE FUNCTION exotic_opening_stock_movement_guard();
CREATE FUNCTION exotic_opening_stock_layer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE item {ITEM}%ROWTYPE; product inventory_items_inventoryitem%ROWTYPE; h {HEADER}%ROWTYPE; prior {COST}%ROWTYPE; original {COST}%ROWTYPE; expected_posting uuid; precision_value integer;
BEGIN
    PERFORM exotic_production_day(NEW.business_id,NEW.effective_date);
    SELECT * INTO item FROM {ITEM} WHERE id=NEW.opening_item_id;
    SELECT * INTO product FROM inventory_items_inventoryitem WHERE id=item.inventory_item_id;
    SELECT * INTO h FROM {HEADER} WHERE id=item.opening_balance_id;
    SELECT * INTO prior FROM {COST} WHERE inventory_item_id=product.id ORDER BY ordinal DESC LIMIT 1;
    SELECT c.decimal_places INTO precision_value FROM businesses_business b JOIN currencies_currency c ON c.code=b.currency_code WHERE b.id=NEW.business_id;
    IF NOT h.stock_finalized OR item.inventory_item_id IS DISTINCT FROM NEW.inventory_item_id OR item.inventory_account_id IS DISTINCT FROM NEW.inventory_account_id OR product.inventory_account_id IS DISTINCT FROM item.inventory_account_id OR exotic_inventory_legacy_blocked(product.id) OR NEW.value_base<>round(NEW.value_base,precision_value)
       OR NEW.ordinal<>coalesce(prior.ordinal,0)+1 OR NEW.effective_date<prior.effective_date OR (NEW.balance_quantity,NEW.balance_value_base) IS DISTINCT FROM (coalesce(prior.balance_quantity,0)+NEW.quantity,coalesce(prior.balance_value_base,0)+NEW.value_base) THEN RAISE EXCEPTION 'Invalid opening stock valuation history' USING ERRCODE='23514'; END IF;
    IF NEW.reversal_of_id IS NULL THEN
        SELECT id INTO expected_posting FROM ledger_posting WHERE source_id=h.source_id AND reversal_of_id IS NULL AND is_finalized AND effective_date=h.effective_date;
        IF prior.id IS NOT NULL OR h.stock_reversal_date IS NOT NULL OR NEW.effective_date<>h.effective_date OR (NEW.quantity,NEW.value_base) IS DISTINCT FROM (item.owned_quantity,item.value_base) OR NEW.posting_id IS DISTINCT FROM expected_posting OR (h.source_id IS NOT NULL AND expected_posting IS NULL) OR NOT product.is_active OR NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=item.inventory_account_id AND role='inventory' AND is_active) THEN RAISE EXCEPTION 'Invalid original opening valuation' USING ERRCODE='23514'; END IF;
    ELSE
        SELECT * INTO original FROM {COST} WHERE id=NEW.reversal_of_id;
        SELECT id INTO expected_posting FROM ledger_posting WHERE reversal_of_id=original.posting_id AND is_finalized AND effective_date=NEW.effective_date;
        IF h.stock_reversal_date IS DISTINCT FROM NEW.effective_date OR original.reversal_of_id IS NOT NULL OR (NEW.opening_item_id,NEW.quantity,NEW.value_base) IS DISTINCT FROM (original.opening_item_id,-original.quantity,-original.value_base) OR NEW.posting_id IS DISTINCT FROM expected_posting OR (original.posting_id IS NOT NULL AND expected_posting IS NULL) OR EXISTS(SELECT 1 FROM {COST} x WHERE x.inventory_item_id=product.id AND x.ordinal>original.ordinal AND x.reversal_of_id IS NULL AND NOT EXISTS(SELECT 1 FROM {COST} r WHERE r.reversal_of_id=x.id)) THEN RAISE EXCEPTION 'Invalid opening valuation reversal' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER opening_stock_layer_guard BEFORE INSERT ON {COST} FOR EACH ROW WHEN (NEW.opening_item_id IS NOT NULL) EXECUTE FUNCTION exotic_opening_stock_layer_guard();
CREATE FUNCTION exotic_opening_inventory_check(header_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE h {HEADER}%ROWTYPE; p uuid; reversal_day date;
BEGIN
    SELECT * INTO h FROM {HEADER} WHERE id=header_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF NOT h.stock_finalized THEN
        IF EXISTS(SELECT 1 FROM {ITEM} WHERE opening_balance_id=h.id) THEN RAISE EXCEPTION 'Unfinalized opening inventory' USING ERRCODE='23514'; END IF;
        RETURN;
    END IF;
    IF NOT EXISTS(SELECT 1 FROM {ITEM} WHERE opening_balance_id=h.id) THEN RAISE EXCEPTION 'Opening stock items are missing' USING ERRCODE='23514'; END IF;
    IF EXISTS(SELECT 1 FROM {ITEM} i WHERE i.opening_balance_id=h.id AND (
      i.owned_quantity<>coalesce((SELECT sum(quantity) FROM {LOCATION} WHERE opening_item_id=i.id),0)+coalesce((SELECT sum(CASE WHEN supplier_id IS NOT NULL THEN quantity ELSE -quantity END) FROM {COMMITMENT} WHERE opening_item_id=i.id),0)
      OR (SELECT count(*) FROM {COST} WHERE opening_item_id=i.id AND reversal_of_id IS NULL)<>(CASE WHEN i.owned_quantity>0 THEN 1 ELSE 0 END)
      OR (SELECT count(*) FROM {COST} WHERE opening_item_id=i.id AND reversal_of_id IS NOT NULL)<>(CASE WHEN i.owned_quantity>0 AND h.stock_reversal_date IS NOT NULL THEN 1 ELSE 0 END))) THEN RAISE EXCEPTION 'Opening quantities and cost evidence disagree' USING ERRCODE='23514'; END IF;
    IF EXISTS(SELECT 1 FROM {LOCATION} l JOIN {ITEM} i ON i.id=l.opening_item_id WHERE i.opening_balance_id=h.id AND ((SELECT count(*) FROM {MOVE} WHERE opening_location_id=l.id AND reversal_of_id IS NULL)<>1 OR (SELECT count(*) FROM {MOVE} WHERE opening_location_id=l.id AND reversal_of_id IS NOT NULL)<>(CASE WHEN h.stock_reversal_date IS NOT NULL THEN 1 ELSE 0 END))) THEN RAISE EXCEPTION 'Opening physical stock evidence missing' USING ERRCODE='23514'; END IF;
    IF h.source_id IS NOT NULL THEN
        PERFORM exotic_source_consistency(h.source_id);
        SELECT id INTO p FROM ledger_posting WHERE source_id=h.source_id AND reversal_of_id IS NULL AND is_finalized;
        SELECT effective_date INTO reversal_day FROM ledger_posting WHERE reversal_of_id=p AND is_finalized;
        IF reversal_day IS DISTINCT FROM h.stock_reversal_date THEN RAISE EXCEPTION 'Opening stock reversal differs from ledger' USING ERRCODE='23514'; END IF;
    END IF;
    IF EXISTS(WITH expected AS (SELECT inventory_account_id account_id,division_id,sum(value_base) amount FROM {ITEM} WHERE opening_balance_id=h.id AND value_base<>0 GROUP BY 1,2),
      actual AS (SELECT l.account_id,l.division_id,sum(l.debit_base-l.credit_base) amount FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id WHERE l.posting_id=p AND a.role='inventory' GROUP BY 1,2)
      (SELECT * FROM expected EXCEPT ALL SELECT * FROM actual) UNION ALL (SELECT * FROM actual EXCEPT ALL SELECT * FROM expected)) THEN RAISE EXCEPTION 'Opening stock and ledger differ' USING ERRCODE='23514'; END IF;
    PERFORM exotic_inventory_account_check(h.business_id,inventory_account_id) FROM {ITEM} WHERE opening_balance_id=h.id;
END; $$;
CREATE FUNCTION exotic_opening_check_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE header_key uuid; BEGIN
    CASE TG_TABLE_NAME
      WHEN '{HEADER}' THEN header_key:=NEW.id;
      WHEN '{ITEM}' THEN header_key:=NEW.opening_balance_id;
      WHEN '{COST}' THEN SELECT opening_balance_id INTO header_key FROM {ITEM} WHERE id=NEW.opening_item_id;
      WHEN '{MOVE}' THEN SELECT i.opening_balance_id INTO header_key FROM {ITEM} i JOIN {LOCATION} l ON l.opening_item_id=i.id WHERE l.id=NEW.opening_location_id;
      ELSE SELECT opening_balance_id INTO header_key FROM {ITEM} WHERE id=NEW.opening_item_id;
    END CASE;
    PERFORM exotic_opening_inventory_check(header_key); RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER opening_inventory_header_check AFTER INSERT OR UPDATE ON {HEADER} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_opening_check_trigger();
CREATE CONSTRAINT TRIGGER opening_inventory_layer_check AFTER INSERT ON {COST} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.opening_item_id IS NOT NULL) EXECUTE FUNCTION exotic_opening_check_trigger();
CREATE CONSTRAINT TRIGGER opening_inventory_movement_check AFTER INSERT ON {MOVE} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.opening_location_id IS NOT NULL) EXECUTE FUNCTION exotic_opening_check_trigger();
""" + "\n".join(f"CREATE CONSTRAINT TRIGGER opening_inventory_evidence_check AFTER INSERT ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_opening_check_trigger();" for table in (ITEM,LOCATION,COMMITMENT))

REVERSE = f"""
DROP TRIGGER opening_inventory_header_check ON {HEADER}; DROP TRIGGER opening_inventory_layer_check ON {COST}; DROP TRIGGER opening_inventory_movement_check ON {MOVE};
""" + "\n".join(f"DROP TRIGGER opening_inventory_evidence_check ON {table}; DROP TRIGGER exotic_migration_guard ON {table};" for table in (ITEM,LOCATION,COMMITMENT)) + f"""
DROP TRIGGER opening_stock_layer_guard ON {COST}; DROP TRIGGER opening_stock_movement_guard ON {MOVE};
DROP TRIGGER opening_item_immutable ON {ITEM}; DROP TRIGGER opening_location_immutable ON {LOCATION}; DROP TRIGGER opening_commitment_immutable ON {COMMITMENT};
DROP TRIGGER opening_line_stock_guard ON opening_balances_openingbalanceline; DROP FUNCTION exotic_opening_line_stock_guard();
DROP TRIGGER opening_guard ON {HEADER}; DROP FUNCTION exotic_opening_guard(); ALTER FUNCTION exotic_opening_financial_guard() RENAME TO exotic_opening_guard;
CREATE TRIGGER opening_guard BEFORE INSERT OR UPDATE OR DELETE ON {HEADER} FOR EACH ROW EXECUTE FUNCTION exotic_opening_guard();
DROP FUNCTION exotic_opening_check_trigger(); DROP FUNCTION exotic_opening_inventory_check(uuid); DROP FUNCTION exotic_opening_stock_layer_guard(); DROP FUNCTION exotic_opening_stock_movement_guard(); DROP FUNCTION exotic_opening_inventory_guard();
""" + replace_guards(("", "")) + "\n".join(f"ALTER TABLE {table} DROP CONSTRAINT op_{table.split('_')[-1]}_{field}_scope;" for table,fields in FOREIGN.items() for field in fields)


class Migration(migrations.Migration):
    dependencies = [("opening_balances", "0003_openingbalanceimport_stock_finalized_and_more"), ("inventory_items", "0023_opening_layers"), ("production_orders", "0002_integrity")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
