from django.db import migrations

SQL="""
ALTER FUNCTION exotic_invoice_allocations(text,text,text,uuid) RENAME TO exotic_prefee_invoice_allocations;
CREATE FUNCTION exotic_invoice_allocations(invoice_table text,allocation_table text,cash_table text,invoice_key uuid)
RETURNS void LANGUAGE plpgsql AS $$ DECLARE i sales_invoices_salesinvoice%ROWTYPE; invalid boolean; reverse_day date;
BEGIN
    IF invoice_table<>'sales_invoices_salesinvoice' OR NOT EXISTS(SELECT 1 FROM late_payment_fees_latepaymentfee WHERE invoice_id=invoice_key AND status IN ('posted','reversed')) THEN
        PERFORM exotic_prefee_invoice_allocations(invoice_table,allocation_table,cash_table,invoice_key); RETURN;
    END IF;
    SELECT * INTO i FROM sales_invoices_salesinvoice WHERE id=invoice_key; IF NOT FOUND THEN RETURN; END IF;
    SELECT effective_date INTO reverse_day FROM ledger_posting WHERE source_id=i.source_id AND reversal_of_id IS NOT NULL AND is_finalized;
    IF EXISTS(SELECT 1 FROM late_payment_fees_latepaymentfee f WHERE f.invoice_id=i.id AND f.status IN ('posted','reversed')
        AND (f.document_date<i.document_date OR f.business_id<>i.business_id OR (f.status='posted' AND i.status<>'posted')))
    OR EXISTS(SELECT 1 FROM receipts_receiptallocation a JOIN receipts_receipt d ON d.id=a.document_id WHERE a.invoice_id=i.id AND d.status IN ('posted','reversed')
        AND (d.party_id IS DISTINCT FROM i.party_id OR d.document_date<i.document_date OR (d.currency_id=i.currency_id AND a.amount<>a.invoice_amount) OR a.base_amount<=0 OR (d.status='posted' AND i.status<>'posted')))
    OR EXISTS(SELECT 1 FROM credit_notes_creditnote n WHERE n.invoice_id=i.id AND n.status IN ('posted','reversed')
        AND (n.party_id IS DISTINCT FROM i.party_id OR n.currency_id IS DISTINCT FROM i.currency_id OR n.control_account_id IS DISTINCT FROM i.control_account_id OR n.document_date<i.document_date OR (n.status='posted' AND i.status<>'posted')))
    OR EXISTS(SELECT 1 FROM credit_notes_creditnoteapplication a WHERE a.invoice_id=i.id AND a.reversal_date IS NULL AND i.status<>'posted') THEN
        RAISE EXCEPTION 'Invoice fee or settlement metadata disagrees' USING ERRCODE='23514';
    END IF;
    WITH movements AS (
        SELECT i.document_date effective_day,i.total amount,i.total_base base
        UNION ALL SELECT f.document_date,f.amount,f.total_base FROM late_payment_fees_latepaymentfee f WHERE f.invoice_id=i.id AND f.status IN ('posted','reversed')
        UNION ALL SELECT p.effective_date,-f.amount,-f.total_base FROM late_payment_fees_latepaymentfee f JOIN ledger_posting p ON p.source_id=f.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE f.invoice_id=i.id AND f.status='reversed'
        UNION ALL SELECT d.document_date,-a.invoice_amount,-a.base_amount FROM receipts_receiptallocation a JOIN receipts_receipt d ON d.id=a.document_id WHERE a.invoice_id=i.id AND d.status IN ('posted','reversed')
        UNION ALL SELECT p.effective_date,a.invoice_amount,a.base_amount FROM receipts_receiptallocation a JOIN receipts_receipt d ON d.id=a.document_id JOIN ledger_posting p ON p.source_id=d.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE a.invoice_id=i.id AND d.status='reversed'
        UNION ALL SELECT n.document_date,-n.applied_amount,-n.applied_base FROM credit_notes_creditnote n WHERE n.invoice_id=i.id AND n.status IN ('posted','reversed')
        UNION ALL SELECT p.effective_date,n.applied_amount,n.applied_base FROM credit_notes_creditnote n JOIN ledger_posting p ON p.source_id=n.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE n.invoice_id=i.id AND n.status='reversed'
        UNION ALL SELECT a.effective_date,-a.settlement_amount,-a.settlement_base FROM credit_notes_creditnoteapplication a WHERE a.invoice_id=i.id
        UNION ALL SELECT a.reversal_date,a.settlement_amount,a.settlement_base FROM credit_notes_creditnoteapplication a WHERE a.invoice_id=i.id AND a.reversal_date IS NOT NULL
    ), daily AS(SELECT effective_day,sum(amount) amount,sum(base) base FROM movements GROUP BY effective_day),
      balances AS(SELECT effective_day,sum(amount) OVER(ORDER BY effective_day) amount,sum(base) OVER(ORDER BY effective_day) base FROM daily)
    SELECT EXISTS(SELECT 1 FROM balances WHERE amount<0 OR base<0 OR ((amount=0) IS DISTINCT FROM (base=0)))
       OR (reverse_day IS NOT NULL AND EXISTS(SELECT 1 FROM movements WHERE effective_day>reverse_day)) INTO invalid;
    IF invalid THEN RAISE EXCEPTION 'Historical invoice balance including fees is invalid' USING ERRCODE='23514'; END IF;
END; $$;
CREATE FUNCTION exotic_fee_invoice_constraint() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF TG_OP='DELETE' THEN
        PERFORM exotic_invoice_allocations('sales_invoices_salesinvoice','receipts_receiptallocation','receipts_receipt',OLD.invoice_id);
    ELSE
        PERFORM exotic_invoice_allocations('sales_invoices_salesinvoice','receipts_receiptallocation','receipts_receipt',NEW.invoice_id);
    END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER late_payment_fee_invoice_check AFTER INSERT OR UPDATE OR DELETE ON late_payment_fees_latepaymentfee DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_fee_invoice_constraint();
"""
REVERSE="""
DROP TRIGGER late_payment_fee_invoice_check ON late_payment_fees_latepaymentfee; DROP FUNCTION exotic_fee_invoice_constraint();
DROP FUNCTION exotic_invoice_allocations(text,text,text,uuid);
ALTER FUNCTION exotic_prefee_invoice_allocations(text,text,text,uuid) RENAME TO exotic_invoice_allocations;
"""


class Migration(migrations.Migration):
    dependencies=[("late_payment_fees","0001_initial"),("credit_notes","0004_application_integrity"),("specialized","0005_subledger_evidence")]
    operations=[migrations.RunSQL(SQL,REVERSE)]
