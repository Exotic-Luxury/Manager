from django.db import migrations

DOCUMENTS = {
    "purchase_orders_purchaseorder": ("suppliers_supplier", "order"),
    "purchase_invoices_purchaseinvoice": ("suppliers_supplier", "invoice"),
    "sales_invoices_salesinvoice": ("customers_customer", "invoice"),
    "payments_payment": ("suppliers_supplier", "cash"),
    "receipts_receipt": ("customers_customer", "cash"),
}
TABLES = {
    table: {"party": party, "currency": "currencies_businesscurrency", "division": "divisions_division"}
    for table, (party, _) in DOCUMENTS.items()
}
NUMERICS = {table: ["total"] for table in DOCUMENTS}
for table, (_, kind) in DOCUMENTS.items():
    line = table + "line"
    TABLES[line] = {"document": table, "account": "ledger_account"}
    if kind in ("order", "invoice"):
        NUMERICS[table] += ["subtotal", "tax_total", "withholding_percent", "withholding_amount", "withholding_total"]
        TABLES[table]["withholding_account"] = "ledger_account"
        TABLES[line].update(inventory_item="inventory_items_inventoryitem", non_inventory_item="non_inventory_items_noninventoryitem",
                           tax_code="taxes_taxcode", tax_rate="taxes_taxrate")
        NUMERICS[line] = ["quantity", "unit_price", "discount_percent", "discount_amount", "subtotal", "tax_total", "total"]
    else:
        NUMERICS[line] = ["amount"]
    if kind != "order":
        TABLES[table].update(source="ledger_accountingsource", control_account="ledger_account")
        NUMERICS[table] += ["total_base", "exchange_rate"]
    if kind == "cash":
        TABLES[table].update(bank_account="bank_and_cash_accounts_bankaccount", advance_from=table, exchange_difference_account="ledger_account")
        NUMERICS[table] += ["advance_amount", "advance_base", "applied_base", "exchange_difference_base"]
        allocation = table + "allocation"
        TABLES[allocation] = {"document": table, "invoice": "purchase_invoices_purchaseinvoice" if table.startswith("payments") else "sales_invoices_salesinvoice"}
        NUMERICS[allocation] = ["amount", "invoice_amount", "base_amount"]
TABLES["purchase_invoices_purchaseinvoice"]["purchase_order"] = "purchase_orders_purchaseorder"
TABLES["purchase_invoices_purchaseinvoiceline"]["purchase_order_line"] = "purchase_orders_purchaseorderline"
TABLES["business_settings_businesssettings"] = {"exchange_difference_account": "ledger_account", "reverse_charge_account": "ledger_account"}

