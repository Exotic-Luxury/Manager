from django.db import migrations

MOVEMENTS = "inventory_items_stockmovement"
LOCATION = "inventory_locations_inventorylocation"
ITEM = "inventory_items_inventoryitem"
DOCUMENTS = {
    "receipt_line": ("goods_receipts_goodsreceipt", "purchase_orders_purchaseorder", "suppliers_supplier", 1),
    "delivery_line": ("delivery_notes_deliverynote", "sales_orders_salesorder", "customers_customer", -1),
    "transfer_line": ("inventory_transfers_inventorytransfer", None, None, -1),
}
sql = []
reverse = []


def add(statement, rollback):
    sql.append(statement)
    reverse.insert(0, rollback)


def scope(table, field, target):
    add(f"ALTER TABLE {table} ADD CONSTRAINT stock_scope_{field} FOREIGN KEY (business_id,{field}_id) "
        f"REFERENCES {target}(business_id,id);",
        f"ALTER TABLE {table} DROP CONSTRAINT stock_scope_{field};")


def guard(table, name, function, args="", timing="BEFORE INSERT OR UPDATE OR DELETE"):
    add(f"CREATE TRIGGER {name} {timing} ON {table} FOR EACH ROW EXECUTE FUNCTION {function}({args});",
        f"DROP TRIGGER {name} ON {table};")


def deferred(table, name, function, args, events="INSERT OR UPDATE"):
    add(f"CREATE CONSTRAINT TRIGGER {name} AFTER {events} ON {table} DEFERRABLE INITIALLY DEFERRED "
        f"FOR EACH ROW EXECUTE FUNCTION {function}({args});", f"DROP TRIGGER {name} ON {table};")


scope(MOVEMENTS, "inventory_item", ITEM)
scope(MOVEMENTS, "location", LOCATION)
scope(MOVEMENTS, "reversal_of", MOVEMENTS)
for table in (LOCATION, MOVEMENTS):
    guard(table, "stock_migration_guard", "exotic_migration_scope_guard")
for source, (header, order, party, sign) in DOCUMENTS.items():
    line = header + "line"
    scope(MOVEMENTS, source, line)
    scope(header, "location", LOCATION)
    scope(line, "document", header)
    scope(line, "inventory_item", ITEM)
    if order:
        scope(header, "party", party)
        scope(header, "order", order)
        scope(line, "order_line", order + "line")
    else:
        scope(header, "destination", LOCATION)
    for table in (header, line):
        guard(table, "stock_migration_guard", "exotic_migration_scope_guard")
    guard(header, "stock_header_guard", "exotic_trade_header_guard", "'inventory'")
    guard(line, "stock_line_guard", "exotic_trade_line_guard", f"'{header}'")
    add(f"ALTER TABLE {line} ADD CONSTRAINT stock_finite CHECK (quantity <> 'NaN'::numeric);",
        f"ALTER TABLE {line} DROP CONSTRAINT stock_finite;")
    add(f"CREATE UNIQUE INDEX stock_original_{source} ON {MOVEMENTS}({source}_id,location_id) "
        f"WHERE reversal_of_id IS NULL AND {source}_id IS NOT NULL;",
        f"DROP INDEX stock_original_{source};")
add(f"ALTER TABLE {MOVEMENTS} ADD CONSTRAINT stock_finite CHECK (quantity <> 'NaN'::numeric);",
    f"ALTER TABLE {MOVEMENTS} DROP CONSTRAINT stock_finite;")

