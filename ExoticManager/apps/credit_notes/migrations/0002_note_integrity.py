from django.db import migrations

scope = []
deferred = []
unscope = []
for module, model, party, invoice in (
    ('credit_notes', 'creditnote', 'customers_customer', 'sales_invoices_salesinvoice'),
    ('debit_notes', 'debitnote', 'suppliers_supplier', 'purchase_invoices_purchaseinvoice'),
):
    header = f'{module}_{model}'
    line = header + 'line'
    relations = {
        header: {'party': party, 'invoice': invoice, 'source': 'ledger_accountingsource', 'currency': 'currencies_businesscurrency',
                 'division': 'divisions_division', 'control_account': 'ledger_account', 'withholding_account': 'ledger_account',
                 'exchange_difference_account': 'ledger_account'},
        line: {'document': header, 'inventory_item': 'inventory_items_inventoryitem', 'non_inventory_item': 'non_inventory_items_noninventoryitem',
               'account': 'ledger_account', 'tax_code': 'taxes_taxcode', 'tax_rate': 'taxes_taxrate'},
    }
    for table, fields in relations.items():
        for field, target in fields.items():
            constraint = f'scope_{table}_{field}'
            scope.append(f'ALTER TABLE {table} ADD CONSTRAINT {constraint} FOREIGN KEY(business_id,{field}_id) REFERENCES {target}(business_id,id);')
            unscope.insert(0, f'ALTER TABLE {table} DROP CONSTRAINT {constraint};')
        scope.append(f'CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();')
        unscope.insert(0, f'DROP TRIGGER exotic_migration_scope ON {table};')
    for table, columns in (
        (header, ['subtotal','tax_total','total','total_base','exchange_rate','withholding_percent','withholding_amount','withholding_total',
                  'applied_amount','applied_base','unallocated_base','exchange_difference_base']),
        (line, ['quantity','unit_price','discount_percent','discount_amount','subtotal','tax_total','total']),
    ):
        finite = ' AND '.join(f"{field}::text NOT IN ('NaN','Infinity','-Infinity')" for field in columns)
        scope.append(f'ALTER TABLE {table} ADD CONSTRAINT {table}_finite CHECK ({finite});')
        unscope.insert(0, f'ALTER TABLE {table} DROP CONSTRAINT {table}_finite;')
    scope.append(f'ALTER TABLE {line} ADD CONSTRAINT {line}_financial_only CHECK(inventory_item_id IS NULL);')
    unscope.insert(0, f'ALTER TABLE {line} DROP CONSTRAINT {line}_financial_only;')
    scope.append(f"CREATE TRIGGER trade_header_guard BEFORE INSERT OR UPDATE OR DELETE ON {header} FOR EACH ROW EXECUTE FUNCTION exotic_trade_header_guard('note');")
    scope.append(f"CREATE TRIGGER trade_line_guard BEFORE INSERT OR UPDATE OR DELETE ON {line} FOR EACH ROW EXECUTE FUNCTION exotic_trade_line_guard('{header}');")
    deferred.append(f'CREATE CONSTRAINT TRIGGER trade_document_check AFTER INSERT OR UPDATE ON {header} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_note_document_check();')
    unscope[:0] = [f'DROP TRIGGER trade_document_check ON {header};', f'DROP TRIGGER trade_line_guard ON {line};', f'DROP TRIGGER trade_header_guard ON {header};']

