from django.db import migrations

SQL = r'''
ALTER TABLE inventory_items_stockcostlayer
  ADD CONSTRAINT return_layer_scope_original FOREIGN KEY(business_id,return_of_id) REFERENCES inventory_items_stockcostlayer(business_id,id),
  ADD CONSTRAINT return_layer_scope_credit FOREIGN KEY(business_id,credit_note_line_id) REFERENCES credit_notes_creditnoteline(business_id,id),
  ADD CONSTRAINT return_layer_scope_debit FOREIGN KEY(business_id,debit_note_line_id) REFERENCES debit_notes_debitnoteline(business_id,id);
ALTER TABLE inventory_items_stockmovement
  ADD CONSTRAINT return_movement_scope_credit FOREIGN KEY(business_id,credit_note_line_id) REFERENCES credit_notes_creditnoteline(business_id,id),
  ADD CONSTRAINT return_movement_scope_debit FOREIGN KEY(business_id,debit_note_line_id) REFERENCES debit_notes_debitnoteline(business_id,id);
CREATE UNIQUE INDEX stock_original_credit_return_line ON inventory_items_stockmovement(credit_note_line_id) WHERE reversal_of_id IS NULL AND credit_note_line_id IS NOT NULL;
CREATE UNIQUE INDEX stock_original_debit_return_line ON inventory_items_stockmovement(debit_note_line_id) WHERE reversal_of_id IS NULL AND debit_note_line_id IS NOT NULL;
ALTER TABLE credit_notes_creditnote ADD CONSTRAINT scope_return_location FOREIGN KEY(business_id,physical_location_id) REFERENCES inventory_locations_inventorylocation(business_id,id);
ALTER TABLE debit_notes_debitnote ADD CONSTRAINT scope_return_location FOREIGN KEY(business_id,physical_location_id) REFERENCES inventory_locations_inventorylocation(business_id,id);
ALTER TABLE credit_notes_creditnoteline
  DROP CONSTRAINT credit_notes_creditnoteline_financial_only,
  ADD CONSTRAINT return_invoice_line_scope FOREIGN KEY(business_id,return_invoice_line_id) REFERENCES sales_invoices_salesinvoiceline(business_id,id),
  ADD CONSTRAINT return_invoice_line_required CHECK((inventory_item_id IS NULL)=(return_invoice_line_id IS NULL));
ALTER TABLE debit_notes_debitnoteline
  DROP CONSTRAINT debit_notes_debitnoteline_financial_only,
  ADD CONSTRAINT return_invoice_line_scope FOREIGN KEY(business_id,return_invoice_line_id) REFERENCES purchase_invoices_purchaseinvoiceline(business_id,id),
  ADD CONSTRAINT return_invoice_line_required CHECK((inventory_item_id IS NULL)=(return_invoice_line_id IS NULL));
DROP TRIGGER stock_cost_guard ON inventory_items_stockcostlayer;
CREATE TRIGGER stock_cost_guard BEFORE INSERT ON inventory_items_stockcostlayer FOR EACH ROW
  WHEN (NEW.adjustment_id IS NULL AND NEW.credit_note_line_id IS NULL AND NEW.debit_note_line_id IS NULL) EXECUTE FUNCTION exotic_stock_cost_guard();
DROP TRIGGER stock_movement_guard ON inventory_items_stockmovement;
CREATE TRIGGER stock_movement_guard BEFORE INSERT ON inventory_items_stockmovement FOR EACH ROW
  WHEN (NEW.write_off_line_id IS NULL AND NEW.credit_note_line_id IS NULL AND NEW.debit_note_line_id IS NULL) EXECUTE FUNCTION exotic_stock_movement_guard();
DROP TRIGGER cost_layer_check ON inventory_items_stockcostlayer;
CREATE CONSTRAINT TRIGGER cost_layer_check AFTER INSERT ON inventory_items_stockcostlayer DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
  WHEN (NEW.adjustment_id IS NULL AND NEW.credit_note_line_id IS NULL AND NEW.debit_note_line_id IS NULL) EXECUTE FUNCTION exotic_cost_layer_check();
CREATE OR REPLACE FUNCTION exotic_note_source_check(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; p ledger_posting%ROWTYPE; d record; totals record; i record;
    header text; lines text; invoice_table text; cash_table text; sale boolean; control numeric; fx_position integer; invalid boolean; net_base numeric;
BEGIN
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF s.kind='credit_note' THEN
        header:='credit_notes_creditnote'; invoice_table:='sales_invoices_salesinvoice'; cash_table:='receipts_receipt'; sale:=true;
    ELSIF s.kind='debit_note' THEN
        header:='debit_notes_debitnote'; invoice_table:='purchase_invoices_purchaseinvoice'; cash_table:='payments_payment'; sale:=false;
    ELSE RAISE EXCEPTION 'Unexpected accounting note kind' USING ERRCODE='23514'; END IF;
    lines:=header||'line';
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2 AND source_id=$3',header) INTO d USING s.document_id,s.business_id,s.id;
    SELECT * INTO p FROM ledger_posting WHERE source_id=s.id AND reversal_of_id IS NULL AND is_finalized;
    IF d.id IS NULL OR p.id IS NULL OR d.status NOT IN ('posted','reversed') OR d.document_date<>p.effective_date OR
        d.description<>p.description OR d.party_id IS NULL OR d.currency_id IS NULL OR d.control_account_id IS NULL OR
        (d.status='reversed') IS DISTINCT FROM EXISTS(SELECT 1 FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized) THEN
        RAISE EXCEPTION 'Note header or source is inconsistent' USING ERRCODE='23514';
    END IF;
    IF d.invoice_id IS NOT NULL THEN
        EXECUTE format('SELECT * FROM %I WHERE id=$1',invoice_table) INTO i USING d.invoice_id;
        IF i.id IS NULL OR (d.party_id,d.currency_id,d.control_account_id) IS DISTINCT FROM (i.party_id,i.currency_id,i.control_account_id) OR d.document_date<i.document_date THEN
            RAISE EXCEPTION 'Note and linked invoice disagree' USING ERRCODE='23514';
        END IF;
    ELSIF d.applied_amount<>0 OR d.applied_base<>0 THEN
        RAISE EXCEPTION 'Unlinked note cannot allocate to invoice' USING ERRCODE='23514';
    END IF;
    IF (d.applied_amount=0)<>(d.applied_base=0) OR (d.total=d.applied_amount)<>(d.unallocated_base=0)
       OR d.unallocated_base<>round(d.total_base*(d.total-d.applied_amount)/d.total,p.base_decimal_places)
       OR d.exchange_difference_base<>d.applied_base+d.unallocated_base-d.total_base THEN
        RAISE EXCEPTION 'Note application or base credit is inconsistent' USING ERRCODE='23514';
    END IF;
    control:=d.applied_base+d.unallocated_base;
    IF control<=0 OR NOT EXISTS(SELECT 1 FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id WHERE l.posting_id=p.id AND l.source_line_id=d.id
       AND l.account_id=d.control_account_id AND l.currency_id=p.base_currency_id AND a.role=CASE WHEN sale THEN 'receivable' ELSE 'payable' END
       AND (CASE WHEN sale THEN credit ELSE debit END)=control AND (CASE WHEN sale THEN debit ELSE credit END)=0) THEN
        RAISE EXCEPTION 'Note control account differs from posting' USING ERRCODE='23514';
    END IF;
    EXECUTE format('SELECT count(*) n,coalesce(sum(subtotal),0) subtotal,coalesce(sum(tax_total),0) tax,coalesce(sum(total),0) total FROM %I WHERE document_id=$1',lines) INTO totals USING d.id;
    IF totals.n=0 OR (d.subtotal,d.tax_total) IS DISTINCT FROM (totals.subtotal,totals.tax) THEN
        RAISE EXCEPTION 'Note has inconsistent line totals' USING ERRCODE='23514';
    END IF;
    PERFORM exotic_commercial_tax_check(lines,d.id,d.currency_id,d.document_date,d.amount_includes_tax);
    PERFORM exotic_withholding_check(d.currency_id,totals.total,d.withholding_percent,d.withholding_amount,d.withholding_total,d.total);
    IF d.withholding_total>0 AND NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=d.withholding_account_id AND role='tax') THEN
        RAISE EXCEPTION 'Note withholding requires a tax account' USING ERRCODE='23514';
    END IF;
    IF d.exchange_difference_base<>0 THEN
        SELECT max(position) INTO fx_position FROM ledger_postingline WHERE posting_id=p.id;
        IF NOT EXISTS(SELECT 1 FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id JOIN ledger_accountgroup g ON g.id=a.group_id
            WHERE l.posting_id=p.id AND l.position=fx_position AND l.source_line_id<>d.id AND l.account_id=d.exchange_difference_account_id
              AND l.currency_id=p.base_currency_id AND a.role='general' AND g.kind IN ('income','expense')
              AND (CASE WHEN sale THEN l.debit-l.credit ELSE l.credit-l.debit END)=d.exchange_difference_base) THEN
            RAISE EXCEPTION 'Note exchange difference differs from posting' USING ERRCODE='23514';
        END IF;
    ELSIF d.exchange_difference_account_id IS NOT NULL THEN RAISE EXCEPTION 'Unexpected note exchange account' USING ERRCODE='23514'; END IF;
    EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I x WHERE x.document_id=$1 AND (x.account_id IS NULL OR NOT EXISTS(
             SELECT 1 FROM ledger_account a JOIN ledger_accountgroup g ON g.id=a.group_id WHERE a.id=x.account_id AND (a.role=''general'' OR (NOT $4 AND x.inventory_item_id IS NOT NULL AND a.role=''inventory''))
             AND (($4 AND g.kind=''income'') OR (NOT $4 AND g.kind IN (''asset'',''expense''))))
           OR (x.subtotal>0 AND NOT EXISTS(SELECT 1 FROM ledger_postingline l WHERE l.posting_id=$2 AND l.source_line_id=x.id
             AND l.account_id=x.account_id AND l.currency_id=$3 AND (CASE WHEN $4 THEN l.debit ELSE l.credit END)=x.subtotal))))',lines)
       INTO invalid USING d.id,p.id,d.currency_id,sale;
    IF invalid THEN RAISE EXCEPTION 'Note commercial account or line differs from posting' USING ERRCODE='23514'; END IF;
    EXECUTE format('WITH expected AS (
        SELECT account_id,subtotal signed FROM %I WHERE document_id=$1 AND subtotal<>0
        UNION ALL SELECT (c->>''account_id'')::uuid,(c->>''amount'')::numeric FROM %I x CROSS JOIN LATERAL jsonb_array_elements(coalesce(x.tax_detail->''components'',''[]''::jsonb)) c
          WHERE x.document_id=$1 AND (c->>''amount'')::numeric<>0
        UNION ALL SELECT (tax_detail->>''reverse_charge_account_id'')::uuid,-tax_total FROM %I WHERE document_id=$1 AND coalesce((tax_detail->>''reverse_charge'')::boolean,false) AND tax_total<>0
        UNION ALL SELECT $5::uuid,-$6::numeric WHERE $6::numeric<>0),
      e AS(SELECT account_id,sum(greatest(signed,0)) pos,sum(greatest(-signed,0)) neg FROM expected GROUP BY account_id),
      a AS(SELECT account_id,sum(CASE WHEN $4 THEN debit ELSE credit END) pos,sum(CASE WHEN $4 THEN credit ELSE debit END) neg FROM ledger_postingline
           WHERE posting_id=$2 AND source_line_id<>$1 AND ($7::int IS NULL OR position<>$7) AND currency_id=$3 GROUP BY account_id)
      SELECT EXISTS(SELECT 1 FROM e FULL JOIN a USING(account_id) WHERE e.pos IS DISTINCT FROM a.pos OR e.neg IS DISTINCT FROM a.neg)',lines,lines,lines)
      INTO invalid USING d.id,p.id,d.currency_id,sale,d.withholding_account_id,d.withholding_total,fx_position;
    SELECT coalesce(sum(CASE WHEN sale THEN debit_base-credit_base ELSE credit_base-debit_base END),0) INTO net_base FROM ledger_postingline
        WHERE posting_id=p.id AND source_line_id<>d.id AND (fx_position IS NULL OR position<>fx_position);
    IF invalid OR net_base<>d.total_base OR EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND source_line_id<>d.id
        AND (fx_position IS NULL OR position<>fx_position) AND (currency_id<>d.currency_id OR exchange_rate<>d.exchange_rate)) THEN
        RAISE EXCEPTION 'Note tax and commercial postings disagree' USING ERRCODE='23514';
    END IF;
    IF d.invoice_id IS NOT NULL THEN PERFORM exotic_invoice_allocations(invoice_table,cash_table||'allocation',cash_table,d.invoice_id); END IF;
END; $$;


CREATE OR REPLACE FUNCTION exotic_fifo_allocation_check(layer_key uuid) RETURNS void LANGUAGE plpgsql AS $$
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
          AND l.ordinal<v.ordinal AND (v.debit_note_line_id IS NULL OR l.id=v.return_of_id) AND NOT EXISTS(SELECT 1 FROM inventory_items_stockcostlayer r WHERE r.reversal_of_id=l.id AND r.ordinal<v.ordinal)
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
CREATE FUNCTION exotic_inventory_return_layer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE item inventory_items_inventoryitem%ROWTYPE; origin inventory_items_stockcostlayer%ROWTYPE;
    previous inventory_items_stockcostlayer%ROWTYPE; r inventory_items_stockcostlayer%ROWTYPE;
    d record; l record; invoice_line record; header text; source_key uuid; sale boolean;
    p ledger_posting%ROWTYPE; s ledger_accountingsource%ROWTYPE; precision_value integer; scale numeric;
    used_qty numeric; used_value numeric; available_qty numeric; available_value numeric; cost numeric; reversal_day date;
    expected_posting uuid;
BEGIN
    PERFORM exotic_lock_business(NEW.business_id);
    sale:=NEW.credit_note_line_id IS NOT NULL;
    header:=CASE WHEN sale THEN 'credit_notes_creditnote' ELSE 'debit_notes_debitnote' END;
    source_key:=coalesce(NEW.credit_note_line_id,NEW.debit_note_line_id);
    EXECUTE format('SELECT * FROM %I WHERE business_id=$1 AND id=$2',header||'line') INTO l USING NEW.business_id,source_key;
    EXECUTE format('SELECT * FROM %I WHERE business_id=$1 AND id=$2',header) INTO d USING NEW.business_id,l.document_id;
    SELECT * INTO item FROM inventory_items_inventoryitem WHERE business_id=NEW.business_id AND id=NEW.inventory_item_id;
    SELECT * INTO origin FROM inventory_items_stockcostlayer WHERE business_id=NEW.business_id AND id=NEW.return_of_id;
    SELECT * INTO previous FROM inventory_items_stockcostlayer WHERE inventory_item_id=NEW.inventory_item_id ORDER BY ordinal DESC LIMIT 1;
    SELECT c.decimal_places INTO precision_value FROM businesses_business b JOIN currencies_currency c ON c.code=b.currency_code WHERE b.id=NEW.business_id;
    SELECT * INTO p FROM ledger_posting WHERE id=NEW.posting_id AND business_id=NEW.business_id AND is_finalized;
    SELECT * INTO s FROM ledger_accountingsource WHERE id=p.source_id AND business_id=NEW.business_id;
    IF d.id IS NULL OR l.id IS NULL OR item.id IS NULL OR origin.id IS NULL OR previous.id IS NULL OR
       origin.reversal_of_id IS NOT NULL OR exotic_inventory_legacy_blocked(item.id) OR
       (l.inventory_item_id,origin.inventory_item_id,item.inventory_account_id,origin.inventory_account_id) IS DISTINCT FROM
       (NEW.inventory_item_id,NEW.inventory_item_id,NEW.inventory_account_id,NEW.inventory_account_id) OR
       NEW.ordinal<>previous.ordinal+1 OR NEW.effective_date<previous.effective_date OR
       (NEW.balance_quantity,NEW.balance_value_base) IS DISTINCT FROM (previous.balance_quantity+NEW.quantity,previous.balance_value_base+NEW.value_base) OR
       NEW.value_base<>round(NEW.value_base,precision_value) OR
       NOT EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='open' AND NEW.effective_date BETWEEN start_date AND end_date) OR
       EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='closed' AND end_date>=NEW.effective_date) THEN
        RAISE EXCEPTION 'Inventory return requires a reconciled chronological valuation and source item' USING ERRCODE='23514';
    END IF;
    IF sale THEN
        SELECT * INTO invoice_line FROM sales_invoices_salesinvoiceline WHERE id=origin.sales_line_id;
        IF origin.sales_line_id IS DISTINCT FROM l.return_invoice_line_id OR NEW.expense_account_id IS DISTINCT FROM origin.expense_account_id THEN
            RAISE EXCEPTION 'Sales return requires the original sold line and expense account' USING ERRCODE='23514'; END IF;
    ELSE
        SELECT * INTO invoice_line FROM purchase_invoices_purchaseinvoiceline WHERE id=origin.purchase_line_id;
        IF origin.purchase_line_id IS DISTINCT FROM l.return_invoice_line_id OR l.account_id IS DISTINCT FROM NEW.inventory_account_id THEN
            RAISE EXCEPTION 'Purchase return requires the original purchase line and inventory account' USING ERRCODE='23514'; END IF;
    END IF;
    IF invoice_line.id IS NULL OR invoice_line.document_id IS DISTINCT FROM d.invoice_id OR invoice_line.account_id IS DISTINCT FROM l.account_id THEN
        RAISE EXCEPTION 'Inventory return disagrees with linked invoice line' USING ERRCODE='23514'; END IF;
    IF NEW.reversal_of_id IS NOT NULL THEN
        SELECT * INTO r FROM inventory_items_stockcostlayer WHERE id=NEW.reversal_of_id;
        SELECT effective_date INTO reversal_day FROM ledger_posting WHERE source_id=d.source_id AND reversal_of_id IS NOT NULL AND is_finalized;
        IF r.id IS NULL OR r.reversal_of_id IS NOT NULL OR d.status<>'reversed' OR NEW.effective_date IS DISTINCT FROM reversal_day OR
           (r.business_id,r.inventory_item_id,r.inventory_account_id,r.expense_account_id,r.return_of_id,r.credit_note_line_id,r.debit_note_line_id,r.quantity,r.value_base) IS DISTINCT FROM
           (NEW.business_id,NEW.inventory_item_id,NEW.inventory_account_id,NEW.expense_account_id,NEW.return_of_id,NEW.credit_note_line_id,NEW.debit_note_line_id,-NEW.quantity,-NEW.value_base) OR
           EXISTS(SELECT 1 FROM inventory_items_stockcostlayer x WHERE x.inventory_item_id=item.id AND x.ordinal>r.ordinal AND x.reversal_of_id IS NULL
              AND NOT EXISTS(SELECT 1 FROM inventory_items_stockcostlayer rev WHERE rev.reversal_of_id=x.id)) THEN
               RAISE EXCEPTION 'Inventory return reversal must undo the latest active layer on the note reversal date' USING ERRCODE='23514';
        END IF;
        IF r.posting_id IS NOT NULL THEN
            SELECT id INTO expected_posting FROM ledger_posting WHERE reversal_of_id=r.posting_id AND is_finalized AND effective_date=NEW.effective_date;
            IF expected_posting IS NULL THEN RAISE EXCEPTION 'Inventory return requires accounting reversal' USING ERRCODE='23514'; END IF;
        END IF;
        IF NEW.posting_id IS DISTINCT FROM expected_posting THEN RAISE EXCEPTION 'Return posting reversal mismatch' USING ERRCODE='23514'; END IF;
        RETURN NEW;
    END IF;
    IF d.status<>'posted' OR d.document_date<>NEW.effective_date OR abs(NEW.quantity)<>l.quantity OR NOT item.is_active OR
       EXISTS(SELECT 1 FROM inventory_items_stockcostlayer WHERE reversal_of_id=origin.id) OR
       NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=NEW.inventory_account_id AND role='inventory' AND is_active) THEN
        RAISE EXCEPTION 'Inventory return requires an active origin and confirmed note' USING ERRCODE='23514';
    END IF;
    SELECT coalesce(sum(abs(x.quantity)),0),coalesce(sum(abs(x.value_base)),0) INTO used_qty,used_value
      FROM inventory_items_stockcostlayer x WHERE x.return_of_id=origin.id AND x.reversal_of_id IS NULL
        AND NOT EXISTS(SELECT 1 FROM inventory_items_stockcostlayer rev WHERE rev.reversal_of_id=x.id);
    available_qty:=abs(origin.quantity)-used_qty; available_value:=abs(origin.value_base)-used_value;
    IF available_qty<l.quantity THEN RAISE EXCEPTION 'Return exceeds original quantity' USING ERRCODE='23514'; END IF;
    IF sale THEN
        scale:=power(10::numeric,precision_value);
        cost:=CASE WHEN available_qty=l.quantity THEN available_value ELSE div(2*available_value*l.quantity*scale+available_qty,2*available_qty)/scale END;
        IF NEW.quantity<>l.quantity OR NEW.value_base<>cost OR (cost<>0 AND p.id IS NULL) OR
           (p.id IS NOT NULL AND (p.reversal_of_id IS NOT NULL OR p.effective_date<>NEW.effective_date OR s.kind<>'inventory_credit_return' OR s.document_id<>d.id)) OR
           NOT EXISTS(SELECT 1 FROM ledger_account a JOIN ledger_accountgroup g ON g.id=a.group_id WHERE a.id=NEW.expense_account_id AND a.role='general' AND a.is_active AND g.kind='expense') THEN
            RAISE EXCEPTION 'Sales return must restore its original cost and expense account' USING ERRCODE='23514'; END IF;
    ELSE
        SELECT coalesce(sum(credit_base),0) INTO cost FROM ledger_postingline WHERE posting_id=p.id AND source_line_id=l.id AND account_id=NEW.inventory_account_id;
        IF NEW.quantity<>-l.quantity OR NEW.value_base<>-cost OR p.id IS NULL OR p.reversal_of_id IS NOT NULL OR p.effective_date<>NEW.effective_date OR
           s.kind<>'debit_note' OR s.document_id<>d.id OR s.id<>d.source_id THEN
            RAISE EXCEPTION 'Supplier return must match the inventory credit in the note' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER return_layer_guard BEFORE INSERT ON inventory_items_stockcostlayer FOR EACH ROW
  WHEN (NEW.credit_note_line_id IS NOT NULL OR NEW.debit_note_line_id IS NOT NULL) EXECUTE FUNCTION exotic_inventory_return_layer_guard();

CREATE FUNCTION exotic_inventory_return_movement_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d record; l record; r inventory_items_stockmovement%ROWTYPE; header text; key uuid; sign integer; reversal_day date;
BEGIN
    PERFORM exotic_lock_business(NEW.business_id);
    header:=CASE WHEN NEW.credit_note_line_id IS NOT NULL THEN 'credit_notes_creditnote' ELSE 'debit_notes_debitnote' END;
    sign:=CASE WHEN NEW.credit_note_line_id IS NOT NULL THEN 1 ELSE -1 END;
    key:=coalesce(NEW.credit_note_line_id,NEW.debit_note_line_id);
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2',header||'line') INTO l USING key,NEW.business_id;
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2',header) INTO d USING l.document_id,NEW.business_id;
    IF d.id IS NULL OR l.id IS NULL OR (l.inventory_item_id,d.physical_location_id) IS DISTINCT FROM (NEW.inventory_item_id,NEW.location_id) OR
       NEW.effective_date>(now() AT TIME ZONE 'America/Bogota')::date OR
       NOT EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='open' AND NEW.effective_date BETWEEN start_date AND end_date) OR
       EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='closed' AND end_date>=NEW.effective_date) THEN
        RAISE EXCEPTION 'Invalid physical return source or date' USING ERRCODE='23514'; END IF;
    IF NEW.reversal_of_id IS NOT NULL THEN
        SELECT * INTO r FROM inventory_items_stockmovement WHERE id=NEW.reversal_of_id;
        SELECT effective_date INTO reversal_day FROM ledger_posting WHERE source_id=d.source_id AND reversal_of_id IS NOT NULL AND is_finalized;
        IF r.id IS NULL OR r.reversal_of_id IS NOT NULL OR d.status<>'reversed' OR NEW.effective_date IS DISTINCT FROM reversal_day OR
           (r.business_id,r.inventory_item_id,r.location_id,r.credit_note_line_id,r.debit_note_line_id,r.quantity) IS DISTINCT FROM
           (NEW.business_id,NEW.inventory_item_id,NEW.location_id,NEW.credit_note_line_id,NEW.debit_note_line_id,-NEW.quantity) THEN
            RAISE EXCEPTION 'Invalid physical return reversal' USING ERRCODE='23514'; END IF;
    ELSIF d.status<>'posted' OR d.document_date<>NEW.effective_date OR NEW.quantity<>sign*l.quantity OR
       NOT EXISTS(SELECT 1 FROM inventory_locations_inventorylocation WHERE id=NEW.location_id AND is_active) OR
       NOT EXISTS(SELECT 1 FROM inventory_items_inventoryitem WHERE id=NEW.inventory_item_id AND is_active) THEN
        RAISE EXCEPTION 'Invalid confirmed physical return' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER return_movement_guard BEFORE INSERT ON inventory_items_stockmovement FOR EACH ROW
  WHEN (NEW.credit_note_line_id IS NOT NULL OR NEW.debit_note_line_id IS NOT NULL) EXECUTE FUNCTION exotic_inventory_return_movement_guard();

CREATE FUNCTION exotic_note_inventory_check(header text,note_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE d record; field text; n bigint; layers bigint; reversed_layers bigint; total numeric; physical bigint; reversed_physical bigint;
    cost_source ledger_accountingsource%ROWTYPE; p ledger_posting%ROWTYPE; r ledger_posting%ROWTYPE; sale boolean; bad boolean; expected_count integer; account uuid;
BEGIN
    EXECUTE format('SELECT * FROM %I WHERE id=$1',header) INTO d USING note_key;
    IF d.id IS NULL THEN RETURN; END IF;
    sale:=header='credit_notes_creditnote'; field:=CASE WHEN sale THEN 'credit_note_line_id' ELSE 'debit_note_line_id' END;
    EXECUTE format('SELECT count(*) FROM %I WHERE document_id=$1 AND inventory_item_id IS NOT NULL',header||'line') INTO n USING note_key;
    EXECUTE format('SELECT count(*) FILTER(WHERE v.reversal_of_id IS NULL),count(*) FILTER(WHERE v.reversal_of_id IS NOT NULL),
       coalesce(sum(v.value_base) FILTER(WHERE v.reversal_of_id IS NULL),0) FROM inventory_items_stockcostlayer v JOIN %I l ON l.id=v.%I WHERE l.document_id=$1',header||'line',field)
       INTO layers,reversed_layers,total USING note_key;
    EXECUTE format('SELECT count(*) FILTER(WHERE v.reversal_of_id IS NULL),count(*) FILTER(WHERE v.reversal_of_id IS NOT NULL)
       FROM inventory_items_stockmovement v JOIN %I l ON l.id=v.%I WHERE l.document_id=$1',header||'line',field) INTO physical,reversed_physical USING note_key;
    IF d.status='draft' AND (layers<>0 OR reversed_layers<>0 OR physical<>0 OR reversed_physical<>0) THEN
        RAISE EXCEPTION 'Draft note cannot have inventory movements' USING ERRCODE='23514'; END IF;
    IF d.status IN ('posted','reversed') AND (layers<>n OR (d.physical_location_id IS NOT NULL AND n=0) OR
       physical<>CASE WHEN d.physical_location_id IS NULL THEN 0 ELSE n END OR
       reversed_layers<>CASE WHEN d.status='reversed' THEN layers ELSE 0 END OR
       reversed_physical<>CASE WHEN d.status='reversed' THEN physical ELSE 0 END) THEN
        RAISE EXCEPTION 'Note inventory layers or physical returns incomplete' USING ERRCODE='23514'; END IF;
    IF sale THEN
        SELECT * INTO cost_source FROM ledger_accountingsource WHERE business_id=d.business_id AND document_id=d.id AND kind='inventory_credit_return';
        IF (total>0)<>(cost_source.id IS NOT NULL) THEN RAISE EXCEPTION 'Sales return requires reconciled cost posting' USING ERRCODE='23514'; END IF;
        IF cost_source.id IS NOT NULL THEN
            SELECT * INTO p FROM ledger_posting WHERE source_id=cost_source.id AND reversal_of_id IS NULL AND is_finalized;
            SELECT * INTO r FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized;
            IF p.id IS NULL OR p.effective_date<>d.document_date OR (d.status='reversed')<>(r.id IS NOT NULL) THEN
                RAISE EXCEPTION 'Sales return cost posting status mismatch' USING ERRCODE='23514'; END IF;
            EXECUTE format('WITH layers AS (SELECT v.* FROM inventory_items_stockcostlayer v JOIN %I l ON l.id=v.credit_note_line_id
                 WHERE l.document_id=$1 AND v.reversal_of_id IS NULL AND v.value_base>0),
                 expected AS (SELECT inventory_account_id account_id,value_base debit,0::numeric credit FROM layers
                    UNION ALL SELECT expense_account_id,0,value_base FROM layers),
                 e AS (SELECT account_id,sum(debit) debit,sum(credit) credit FROM expected GROUP BY account_id),
                 a AS (SELECT account_id,sum(debit_base) debit,sum(credit_base) credit FROM ledger_postingline WHERE posting_id=$2 GROUP BY account_id)
                 SELECT EXISTS(SELECT 1 FROM e FULL JOIN a USING(account_id) WHERE (e.debit,e.credit) IS DISTINCT FROM (a.debit,a.credit))
                 OR EXISTS(SELECT 1 FROM layers v WHERE v.posting_id IS DISTINCT FROM $2 OR NOT EXISTS(SELECT 1 FROM ledger_postingline l
                     WHERE l.posting_id=$2 AND l.source_line_id=v.id AND l.account_id=v.inventory_account_id AND l.debit_base=v.value_base))
                 OR EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=$2 AND (currency_id<>$3 OR exchange_rate<>1 OR division_id IS DISTINCT FROM $4)),
                 (SELECT count(*)*2 FROM layers)',header||'line') INTO bad,expected_count USING d.id,p.id,p.base_currency_id,d.division_id;
            IF bad OR (SELECT count(*) FROM ledger_postingline WHERE posting_id=p.id)<>expected_count THEN
                RAISE EXCEPTION 'Sales return cost posting differs from restored layer value' USING ERRCODE='23514'; END IF;
        END IF;
    END IF;
    FOR account IN EXECUTE format('SELECT DISTINCT v.inventory_account_id FROM inventory_items_stockcostlayer v JOIN %I l ON l.id=v.%I WHERE l.document_id=$1',header||'line',field) USING note_key
    LOOP PERFORM exotic_inventory_account_check(d.business_id,account); END LOOP;
END; $$;
ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_prereturn_source_consistency;
CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE;
BEGIN
    IF source_key IS NULL THEN RETURN; END IF;
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF s.kind<>'inventory_credit_return' THEN PERFORM exotic_prereturn_source_consistency(source_key); END IF;
    IF s.kind IN ('credit_note','inventory_credit_return') THEN
        IF NOT EXISTS(SELECT 1 FROM credit_notes_creditnote WHERE id=s.document_id AND business_id=s.business_id) THEN
            RAISE EXCEPTION 'Credit return accounting source lacks note' USING ERRCODE='23514'; END IF;
        PERFORM exotic_note_inventory_check('credit_notes_creditnote',s.document_id);
    ELSIF s.kind='debit_note' THEN PERFORM exotic_note_inventory_check('debit_notes_debitnote',s.document_id); END IF;
END; $$;
CREATE FUNCTION exotic_note_return_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE doc_key uuid; header text;
BEGIN
    IF TG_TABLE_NAME IN ('credit_notes_creditnote','debit_notes_debitnote') THEN doc_key:=NEW.id; header:=TG_TABLE_NAME;
    ELSIF NEW.credit_note_line_id IS NOT NULL THEN
        SELECT document_id INTO doc_key FROM credit_notes_creditnoteline WHERE id=NEW.credit_note_line_id; header:='credit_notes_creditnote';
    ELSIF NEW.debit_note_line_id IS NOT NULL THEN
        SELECT document_id INTO doc_key FROM debit_notes_debitnoteline WHERE id=NEW.debit_note_line_id; header:='debit_notes_debitnote';
    ELSE RETURN NULL; END IF;
    PERFORM exotic_note_inventory_check(header,doc_key); RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER note_return_check AFTER INSERT OR UPDATE ON credit_notes_creditnote DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_note_return_trigger();
CREATE CONSTRAINT TRIGGER note_return_check AFTER INSERT OR UPDATE ON debit_notes_debitnote DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_note_return_trigger();
CREATE CONSTRAINT TRIGGER return_layer_check AFTER INSERT ON inventory_items_stockcostlayer DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
   WHEN (NEW.credit_note_line_id IS NOT NULL OR NEW.debit_note_line_id IS NOT NULL) EXECUTE FUNCTION exotic_note_return_trigger();
CREATE CONSTRAINT TRIGGER return_movement_check AFTER INSERT ON inventory_items_stockmovement DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
   WHEN (NEW.credit_note_line_id IS NOT NULL OR NEW.debit_note_line_id IS NOT NULL) EXECUTE FUNCTION exotic_note_return_trigger();
'''