scope_sql = []
scope_reverse = []
for table, fields in TABLES.items():
    for field, target in fields.items():
        name = f"scope_{table}_{field}"
        scope_sql.append(f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY (business_id,{field}_id) REFERENCES {target}(business_id,id);")
        scope_reverse.insert(0, f"ALTER TABLE {table} DROP CONSTRAINT {name};")
for table, columns in NUMERICS.items():
    condition = " AND ".join(f"{column} <> 'NaN'::numeric" for column in columns)
    scope_sql.append(f"ALTER TABLE {table} ADD CONSTRAINT {table}_finite CHECK ({condition});")
    scope_reverse.insert(0, f"ALTER TABLE {table} DROP CONSTRAINT {table}_finite;")

GUARDS = """
CREATE FUNCTION exotic_trade_header_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE mode text:=TG_ARGV[0];
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='INSERT' THEN NEW.business_id ELSE OLD.business_id END);
    IF TG_OP='INSERT' THEN
        IF NEW.status<>'draft' THEN RAISE EXCEPTION 'Document must start as draft' USING ERRCODE='23514'; END IF;
        RETURN NEW;
    END IF;
    IF TG_OP='DELETE' THEN
        IF OLD.status<>'draft' THEN RAISE EXCEPTION 'Confirmed document cannot be deleted' USING ERRCODE='23514'; END IF;
        RETURN OLD;
    END IF;
    IF (NEW.id,NEW.business_id) IS DISTINCT FROM (OLD.id,OLD.business_id) THEN
        RAISE EXCEPTION 'Document identity is immutable' USING ERRCODE='23514';
    END IF;
    IF OLD.status='draft' THEN
        IF (mode='order' AND NEW.status NOT IN ('draft','issued','cancelled')) OR
           (mode<>'order' AND NEW.status NOT IN ('draft','posted')) THEN
            RAISE EXCEPTION 'Invalid document transition' USING ERRCODE='23514';
        END IF;
        IF NEW.status<>'draft' AND NEW.version<>OLD.version+1 THEN
            RAISE EXCEPTION 'Confirmation must increment document version' USING ERRCODE='23514';
        END IF;
    ELSE
        IF NEW.version<>OLD.version+1 OR
           (to_jsonb(NEW)-ARRAY['status','version','updated_at']) IS DISTINCT FROM
           (to_jsonb(OLD)-ARRAY['status','version','updated_at']) OR
           (NEW.status<>OLD.status AND NOT (OLD.status='posted' AND NEW.status='reversed')
             AND NOT (OLD.status='issued' AND NEW.status='cancelled')) THEN
            RAISE EXCEPTION 'Confirmed document is immutable' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION exotic_trade_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid; scope uuid; parent_status text;
BEGIN
    target:=CASE WHEN TG_OP='DELETE' THEN OLD.document_id ELSE NEW.document_id END;
    scope:=CASE WHEN TG_OP='DELETE' THEN OLD.business_id ELSE NEW.business_id END;
    PERFORM exotic_lock_business(scope);
    IF TG_OP='UPDATE' AND (NEW.id,NEW.business_id,NEW.document_id) IS DISTINCT FROM
       (OLD.id,OLD.business_id,OLD.document_id) THEN
        RAISE EXCEPTION 'Document line identity is immutable' USING ERRCODE='23514';
    END IF;
    EXECUTE format('SELECT status FROM %I WHERE id=$1 AND business_id=$2 FOR UPDATE', TG_ARGV[0])
        INTO parent_status USING target,scope;
    IF parent_status IS DISTINCT FROM 'draft' THEN
        RAISE EXCEPTION 'Confirmed document lines are immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION exotic_commercial_tax_check(line_table text, doc_key uuid, currency_key uuid, day date,
    include_tax boolean) RETURNS void LANGUAGE plpgsql AS $$
DECLARE l record; r taxes_taxrate%ROWTYPE; c taxes_taxcomponent%ROWTYPE; places integer; raw numeric; discounted numeric;
        denom numeric; positives numeric; component_amount numeric; tax_amount numeric; positive_amount numeric;
        taxable numeric; final_total numeric; detail jsonb; n integer; i integer;
BEGIN
    SELECT cc.decimal_places INTO places FROM currencies_businesscurrency bc
      JOIN currencies_currency cc ON cc.code=bc.currency_id WHERE bc.id=currency_key;
    FOR l IN EXECUTE format('SELECT * FROM %I WHERE document_id=$1',line_table) USING doc_key LOOP
        raw:=round(l.quantity*l.unit_price,places);
        discounted:=raw-CASE WHEN l.discount_percent<>0 THEN round(raw*l.discount_percent/100,places) ELSE l.discount_amount END;
        IF discounted<0 OR round(discounted,places)<>discounted THEN
            RAISE EXCEPTION 'Invalid commercial discount or precision' USING ERRCODE='23514';
        END IF;
        IF l.tax_code_id IS NULL THEN
            IF l.tax_rate_id IS NOT NULL OR l.tax_detail<>'{}'::jsonb OR
               (l.subtotal,l.tax_total,l.total) IS DISTINCT FROM (discounted,0::numeric,discounted) THEN
                RAISE EXCEPTION 'Commercial line without tax is inconsistent' USING ERRCODE='23514';
            END IF;
            CONTINUE;
        END IF;
        SELECT * INTO r FROM taxes_taxrate WHERE id=l.tax_rate_id AND tax_code_id=l.tax_code_id
          AND business_id=l.business_id AND is_finalized AND effective_date<=day;
        IF NOT FOUND THEN RAISE EXCEPTION 'Invalid tax tariff snapshot' USING ERRCODE='23514'; END IF;
        SELECT count(*),coalesce(sum(percentage) FILTER(WHERE percentage>0),0) INTO n,positives
          FROM taxes_taxcomponent WHERE rate_id=r.id;
        IF jsonb_array_length(l.tax_detail->'components') IS DISTINCT FROM n OR
           l.tax_detail->>'rate_id' IS DISTINCT FROM r.id::text OR
           (l.tax_detail->>'reverse_charge')::boolean IS DISTINCT FROM r.reverse_charge THEN
            RAISE EXCEPTION 'Invalid snapshot of tax components' USING ERRCODE='23514';
        END IF;
        denom:=CASE WHEN include_tax AND NOT r.reverse_charge THEN 100+positives ELSE 100 END;
        tax_amount:=0; positive_amount:=0; i:=0;
        FOR c IN SELECT * FROM taxes_taxcomponent WHERE rate_id=r.id ORDER BY position LOOP
            detail:=l.tax_detail->'components'->i;
            component_amount:=CASE WHEN r.mode='total' THEN discounted ELSE round(discounted*c.percentage/denom,places) END;
            IF detail->>'account_id' IS DISTINCT FROM c.account_id::text OR
              (detail->>'percentage')::numeric IS DISTINCT FROM c.percentage OR
              detail->>'name' IS DISTINCT FROM c.name OR (detail->>'amount')::numeric IS DISTINCT FROM component_amount THEN
                RAISE EXCEPTION 'Tax component amounts or account differ from published rate' USING ERRCODE='23514';
            END IF;
            tax_amount:=tax_amount+component_amount;
            positive_amount:=positive_amount+greatest(component_amount,0);
            i:=i+1;
        END LOOP;
        IF r.reverse_charge AND tax_amount<>0 AND line_table<>'purchase_orders_purchaseorderline' AND NOT EXISTS(
            SELECT 1 FROM ledger_account WHERE id=(l.tax_detail->>'reverse_charge_account_id')::uuid AND business_id=l.business_id AND role='tax'
        ) THEN RAISE EXCEPTION 'Reverse charge requires its historical tax account' USING ERRCODE='23514'; END IF;
        taxable:=CASE WHEN r.mode='total' THEN 0 WHEN include_tax AND NOT r.reverse_charge THEN discounted-positive_amount ELSE discounted END;
        final_total:=CASE WHEN r.reverse_charge THEN taxable ELSE taxable+tax_amount END;
        IF (l.subtotal,l.tax_total,l.total) IS DISTINCT FROM (taxable,tax_amount,final_total) OR
           ((l.tax_detail->>'base_amount')::numeric,(l.tax_detail->>'tax_amount')::numeric,(l.tax_detail->>'total_amount')::numeric)
            IS DISTINCT FROM (taxable,tax_amount,final_total) THEN
            RAISE EXCEPTION 'Commercial tax amounts are inconsistent' USING ERRCODE='23514';
        END IF;
    END LOOP;
END;
$$;

CREATE FUNCTION exotic_withholding_check(currency_key uuid, gross numeric, percentage numeric, fixed numeric,
    withheld numeric, net numeric) RETURNS void LANGUAGE plpgsql AS $$
DECLARE places integer; expected numeric;
BEGIN
    SELECT cc.decimal_places INTO places FROM currencies_businesscurrency bc
      JOIN currencies_currency cc ON cc.code=bc.currency_id WHERE bc.id=currency_key;
    expected:=CASE WHEN percentage<>0 THEN round(gross*percentage/100,places) ELSE fixed END;
    IF percentage NOT BETWEEN 0 AND 100 OR fixed<0 OR (percentage<>0 AND fixed<>0)
       OR round(expected,places)<>expected OR expected>gross OR withheld IS DISTINCT FROM expected
       OR net IS DISTINCT FROM gross-expected THEN
        RAISE EXCEPTION 'Document withholding or net total invalid' USING ERRCODE='23514';
    END IF;
END;
$$;

CREATE FUNCTION exotic_order_check(order_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE o purchase_orders_purchaseorder%ROWTYPE; totals record;
BEGIN
    IF order_key IS NULL THEN RETURN; END IF;
    SELECT * INTO o FROM purchase_orders_purchaseorder WHERE id=order_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF o.status='issued' THEN
        SELECT count(*) AS n,coalesce(sum(subtotal),0) AS subtotal,coalesce(sum(tax_total),0) AS tax,
               coalesce(sum(total),0) AS total INTO totals
        FROM purchase_orders_purchaseorderline WHERE document_id=o.id;
        IF o.party_id IS NULL OR o.currency_id IS NULL OR o.document_date IS NULL OR length(o.reference)=0 OR
          totals.n<1 OR (o.subtotal,o.tax_total) IS DISTINCT FROM (totals.subtotal,totals.tax)
          OR (o.expected_date IS NOT NULL AND o.expected_date<o.document_date) THEN
            RAISE EXCEPTION 'Issued purchase order has inconsistent totals' USING ERRCODE='23514';
        END IF;
        PERFORM exotic_commercial_tax_check('purchase_orders_purchaseorderline',o.id,o.currency_id,o.document_date,o.amount_includes_tax);
        PERFORM exotic_withholding_check(o.currency_id,totals.total,o.withholding_percent,o.withholding_amount,o.withholding_total,o.total);
    END IF;
    IF EXISTS (
        SELECT 1 FROM purchase_invoices_purchaseinvoice i WHERE i.purchase_order_id=o.id AND i.status='posted'
        AND (o.status<>'issued' OR i.party_id IS DISTINCT FROM o.party_id OR i.currency_id IS DISTINCT FROM o.currency_id
          OR i.document_date<o.document_date)
    ) OR EXISTS (
        SELECT 1 FROM purchase_orders_purchaseorderline ol
        JOIN purchase_invoices_purchaseinvoiceline il ON il.purchase_order_line_id=ol.id
        JOIN purchase_invoices_purchaseinvoice i ON i.id=il.document_id AND i.status='posted'
        WHERE ol.document_id=o.id GROUP BY ol.id,ol.quantity HAVING sum(il.quantity)>ol.quantity
    ) THEN RAISE EXCEPTION 'Purchase order has incompatible or excessive invoicing' USING ERRCODE='23514'; END IF;
    IF EXISTS (
        WITH moves AS (
          SELECT ol.id line_id,i.document_date AS effective_day,il.quantity qty FROM purchase_orders_purchaseorderline ol
            JOIN purchase_invoices_purchaseinvoiceline il ON il.purchase_order_line_id=ol.id
            JOIN purchase_invoices_purchaseinvoice i ON i.id=il.document_id
            WHERE ol.document_id=o.id AND i.status IN ('posted','reversed')
          UNION ALL SELECT ol.id,p.effective_date,-il.quantity FROM purchase_orders_purchaseorderline ol
            JOIN purchase_invoices_purchaseinvoiceline il ON il.purchase_order_line_id=ol.id
            JOIN purchase_invoices_purchaseinvoice i ON i.id=il.document_id
            JOIN ledger_posting p ON p.source_id=i.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized
            WHERE ol.document_id=o.id AND i.status='reversed'
        ), daily AS(SELECT line_id,effective_day,sum(qty) qty FROM moves GROUP BY line_id,effective_day),
        balances AS(SELECT line_id,sum(qty) OVER(PARTITION BY line_id ORDER BY effective_day) billed FROM daily)
        SELECT 1 FROM balances b JOIN purchase_orders_purchaseorderline l ON l.id=b.line_id
            WHERE b.billed<0 OR b.billed>l.quantity
    ) THEN RAISE EXCEPTION 'Historical purchase order quantities would be exceeded' USING ERRCODE='23514'; END IF;
END;
$$;

CREATE FUNCTION exotic_order_check_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM exotic_order_check(NEW.id); RETURN NULL; END;
$$;

CREATE FUNCTION exotic_invoice_allocations(invoice_table text, allocation_table text, cash_table text, invoice_key uuid)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE i record; totals record; invalid boolean;
BEGIN
    EXECUTE format('SELECT * FROM %I WHERE id=$1', invoice_table) INTO i USING invoice_key;
    IF i.id IS NULL THEN RETURN; END IF;
    EXECUTE format(
      'SELECT coalesce(sum(a.invoice_amount),0) amount,coalesce(sum(a.base_amount),0) base,
        count(*) FILTER(WHERE d.party_id IS DISTINCT FROM $2 OR d.document_date<$3 OR
          (d.currency_id=$4 AND a.amount<>a.invoice_amount) OR a.base_amount<=0) invalid
       FROM %I a JOIN %I d ON d.id=a.document_id WHERE a.invoice_id=$1 AND d.status=''posted''',
       allocation_table,cash_table) INTO totals USING invoice_key,i.party_id,i.document_date,i.currency_id;
    IF totals.invalid>0 OR totals.amount>i.total OR totals.base>i.total_base OR
       (totals.amount>0 AND i.status<>'posted') OR
       (totals.amount=i.total AND totals.base<>i.total_base) OR
       (totals.amount<i.total AND i.status='posted' AND totals.base>=i.total_base) THEN
        RAISE EXCEPTION 'Invoice allocations exceed or disagree with carrying balance' USING ERRCODE='23514';
    END IF;
    EXECUTE format(
      'WITH moves AS (
        SELECT d.document_date AS effective_day,a.invoice_amount amount,a.base_amount base
          FROM %I a JOIN %I d ON d.id=a.document_id WHERE a.invoice_id=$1 AND d.status IN (''posted'',''reversed'')
        UNION ALL SELECT p.effective_date,-a.invoice_amount,-a.base_amount
          FROM %I a JOIN %I d ON d.id=a.document_id JOIN ledger_posting p ON p.source_id=d.source_id
            AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE a.invoice_id=$1 AND d.status=''reversed''
      ), daily AS(SELECT effective_day,sum(amount) amount,sum(base) base FROM moves GROUP BY effective_day),
      balances AS (SELECT effective_day,sum(amount) OVER(ORDER BY effective_day) amount,sum(base) OVER(ORDER BY effective_day) base FROM daily)
      SELECT EXISTS(SELECT 1 FROM balances WHERE amount<0 OR amount>$2 OR base<0 OR base>$3 OR
          (amount=$2 AND base<>$3) OR (amount=0 AND base<>0))
      OR ($4 AND EXISTS(SELECT 1 FROM moves WHERE effective_day>(SELECT effective_date FROM ledger_posting
          WHERE source_id=$5 AND reversal_of_id IS NOT NULL AND is_finalized)))',
      allocation_table,cash_table,allocation_table,cash_table) INTO invalid
      USING invoice_key,i.total,i.total_base,i.status='reversed',i.source_id;
    IF invalid THEN RAISE EXCEPTION 'Historical allocation balance would be invalid' USING ERRCODE='23514'; END IF;
END;
$$;

CREATE FUNCTION exotic_advance_check(cash_table text, parent_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE p record; totals record; invalid boolean;
BEGIN
    IF parent_key IS NULL THEN RETURN; END IF;
    EXECUTE format('SELECT * FROM %I WHERE id=$1',cash_table) INTO p USING parent_key;
    IF p.id IS NULL THEN RETURN; END IF;
    EXECUTE format(
      'SELECT coalesce(sum(total),0) amount,coalesce(sum(applied_base),0) base,
       count(*) FILTER(WHERE party_id IS DISTINCT FROM $2 OR currency_id IS DISTINCT FROM $3 OR document_date<$4
        OR applied_base<=0) invalid FROM %I WHERE advance_from_id=$1 AND status=''posted''',
       cash_table) INTO totals USING parent_key,p.party_id,p.currency_id,p.document_date;
    IF totals.invalid>0 OR totals.amount>p.advance_amount OR totals.base>p.advance_base OR
       (totals.amount>0 AND p.status<>'posted') OR
       (totals.amount=p.advance_amount AND totals.base<>p.advance_base) OR
       (totals.amount<p.advance_amount AND p.status='posted' AND totals.base>=p.advance_base) THEN
        RAISE EXCEPTION 'Advance applications exceed or disagree with carrying balance' USING ERRCODE='23514';
    END IF;
    EXECUTE format(
      'WITH moves AS (
        SELECT document_date AS effective_day,total amount,applied_base base FROM %I
          WHERE advance_from_id=$1 AND status IN (''posted'',''reversed'')
        UNION ALL SELECT p.effective_date,-d.total,-d.applied_base FROM %I d
          JOIN ledger_posting p ON p.source_id=d.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized
          WHERE d.advance_from_id=$1 AND d.status=''reversed''
      ), daily AS(SELECT effective_day,sum(amount) amount,sum(base) base FROM moves GROUP BY effective_day),
      balances AS (SELECT effective_day,sum(amount) OVER(ORDER BY effective_day) amount,sum(base) OVER(ORDER BY effective_day) base FROM daily)
      SELECT EXISTS(SELECT 1 FROM balances WHERE amount<0 OR amount>$2 OR base<0 OR base>$3 OR
          (amount=$2 AND base<>$3) OR (amount=0 AND base<>0))
       OR ($4 AND EXISTS(SELECT 1 FROM moves WHERE effective_day>(SELECT effective_date FROM ledger_posting
          WHERE source_id=$5 AND reversal_of_id IS NOT NULL AND is_finalized)))',
      cash_table,cash_table) INTO invalid USING parent_key,p.advance_amount,p.advance_base,p.status='reversed',p.source_id;
    IF invalid THEN RAISE EXCEPTION 'Historical advance balance would be invalid' USING ERRCODE='23514'; END IF;
END;
$$;

CREATE FUNCTION exotic_new_source_from_document() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source_key uuid;
BEGIN
    EXECUTE format('SELECT source_id FROM %I WHERE id=$1',TG_TABLE_NAME) INTO source_key USING NEW.id;
    PERFORM exotic_source_consistency(source_key);
    RETURN NULL;
END;
$$;
"""

SOURCES = """
ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_phase2_source_consistency;

CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; p ledger_posting%ROWTYPE; d record; totals record;
        t text; lt text; at text; it text; ct text; side boolean; was_reversed boolean;
        invalid boolean; alloc record; bank record; parent record; direct_count integer;
        ledger_count integer; expected_count integer; line_total numeric; allocation_total numeric;
        relevant_count integer; ledger_parent record;
BEGIN
    IF source_key IS NULL THEN RETURN; END IF;
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF s.kind IN ('journal_entry','opening_balance') THEN
        PERFORM exotic_phase2_source_consistency(source_key); RETURN;
    END IF;
    CASE s.kind
      WHEN 'purchase_invoice' THEN t:='purchase_invoices_purchaseinvoice'; ct:='payments_payment'; side:=false;
      WHEN 'sales_invoice' THEN t:='sales_invoices_salesinvoice'; ct:='receipts_receipt'; side:=true;
      WHEN 'payment' THEN t:='payments_payment'; it:='purchase_invoices_purchaseinvoice'; side:=false;
      WHEN 'receipt' THEN t:='receipts_receipt'; it:='sales_invoices_salesinvoice'; side:=true;
      ELSE RAISE EXCEPTION 'Unknown accounting source kind' USING ERRCODE='23514';
    END CASE;
    lt:=t||'line';
    SELECT * INTO p FROM ledger_posting WHERE source_id=s.id AND reversal_of_id IS NULL AND is_finalized;
    IF NOT FOUND THEN RAISE EXCEPTION 'Source has no finalized original posting' USING ERRCODE='23514'; END IF;
    SELECT EXISTS(SELECT 1 FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized) INTO was_reversed;
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2',t) INTO d USING s.document_id,s.business_id;
    IF d.id IS NULL OR d.source_id IS DISTINCT FROM s.id OR d.status NOT IN ('posted','reversed') OR
       (d.status='reversed')<>was_reversed OR d.document_date IS DISTINCT FROM p.effective_date OR
       d.currency_id IS NULL OR d.reference='' OR d.total<0 OR d.total_base<0 OR d.description<>p.description THEN
        RAISE EXCEPTION 'Document and accounting source differ' USING ERRCODE='23514';
    END IF;

    IF s.kind IN ('sales_invoice','purchase_invoice') THEN
        EXECUTE format('SELECT count(*) n,coalesce(sum(subtotal),0) subtotal,coalesce(sum(tax_total),0) tax,
                        coalesce(sum(total),0) total FROM %I WHERE document_id=$1',lt) INTO totals USING d.id;
        IF d.party_id IS NULL OR d.control_account_id IS NULL OR d.due_date IS NULL OR totals.n<1 OR
            (d.subtotal,d.tax_total) IS DISTINCT FROM (totals.subtotal,totals.tax) OR
            (d.total=0)<>(d.total_base=0) OR (d.total_base>0 AND NOT EXISTS(
            SELECT 1 FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id WHERE l.posting_id=p.id
            AND l.source_line_id=d.id AND l.currency_id=p.base_currency_id AND l.account_id=d.control_account_id
            AND a.role=CASE WHEN side THEN 'receivable' ELSE 'payable' END
            AND (CASE WHEN side THEN l.debit ELSE l.credit END)=d.total_base
        )) OR (d.total_base=0 AND EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND source_line_id=d.id))
        THEN RAISE EXCEPTION 'Invoice totals or control account disagree with posting' USING ERRCODE='23514'; END IF;
        PERFORM exotic_commercial_tax_check(lt,d.id,d.currency_id,d.document_date,d.amount_includes_tax);
        PERFORM exotic_withholding_check(d.currency_id,totals.total,d.withholding_percent,d.withholding_amount,d.withholding_total,d.total);
        IF d.withholding_total>0 AND NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=d.withholding_account_id AND role='tax') THEN
            RAISE EXCEPTION 'Withholding requires a tax account' USING ERRCODE='23514';
        END IF;
        IF EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND source_line_id<>d.id AND exchange_rate<>d.exchange_rate) THEN
            RAISE EXCEPTION 'Invoice exchange rate differs from posting' USING ERRCODE='23514';
        END IF;
        EXECUTE format(
          'SELECT EXISTS(SELECT 1 FROM %I x WHERE x.document_id=$1 AND (x.account_id IS NULL OR x.total<0 OR NOT EXISTS(
             SELECT 1 FROM ledger_account a JOIN ledger_accountgroup g ON g.id=a.group_id WHERE a.id=x.account_id
             AND a.role IN (''general'',''inventory'') AND (($4 AND g.kind=''income'') OR (NOT $4 AND g.kind IN (''asset'',''expense''))))
           OR
           x.total<>x.subtotal+CASE WHEN coalesce((x.tax_detail->>''reverse_charge'')::boolean,false) THEN 0 ELSE x.tax_total END
           OR x.tax_total<>coalesce((SELECT sum((c->>''amount'')::numeric) FROM jsonb_array_elements(coalesce(x.tax_detail->''components'',''[]''::jsonb)) c),0)
           OR (x.subtotal>0 AND NOT EXISTS (SELECT 1 FROM ledger_postingline l WHERE l.posting_id=$2
            AND l.source_line_id=x.id AND l.account_id=x.account_id AND l.currency_id=$3
            AND (CASE WHEN $4 THEN l.credit ELSE l.debit END)=x.subtotal))))',lt)
          INTO invalid USING d.id,p.id,d.currency_id,side;
        IF invalid THEN RAISE EXCEPTION 'Invoice line totals disagree with posting' USING ERRCODE='23514'; END IF;
        -- Compare every non-control ledger amount, including tax components and their contra account.
        EXECUTE format(
          'WITH expected AS (
             SELECT account_id,subtotal signed FROM %I WHERE document_id=$1 AND subtotal<>0
             UNION ALL SELECT (c->>''account_id'')::uuid,(c->>''amount'')::numeric FROM %I x
               CROSS JOIN LATERAL jsonb_array_elements(coalesce(x.tax_detail->''components'',''[]''::jsonb)) c
               WHERE x.document_id=$1 AND (c->>''amount'')::numeric<>0
             UNION ALL SELECT (tax_detail->>''reverse_charge_account_id'')::uuid,-tax_total FROM %I
               WHERE document_id=$1 AND coalesce((tax_detail->>''reverse_charge'')::boolean,false) AND tax_total<>0
             UNION ALL SELECT $5::uuid,-$6::numeric WHERE $6::numeric<>0
           ), e AS (SELECT account_id,sum(greatest(signed,0)) pos,sum(greatest(-signed,0)) neg FROM expected GROUP BY account_id),
           a AS (SELECT account_id,sum(CASE WHEN $4 THEN credit ELSE debit END) pos,
                  sum(CASE WHEN $4 THEN debit ELSE credit END) neg FROM ledger_postingline
                  WHERE posting_id=$2 AND source_line_id<>$1 AND currency_id=$3 GROUP BY account_id)
           SELECT EXISTS(SELECT 1 FROM e FULL JOIN a USING(account_id) WHERE e.pos IS DISTINCT FROM a.pos OR e.neg IS DISTINCT FROM a.neg)
             OR EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=$2 AND source_line_id<>$1 AND currency_id<>$3)',
             lt,lt,lt) INTO invalid USING d.id,p.id,d.currency_id,side,d.withholding_account_id,d.withholding_total;
        IF invalid THEN RAISE EXCEPTION 'Invoice accounting amounts disagree with line and tax detail' USING ERRCODE='23514'; END IF;
        PERFORM exotic_invoice_allocations(t,ct||'allocation',ct,d.id);
        IF s.kind='purchase_invoice' THEN
            IF EXISTS(SELECT 1 FROM purchase_invoices_purchaseinvoiceline il
                LEFT JOIN purchase_orders_purchaseorderline ol ON ol.id=il.purchase_order_line_id
                WHERE il.document_id=d.id AND ((d.purchase_order_id IS NULL AND il.purchase_order_line_id IS NOT NULL)
                  OR (d.purchase_order_id IS NOT NULL AND (ol.id IS NULL OR ol.document_id<>d.purchase_order_id
                    OR (il.inventory_item_id,il.non_inventory_item_id) IS DISTINCT FROM (ol.inventory_item_id,ol.non_inventory_item_id))))) THEN
                RAISE EXCEPTION 'Purchase invoice lines do not match order' USING ERRCODE='23514';
            END IF;
            PERFORM exotic_order_check(d.purchase_order_id);
        END IF;
    ELSE
        at:=t||'allocation';
        EXECUTE format('SELECT count(*),coalesce(sum(amount),0) FROM %I WHERE document_id=$1',lt)
          INTO direct_count,line_total USING d.id;
        EXECUTE format('SELECT count(*),coalesce(sum(amount),0) FROM %I WHERE document_id=$1',at)
          INTO relevant_count,allocation_total USING d.id;
        IF d.total<=0 OR d.total_base<=0 OR d.total<>line_total+allocation_total+d.advance_amount OR
           (d.bank_account_id IS NULL)=(d.advance_from_id IS NULL) THEN
            RAISE EXCEPTION 'Cash document total or origin invalid' USING ERRCODE='23514';
        END IF;
        IF d.bank_account_id IS NOT NULL THEN
            SELECT * INTO bank FROM bank_and_cash_accounts_bankaccount WHERE id=d.bank_account_id;
            IF bank.currency_id<>d.currency_id OR d.applied_base<>0 OR NOT EXISTS(
              SELECT 1 FROM ledger_postingline l WHERE l.posting_id=p.id AND l.source_line_id=d.id
              AND l.account_id=bank.account_id AND l.currency_id=d.currency_id
              AND (CASE WHEN side THEN l.debit ELSE l.credit END)=d.total
              AND (CASE WHEN side THEN l.debit_base ELSE l.credit_base END)=d.total_base AND l.exchange_rate=d.exchange_rate) THEN
                RAISE EXCEPTION 'Cash document and bank posting differ' USING ERRCODE='23514';
            END IF;
        ELSE
            EXECUTE format('SELECT * FROM %I WHERE id=$1',t) INTO parent USING d.advance_from_id;
            IF parent.id IS NULL OR parent.party_id IS DISTINCT FROM d.party_id OR d.party_id IS NULL OR
               parent.currency_id<>d.currency_id OR parent.document_date>d.document_date OR direct_count<>0 OR
               d.advance_amount<>0 OR d.advance_base<>0 OR d.total_base<>d.applied_base OR
               d.control_account_id IS DISTINCT FROM parent.control_account_id OR d.exchange_rate<>parent.exchange_rate OR NOT EXISTS(
                  SELECT 1 FROM ledger_postingline l WHERE l.posting_id=p.id AND l.source_line_id=d.id
                    AND l.account_id=parent.control_account_id AND l.currency_id=p.base_currency_id
                    AND (CASE WHEN side THEN l.debit ELSE l.credit END)=d.applied_base) THEN
                RAISE EXCEPTION 'Invalid advance application posting' USING ERRCODE='23514';
            END IF;
            PERFORM exotic_advance_check(t,d.advance_from_id);
        END IF;
        EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I x WHERE x.document_id=$1 AND NOT EXISTS (
             SELECT 1 FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id WHERE l.posting_id=$2 AND l.source_line_id=x.id AND l.account_id=x.account_id
              AND a.role IN (''general'',''tax'') AND l.currency_id=$3 AND (CASE WHEN $4 THEN l.credit ELSE l.debit END)=x.amount))',lt)
            INTO invalid USING d.id,p.id,d.currency_id,side;
        IF invalid THEN RAISE EXCEPTION 'Direct cash lines disagree with posting' USING ERRCODE='23514'; END IF;
        FOR alloc IN EXECUTE format('SELECT a.*,i.control_account_id,i.party_id,i.document_date invoice_date,
               i.currency_id invoice_currency FROM %I a JOIN %I i ON i.id=a.invoice_id WHERE a.document_id=$1',at,it)
             USING d.id LOOP
            IF alloc.party_id IS DISTINCT FROM d.party_id OR d.party_id IS NULL OR alloc.invoice_date>d.document_date OR
                (alloc.invoice_currency=d.currency_id AND alloc.invoice_amount<>alloc.amount) OR alloc.base_amount<=0 OR NOT EXISTS(
                SELECT 1 FROM ledger_postingline l WHERE l.posting_id=p.id AND l.source_line_id=alloc.id
                 AND l.account_id=alloc.control_account_id AND l.currency_id=p.base_currency_id
                 AND (CASE WHEN side THEN l.credit ELSE l.debit END)=alloc.base_amount) THEN
                RAISE EXCEPTION 'Cash allocation differs from posting or invoice' USING ERRCODE='23514';
            END IF;
            PERFORM exotic_invoice_allocations(it,at,t,alloc.invoice_id);
        END LOOP;
        expected_count:=1+direct_count+relevant_count+CASE WHEN d.advance_amount>0 THEN 1 ELSE 0 END;
        IF d.advance_amount>0 THEN
            EXECUTE format('SELECT count(*) FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id
              WHERE l.posting_id=$1 AND l.account_id=$2 AND a.role=CASE WHEN $3 THEN ''receivable'' ELSE ''payable'' END
              AND l.currency_id=$4 AND (CASE WHEN $3 THEN l.credit ELSE l.debit END)=$5 AND l.source_line_id<>$6
              AND NOT EXISTS(SELECT 1 FROM %I x WHERE x.document_id=$6 AND x.id=l.source_line_id)
              AND NOT EXISTS(SELECT 1 FROM %I x WHERE x.document_id=$6 AND x.id=l.source_line_id)',lt,at)
              INTO relevant_count USING p.id,d.control_account_id,side,p.base_currency_id,d.advance_base,d.id;
            IF d.party_id IS NULL OR d.control_account_id IS NULL OR d.advance_base<=0 OR relevant_count<>1 THEN
                RAISE EXCEPTION 'Bank advance differs from posting' USING ERRCODE='23514';
            END IF;
        ELSIF d.advance_base<>0 THEN RAISE EXCEPTION 'Advance base without amount' USING ERRCODE='23514';
        END IF;
        IF d.exchange_difference_base<>0 THEN
            EXECUTE format('SELECT count(*) FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id
                JOIN ledger_accountgroup g ON g.id=a.group_id WHERE l.posting_id=$1 AND l.account_id=$2
                AND a.role=''general'' AND g.kind IN (''income'',''expense'') AND l.currency_id=$3
                AND l.debit-l.credit=$4 AND l.source_line_id<>$5
                AND NOT EXISTS(SELECT 1 FROM %I x WHERE x.document_id=$5 AND x.id=l.source_line_id)
                AND NOT EXISTS(SELECT 1 FROM %I x WHERE x.document_id=$5 AND x.id=l.source_line_id)',lt,at)
                INTO relevant_count USING p.id,d.exchange_difference_account_id,p.base_currency_id,d.exchange_difference_base,d.id;
            IF relevant_count<>1 THEN RAISE EXCEPTION 'Cash exchange difference disagrees with posting' USING ERRCODE='23514'; END IF;
            expected_count:=expected_count+1;
        ELSIF d.exchange_difference_account_id IS NOT NULL THEN
            RAISE EXCEPTION 'Cash exchange account without difference' USING ERRCODE='23514';
        END IF;
        SELECT count(*) INTO ledger_count FROM ledger_postingline WHERE posting_id=p.id;
        IF ledger_count<>expected_count THEN
            RAISE EXCEPTION 'Unexpected cash posting lines' USING ERRCODE='23514';
        END IF;
        PERFORM exotic_advance_check(t,d.id);
    END IF;
END;
$$;
"""

sql = [*scope_sql, GUARDS, SOURCES]
reverse = []
for table, (_, kind) in DOCUMENTS.items():
    sql.append(f"CREATE TRIGGER trade_header_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_trade_header_guard('{kind}');")
    reverse.append(f"DROP TRIGGER trade_header_guard ON {table};")
    for children in [table+"line"] + ([table+"allocation"] if kind=="cash" else []):
        sql.append(f"CREATE TRIGGER trade_line_guard BEFORE INSERT OR UPDATE OR DELETE ON {children} FOR EACH ROW EXECUTE FUNCTION exotic_trade_line_guard('{table}');")
        reverse.append(f"DROP TRIGGER trade_line_guard ON {children};")
    function = "exotic_order_check_trigger" if kind=="order" else "exotic_new_source_from_document"
    sql.append(f"CREATE CONSTRAINT TRIGGER trade_document_check AFTER INSERT OR UPDATE ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {function}();")
    reverse.append(f"DROP TRIGGER trade_document_check ON {table};")
reverse += [
    "DROP FUNCTION exotic_source_consistency(uuid);",
    "ALTER FUNCTION exotic_phase2_source_consistency(uuid) RENAME TO exotic_source_consistency;",
    "DROP FUNCTION exotic_new_source_from_document();",
    "DROP FUNCTION exotic_advance_check(text,uuid);",
    "DROP FUNCTION exotic_invoice_allocations(text,text,text,uuid);",
    "DROP FUNCTION exotic_order_check_trigger();",
    "DROP FUNCTION exotic_order_check(uuid);",
    "DROP FUNCTION exotic_withholding_check(uuid,numeric,numeric,numeric,numeric,numeric);",
    "DROP FUNCTION exotic_commercial_tax_check(text,uuid,uuid,date,boolean);",
    "DROP FUNCTION exotic_trade_line_guard();",
    "DROP FUNCTION exotic_trade_header_guard();",
    *scope_reverse,
]


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0004_alter_accountingsource_kind_and_more"),
        ("business_settings", "0003_businesssettings_reverse_charge_account"),
        ("opening_balances", "0002_integrity"),
        ("purchase_orders", "0004_purchaseorder_withholding_account_and_more"),
        ("purchase_invoices", "0005_purchaseinvoice_withholding_account_and_more"),
        ("sales_invoices", "0004_salesinvoice_withholding_account_and_more"),
        ("payments", "0002_payment_exchange_difference_account_and_more"),
        ("receipts", "0002_receipt_exchange_difference_account_and_more"),
    ]
    operations = [migrations.RunSQL("\n".join(sql), "\n".join(reverse))]
