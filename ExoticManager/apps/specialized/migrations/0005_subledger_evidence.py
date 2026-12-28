from django.db import migrations

SQL="""
CREATE FUNCTION exotic_subledger_document_evidence() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE posting_key uuid; count_rows bigint; movement_qty numeric;
BEGIN
    IF NEW.status='draft' THEN RETURN NULL; END IF;
    SELECT id INTO posting_key FROM ledger_posting WHERE source_id=NEW.source_id AND reversal_of_id IS NULL AND is_finalized;
    IF TG_TABLE_NAME='investments_investmenttransaction' THEN
        SELECT count(*),coalesce(sum(m.quantity),0) INTO count_rows,movement_qty FROM investments_investmentmovement m JOIN ledger_postingline p ON p.id=m.posting_line_id
            WHERE p.posting_id=posting_key AND m.investment_id=NEW.investment_id;
        IF count_rows<>1 OR movement_qty IS DISTINCT FROM (CASE WHEN NEW.operation='buy' THEN NEW.quantity ELSE -NEW.quantity END) THEN
            RAISE EXCEPTION 'Investment transaction units do not match accounting' USING ERRCODE='23514';
        END IF;
    ELSE
        SELECT count(*) INTO count_rows FROM capital_accounts_capitalallocation c JOIN ledger_postingline p ON p.id=c.posting_line_id JOIN specialized_dimensionallocation d ON d.posting_line_id=p.id
            WHERE p.posting_id=posting_key AND c.subaccount_id=NEW.subaccount_id AND d.kind='capital_account' AND d.object_id=NEW.account_id;
        IF count_rows<>1 THEN RAISE EXCEPTION 'Capital transaction category missing' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER investment_transaction_evidence AFTER INSERT OR UPDATE ON investments_investmenttransaction DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_subledger_document_evidence();
CREATE CONSTRAINT TRIGGER capital_transaction_evidence AFTER INSERT OR UPDATE ON capital_accounts_capitaltransaction DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_subledger_document_evidence();
"""
REVERSE="""
DROP TRIGGER capital_transaction_evidence ON capital_accounts_capitaltransaction; DROP TRIGGER investment_transaction_evidence ON investments_investmenttransaction;
DROP FUNCTION exotic_subledger_document_evidence();
"""


class Migration(migrations.Migration):
    dependencies=[("specialized","0004_subledger_integrity")]
    operations=[migrations.RunSQL(SQL,REVERSE)]
