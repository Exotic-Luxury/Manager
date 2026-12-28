from django.db import migrations

LAYER = "inventory_items_stockcostlayer"
MOVE = "inventory_items_stockmovement"
ITEM = "inventory_items_inventoryitem"
LEGACY = "inventory_items_unvaluedinventorysource"
WRITE_OFF = "inventory_write_offs_inventorywriteoff"
sql = []
reverse = []


def add(forward, backward):
    sql.append(forward)
    reverse.insert(0, backward)


def scope(table, field, target):
    add(f"ALTER TABLE {table} ADD CONSTRAINT valuation_scope_{field} FOREIGN KEY (business_id,{field}_id) REFERENCES {target}(business_id,id);",
        f"ALTER TABLE {table} DROP CONSTRAINT valuation_scope_{field};")


for table, fields in {
    LAYER: {
        "inventory_item": ITEM, "inventory_account": "ledger_account", "expense_account": "ledger_account",
        "purchase_line": "purchase_invoices_purchaseinvoiceline", "sales_line": "sales_invoices_salesinvoiceline",
        "write_off_line": WRITE_OFF + "line", "posting": "ledger_posting", "reversal_of": LAYER,
    },
    ITEM: {"cost_account": "ledger_account"},
    MOVE: {"write_off_line": WRITE_OFF + "line"},
    LEGACY: {"source": "ledger_accountingsource"},
    WRITE_OFF: {"location": "inventory_locations_inventorylocation", "expense_account": "ledger_account",
                "source": "ledger_accountingsource"},
    WRITE_OFF + "line": {"document": WRITE_OFF, "inventory_item": ITEM},
}.items():
    for field, target in fields.items():
        scope(table, field, target)


for table, fields in ((LAYER, ("quantity", "value_base", "balance_quantity", "balance_value_base")),
                      (WRITE_OFF, ("total_base",)), (WRITE_OFF + "line", ("quantity",))):
    add(f"ALTER TABLE {table} ADD CONSTRAINT valuation_finite CHECK (" +
        " AND ".join(f"{field} <> 'NaN'::numeric" for field in fields) + ");",
        f"ALTER TABLE {table} DROP CONSTRAINT valuation_finite;")

for table in (LAYER, WRITE_OFF, WRITE_OFF + "line"):
    add(f"CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
        "FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();",
        f"DROP TRIGGER exotic_migration_guard ON {table};")

# Only sources existing at migration time are grandfathered. They cannot acquire artificial
# costs or new valuation movements until their historical subledger is reconciled.
add(f"""
INSERT INTO {LEGACY}(id,created_at,updated_at,business_id,source_id)
SELECT gen_random_uuid(),now(),now(),s.business_id,s.id FROM ledger_accountingsource s
WHERE (s.kind='purchase_invoice' AND EXISTS (
  SELECT 1 FROM purchase_invoices_purchaseinvoiceline l WHERE l.document_id=s.document_id AND l.inventory_item_id IS NOT NULL
)) OR (s.kind='sales_invoice' AND EXISTS (
  SELECT 1 FROM sales_invoices_salesinvoiceline l WHERE l.document_id=s.document_id AND l.inventory_item_id IS NOT NULL
));
CREATE FUNCTION exotic_unvalued_source_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Historical valuation baseline is immutable' USING ERRCODE='23514'; END;
$$;
CREATE TRIGGER unvalued_source_guard BEFORE INSERT OR UPDATE OR DELETE ON {LEGACY}
FOR EACH ROW EXECUTE FUNCTION exotic_unvalued_source_guard();
""", f"DROP TRIGGER unvalued_source_guard ON {LEGACY}; DROP FUNCTION exotic_unvalued_source_guard(); DELETE FROM {LEGACY};")

