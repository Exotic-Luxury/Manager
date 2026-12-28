from django.db import migrations

# Commercial quotes and sales orders use the same immutable-header, line and tax
# guards as purchase orders. Keep these checks in PostgreSQL for non-API writers.
DOCUMENTS = {
    "sales_orders_salesorder": "customers_customer",
    "sales_quotes_salesquote": "customers_customer",
    "purchase_quotes_purchasequote": "suppliers_supplier",
}
LINKS = {
    "sales_orders_salesorder": {"quote": "sales_quotes_salesquote"},
    "purchase_orders_purchaseorder": {"quote": "purchase_quotes_purchasequote"},
    "sales_invoices_salesinvoice": {
        "quote": "sales_quotes_salesquote", "sales_order": "sales_orders_salesorder",
    },
    "purchase_invoices_purchaseinvoice": {"quote": "purchase_quotes_purchasequote"},
    "sales_invoices_salesinvoiceline": {"sales_order_line": "sales_orders_salesorderline"},
}
sql = []
reverse = []


def scope(table, field, target):
    name = f"p1_scope_{field}"
    sql.append(f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY (business_id,{field}_id) REFERENCES {target}(business_id,id);")
    reverse.insert(0, f"ALTER TABLE {table} DROP CONSTRAINT {name};")


for table, party in DOCUMENTS.items():
    line = table + "line"
    for field, target in {
        "party": party, "currency": "currencies_businesscurrency",
        "division": "divisions_division", "withholding_account": "ledger_account",
    }.items():
        scope(table, field, target)
    for field, target in {
        "document": table, "account": "ledger_account", "inventory_item": "inventory_items_inventoryitem",
        "non_inventory_item": "non_inventory_items_noninventoryitem", "tax_code": "taxes_taxcode",
        "tax_rate": "taxes_taxrate",
    }.items():
        scope(line, field, target)
    for current, fields in (
        (table, ("subtotal", "tax_total", "total", "withholding_percent", "withholding_amount", "withholding_total")),
        (line, ("quantity", "unit_price", "discount_percent", "discount_amount", "subtotal", "tax_total", "total")),
    ):
        sql.append(f"ALTER TABLE {current} ADD CONSTRAINT p1_finite CHECK (" +
                   " AND ".join(f"{f}<>'NaN'::numeric" for f in fields) + ");")
        reverse.insert(0, f"ALTER TABLE {current} DROP CONSTRAINT p1_finite;")
        if current != "sales_orders_salesorder":  # Existing migration already protects the old header.
            sql.append(f"CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {current} "
                       "FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();")
            reverse.insert(0, f"DROP TRIGGER exotic_migration_guard ON {current};")
    sql.append(f"CREATE TRIGGER trade_header_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
               "FOR EACH ROW EXECUTE FUNCTION exotic_trade_header_guard('order');")
    sql.append(f"CREATE TRIGGER trade_line_guard BEFORE INSERT OR UPDATE OR DELETE ON {line} "
               f"FOR EACH ROW EXECUTE FUNCTION exotic_trade_line_guard('{table}');")
    reverse.insert(0, f"DROP TRIGGER trade_header_guard ON {table};")
    reverse.insert(0, f"DROP TRIGGER trade_line_guard ON {line};")
for table, fields in LINKS.items():
    for field, target in fields.items():
        scope(table, field, target)

sql.append("""
CREATE FUNCTION exotic_p1_commercial_check(header_table text, doc_key uuid)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE d record; totals record;
BEGIN
    EXECUTE format('SELECT * FROM %I WHERE id=$1',header_table) INTO d USING doc_key;
    IF d.id IS NULL OR d.status<>'issued' THEN RETURN; END IF;
    EXECUTE format('SELECT count(*) n,coalesce(sum(subtotal),0) subtotal,coalesce(sum(tax_total),0) tax,
                   coalesce(sum(total),0) total FROM %I WHERE document_id=$1',header_table||'line')
        INTO totals USING doc_key;
    IF d.party_id IS NULL OR d.currency_id IS NULL OR d.document_date IS NULL OR length(d.reference)=0
       OR totals.n<1 OR (d.subtotal,d.tax_total) IS DISTINCT FROM (totals.subtotal,totals.tax)
       OR (d.expected_date IS NOT NULL AND d.expected_date<d.document_date) THEN
        RAISE EXCEPTION 'Issued commercial document has inconsistent totals' USING ERRCODE='23514';
    END IF;
    PERFORM exotic_commercial_tax_check(header_table||'line',d.id,d.currency_id,d.document_date,d.amount_includes_tax);
    PERFORM exotic_withholding_check(d.currency_id,totals.total,d.withholding_percent,d.withholding_amount,d.withholding_total,d.total);
END;
$$;

CREATE FUNCTION exotic_p1_sales_order_check(order_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE o sales_orders_salesorder%ROWTYPE;
BEGIN
    IF order_key IS NULL THEN RETURN; END IF;
    SELECT * INTO o FROM sales_orders_salesorder WHERE id=order_key;
    IF NOT FOUND THEN RETURN; END IF;
    PERFORM exotic_p1_commercial_check('sales_orders_salesorder',o.id);
    IF EXISTS (
        SELECT 1 FROM sales_invoices_salesinvoice i WHERE i.sales_order_id=o.id AND i.status='posted'
        AND (o.status<>'issued' OR i.party_id IS DISTINCT FROM o.party_id OR i.currency_id IS DISTINCT FROM o.currency_id
          OR i.document_date<o.document_date)
    ) OR EXISTS (
        SELECT 1 FROM sales_orders_salesorderline ol
        JOIN sales_invoices_salesinvoiceline il ON il.sales_order_line_id=ol.id
        JOIN sales_invoices_salesinvoice i ON i.id=il.document_id AND i.status='posted'
        WHERE ol.document_id=o.id GROUP BY ol.id,ol.quantity HAVING sum(il.quantity)>ol.quantity
    ) THEN RAISE EXCEPTION 'Sales order has incompatible or excessive invoicing' USING ERRCODE='23514'; END IF;
    IF EXISTS (
        WITH moves AS (
          SELECT ol.id line_id,i.document_date AS effective_day,il.quantity qty FROM sales_orders_salesorderline ol
            JOIN sales_invoices_salesinvoiceline il ON il.sales_order_line_id=ol.id
            JOIN sales_invoices_salesinvoice i ON i.id=il.document_id
            WHERE ol.document_id=o.id AND i.status IN ('posted','reversed')
          UNION ALL SELECT ol.id,p.effective_date,-il.quantity FROM sales_orders_salesorderline ol
            JOIN sales_invoices_salesinvoiceline il ON il.sales_order_line_id=ol.id
            JOIN sales_invoices_salesinvoice i ON i.id=il.document_id
            JOIN ledger_posting p ON p.source_id=i.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized
            WHERE ol.document_id=o.id AND i.status='reversed'
        ), daily AS(SELECT line_id,effective_day,sum(qty) qty FROM moves GROUP BY line_id,effective_day),
        balances AS(SELECT line_id,sum(qty) OVER(PARTITION BY line_id ORDER BY effective_day) billed FROM daily)
        SELECT 1 FROM balances b JOIN sales_orders_salesorderline l ON l.id=b.line_id
            WHERE b.billed<0 OR b.billed>l.quantity
    ) THEN RAISE EXCEPTION 'Historical sales order quantities would be exceeded' USING ERRCODE='23514'; END IF;
END;
$$;

CREATE FUNCTION exotic_p1_quote_check(side text, quote_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE q record; bad boolean; qt text:=side||'_quotes_'||side||'quote';
        ot text:=side||'_orders_'||side||'order'; it text:=side||'_invoices_'||side||'invoice';
BEGIN
    IF quote_key IS NULL THEN RETURN; END IF;
    EXECUTE format('SELECT * FROM %I WHERE id=$1',qt) INTO q USING quote_key;
    IF q.id IS NULL THEN RETURN; END IF;
    PERFORM exotic_p1_commercial_check(qt,q.id);
    EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I d WHERE d.quote_id=$1 AND d.status=''issued''
      AND ($2<>''issued'' OR d.party_id IS DISTINCT FROM $3 OR d.currency_id IS DISTINCT FROM $4
      OR d.document_date<$5 OR ($6 IS NOT NULL AND d.document_date>$6))) OR
      EXISTS(SELECT 1 FROM %I d WHERE d.quote_id=$1 AND d.status=''posted''
      AND ($2<>''issued'' OR d.party_id IS DISTINCT FROM $3 OR d.currency_id IS DISTINCT FROM $4
      OR d.document_date<$5 OR ($6 IS NOT NULL AND d.document_date>$6)))',ot,it)
      INTO bad USING q.id,q.status,q.party_id,q.currency_id,q.document_date,q.expected_date;
    IF bad THEN RAISE EXCEPTION 'Quote incompatible with linked document' USING ERRCODE='23514'; END IF;
END;
$$;

CREATE FUNCTION exotic_p1_commercial_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d record; q record; field text; order_key uuid;
BEGIN
    EXECUTE format('SELECT * FROM %I WHERE id=$1',TG_TABLE_NAME) INTO d USING NEW.id;
    IF d.id IS NULL THEN RETURN NULL; END IF;
    IF TG_ARGV[0]='quote' THEN
        PERFORM exotic_p1_quote_check(TG_ARGV[1],d.id);
    ELSE
        PERFORM exotic_p1_quote_check(TG_ARGV[1],d.quote_id);
        IF TG_TABLE_NAME='sales_orders_salesorder' THEN
            PERFORM exotic_p1_sales_order_check(d.id);
        ELSIF TG_TABLE_NAME='sales_invoices_salesinvoice' THEN
            IF d.status IN ('posted','reversed') AND EXISTS (
                SELECT 1 FROM sales_invoices_salesinvoiceline il
                LEFT JOIN sales_orders_salesorderline ol ON ol.id=il.sales_order_line_id
                WHERE il.document_id=d.id AND (
                  (d.sales_order_id IS NULL AND il.sales_order_line_id IS NOT NULL) OR
                  (d.sales_order_id IS NOT NULL AND
                    (ol.document_id IS DISTINCT FROM d.sales_order_id OR
                     (il.inventory_item_id,il.non_inventory_item_id) IS DISTINCT FROM
                     (ol.inventory_item_id,ol.non_inventory_item_id)))
                )
            ) THEN RAISE EXCEPTION 'Sales invoice lines incompatible with order' USING ERRCODE='23514'; END IF;
            PERFORM exotic_p1_sales_order_check(d.sales_order_id);
        END IF;
        IF TG_ARGV[0]='invoice' AND d.status='posted' AND d.quote_id IS NOT NULL THEN
            field:=TG_ARGV[1]||'_order_id';
            EXECUTE format('SELECT %I FROM %I WHERE id=$1',field,TG_TABLE_NAME) INTO order_key USING d.id;
            IF order_key IS NOT NULL THEN
                EXECUTE format('SELECT quote_id FROM %I WHERE id=$1',TG_ARGV[1]||'_orders_'||TG_ARGV[1]||'order')
                    INTO q USING order_key;
                IF q.quote_id IS NOT NULL AND q.quote_id<>d.quote_id THEN
                    RAISE EXCEPTION 'Invoice quote differs from linked order' USING ERRCODE='23514';
                END IF;
            END IF;
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
""")
for side in ("sales", "purchase"):
    for kind in ("quote", "order", "invoice"):
        table = f"{side}_{kind}s_{side}{kind}"
        sql.append(f"CREATE CONSTRAINT TRIGGER p1_document_check AFTER INSERT OR UPDATE ON {table} "
                   f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_p1_commercial_trigger('{kind}','{side}');")
        reverse.insert(0, f"DROP TRIGGER p1_document_check ON {table};")
reverse += [
    "DROP FUNCTION exotic_p1_commercial_trigger();",
    "DROP FUNCTION exotic_p1_quote_check(text,uuid);",
    "DROP FUNCTION exotic_p1_sales_order_check(uuid);",
    "DROP FUNCTION exotic_p1_commercial_check(text,uuid);",
]


class Migration(migrations.Migration):
    dependencies = [
        ("sales_orders", "0003_salesorder_quote_salesorder_status_and_more"),
        ("sales_invoices", "0005_salesinvoice_quote_salesinvoice_sales_order_and_more"),
        ("purchase_orders", "0005_purchaseorder_quote"),
        ("purchase_invoices", "0006_purchaseinvoice_quote"),
        ("legacy_import", "0003_migration_scope_guard"),
        ("ledger", "0006_alter_documentsequence_kind"),
    ]
    operations = [migrations.RunSQL("\n".join(sql), "\n".join(reverse))]
