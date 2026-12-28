from django.db import migrations

scope, reverse_scope, deferred = [], [], []
for module, model, invoice in (('credit_notes','creditnote','sales_invoices_salesinvoice'),('debit_notes','debitnote','purchase_invoices_purchaseinvoice')):
    table=f'{module}_{model}application'
    for field,target in {'note':f'{module}_{model}','invoice':invoice,'bank_account':'bank_and_cash_accounts_bankaccount',
                         'source':'ledger_accountingsource','exchange_difference_account':'ledger_account'}.items():
        name=f'scope_{table}_{field}'
        scope.append(f'ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY(business_id,{field}_id) REFERENCES {target}(business_id,id);')
        reverse_scope.insert(0,f'ALTER TABLE {table} DROP CONSTRAINT {name};')
    finite=' AND '.join(f"{field}::text NOT IN ('NaN','Infinity','-Infinity')" for field in ('amount','note_base','settlement_amount','settlement_base','exchange_difference_base'))
    scope.append(f'ALTER TABLE {table} ADD CONSTRAINT {table}_finite CHECK ({finite});')
    reverse_scope.insert(0,f'ALTER TABLE {table} DROP CONSTRAINT {table}_finite;')
    deferred.extend([f'CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();',
                     f'CREATE TRIGGER note_application_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_note_application_guard();',
                     f'CREATE CONSTRAINT TRIGGER note_application_check AFTER INSERT OR UPDATE ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_note_application_trigger();'])
    reverse_scope[:0]=[f'DROP TRIGGER note_application_check ON {table};',f'DROP TRIGGER note_application_guard ON {table};',f'DROP TRIGGER exotic_migration_scope ON {table};']

