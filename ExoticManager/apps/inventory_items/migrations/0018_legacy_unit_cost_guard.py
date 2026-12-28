from django.db import migrations

SQL = r'''
CREATE OR REPLACE FUNCTION exotic_manual_inventory_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE item inventory_items_inventoryitem%ROWTYPE; reference_only boolean:=false;
BEGIN
    IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Manual inventory records are immutable' USING ERRCODE='23514'; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    SELECT * INTO item FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id AND business_id=NEW.business_id;
    IF TG_TABLE_NAME='inventory_items_inventoryunitcost' THEN
        reference_only:=NEW.legacy_reference_only;
    END IF;
    IF reference_only THEN
        IF item.id IS NULL OR item.valuation_method='manual' OR
           current_setting('exoticmanager.migration_business', true) IS DISTINCT FROM NEW.business_id::text OR
           NOT EXISTS(SELECT 1 FROM businesses_business WHERE id=NEW.business_id AND migration_status='importing') THEN
            RAISE EXCEPTION 'Reference costs can only be imported for automatically valued inventory' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    END IF;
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
'''

REVERSE = r'''
CREATE OR REPLACE FUNCTION exotic_manual_inventory_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
'''


class Migration(migrations.Migration):
    dependencies = [('inventory_items', '0017_inventoryunitcost_legacy_reference_only')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