add("""
CREATE FUNCTION exotic_inventory_item_valuation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(OLD.business_id);
    IF (NEW.inventory_account_id,NEW.valuation_method) IS DISTINCT FROM (OLD.inventory_account_id,OLD.valuation_method) AND EXISTS (
        SELECT 1 FROM inventory_items_stockcostlayer WHERE inventory_item_id=OLD.id
    ) THEN RAISE EXCEPTION 'Inventory account with cost layers is immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER inventory_item_valuation_guard BEFORE UPDATE ON inventory_items_inventoryitem
FOR EACH ROW EXECUTE FUNCTION exotic_inventory_item_valuation_guard();
CREATE FUNCTION exotic_inventory_account_role_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.role IS DISTINCT FROM OLD.role AND EXISTS(
        SELECT 1 FROM inventory_items_stockcostlayer WHERE inventory_account_id=OLD.id
    ) THEN RAISE EXCEPTION 'Valued inventory account role is immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER inventory_account_role_guard BEFORE UPDATE ON ledger_account
FOR EACH ROW EXECUTE FUNCTION exotic_inventory_account_role_guard();

""", "DROP TRIGGER inventory_account_role_guard ON ledger_account; DROP FUNCTION exotic_inventory_account_role_guard(); DROP TRIGGER inventory_item_valuation_guard ON inventory_items_inventoryitem; DROP FUNCTION exotic_inventory_item_valuation_guard();")

add(f"""
CREATE TRIGGER stock_header_guard BEFORE INSERT OR UPDATE OR DELETE ON {WRITE_OFF}
FOR EACH ROW EXECUTE FUNCTION exotic_trade_header_guard('inventory');
CREATE TRIGGER stock_line_guard BEFORE INSERT OR UPDATE OR DELETE ON {WRITE_OFF}line
FOR EACH ROW EXECUTE FUNCTION exotic_trade_line_guard('{WRITE_OFF}');
CREATE UNIQUE INDEX stock_original_write_off_line ON {MOVE}(write_off_line_id,location_id)
WHERE reversal_of_id IS NULL AND write_off_line_id IS NOT NULL;
DROP TRIGGER stock_movement_guard ON {MOVE};
CREATE TRIGGER stock_movement_guard BEFORE INSERT ON {MOVE} FOR EACH ROW
WHEN (NEW.write_off_line_id IS NULL) EXECUTE FUNCTION exotic_stock_movement_guard();
CREATE TRIGGER stock_movement_mutation_guard BEFORE UPDATE OR DELETE ON {MOVE} FOR EACH ROW
EXECUTE FUNCTION exotic_stock_movement_guard();
CREATE FUNCTION exotic_write_off_stock_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE l {WRITE_OFF}line%ROWTYPE; d {WRITE_OFF}%ROWTYPE; original {MOVE}%ROWTYPE;
BEGIN
    PERFORM exotic_lock_business(NEW.business_id);
    IF NEW.effective_date > (now() AT TIME ZONE 'America/Bogota')::date OR
        NOT EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id
            AND status='open' AND NEW.effective_date BETWEEN start_date AND end_date)
        OR EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id
            AND status='closed' AND end_date>=NEW.effective_date) THEN
        RAISE EXCEPTION 'Write-off date requires an open period' USING ERRCODE='23514';
    END IF;
    SELECT * INTO l FROM {WRITE_OFF}line WHERE id=NEW.write_off_line_id AND business_id=NEW.business_id;
    SELECT * INTO d FROM {WRITE_OFF} WHERE id=l.document_id AND business_id=NEW.business_id;
    IF l.id IS NULL OR d.id IS NULL OR (l.inventory_item_id,d.location_id) IS DISTINCT FROM
       (NEW.inventory_item_id,NEW.location_id) THEN
        RAISE EXCEPTION 'Invalid physical write-off source' USING ERRCODE='23514';
    END IF;
    IF NEW.reversal_of_id IS NOT NULL THEN
        SELECT * INTO original FROM {MOVE} WHERE id=NEW.reversal_of_id;
        IF d.status<>'reversed' OR original.id IS NULL OR original.reversal_of_id IS NOT NULL OR
           NEW.effective_date<original.effective_date OR
           (NEW.business_id,NEW.inventory_item_id,NEW.location_id,NEW.write_off_line_id,NEW.quantity) IS DISTINCT FROM
           (original.business_id,original.inventory_item_id,original.location_id,original.write_off_line_id,-original.quantity) THEN
            RAISE EXCEPTION 'Invalid physical write-off reversal' USING ERRCODE='23514';
        END IF;
    ELSIF d.status<>'posted' OR NEW.effective_date<>d.document_date OR NEW.quantity<>-l.quantity OR
        NOT EXISTS(SELECT 1 FROM inventory_locations_inventorylocation WHERE id=NEW.location_id AND is_active) OR
        NOT EXISTS(SELECT 1 FROM {ITEM} WHERE id=l.inventory_item_id AND is_active) THEN
        RAISE EXCEPTION 'Invalid physical write-off' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER write_off_stock_guard BEFORE INSERT ON {MOVE} FOR EACH ROW
WHEN (NEW.write_off_line_id IS NOT NULL) EXECUTE FUNCTION exotic_write_off_stock_guard();
CREATE FUNCTION exotic_write_off_document_stock_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE doc_key uuid;
BEGIN
    IF TG_TABLE_NAME='{MOVE}' THEN
        IF NEW.write_off_line_id IS NULL THEN RETURN NULL; END IF;
        SELECT document_id INTO doc_key FROM {WRITE_OFF}line WHERE id=NEW.write_off_line_id;
    ELSE doc_key:=NEW.id; END IF;
    PERFORM exotic_stock_document_check('{WRITE_OFF}','write_off_line',doc_key,1);
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER write_off_document_stock_check AFTER INSERT OR UPDATE ON {WRITE_OFF}
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_write_off_document_stock_check();
CREATE CONSTRAINT TRIGGER write_off_movement_stock_check AFTER INSERT ON {MOVE}
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_write_off_document_stock_check();
""", f"""
DROP TRIGGER write_off_movement_stock_check ON {MOVE};
DROP TRIGGER write_off_document_stock_check ON {WRITE_OFF};
DROP FUNCTION exotic_write_off_document_stock_check();
DROP TRIGGER write_off_stock_guard ON {MOVE}; DROP FUNCTION exotic_write_off_stock_guard();
DROP TRIGGER stock_movement_mutation_guard ON {MOVE}; DROP TRIGGER stock_movement_guard ON {MOVE};
CREATE TRIGGER stock_movement_guard BEFORE INSERT OR UPDATE OR DELETE ON {MOVE} FOR EACH ROW EXECUTE FUNCTION exotic_stock_movement_guard();
DROP INDEX stock_original_write_off_line;
DROP TRIGGER stock_line_guard ON {WRITE_OFF}line; DROP TRIGGER stock_header_guard ON {WRITE_OFF};
""")

