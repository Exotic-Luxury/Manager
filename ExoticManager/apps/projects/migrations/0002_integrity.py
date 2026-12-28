from django.db import migrations

PROJECT = 'projects_project'
BUDGET = 'projects_projectbudget'
SOURCES = {
    'sales_invoice': 'sales_invoices_salesinvoiceline',
    'purchase_invoice': 'purchase_invoices_purchaseinvoiceline',
    'credit_note': 'credit_notes_creditnoteline',
    'debit_note': 'debit_notes_debitnoteline',
    'receipt': 'receipts_receiptline',
    'payment': 'payments_paymentline',
    'journal_entry': 'journal_entries_journalentryline',
}
TABLES = [*SOURCES.values(), 'ledger_postingline', 'sales_quotes_salesquoteline', 'purchase_quotes_purchasequoteline',
          'sales_orders_salesorderline', 'purchase_orders_purchaseorderline', 'inventory_write_offs_inventorywriteoff', BUDGET]

SQL = '\n'.join(f'ALTER TABLE {table} ADD CONSTRAINT project_scope FOREIGN KEY(business_id,project_id) REFERENCES {PROJECT}(business_id,id);' for table in TABLES)
REVERSE = '\n'.join(f'ALTER TABLE {table} DROP CONSTRAINT project_scope;' for table in TABLES)
SQL += r'''
ALTER TABLE projects_projectbudget ADD CONSTRAINT project_budget_finite CHECK(planned_income_base::text NOT IN ('NaN','Infinity','-Infinity') AND planned_expenses_base::text NOT IN ('NaN','Infinity','-Infinity'));
CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON projects_project FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON projects_projectbudget FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE FUNCTION exotic_project_budget_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE places integer;
BEGIN
    PERFORM exotic_lock_business(NEW.business_id);
    SELECT c.decimal_places INTO places FROM currencies_currency c JOIN businesses_business b ON b.currency_code=c.code WHERE b.id=NEW.business_id;
    IF NEW.planned_income_base<>round(NEW.planned_income_base,places) OR NEW.planned_expenses_base<>round(NEW.planned_expenses_base,places) THEN
        RAISE EXCEPTION 'Budget amounts must respect base currency precision' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER project_budget_guard BEFORE INSERT OR UPDATE ON projects_projectbudget FOR EACH ROW EXECUTE FUNCTION exotic_project_budget_guard();
CREATE FUNCTION exotic_project_posting_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p ledger_posting%ROWTYPE; original_project uuid;
BEGIN
    SELECT * INTO p FROM ledger_posting WHERE id=NEW.posting_id;
    IF p.reversal_of_id IS NULL THEN
        IF NEW.project_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM projects_project WHERE id=NEW.project_id AND business_id=NEW.business_id AND is_active) THEN
            RAISE EXCEPTION 'Accounting project must be active and belong to the company' USING ERRCODE='23514'; END IF;
    ELSE
        SELECT project_id INTO original_project FROM ledger_postingline WHERE posting_id=p.reversal_of_id AND source_line_id=NEW.source_line_id;
        IF NOT FOUND OR original_project IS DISTINCT FROM NEW.project_id THEN
            RAISE EXCEPTION 'Reversal project must match the original posting' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER project_posting_guard BEFORE INSERT ON ledger_postingline FOR EACH ROW EXECUTE FUNCTION exotic_project_posting_guard();
CREATE FUNCTION exotic_project_source_check(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; p ledger_posting%ROWTYPE; header text; doc_field text; amount_field text; mismatch boolean;
BEGIN
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT * INTO p FROM ledger_posting WHERE source_id=s.id AND reversal_of_id IS NULL AND is_finalized;
    IF p.id IS NULL THEN RETURN; END IF;
    CASE s.kind
       WHEN 'sales_invoice' THEN header:='sales_invoices_salesinvoiceline';
       WHEN 'purchase_invoice' THEN header:='purchase_invoices_purchaseinvoiceline';
       WHEN 'credit_note' THEN header:='credit_notes_creditnoteline';
       WHEN 'debit_note' THEN header:='debit_notes_debitnoteline';
       WHEN 'receipt' THEN header:='receipts_receiptline';
       WHEN 'payment' THEN header:='payments_paymentline';
       WHEN 'journal_entry' THEN header:='journal_entries_journalentryline';
       ELSE header:=NULL;
    END CASE;
    IF header IS NOT NULL THEN
        doc_field:=CASE WHEN s.kind='journal_entry' THEN 'journal_entry_id' ELSE 'document_id' END;
        amount_field:=CASE WHEN s.kind='journal_entry' THEN 'x.debit+x.credit' WHEN s.kind IN ('receipt','payment') THEN 'x.amount' ELSE 'x.subtotal' END;
        EXECUTE format('SELECT EXISTS(SELECT 1 FROM %I x LEFT JOIN ledger_postingline l ON l.posting_id=$2 AND l.source_line_id=x.id
             WHERE x.%I=$1 AND (%s)>0 AND x.project_id IS DISTINCT FROM l.project_id) OR
             EXISTS(SELECT 1 FROM ledger_postingline l LEFT JOIN %I x ON x.id=l.source_line_id AND x.%I=$1
               WHERE l.posting_id=$2 AND l.project_id IS NOT NULL AND x.project_id IS DISTINCT FROM l.project_id)',
            header,doc_field,amount_field,header,doc_field) INTO mismatch USING s.document_id,p.id;
    ELSIF s.kind='inventory_cost' THEN
        WITH expected AS (SELECT v.expense_account_id account_id,l.project_id,sum(-v.value_base) amount
          FROM inventory_items_stockcostlayer v JOIN sales_invoices_salesinvoiceline l ON l.id=v.sales_line_id
          WHERE l.document_id=s.document_id AND v.reversal_of_id IS NULL AND l.project_id IS NOT NULL AND v.value_base<0 GROUP BY 1,2),
        actual AS (SELECT account_id,project_id,sum(debit_base-credit_base) amount FROM ledger_postingline WHERE posting_id=p.id AND project_id IS NOT NULL GROUP BY 1,2)
        SELECT EXISTS(SELECT 1 FROM expected e FULL JOIN actual a USING(account_id,project_id) WHERE e.amount IS DISTINCT FROM a.amount) INTO mismatch;
    ELSIF s.kind='inventory_write_off' THEN
        WITH expected AS (SELECT v.expense_account_id account_id,d.project_id,sum(-v.value_base) amount
          FROM inventory_items_stockcostlayer v JOIN inventory_write_offs_inventorywriteoffline l ON l.id=v.write_off_line_id
          JOIN inventory_write_offs_inventorywriteoff d ON d.id=l.document_id WHERE d.id=s.document_id AND v.reversal_of_id IS NULL
            AND d.project_id IS NOT NULL AND v.value_base<0 GROUP BY 1,2),
        actual AS (SELECT account_id,project_id,sum(debit_base-credit_base) amount FROM ledger_postingline WHERE posting_id=p.id AND project_id IS NOT NULL GROUP BY 1,2)
        SELECT EXISTS(SELECT 1 FROM expected e FULL JOIN actual a USING(account_id,project_id) WHERE e.amount IS DISTINCT FROM a.amount) INTO mismatch;
    ELSIF s.kind='inventory_credit_return' THEN
        WITH expected AS (SELECT v.expense_account_id account_id,l.project_id,sum(v.value_base) amount
          FROM inventory_items_stockcostlayer v JOIN credit_notes_creditnoteline l ON l.id=v.credit_note_line_id
          WHERE l.document_id=s.document_id AND v.reversal_of_id IS NULL AND l.project_id IS NOT NULL AND v.value_base>0 GROUP BY 1,2),
        actual AS (SELECT account_id,project_id,sum(credit_base-debit_base) amount FROM ledger_postingline WHERE posting_id=p.id AND project_id IS NOT NULL GROUP BY 1,2)
        SELECT EXISTS(SELECT 1 FROM expected e FULL JOIN actual a USING(account_id,project_id) WHERE e.amount IS DISTINCT FROM a.amount) INTO mismatch;
    ELSE
        SELECT EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND project_id IS NOT NULL) INTO mismatch;
    END IF;
    IF mismatch THEN RAISE EXCEPTION 'Posted project allocation disagrees with its accounting source' USING ERRCODE='23514'; END IF;
END; $$;
ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_preproject_source_consistency;
CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_preproject_source_consistency(source_key);
    PERFORM exotic_project_source_check(source_key);
END; $$;
'''
REVERSE = r'''
DROP FUNCTION exotic_source_consistency(uuid);
ALTER FUNCTION exotic_preproject_source_consistency RENAME TO exotic_source_consistency;
DROP FUNCTION exotic_project_source_check(uuid);
DROP TRIGGER project_posting_guard ON ledger_postingline;
DROP FUNCTION exotic_project_posting_guard();
DROP TRIGGER project_budget_guard ON projects_projectbudget;
DROP FUNCTION exotic_project_budget_guard();
DROP TRIGGER exotic_migration_scope ON projects_projectbudget;
DROP TRIGGER exotic_migration_scope ON projects_project;
ALTER TABLE projects_projectbudget DROP CONSTRAINT project_budget_finite;
''' + REVERSE


class Migration(migrations.Migration):
    dependencies = [('projects','0001_initial'),('ledger','0013_postingline_project_and_more'),
                    ('journal_entries','0004_journalentryline_project'),('sales_invoices','0007_salesinvoiceline_project'),
                    ('purchase_invoices','0008_purchaseinvoiceline_project'),('credit_notes','0006_creditnoteline_project'),
                    ('debit_notes','0004_debitnoteline_project'),('payments','0003_paymentline_project'),('receipts','0003_receiptline_project'),
                    ('sales_quotes','0002_salesquoteline_project'),('purchase_quotes','0002_purchasequoteline_project'),
                    ('sales_orders','0005_salesorderline_project'),('purchase_orders','0006_purchaseorderline_project'),
                    ('inventory_write_offs','0002_inventorywriteoff_project'),('inventory_items','0021_inventory_return_integrity')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