add("""
CREATE FUNCTION exotic_stock_movement_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE original inventory_items_stockmovement%ROWTYPE; l record; d record; source_key uuid;
        header text; expected_qty numeric; expected_location uuid;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Stock movements are immutable' USING ERRCODE='23514';
    END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    IF NEW.effective_date > (now() AT TIME ZONE 'America/Bogota')::date OR
       NOT EXISTS (SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id
        AND status='open' AND start_date<=NEW.effective_date AND end_date>=NEW.effective_date)
        OR EXISTS (SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id
        AND status='closed' AND end_date>=NEW.effective_date) THEN
        RAISE EXCEPTION 'Stock date requires an open period' USING ERRCODE='23514';
    END IF;
    IF NEW.receipt_line_id IS NOT NULL THEN
        header:='goods_receipts_goodsreceipt'; source_key:=NEW.receipt_line_id;
    ELSIF NEW.delivery_line_id IS NOT NULL THEN
        header:='delivery_notes_deliverynote'; source_key:=NEW.delivery_line_id;
    ELSE
        header:='inventory_transfers_inventorytransfer'; source_key:=NEW.transfer_line_id;
    END IF;
    EXECUTE format('SELECT * FROM %I WHERE id=$1',header||'line') INTO l USING source_key;
    EXECUTE format('SELECT * FROM %I WHERE id=$1',header) INTO d USING l.document_id;
    IF l.id IS NULL OR d.id IS NULL OR l.inventory_item_id<>NEW.inventory_item_id
        OR l.business_id<>NEW.business_id OR d.business_id<>NEW.business_id THEN
        RAISE EXCEPTION 'Invalid stock source' USING ERRCODE='23514';
    END IF;
    IF NEW.reversal_of_id IS NOT NULL THEN
        SELECT * INTO original FROM inventory_items_stockmovement WHERE id=NEW.reversal_of_id;
        IF d.status<>'reversed' OR original.id IS NULL OR original.reversal_of_id IS NOT NULL
           OR NEW.effective_date<original.effective_date OR
           (NEW.business_id,NEW.inventory_item_id,NEW.location_id,NEW.quantity,NEW.receipt_line_id,
            NEW.delivery_line_id,NEW.transfer_line_id) IS DISTINCT FROM
           (original.business_id,original.inventory_item_id,original.location_id,-original.quantity,
            original.receipt_line_id,original.delivery_line_id,original.transfer_line_id) THEN
            RAISE EXCEPTION 'Invalid stock reversal' USING ERRCODE='23514';
        END IF;
    ELSE
        expected_location:=d.location_id;
        expected_qty:=CASE WHEN NEW.receipt_line_id IS NOT NULL THEN l.quantity ELSE -l.quantity END;
        IF NEW.transfer_line_id IS NOT NULL THEN
            IF NEW.location_id=d.destination_id THEN
                expected_location:=d.destination_id; expected_qty:=l.quantity;
            END IF;
        END IF;
        IF d.status<>'posted' OR NEW.effective_date<>d.document_date OR
          (NEW.location_id,NEW.quantity) IS DISTINCT FROM (expected_location,expected_qty)
          OR NOT EXISTS (SELECT 1 FROM inventory_locations_inventorylocation WHERE id=NEW.location_id AND is_active)
          OR NOT EXISTS (SELECT 1 FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id AND is_active) THEN
            RAISE EXCEPTION 'Stock movement does not match its confirmed document' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
""", "DROP FUNCTION exotic_stock_movement_guard();")
guard(MOVEMENTS, "stock_movement_guard", "exotic_stock_movement_guard")

add("""
CREATE FUNCTION exotic_stock_balance_check(scope uuid, location_key uuid, item_key uuid)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        WITH daily AS (
            SELECT effective_date,sum(quantity) qty FROM inventory_items_stockmovement
            WHERE business_id=scope AND location_id=location_key AND inventory_item_id=item_key GROUP BY effective_date
        ), balances AS (
            SELECT sum(qty) OVER (ORDER BY effective_date) balance FROM daily
        ) SELECT 1 FROM balances WHERE balance<0
    ) THEN RAISE EXCEPTION 'Insufficient physical stock' USING ERRCODE='23514'; END IF;
END;
$$;
CREATE FUNCTION exotic_stock_document_check(header text, source text, doc_key uuid, multiplier integer)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE d record; n bigint; originals bigint; reversals bigint; reversal_days bigint;
BEGIN
    EXECUTE format('SELECT * FROM %I WHERE id=$1',header) INTO d USING doc_key;
    IF d.id IS NULL THEN RETURN; END IF;
    EXECUTE format('SELECT count(*) FROM %I WHERE document_id=$1',header||'line') INTO n USING doc_key;
    EXECUTE format('SELECT count(*) FILTER (WHERE m.reversal_of_id IS NULL),
        count(*) FILTER (WHERE m.reversal_of_id IS NOT NULL),
        count(DISTINCT m.effective_date) FILTER (WHERE m.reversal_of_id IS NOT NULL)
        FROM inventory_items_stockmovement m JOIN %I l ON m.%I=l.id WHERE l.document_id=$1',
        header||'line',source||'_id') INTO originals,reversals,reversal_days USING doc_key;
    IF (d.status='draft' AND (originals<>0 OR reversals<>0)) OR
       (d.status IN ('posted','reversed') AND (n=0 OR length(btrim(d.reference))=0 OR originals<>n*multiplier)) OR
       (d.status='posted' AND reversals<>0) OR
       (d.status='reversed' AND (reversals<>originals OR reversal_days<>1)) THEN
        RAISE EXCEPTION 'Incomplete stock document or reversal' USING ERRCODE='23514';
    END IF;
END;
$$;
CREATE FUNCTION exotic_stock_document_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_stock_document_check(TG_TABLE_NAME,TG_ARGV[0],NEW.id,TG_ARGV[1]::integer);
    RETURN NULL;
END;
$$;
CREATE FUNCTION exotic_stock_balance_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_stock_balance_check(NEW.business_id,NEW.location_id,NEW.inventory_item_id);
    RETURN NULL;
END;
$$;
""", """DROP FUNCTION exotic_stock_balance_trigger(); DROP FUNCTION exotic_stock_document_trigger();
DROP FUNCTION exotic_stock_document_check(text,text,uuid,integer); DROP FUNCTION exotic_stock_balance_check(uuid,uuid,uuid);""")
deferred(MOVEMENTS, "stock_balance_check", "exotic_stock_balance_trigger", "", "INSERT")