add("""
CREATE FUNCTION exotic_inventory_legacy_blocked(item_key uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
SELECT EXISTS (
    SELECT 1 FROM purchase_invoices_purchaseinvoiceline l
    JOIN purchase_invoices_purchaseinvoice d ON d.id=l.document_id
    JOIN inventory_items_unvaluedinventorysource u ON u.source_id=d.source_id
    WHERE l.inventory_item_id=item_key
    UNION ALL
    SELECT 1 FROM sales_invoices_salesinvoiceline l
    JOIN sales_invoices_salesinvoice d ON d.id=l.document_id
    JOIN inventory_items_unvaluedinventorysource u ON u.source_id=d.source_id
    WHERE l.inventory_item_id=item_key
);
$$;
CREATE FUNCTION exotic_stock_cost_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last_layer inventory_items_stockcostlayer%ROWTYPE; original inventory_items_stockcostlayer%ROWTYPE;
        item inventory_items_inventoryitem%ROWTYPE; l record; d record; p ledger_posting%ROWTYPE; s ledger_accountingsource%ROWTYPE;
        header text; line_key uuid; previous_qty numeric; previous_value numeric; precision_value integer;
        expected_value numeric; expected_account uuid; expected_posting uuid; reversal_day date; scale numeric;
BEGIN
    IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Cost layers are immutable' USING ERRCODE='23514'; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    SELECT * INTO item FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id AND business_id=NEW.business_id;
    IF item.id IS NULL OR item.valuation_method<>'weighted_average_cost' OR exotic_inventory_legacy_blocked(item.id) OR item.inventory_account_id IS DISTINCT FROM NEW.inventory_account_id THEN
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
        expected_value:=CASE WHEN l.quantity=previous_qty THEN previous_value
            ELSE div(2*previous_value*l.quantity*scale+previous_qty,2*previous_qty)/scale END;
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
            ) THEN RAISE EXCEPTION 'Outgoing valuation must use owned weighted average and valid expense account' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER stock_cost_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_items_stockcostlayer FOR EACH ROW
EXECUTE FUNCTION exotic_stock_cost_guard();
""", """DROP TRIGGER stock_cost_guard ON inventory_items_stockcostlayer; DROP FUNCTION exotic_stock_cost_guard();
DROP FUNCTION exotic_inventory_legacy_blocked(uuid);""")