SQL = r'''
ALTER FUNCTION exotic_invoice_allocations(text,text,text,uuid) RENAME TO exotic_prenote_invoice_allocations;
CREATE FUNCTION exotic_invoice_allocations(invoice_table text,allocation_table text,cash_table text,invoice_key uuid)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE i record; notes_table text; t record; invalid boolean;
BEGIN
    PERFORM exotic_prenote_invoice_allocations(invoice_table,allocation_table,cash_table,invoice_key);
    EXECUTE format('SELECT * FROM %I WHERE id=$1',invoice_table) INTO i USING invoice_key;
    IF i.id IS NULL THEN RETURN; END IF;
    notes_table:=CASE WHEN invoice_table='sales_invoices_salesinvoice' THEN 'credit_notes_creditnote' ELSE 'debit_notes_debitnote' END;
    EXECUTE format('WITH moves AS (
        SELECT a.invoice_amount amount,a.base_amount base FROM %I a JOIN %I d ON d.id=a.document_id WHERE a.invoice_id=$1 AND d.status=''posted''
        UNION ALL SELECT applied_amount,applied_base FROM %I WHERE invoice_id=$1 AND status=''posted''
      ) SELECT coalesce(sum(amount),0) amount,coalesce(sum(base),0) base FROM moves',allocation_table,cash_table,notes_table) INTO t USING invoice_key;
    IF t.amount>i.total OR t.base>i.total_base OR (t.amount>0 AND i.status<>'posted')
       OR (t.amount=i.total AND t.base<>i.total_base) OR (t.amount<i.total AND t.base>=i.total_base AND i.status='posted') THEN
        RAISE EXCEPTION 'Combined notes and cash exceed invoice carrying balance' USING ERRCODE='23514';
    END IF;
    EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I n WHERE n.invoice_id=$1 AND n.status=''posted'' AND
      (n.party_id IS DISTINCT FROM $2 OR n.currency_id IS DISTINCT FROM $3 OR n.control_account_id IS DISTINCT FROM $4 OR n.document_date<$5 OR $6<>''posted''))',notes_table)
      INTO invalid USING invoice_key,i.party_id,i.currency_id,i.control_account_id,i.document_date,i.status;
    IF invalid THEN RAISE EXCEPTION 'Linked note disagrees with invoice' USING ERRCODE='23514'; END IF;
    EXECUTE format('WITH moves AS (
        SELECT d.document_date effective_day,a.invoice_amount amount,a.base_amount base FROM %I a JOIN %I d ON d.id=a.document_id WHERE a.invoice_id=$1 AND d.status IN (''posted'',''reversed'')
        UNION ALL SELECT p.effective_date,-a.invoice_amount,-a.base_amount FROM %I a JOIN %I d ON d.id=a.document_id JOIN ledger_posting p ON p.source_id=d.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE a.invoice_id=$1 AND d.status=''reversed''
        UNION ALL SELECT document_date,applied_amount,applied_base FROM %I WHERE invoice_id=$1 AND status IN (''posted'',''reversed'')
        UNION ALL SELECT p.effective_date,-n.applied_amount,-n.applied_base FROM %I n JOIN ledger_posting p ON p.source_id=n.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE n.invoice_id=$1 AND n.status=''reversed''
      ), daily AS(SELECT effective_day,sum(amount) amount,sum(base) base FROM moves GROUP BY effective_day),
        balances AS(SELECT effective_day,sum(amount) OVER(ORDER BY effective_day) amount,sum(base) OVER(ORDER BY effective_day) base FROM daily)
      SELECT EXISTS(SELECT 1 FROM balances WHERE amount<0 OR amount>$2 OR base<0 OR base>$3 OR (amount=$2 AND base<>$3) OR (amount=0 AND base<>0))
      OR ($4 AND EXISTS(SELECT 1 FROM moves WHERE effective_day>(SELECT effective_date FROM ledger_posting WHERE source_id=$5 AND reversal_of_id IS NOT NULL AND is_finalized)))',
      allocation_table,cash_table,allocation_table,cash_table,notes_table,notes_table) INTO invalid USING invoice_key,i.total,i.total_base,i.status='reversed',i.source_id;
    IF invalid THEN RAISE EXCEPTION 'Historical note and cash application balance invalid' USING ERRCODE='23514'; END IF;
END; $$;

CREATE FUNCTION exotic_note_source_check(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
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

CREATE FUNCTION exotic_note_document_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source_key uuid; expected_kind text;
BEGIN
    EXECUTE format('SELECT source_id FROM %I WHERE id=$1',TG_TABLE_NAME) INTO source_key USING NEW.id;
    IF source_key IS NOT NULL THEN
        expected_kind:=CASE WHEN TG_TABLE_NAME='credit_notes_creditnote' THEN 'credit_note' ELSE 'debit_note' END;
        IF NOT EXISTS(SELECT 1 FROM ledger_accountingsource WHERE id=source_key AND business_id=NEW.business_id AND kind=expected_kind AND document_id=NEW.id) THEN
            RAISE EXCEPTION 'Note source kind or identity is invalid' USING ERRCODE='23514';
        END IF;
        PERFORM exotic_note_source_check(source_key);
    END IF;
    RETURN NULL;
END; $$;

ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_prenote_source_consistency;
CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS(SELECT 1 FROM ledger_accountingsource WHERE id=source_key AND kind IN ('credit_note','debit_note')) THEN
        PERFORM exotic_note_source_check(source_key);
    ELSE PERFORM exotic_prenote_source_consistency(source_key); END IF;
END; $$;
'''

REVERSE = '''
DROP FUNCTION exotic_source_consistency(uuid);
ALTER FUNCTION exotic_prenote_source_consistency(uuid) RENAME TO exotic_source_consistency;
DROP FUNCTION exotic_note_document_check();
DROP FUNCTION exotic_note_source_check(uuid);
DROP FUNCTION exotic_invoice_allocations(text,text,text,uuid);
ALTER FUNCTION exotic_prenote_invoice_allocations(text,text,text,uuid) RENAME TO exotic_invoice_allocations;
'''


class Migration(migrations.Migration):
    dependencies = [('credit_notes','0001_initial'),('debit_notes','0001_initial'),('inter_account_transfers','0002_transfer_integrity')]
    operations = [migrations.RunSQL('\n'.join(scope)+SQL+'\n'+'\n'.join(deferred),'\n'.join(unscope)+REVERSE)]