for source, (header, order, party, sign) in DOCUMENTS.items():
    multiplier = 1 if order else 2
    deferred(header, "stock_document_check", "exotic_stock_document_trigger", f"'{source}','{multiplier}'")
    # Check both header status changes and movement inserts, including direct SQL.
    add(f"""
CREATE FUNCTION exotic_{source}_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE doc_key uuid;
BEGIN
    IF TG_TABLE_NAME='{MOVEMENTS}' THEN
        IF NEW.{source}_id IS NULL THEN RETURN NULL; END IF;
        SELECT document_id INTO doc_key FROM {header}line WHERE id=NEW.{source}_id;
    ELSE
        doc_key:=NEW.id;
    END IF;
    PERFORM exotic_stock_document_check('{header}','{source}',doc_key,{multiplier});
    RETURN NULL;
END;
$$;
""", f"DROP FUNCTION exotic_{source}_check();")
    deferred(MOVEMENTS, f"stock_{source}_check", f"exotic_{source}_check", "", "INSERT")
    if not order:
        continue
    add(f"""
CREATE FUNCTION exotic_{source}_order_check(order_key uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF order_key IS NULL THEN RETURN; END IF;
    IF EXISTS (
        SELECT 1 FROM {header} d JOIN {order} o ON o.id=d.order_id
        WHERE o.id=order_key AND d.status IN ('posted','reversed') AND
        ((d.status='posted' AND o.status<>'issued') OR (d.status='reversed' AND o.status NOT IN ('issued','cancelled'))
          OR o.party_id IS DISTINCT FROM d.party_id OR d.document_date<o.document_date)
    ) OR EXISTS (
        SELECT 1 FROM {header} d JOIN {header}line l ON l.document_id=d.id
        LEFT JOIN {order}line ol ON ol.id=l.order_line_id
        WHERE d.order_id=order_key AND d.status IN ('posted','reversed')
          AND (ol.id IS NULL OR ol.document_id<>d.order_id OR ol.inventory_item_id IS DISTINCT FROM l.inventory_item_id)
    ) OR EXISTS (
        WITH daily AS (
            SELECT ol.id,m.effective_date,sum(m.quantity*{sign}) qty FROM {order}line ol
            JOIN {header}line l ON l.order_line_id=ol.id
            JOIN {MOVEMENTS} m ON m.{source}_id=l.id
            WHERE ol.document_id=order_key GROUP BY ol.id,m.effective_date
        ), balances AS (
            SELECT id,sum(qty) OVER (PARTITION BY id ORDER BY effective_date) fulfilled FROM daily
        ) SELECT 1 FROM balances b JOIN {order}line ol ON ol.id=b.id WHERE b.fulfilled<0 OR b.fulfilled>ol.quantity
    ) THEN RAISE EXCEPTION 'Stock fulfillment exceeds or conflicts with the order' USING ERRCODE='23514'; END IF;
END;
$$;
CREATE FUNCTION exotic_{source}_order_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d record; doc_key uuid;
BEGIN
    IF TG_TABLE_NAME='{order}' THEN
        PERFORM exotic_{source}_order_check(NEW.id);
        RETURN NULL;
    ELSIF TG_TABLE_NAME='{MOVEMENTS}' THEN
        IF NEW.{source}_id IS NULL THEN RETURN NULL; END IF;
        SELECT document_id INTO doc_key FROM {header}line WHERE id=NEW.{source}_id;
    ELSE
        doc_key:=NEW.id;
    END IF;
    SELECT * INTO d FROM {header} WHERE id=doc_key;
    IF d.status IN ('posted','reversed') AND d.order_id IS NULL AND EXISTS (
        SELECT 1 FROM {header}line WHERE document_id=d.id AND order_line_id IS NOT NULL
    ) THEN RAISE EXCEPTION 'Stock order line requires an order' USING ERRCODE='23514'; END IF;
    PERFORM exotic_{source}_order_check(d.order_id);
    RETURN NULL;
END;
$$;
""", f"DROP FUNCTION exotic_{source}_order_trigger(); DROP FUNCTION exotic_{source}_order_check(uuid);")
    for table, events in ((header, "INSERT OR UPDATE"), (order, "UPDATE"), (MOVEMENTS, "INSERT")):
        deferred(table, f"stock_{source}_order_check", f"exotic_{source}_order_trigger", "", events)

add("""
CREATE FUNCTION exotic_stock_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (TG_OP='DELETE' OR (NEW.start_date,NEW.end_date) IS DISTINCT FROM (OLD.start_date,OLD.end_date))
       AND EXISTS (SELECT 1 FROM inventory_items_stockmovement WHERE business_id=OLD.business_id
           AND effective_date BETWEEN OLD.start_date AND OLD.end_date) THEN
        RAISE EXCEPTION 'Accounting period contains stock movements' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
""", "DROP FUNCTION exotic_stock_period_guard();")
guard("ledger_accountingperiod", "stock_period_guard", "exotic_stock_period_guard", timing="BEFORE UPDATE OR DELETE")


class Migration(migrations.Migration):
    dependencies = [
        ("inventory_items", "0007_stockmovement_transfer_line_and_more"),
        ("businesses", "0008_commercial_modules"),
        ("sales_orders", "0004_commercial_integrity"),
        ("delivery_notes", "0002_initial"),
    ]
    operations = [migrations.RunSQL("\n".join(sql), "\n".join(reverse))]