add("""
CREATE FUNCTION exotic_inventory_account_check(scope uuid, account_key uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        WITH ledger AS (
            SELECT p.effective_date,sum(l.debit_base-l.credit_base) AS amount
            FROM ledger_postingline l JOIN ledger_posting p ON p.id=l.posting_id
            WHERE l.business_id=scope AND l.account_id=account_key AND p.is_finalized GROUP BY p.effective_date
        ), owned AS (
            SELECT effective_date,sum(value_base) AS amount FROM inventory_items_stockcostlayer
            WHERE business_id=scope AND inventory_account_id=account_key GROUP BY effective_date
        ) SELECT 1 FROM ledger FULL JOIN owned USING(effective_date)
          WHERE coalesce(ledger.amount,0)<>coalesce(owned.amount,0)
    ) THEN RAISE EXCEPTION 'Inventory account does not reconcile with daily valued ownership' USING ERRCODE='23514'; END IF;
END;
$$;
CREATE FUNCTION exotic_cost_posting_check(source_key uuid, document_key uuid, header text, field text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; p ledger_posting%ROWTYPE; r ledger_posting%ROWTYPE;
        d record; bad boolean; expected_count integer; actual_count integer; expected_division uuid;
BEGIN
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2',header) INTO d USING document_key,s.business_id;
    SELECT * INTO p FROM ledger_posting WHERE source_id=source_key AND reversal_of_id IS NULL AND is_finalized;
    SELECT * INTO r FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized;
    IF s.id IS NULL OR p.id IS NULL OR d.id IS NULL OR s.document_id<>d.id OR p.effective_date<>d.document_date OR
       d.status NOT IN ('posted','reversed') OR (d.status='reversed')<>(r.id IS NOT NULL) THEN
        RAISE EXCEPTION 'Valuation accounting source is incomplete' USING ERRCODE='23514';
    END IF;
    IF header='sales_invoices_salesinvoice' THEN expected_division:=d.division_id; END IF;
    EXECUTE format(
      'WITH layers AS (SELECT v.* FROM inventory_items_stockcostlayer v JOIN %I l ON l.id=v.%I
                         WHERE l.document_id=$1 AND v.reversal_of_id IS NULL AND v.value_base<0),
       expected AS (
           SELECT expense_account_id account_id,-value_base debit,0::numeric credit FROM layers
           UNION ALL SELECT inventory_account_id,0,-value_base FROM layers
       ), e AS (SELECT account_id,sum(debit) debit,sum(credit) credit FROM expected GROUP BY account_id),
       a AS (SELECT account_id,sum(debit_base) debit,sum(credit_base) credit FROM ledger_postingline WHERE posting_id=$2 GROUP BY account_id)
       SELECT EXISTS(SELECT 1 FROM e FULL JOIN a USING(account_id) WHERE (e.debit,e.credit) IS DISTINCT FROM (a.debit,a.credit))
       OR EXISTS(SELECT 1 FROM layers v WHERE v.posting_id IS DISTINCT FROM $2 OR NOT EXISTS(
           SELECT 1 FROM ledger_postingline l WHERE l.posting_id=$2 AND l.source_line_id=v.id
             AND l.account_id=v.expense_account_id AND l.debit_base=-v.value_base))
       OR EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=$2 AND (currency_id<>$3 OR exchange_rate<>1 OR division_id IS DISTINCT FROM $4)),
       (SELECT count(*)*2 FROM layers), (SELECT count(*) FROM ledger_postingline WHERE posting_id=$2)',
       header||'line',field||'_id') INTO bad,expected_count,actual_count USING d.id,p.id,p.base_currency_id,expected_division;
    IF bad OR expected_count<>actual_count OR expected_count<2 THEN
        RAISE EXCEPTION 'Valuation posting does not equal the recorded cost layers' USING ERRCODE='23514';
    END IF;
END;
$$;
CREATE FUNCTION exotic_valuation_document_check(header text, field text, doc_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE d record; n bigint; originals bigint; reversals bigint; total numeric; source_key uuid; invalid boolean;
BEGIN
    EXECUTE format('SELECT * FROM %I WHERE id=$1',header) INTO d USING doc_key;
    IF d.id IS NULL THEN RETURN; END IF;
    IF header<>'inventory_write_offs_inventorywriteoff' AND EXISTS(
        SELECT 1 FROM inventory_items_unvaluedinventorysource WHERE source_id=d.source_id
    ) THEN RETURN; END IF;
    EXECUTE format('SELECT count(*) FROM %I WHERE document_id=$1 AND inventory_item_id IS NOT NULL',header||'line') INTO n USING doc_key;
    EXECUTE format('SELECT count(*) FILTER(WHERE v.reversal_of_id IS NULL),
        count(*) FILTER(WHERE v.reversal_of_id IS NOT NULL),coalesce(sum(v.value_base) FILTER(WHERE v.reversal_of_id IS NULL),0)
        FROM inventory_items_stockcostlayer v JOIN %I l ON l.id=v.%I WHERE l.document_id=$1',
        header||'line',field||'_id') INTO originals,reversals,total USING doc_key;
    IF (d.status='draft' AND (originals<>0 OR reversals<>0)) OR
       (d.status IN ('posted','reversed') AND originals<>n) OR
       (d.status='posted' AND reversals<>0) OR (d.status='reversed' AND reversals<>originals) THEN
        RAISE EXCEPTION 'Valuation layers do not cover the finalized document' USING ERRCODE='23514';
    END IF;
    IF header='purchase_invoices_purchaseinvoice' THEN RETURN; END IF;
    IF header='sales_invoices_salesinvoice' THEN
        SELECT id INTO source_key FROM ledger_accountingsource WHERE business_id=d.business_id AND kind='inventory_cost' AND document_id=d.id;
    ELSE
        source_key:=d.source_id;
        IF d.total_base<>-total THEN RAISE EXCEPTION 'Write-off amount differs from cost layers' USING ERRCODE='23514'; END IF;
    END IF;
    IF (total<0)<>(source_key IS NOT NULL) THEN
        RAISE EXCEPTION 'Valued outgoing stock requires its accounting source' USING ERRCODE='23514';
    END IF;
    IF source_key IS NOT NULL THEN
        PERFORM exotic_cost_posting_check(source_key,doc_key,header,field);
    END IF;
    IF header='inventory_write_offs_inventorywriteoff' AND d.status='reversed' THEN
        SELECT EXISTS (
            SELECT 1 FROM inventory_items_stockcostlayer v JOIN inventory_write_offs_inventorywriteoffline l ON l.id=v.write_off_line_id
            WHERE l.document_id=d.id AND NOT EXISTS(
                SELECT 1 FROM inventory_items_stockmovement m WHERE m.write_off_line_id=l.id
                AND (m.reversal_of_id IS NULL)=(v.reversal_of_id IS NULL) AND m.effective_date=v.effective_date)
        ) INTO invalid;
        IF invalid THEN RAISE EXCEPTION 'Physical and valued write-off dates disagree' USING ERRCODE='23514'; END IF;
    END IF;
END;
$$;
ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_prevaluation_source_consistency;
CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; account uuid;
BEGIN
    IF source_key IS NULL THEN RETURN; END IF;
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF s.kind NOT IN ('inventory_cost','inventory_write_off') THEN
        PERFORM exotic_prevaluation_source_consistency(source_key);
    END IF;
    IF s.kind='purchase_invoice' THEN
        PERFORM exotic_valuation_document_check('purchase_invoices_purchaseinvoice','purchase_line',s.document_id);
    ELSIF s.kind IN ('sales_invoice','inventory_cost') THEN
        PERFORM exotic_valuation_document_check('sales_invoices_salesinvoice','sales_line',s.document_id);
        IF s.kind='inventory_cost' THEN
            PERFORM exotic_cost_posting_check(s.id,s.document_id,'sales_invoices_salesinvoice','sales_line');
        END IF;
    ELSIF s.kind='inventory_write_off' THEN
        PERFORM exotic_valuation_document_check('inventory_write_offs_inventorywriteoff','write_off_line',s.document_id);
        PERFORM exotic_cost_posting_check(s.id,s.document_id,'inventory_write_offs_inventorywriteoff','write_off_line');
    END IF;
    FOR account IN SELECT DISTINCT l.account_id FROM ledger_postingline l JOIN ledger_posting p ON p.id=l.posting_id
       WHERE p.source_id=s.id AND EXISTS(SELECT 1 FROM inventory_items_stockcostlayer v WHERE v.inventory_account_id=l.account_id)
    LOOP PERFORM exotic_inventory_account_check(s.business_id,account); END LOOP;
END;
$$;
CREATE FUNCTION exotic_cost_layer_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE doc_key uuid;
BEGIN
    IF NEW.purchase_line_id IS NOT NULL THEN
        SELECT document_id INTO doc_key FROM purchase_invoices_purchaseinvoiceline WHERE id=NEW.purchase_line_id;
        PERFORM exotic_valuation_document_check('purchase_invoices_purchaseinvoice','purchase_line',doc_key);
    ELSIF NEW.sales_line_id IS NOT NULL THEN
        SELECT document_id INTO doc_key FROM sales_invoices_salesinvoiceline WHERE id=NEW.sales_line_id;
        PERFORM exotic_valuation_document_check('sales_invoices_salesinvoice','sales_line',doc_key);
    ELSE
        SELECT document_id INTO doc_key FROM inventory_write_offs_inventorywriteoffline WHERE id=NEW.write_off_line_id;
        PERFORM exotic_valuation_document_check('inventory_write_offs_inventorywriteoff','write_off_line',doc_key);
    END IF;
    PERFORM exotic_inventory_account_check(NEW.business_id,NEW.inventory_account_id);
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER cost_layer_check AFTER INSERT ON inventory_items_stockcostlayer
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_cost_layer_check();
CREATE FUNCTION exotic_write_off_value_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM exotic_valuation_document_check('inventory_write_offs_inventorywriteoff','write_off_line',NEW.id); RETURN NULL; END;
$$;
CREATE CONSTRAINT TRIGGER write_off_value_check AFTER INSERT OR UPDATE ON inventory_write_offs_inventorywriteoff
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_write_off_value_check();
""", """
DROP TRIGGER write_off_value_check ON inventory_write_offs_inventorywriteoff;
DROP FUNCTION exotic_write_off_value_check();
DROP TRIGGER cost_layer_check ON inventory_items_stockcostlayer;
DROP FUNCTION exotic_cost_layer_check();
DROP FUNCTION exotic_source_consistency(uuid);
ALTER FUNCTION exotic_prevaluation_source_consistency(uuid) RENAME TO exotic_source_consistency;
DROP FUNCTION exotic_valuation_document_check(text,text,uuid);
DROP FUNCTION exotic_cost_posting_check(uuid,uuid,text,text);
DROP FUNCTION exotic_inventory_account_check(uuid,uuid);
""")


class Migration(migrations.Migration):
    dependencies = [("inventory_items", "0010_stockmovement_write_off_line_and_more"),
                    ("legacy_import", "0003_migration_scope_guard")]
    operations = [migrations.RunSQL("\n".join(sql), "\n".join(reverse))]