REVERSE = r'''
DROP TRIGGER return_layer_check ON inventory_items_stockcostlayer;
DROP TRIGGER return_movement_check ON inventory_items_stockmovement;
DROP TRIGGER note_return_check ON credit_notes_creditnote;
DROP TRIGGER note_return_check ON debit_notes_debitnote;
DROP FUNCTION exotic_note_return_trigger();
DROP FUNCTION exotic_source_consistency(uuid);
ALTER FUNCTION exotic_prereturn_source_consistency RENAME TO exotic_source_consistency;
DROP FUNCTION exotic_note_inventory_check(text,uuid);
DROP TRIGGER return_movement_guard ON inventory_items_stockmovement;
DROP FUNCTION exotic_inventory_return_movement_guard();
DROP TRIGGER return_layer_guard ON inventory_items_stockcostlayer;
DROP FUNCTION exotic_inventory_return_layer_guard();
CREATE OR REPLACE FUNCTION exotic_note_source_check(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; p ledger_posting%ROWTYPE; d record; totals record; i record;
    header text; lines text; invoice_table text; cash_table text; sale boolean; control numeric; fx_position integer; invalid boolean; net_base numeric;
BEGIN
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF s.kind='credit_note' THEN
        header:='credit_notes_creditnote'; invoice_table:='sales_invoices_salesinvoice'; cash_table:='receipts_receipt'; sale:=true;
    ELSIF s.kind='debit_note' THEN
        header:='debit_notes_debitnote'; invoice_table:='purchase_invoices_purchaseinvoice'; cash_table:='payments_payment'; sale:=false;
    ELSE RAISE EXCEPTION 'Unexpected accounting note kind' USING ERRCODE='23514'; END IF;
    lines:=header||'line';
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2 AND source_id=$3',header) INTO d USING s.document_id,s.business_id,s.id;
    SELECT * INTO p FROM ledger_posting WHERE source_id=s.id AND reversal_of_id IS NULL AND is_finalized;
    IF d.id IS NULL OR p.id IS NULL OR d.status NOT IN ('posted','reversed') OR d.document_date<>p.effective_date OR
        d.description<>p.description OR d.party_id IS NULL OR d.currency_id IS NULL OR d.control_account_id IS NULL OR
        (d.status='reversed') IS DISTINCT FROM EXISTS(SELECT 1 FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized) THEN
        RAISE EXCEPTION 'Note header or source is inconsistent' USING ERRCODE='23514';
    END IF;
    IF d.invoice_id IS NOT NULL THEN
        EXECUTE format('SELECT * FROM %I WHERE id=$1',invoice_table) INTO i USING d.invoice_id;
        IF i.id IS NULL OR (d.party_id,d.currency_id,d.control_account_id) IS DISTINCT FROM (i.party_id,i.currency_id,i.control_account_id) OR d.document_date<i.document_date THEN
            RAISE EXCEPTION 'Note and linked invoice disagree' USING ERRCODE='23514';
        END IF;
    ELSIF d.applied_amount<>0 OR d.applied_base<>0 THEN
        RAISE EXCEPTION 'Unlinked note cannot allocate to invoice' USING ERRCODE='23514';
    END IF;
    IF (d.applied_amount=0)<>(d.applied_base=0) OR (d.total=d.applied_amount)<>(d.unallocated_base=0)
       OR d.unallocated_base<>round(d.total_base*(d.total-d.applied_amount)/d.total,p.base_decimal_places)
       OR d.exchange_difference_base<>d.applied_base+d.unallocated_base-d.total_base THEN
        RAISE EXCEPTION 'Note application or base credit is inconsistent' USING ERRCODE='23514';
    END IF;
    control:=d.applied_base+d.unallocated_base;
    IF control<=0 OR NOT EXISTS(SELECT 1 FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id WHERE l.posting_id=p.id AND l.source_line_id=d.id
       AND l.account_id=d.control_account_id AND l.currency_id=p.base_currency_id AND a.role=CASE WHEN sale THEN 'receivable' ELSE 'payable' END
       AND (CASE WHEN sale THEN credit ELSE debit END)=control AND (CASE WHEN sale THEN debit ELSE credit END)=0) THEN
        RAISE EXCEPTION 'Note control account differs from posting' USING ERRCODE='23514';
    END IF;
    EXECUTE format('SELECT count(*) n,coalesce(sum(subtotal),0) subtotal,coalesce(sum(tax_total),0) tax,coalesce(sum(total),0) total FROM %I WHERE document_id=$1',lines) INTO totals USING d.id;
    IF totals.n=0 OR (d.subtotal,d.tax_total) IS DISTINCT FROM (totals.subtotal,totals.tax) THEN
        RAISE EXCEPTION 'Note has inconsistent line totals' USING ERRCODE='23514';
    END IF;
    PERFORM exotic_commercial_tax_check(lines,d.id,d.currency_id,d.document_date,d.amount_includes_tax);
    PERFORM exotic_withholding_check(d.currency_id,totals.total,d.withholding_percent,d.withholding_amount,d.withholding_total,d.total);
    IF d.withholding_total>0 AND NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=d.withholding_account_id AND role='tax') THEN
        RAISE EXCEPTION 'Note withholding requires a tax account' USING ERRCODE='23514';
    END IF;
    IF d.exchange_difference_base<>0 THEN
        SELECT max(position) INTO fx_position FROM ledger_postingline WHERE posting_id=p.id;
        IF NOT EXISTS(SELECT 1 FROM ledger_postingline l JOIN ledger_account a ON a.id=l.account_id JOIN ledger_accountgroup g ON g.id=a.group_id
            WHERE l.posting_id=p.id AND l.position=fx_position AND l.source_line_id<>d.id AND l.account_id=d.exchange_difference_account_id
              AND l.currency_id=p.base_currency_id AND a.role='general' AND g.kind IN ('income','expense')
              AND (CASE WHEN sale THEN l.debit-l.credit ELSE l.credit-l.debit END)=d.exchange_difference_base) THEN
            RAISE EXCEPTION 'Note exchange difference differs from posting' USING ERRCODE='23514';
        END IF;
    ELSIF d.exchange_difference_account_id IS NOT NULL THEN RAISE EXCEPTION 'Unexpected note exchange account' USING ERRCODE='23514'; END IF;
    EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I x WHERE x.document_id=$1 AND (x.inventory_item_id IS NOT NULL OR x.account_id IS NULL OR NOT EXISTS(
             SELECT 1 FROM ledger_account a JOIN ledger_accountgroup g ON g.id=a.group_id WHERE a.id=x.account_id AND a.role=''general''
             AND (($4 AND g.kind=''income'') OR (NOT $4 AND g.kind IN (''asset'',''expense''))))
           OR (x.subtotal>0 AND NOT EXISTS(SELECT 1 FROM ledger_postingline l WHERE l.posting_id=$2 AND l.source_line_id=x.id
             AND l.account_id=x.account_id AND l.currency_id=$3 AND (CASE WHEN $4 THEN l.debit ELSE l.credit END)=x.subtotal))))',lines)
       INTO invalid USING d.id,p.id,d.currency_id,sale;
    IF invalid THEN RAISE EXCEPTION 'Note commercial account or line differs from posting' USING ERRCODE='23514'; END IF;
    EXECUTE format('WITH expected AS (
        SELECT account_id,subtotal signed FROM %I WHERE document_id=$1 AND subtotal<>0
        UNION ALL SELECT (c->>''account_id'')::uuid,(c->>''amount'')::numeric FROM %I x CROSS JOIN LATERAL jsonb_array_elements(coalesce(x.tax_detail->''components'',''[]''::jsonb)) c
          WHERE x.document_id=$1 AND (c->>''amount'')::numeric<>0
        UNION ALL SELECT (tax_detail->>''reverse_charge_account_id'')::uuid,-tax_total FROM %I WHERE document_id=$1 AND coalesce((tax_detail->>''reverse_charge'')::boolean,false) AND tax_total<>0
        UNION ALL SELECT $5::uuid,-$6::numeric WHERE $6::numeric<>0),
      e AS(SELECT account_id,sum(greatest(signed,0)) pos,sum(greatest(-signed,0)) neg FROM expected GROUP BY account_id),
      a AS(SELECT account_id,sum(CASE WHEN $4 THEN debit ELSE credit END) pos,sum(CASE WHEN $4 THEN credit ELSE debit END) neg FROM ledger_postingline
           WHERE posting_id=$2 AND source_line_id<>$1 AND ($7::int IS NULL OR position<>$7) AND currency_id=$3 GROUP BY account_id)
      SELECT EXISTS(SELECT 1 FROM e FULL JOIN a USING(account_id) WHERE e.pos IS DISTINCT FROM a.pos OR e.neg IS DISTINCT FROM a.neg)',lines,lines,lines)
      INTO invalid USING d.id,p.id,d.currency_id,sale,d.withholding_account_id,d.withholding_total,fx_position;
    SELECT coalesce(sum(CASE WHEN sale THEN debit_base-credit_base ELSE credit_base-debit_base END),0) INTO net_base FROM ledger_postingline
        WHERE posting_id=p.id AND source_line_id<>d.id AND (fx_position IS NULL OR position<>fx_position);
    IF invalid OR net_base<>d.total_base OR EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND source_line_id<>d.id
        AND (fx_position IS NULL OR position<>fx_position) AND (currency_id<>d.currency_id OR exchange_rate<>d.exchange_rate)) THEN
        RAISE EXCEPTION 'Note tax and commercial postings disagree' USING ERRCODE='23514';
    END IF;
    IF d.invoice_id IS NOT NULL THEN PERFORM exotic_invoice_allocations(invoice_table,cash_table||'allocation',cash_table,d.invoice_id); END IF;
END; $$;


CREATE OR REPLACE FUNCTION exotic_fifo_allocation_check(layer_key uuid) RETURNS void LANGUAGE plpgsql AS $$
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

DROP TRIGGER cost_layer_check ON inventory_items_stockcostlayer;
CREATE CONSTRAINT TRIGGER cost_layer_check AFTER INSERT ON inventory_items_stockcostlayer DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
  WHEN (NEW.adjustment_id IS NULL) EXECUTE FUNCTION exotic_cost_layer_check();
DROP TRIGGER stock_movement_guard ON inventory_items_stockmovement;
CREATE TRIGGER stock_movement_guard BEFORE INSERT ON inventory_items_stockmovement FOR EACH ROW
  WHEN (NEW.write_off_line_id IS NULL) EXECUTE FUNCTION exotic_stock_movement_guard();
DROP TRIGGER stock_cost_guard ON inventory_items_stockcostlayer;
CREATE TRIGGER stock_cost_guard BEFORE INSERT ON inventory_items_stockcostlayer FOR EACH ROW
  WHEN (NEW.adjustment_id IS NULL) EXECUTE FUNCTION exotic_stock_cost_guard();
ALTER TABLE credit_notes_creditnoteline DROP CONSTRAINT return_invoice_line_scope,DROP CONSTRAINT return_invoice_line_required,
    ADD CONSTRAINT credit_notes_creditnoteline_financial_only CHECK(inventory_item_id IS NULL);
ALTER TABLE debit_notes_debitnoteline DROP CONSTRAINT return_invoice_line_scope,DROP CONSTRAINT return_invoice_line_required,
    ADD CONSTRAINT debit_notes_debitnoteline_financial_only CHECK(inventory_item_id IS NULL);
ALTER TABLE credit_notes_creditnote DROP CONSTRAINT scope_return_location;
ALTER TABLE debit_notes_debitnote DROP CONSTRAINT scope_return_location;
DROP INDEX stock_original_credit_return_line;
DROP INDEX stock_original_debit_return_line;
ALTER TABLE inventory_items_stockmovement DROP CONSTRAINT return_movement_scope_credit,DROP CONSTRAINT return_movement_scope_debit;
ALTER TABLE inventory_items_stockcostlayer DROP CONSTRAINT return_layer_scope_original,DROP CONSTRAINT return_layer_scope_credit,DROP CONSTRAINT return_layer_scope_debit;
'''


class Migration(migrations.Migration):
    dependencies = [('inventory_items','0020_remove_stockcostlayer_stock_cost_one_source_and_more'),
                    ('ledger','0012_alter_accountingsource_kind_and_more')]
    operations = [migrations.RunSQL(SQL,REVERSE)]