SQL=r'''
CREATE FUNCTION exotic_note_credit_check(note_table text,note_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE n record; t record; invalid boolean; app_table text:=note_table||'application';
BEGIN
    EXECUTE format('SELECT * FROM %I WHERE id=$1',note_table) INTO n USING note_key;
    IF n.id IS NULL THEN RETURN; END IF;
    EXECUTE format('SELECT coalesce(sum(amount),0) amount,coalesce(sum(note_base),0) base FROM %I WHERE note_id=$1 AND reversal_date IS NULL',app_table) INTO t USING note_key;
    IF t.amount>n.total-n.applied_amount OR t.base>n.unallocated_base OR (t.amount>0 AND n.status<>'posted') OR
       (t.amount=n.total-n.applied_amount AND t.base<>n.unallocated_base) OR
       (t.amount<n.total-n.applied_amount AND t.base>=n.unallocated_base AND n.status<>'draft') THEN
        RAISE EXCEPTION 'Note applications exceed remaining credit' USING ERRCODE='23514';
    END IF;
    EXECUTE format('WITH moves AS(SELECT effective_date effective_day,amount,note_base base FROM %I WHERE note_id=$1
      UNION ALL SELECT reversal_date,-amount,-note_base FROM %I WHERE note_id=$1 AND reversal_date IS NOT NULL),
      daily AS(SELECT effective_day,sum(amount) amount,sum(base) base FROM moves GROUP BY effective_day),
      balances AS(SELECT effective_day,sum(amount) OVER(ORDER BY effective_day) amount,sum(base) OVER(ORDER BY effective_day) base FROM daily)
      SELECT EXISTS(SELECT 1 FROM balances WHERE amount<0 OR amount>$2 OR base<0 OR base>$3 OR (amount=$2 AND base<>$3) OR (amount=0 AND base<>0))
       OR ($4 AND EXISTS(SELECT 1 FROM moves WHERE effective_day>(SELECT effective_date FROM ledger_posting WHERE source_id=$5 AND reversal_of_id IS NOT NULL AND is_finalized)))',app_table,app_table)
       INTO invalid USING note_key,n.total-n.applied_amount,n.unallocated_base,n.status='reversed',n.source_id;
    IF invalid THEN RAISE EXCEPTION 'Historical note credit applications invalid' USING ERRCODE='23514'; END IF;
END; $$;

ALTER FUNCTION exotic_invoice_allocations(text,text,text,uuid) RENAME TO exotic_preapplication_invoice_allocations;
CREATE FUNCTION exotic_invoice_allocations(invoice_table text,allocation_table text,cash_table text,invoice_key uuid)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE i record; nt text; ap text; invalid boolean; t record;
BEGIN
    PERFORM exotic_preapplication_invoice_allocations(invoice_table,allocation_table,cash_table,invoice_key);
    EXECUTE format('SELECT * FROM %I WHERE id=$1',invoice_table) INTO i USING invoice_key;
    IF i.id IS NULL THEN RETURN; END IF;
    nt:=CASE WHEN invoice_table='sales_invoices_salesinvoice' THEN 'credit_notes_creditnote' ELSE 'debit_notes_debitnote' END; ap:=nt||'application';
    EXECUTE format('WITH moves AS(SELECT a.invoice_amount amount,a.base_amount base FROM %I a JOIN %I d ON d.id=a.document_id WHERE a.invoice_id=$1 AND d.status=''posted''
      UNION ALL SELECT applied_amount,applied_base FROM %I WHERE invoice_id=$1 AND status=''posted''
      UNION ALL SELECT settlement_amount,settlement_base FROM %I WHERE invoice_id=$1 AND reversal_date IS NULL)
      SELECT coalesce(sum(amount),0) amount,coalesce(sum(base),0) base FROM moves',allocation_table,cash_table,nt,ap) INTO t USING invoice_key;
    IF t.amount>i.total OR t.base>i.total_base OR (t.amount>0 AND i.status<>'posted') OR
       (t.amount=i.total AND t.base<>i.total_base) OR (t.amount<i.total AND t.base>=i.total_base AND i.status='posted') THEN
        RAISE EXCEPTION 'Invoice balance exhausted by credit applications' USING ERRCODE='23514';
    END IF;
    EXECUTE format('WITH moves AS(
      SELECT d.document_date effective_day,a.invoice_amount amount,a.base_amount base FROM %I a JOIN %I d ON d.id=a.document_id WHERE a.invoice_id=$1 AND d.status IN (''posted'',''reversed'')
      UNION ALL SELECT p.effective_date,-a.invoice_amount,-a.base_amount FROM %I a JOIN %I d ON d.id=a.document_id JOIN ledger_posting p ON p.source_id=d.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE a.invoice_id=$1 AND d.status=''reversed''
      UNION ALL SELECT document_date,applied_amount,applied_base FROM %I WHERE invoice_id=$1 AND status IN (''posted'',''reversed'')
      UNION ALL SELECT p.effective_date,-n.applied_amount,-n.applied_base FROM %I n JOIN ledger_posting p ON p.source_id=n.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE n.invoice_id=$1 AND n.status=''reversed''
      UNION ALL SELECT effective_date,settlement_amount,settlement_base FROM %I WHERE invoice_id=$1
      UNION ALL SELECT reversal_date,-settlement_amount,-settlement_base FROM %I WHERE invoice_id=$1 AND reversal_date IS NOT NULL),
      daily AS(SELECT effective_day,sum(amount) amount,sum(base) base FROM moves GROUP BY effective_day),
      balances AS(SELECT effective_day,sum(amount) OVER(ORDER BY effective_day) amount,sum(base) OVER(ORDER BY effective_day) base FROM daily)
      SELECT EXISTS(SELECT 1 FROM balances WHERE amount<0 OR amount>$2 OR base<0 OR base>$3 OR (amount=$2 AND base<>$3) OR (amount=0 AND base<>0))
      OR ($4 AND EXISTS(SELECT 1 FROM moves WHERE effective_day>(SELECT effective_date FROM ledger_posting WHERE source_id=$5 AND reversal_of_id IS NOT NULL AND is_finalized)))',
      allocation_table,cash_table,allocation_table,cash_table,nt,nt,ap,ap) INTO invalid USING invoice_key,i.total,i.total_base,i.status='reversed',i.source_id;
    IF invalid THEN RAISE EXCEPTION 'Historical invoice credit applications invalid' USING ERRCODE='23514'; END IF;
END; $$;

CREATE FUNCTION exotic_note_application_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n record; i record; b bank_and_cash_accounts_bankaccount%ROWTYPE; note_table text; invoice_table text;
    effective_day date; destination_currency uuid; note_places integer; destination_places integer;
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='DELETE' THEN OLD.business_id ELSE NEW.business_id END);
    IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Credit application is immutable' USING ERRCODE='23514'; END IF;
    IF TG_OP='INSERT' THEN
        IF NEW.reversal_date IS NOT NULL THEN RAISE EXCEPTION 'Application must start without reversal' USING ERRCODE='23514'; END IF;
        effective_day:=NEW.effective_date;
    ELSE
        IF OLD.reversal_date IS NOT NULL OR NEW.reversal_date IS NULL OR
           (to_jsonb(NEW)-ARRAY['reversal_date','reversal_reason','updated_at']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['reversal_date','reversal_reason','updated_at']) THEN
            RAISE EXCEPTION 'Application accepts only a single historical reversal' USING ERRCODE='23514';
        END IF;
        effective_day:=NEW.reversal_date;
    END IF;
    IF NOT EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='open' AND effective_day BETWEEN start_date AND end_date)
       OR EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id AND status='closed' AND end_date>=effective_day) THEN
        RAISE EXCEPTION 'Application requires an open accounting date' USING ERRCODE='23514';
    END IF;
    note_table:=CASE WHEN TG_TABLE_NAME='credit_notes_creditnoteapplication' THEN 'credit_notes_creditnote' ELSE 'debit_notes_debitnote' END;
    invoice_table:=CASE WHEN TG_TABLE_NAME='credit_notes_creditnoteapplication' THEN 'sales_invoices_salesinvoice' ELSE 'purchase_invoices_purchaseinvoice' END;
    EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2',note_table) INTO n USING NEW.note_id,NEW.business_id;
    IF n.id IS NULL OR n.status<>'posted' OR n.document_date>NEW.effective_date THEN RAISE EXCEPTION 'Application must reference a posted note' USING ERRCODE='23514'; END IF;
    IF NEW.invoice_id IS NOT NULL THEN
        EXECUTE format('SELECT * FROM %I WHERE id=$1 AND business_id=$2',invoice_table) INTO i USING NEW.invoice_id,NEW.business_id;
        IF i.id IS NULL OR i.status<>'posted' OR i.party_id IS DISTINCT FROM n.party_id OR i.document_date>NEW.effective_date THEN
            RAISE EXCEPTION 'Application invoice disagrees with note' USING ERRCODE='23514';
        END IF;
        destination_currency:=i.currency_id;
    ELSE
        SELECT * INTO b FROM bank_and_cash_accounts_bankaccount WHERE id=NEW.bank_account_id AND business_id=NEW.business_id;
        IF NOT FOUND OR (TG_OP='INSERT' AND NOT b.is_active) THEN RAISE EXCEPTION 'Refund bank is invalid' USING ERRCODE='23514'; END IF;
        destination_currency:=b.currency_id;
    END IF;
    SELECT c.decimal_places INTO note_places FROM currencies_businesscurrency bc JOIN currencies_currency c ON c.code=bc.currency_id WHERE bc.id=n.currency_id;
    SELECT c.decimal_places INTO destination_places FROM currencies_businesscurrency bc JOIN currencies_currency c ON c.code=bc.currency_id WHERE bc.id=destination_currency;
    IF round(NEW.amount,note_places)<>NEW.amount OR round(NEW.settlement_amount,destination_places)<>NEW.settlement_amount
       OR (n.currency_id=destination_currency AND NEW.amount<>NEW.settlement_amount) THEN
        RAISE EXCEPTION 'Application violates currency precision or amount' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE FUNCTION exotic_note_application_check(app_table text,app_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE a record; n record; i record; b bank_and_cash_accounts_bankaccount%ROWTYPE; s ledger_accountingsource%ROWTYPE; p ledger_posting%ROWTYPE;
    note_table text; invoice_table text; cash_table text; expected_kind text; sale boolean; destination_account uuid; destination_currency uuid;
    destination_amount numeric; diff numeric; expected_lines int; reverse_day date; precision_value integer;
BEGIN
    sale:=app_table='credit_notes_creditnoteapplication';
    note_table:=CASE WHEN sale THEN 'credit_notes_creditnote' ELSE 'debit_notes_debitnote' END;
    invoice_table:=CASE WHEN sale THEN 'sales_invoices_salesinvoice' ELSE 'purchase_invoices_purchaseinvoice' END;
    cash_table:=CASE WHEN sale THEN 'receipts_receipt' ELSE 'payments_payment' END;
    expected_kind:=CASE WHEN sale THEN 'credit_note_application' ELSE 'debit_note_application' END;
    EXECUTE format('SELECT * FROM %I WHERE id=$1',app_table) INTO a USING app_key;
    IF a.id IS NULL THEN RETURN; END IF;
    EXECUTE format('SELECT * FROM %I WHERE id=$1',note_table) INTO n USING a.note_id;
    IF a.invoice_id IS NOT NULL THEN
        EXECUTE format('SELECT * FROM %I WHERE id=$1',invoice_table) INTO i USING a.invoice_id;
        destination_account:=i.control_account_id; destination_amount:=a.settlement_base;
        PERFORM exotic_invoice_allocations(invoice_table,cash_table||'allocation',cash_table,i.id);
    ELSE
        SELECT * INTO b FROM bank_and_cash_accounts_bankaccount WHERE id=a.bank_account_id;
        destination_account:=b.account_id; destination_currency:=b.currency_id; destination_amount:=a.settlement_amount;
    END IF;
    SELECT c.decimal_places INTO precision_value FROM businesses_business x JOIN currencies_currency c ON c.code=x.currency_code WHERE x.id=a.business_id;
    diff:=a.settlement_base-a.note_base;
    IF a.exchange_difference_base<>diff OR round(a.note_base,precision_value)<>a.note_base OR round(a.settlement_base,precision_value)<>a.settlement_base THEN
        RAISE EXCEPTION 'Application carrying value is inconsistent' USING ERRCODE='23514';
    END IF;
    PERFORM exotic_note_credit_check(note_table,n.id);
    IF a.source_id IS NULL THEN
        IF a.invoice_id IS NULL OR destination_account IS DISTINCT FROM n.control_account_id OR diff<>0 OR a.exchange_difference_account_id IS NOT NULL THEN
            RAISE EXCEPTION 'Application without a posting must offset equal carrying values' USING ERRCODE='23514';
        END IF;
        RETURN;
    END IF;
    SELECT * INTO s FROM ledger_accountingsource WHERE id=a.source_id;
    SELECT * INTO p FROM ledger_posting WHERE source_id=a.source_id AND reversal_of_id IS NULL AND is_finalized;
    SELECT effective_date INTO reverse_day FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized;
    IF s.kind IS DISTINCT FROM expected_kind OR s.document_id IS DISTINCT FROM a.id OR s.business_id IS DISTINCT FROM a.business_id OR p.id IS NULL
       OR p.effective_date<>a.effective_date OR p.description<>a.description OR reverse_day IS DISTINCT FROM a.reversal_date THEN
        RAISE EXCEPTION 'Credit application source disagrees with posting' USING ERRCODE='23514';
    END IF;
    destination_currency:=coalesce(destination_currency,p.base_currency_id);
    expected_lines:=2+(CASE WHEN diff<>0 THEN 1 ELSE 0 END);
    IF NOT EXISTS(SELECT 1 FROM ledger_postingline l WHERE l.posting_id=p.id AND l.position=1 AND l.source_line_id=a.id
        AND l.account_id=n.control_account_id AND l.currency_id=p.base_currency_id AND (CASE WHEN sale THEN debit ELSE credit END)=a.note_base)
       OR NOT EXISTS(SELECT 1 FROM ledger_postingline l WHERE l.posting_id=p.id AND l.position=2 AND l.account_id=destination_account
        AND l.currency_id=destination_currency AND (CASE WHEN sale THEN credit ELSE debit END)=destination_amount
        AND (CASE WHEN sale THEN credit_base ELSE debit_base END)=a.settlement_base)
       OR (SELECT count(*) FROM ledger_postingline WHERE posting_id=p.id)<>expected_lines
       OR (diff=0 AND a.exchange_difference_account_id IS NOT NULL)
       OR (diff<>0 AND NOT EXISTS(SELECT 1 FROM ledger_postingline l JOIN ledger_account x ON x.id=l.account_id JOIN ledger_accountgroup g ON g.id=x.group_id
          WHERE l.posting_id=p.id AND l.position=3 AND l.account_id=a.exchange_difference_account_id AND l.currency_id=p.base_currency_id
          AND x.role='general' AND g.kind IN ('income','expense') AND (CASE WHEN sale THEN debit-credit ELSE credit-debit END)=diff)) THEN
        RAISE EXCEPTION 'Credit application posting lines disagree with settlement' USING ERRCODE='23514';
    END IF;
END; $$;

CREATE FUNCTION exotic_note_application_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM exotic_note_application_check(TG_TABLE_NAME,NEW.id); RETURN NULL; END; $$;

ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_preapplication_source_consistency;
CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; app_table text;
BEGIN
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    IF s.kind IN ('credit_note_application','debit_note_application') THEN
        app_table:=CASE WHEN s.kind='credit_note_application' THEN 'credit_notes_creditnoteapplication' ELSE 'debit_notes_debitnoteapplication' END;
        IF NOT EXISTS(SELECT 1 FROM ledger_posting WHERE source_id=s.id AND reversal_of_id IS NULL AND is_finalized) THEN
            RAISE EXCEPTION 'Application source requires a finalized posting' USING ERRCODE='23514';
        END IF;
        IF s.kind='credit_note_application' AND NOT EXISTS(SELECT 1 FROM credit_notes_creditnoteapplication WHERE id=s.document_id AND source_id=s.id) OR
           s.kind='debit_note_application' AND NOT EXISTS(SELECT 1 FROM debit_notes_debitnoteapplication WHERE id=s.document_id AND source_id=s.id) THEN
            RAISE EXCEPTION 'Application source has no document' USING ERRCODE='23514';
        END IF;
        PERFORM exotic_note_application_check(app_table,s.document_id);
    ELSE
        PERFORM exotic_preapplication_source_consistency(source_key);
        IF s.kind IN ('credit_note','debit_note') THEN
            PERFORM exotic_note_credit_check(CASE WHEN s.kind='credit_note' THEN 'credit_notes_creditnote' ELSE 'debit_notes_debitnote' END,s.document_id);
        END IF;
    END IF;
END; $$;
'''
REVERSE='''
DROP FUNCTION exotic_source_consistency(uuid);
ALTER FUNCTION exotic_preapplication_source_consistency(uuid) RENAME TO exotic_source_consistency;
DROP FUNCTION exotic_note_application_trigger();
DROP FUNCTION exotic_note_application_check(text,uuid);
DROP FUNCTION exotic_note_application_guard();
DROP FUNCTION exotic_invoice_allocations(text,text,text,uuid);
ALTER FUNCTION exotic_preapplication_invoice_allocations(text,text,text,uuid) RENAME TO exotic_invoice_allocations;
DROP FUNCTION exotic_note_credit_check(text,uuid);
'''


class Migration(migrations.Migration):
    dependencies=[('credit_notes','0003_creditnoteapplication'),('debit_notes','0002_debitnoteapplication'),('businesses','0012_note_modules')]
    operations=[migrations.RunSQL('\n'.join(scope)+SQL+'\n'+'\n'.join(deferred),'\n'.join(reverse_scope)+REVERSE)]
