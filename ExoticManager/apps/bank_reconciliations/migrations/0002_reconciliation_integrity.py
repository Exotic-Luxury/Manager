from django.db import migrations

SQL = r'''
ALTER TABLE bank_reconciliations_bankreconciliation ADD CONSTRAINT reconciliation_bank_scope
    FOREIGN KEY(business_id,bank_account_id) REFERENCES bank_and_cash_accounts_bankaccount(business_id,id);
ALTER TABLE bank_reconciliations_reconciliationline
    ADD CONSTRAINT reconciliation_line_document_scope FOREIGN KEY(business_id,document_id) REFERENCES bank_reconciliations_bankreconciliation(business_id,id),
    ADD CONSTRAINT reconciliation_line_posting_scope FOREIGN KEY(business_id,posting_line_id) REFERENCES ledger_postingline(business_id,id);
CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON bank_reconciliations_bankreconciliation
    FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON bank_reconciliations_reconciliationline
    FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();

CREATE FUNCTION exotic_reconciliation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE precision_value integer;
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='DELETE' THEN OLD.business_id ELSE NEW.business_id END);
    IF TG_OP='DELETE' THEN
        IF OLD.status<>'draft' THEN RAISE EXCEPTION 'Confirmed reconciliation is immutable' USING ERRCODE='23514'; END IF;
        RETURN OLD;
    END IF;
    IF TG_OP='INSERT' AND NEW.status<>'draft' THEN
        RAISE EXCEPTION 'Reconciliation must begin as draft' USING ERRCODE='23514';
    ELSIF TG_OP='UPDATE' THEN
        IF NEW.business_id<>OLD.business_id OR NEW.id<>OLD.id OR NEW.version<>OLD.version+1
           OR (OLD.status='draft' AND NEW.status NOT IN ('draft','posted'))
           OR (OLD.status<>'draft' AND (OLD.status<>'posted' OR NEW.status<>'reversed' OR
               (to_jsonb(NEW)-ARRAY['status','version','updated_at']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['status','version','updated_at']))) THEN
            RAISE EXCEPTION 'Invalid reconciliation transition' USING ERRCODE='23514';
        END IF;
        IF (NEW.bank_account_id,NEW.statement_date) IS DISTINCT FROM (OLD.bank_account_id,OLD.statement_date)
           AND EXISTS(SELECT 1 FROM bank_reconciliations_reconciliationline WHERE document_id=OLD.id) THEN
            RAISE EXCEPTION 'Clear selections before changing account or date' USING ERRCODE='23514';
        END IF;
        IF NEW.status<>'draft' AND EXISTS(SELECT 1 FROM bank_reconciliations_bankreconciliation r
            WHERE r.bank_account_id=NEW.bank_account_id AND r.id<>NEW.id AND r.status='posted' AND r.statement_date>=NEW.statement_date) THEN
            RAISE EXCEPTION 'Reconciliation date must follow previous confirmed dates' USING ERRCODE='23514';
        END IF;
    END IF;
    IF trim(NEW.reference)='' OR (NEW.status='posted' AND NEW.statement_date>(CURRENT_TIMESTAMP AT TIME ZONE 'America/Bogota')::date) THEN
        RAISE EXCEPTION 'Invalid reconciliation date or reference' USING ERRCODE='23514';
    END IF;
    SELECT c.decimal_places INTO precision_value FROM bank_and_cash_accounts_bankaccount a
        JOIN currencies_businesscurrency bc ON bc.id=a.currency_id JOIN currencies_currency c ON c.code=bc.currency_id WHERE a.id=NEW.bank_account_id;
    IF NEW.statement_balance::text IN ('NaN','Infinity','-Infinity') OR round(NEW.statement_balance,precision_value)<>NEW.statement_balance
       OR NEW.book_balance::text IN ('NaN','Infinity','-Infinity') OR NEW.cleared_balance::text IN ('NaN','Infinity','-Infinity')
       OR NEW.pending_deposits::text IN ('NaN','Infinity','-Infinity') OR NEW.pending_withdrawals::text IN ('NaN','Infinity','-Infinity') THEN
        RAISE EXCEPTION 'Invalid bank reconciliation amount' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER reconciliation_guard BEFORE INSERT OR UPDATE OR DELETE ON bank_reconciliations_bankreconciliation
    FOR EACH ROW EXECUTE FUNCTION exotic_reconciliation_guard();

CREATE FUNCTION exotic_reconciliation_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent bank_reconciliations_bankreconciliation%ROWTYPE; k uuid;
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='DELETE' THEN OLD.business_id ELSE NEW.business_id END);
    k:=CASE WHEN TG_OP='DELETE' THEN OLD.document_id ELSE NEW.document_id END;
    SELECT * INTO parent FROM bank_reconciliations_bankreconciliation WHERE id=k;
    IF NOT FOUND OR parent.status<>'draft' THEN
        RAISE EXCEPTION 'Confirmed reconciliation selection is immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    IF TG_OP='UPDATE' AND (NEW.business_id,NEW.document_id,NEW.posting_line_id) IS DISTINCT FROM (OLD.business_id,OLD.document_id,OLD.posting_line_id) THEN
        RAISE EXCEPTION 'Reconciliation line identity is immutable' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS(SELECT 1 FROM ledger_postingline l JOIN ledger_posting p ON p.id=l.posting_id
        JOIN bank_and_cash_accounts_bankaccount a ON a.account_id=l.account_id WHERE l.id=NEW.posting_line_id
        AND a.id=parent.bank_account_id AND p.is_finalized AND p.effective_date<=parent.statement_date) THEN
        RAISE EXCEPTION 'Movement does not belong to reconciliation bank and date' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER reconciliation_line_guard BEFORE INSERT OR UPDATE OR DELETE ON bank_reconciliations_reconciliationline
    FOR EACH ROW EXECUTE FUNCTION exotic_reconciliation_line_guard();

CREATE FUNCTION exotic_reconciliation_check(document_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE d bank_reconciliations_bankreconciliation%ROWTYPE; a bank_and_cash_accounts_bankaccount%ROWTYPE; t record;
BEGIN
    SELECT * INTO d FROM bank_reconciliations_bankreconciliation WHERE id=document_key;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT * INTO a FROM bank_and_cash_accounts_bankaccount WHERE id=d.bank_account_id;
    IF d.status='draft' THEN
        IF (d.book_balance,d.cleared_balance,d.pending_deposits,d.pending_withdrawals) IS DISTINCT FROM (0::numeric,0::numeric,0::numeric,0::numeric)
           OR EXISTS(SELECT 1 FROM bank_reconciliations_reconciliationline WHERE document_id=d.id AND NOT is_cleared) THEN
            RAISE EXCEPTION 'Draft contains confirmed balance or pending snapshot' USING ERRCODE='23514';
        END IF;
        RETURN;
    END IF;
    SELECT coalesce(sum(l.debit-l.credit),0) AS book,
        coalesce(sum(l.debit-l.credit) FILTER(WHERE r.is_cleared),0) AS cleared,
        coalesce(sum(l.debit) FILTER(WHERE NOT r.is_cleared),0) AS deposits,
        coalesce(sum(l.credit) FILTER(WHERE NOT r.is_cleared),0) AS withdrawals
      INTO t FROM bank_reconciliations_reconciliationline r JOIN ledger_postingline l ON l.id=r.posting_line_id WHERE r.document_id=d.id;
    IF (d.book_balance,d.cleared_balance,d.pending_deposits,d.pending_withdrawals,d.statement_balance) IS DISTINCT FROM
       (t.book,t.cleared,t.deposits,t.withdrawals,t.cleared) THEN
        RAISE EXCEPTION 'Confirmed reconciliation balances do not match selections' USING ERRCODE='23514';
    END IF;
    IF d.status='posted' AND (EXISTS(SELECT 1 FROM ledger_postingline l JOIN ledger_posting p ON p.id=l.posting_id
        WHERE l.business_id=d.business_id AND l.account_id=a.account_id AND p.is_finalized AND p.effective_date<=d.statement_date
          AND NOT EXISTS(SELECT 1 FROM bank_reconciliations_reconciliationline r WHERE r.document_id=d.id AND r.posting_line_id=l.id))
        OR EXISTS(SELECT 1 FROM bank_reconciliations_reconciliationline old_line
            JOIN bank_reconciliations_bankreconciliation previous ON previous.id=old_line.document_id
            WHERE previous.bank_account_id=d.bank_account_id AND previous.status='posted' AND previous.statement_date<d.statement_date AND old_line.is_cleared
              AND NOT EXISTS(SELECT 1 FROM bank_reconciliations_reconciliationline r WHERE r.document_id=d.id AND r.posting_line_id=old_line.posting_line_id AND r.is_cleared))) THEN
        RAISE EXCEPTION 'Confirmed reconciliation omits bank movements or prior clearings' USING ERRCODE='23514';
    END IF;
END; $$;

CREATE FUNCTION exotic_reconciliation_header_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM exotic_reconciliation_check(NEW.id); RETURN NULL; END; $$;
CREATE CONSTRAINT TRIGGER reconciliation_header_check AFTER INSERT OR UPDATE ON bank_reconciliations_bankreconciliation
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_reconciliation_header_check();
CREATE FUNCTION exotic_reconciliation_line_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP<>'DELETE' AND NOT NEW.is_cleared AND EXISTS(SELECT 1 FROM bank_reconciliations_bankreconciliation
        WHERE id=NEW.document_id AND status='draft') THEN
        RAISE EXCEPTION 'Draft cannot contain pending snapshot movements' USING ERRCODE='23514';
    END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER reconciliation_line_check AFTER INSERT OR UPDATE OR DELETE ON bank_reconciliations_reconciliationline
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_reconciliation_line_check();

CREATE FUNCTION exotic_reconciled_account_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.account_id,NEW.currency_id) IS DISTINCT FROM (OLD.account_id,OLD.currency_id)
       AND EXISTS(SELECT 1 FROM bank_reconciliations_bankreconciliation WHERE bank_account_id=OLD.id AND status<>'draft') THEN
        RAISE EXCEPTION 'Account and currency of reconciled bank are immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER reconciled_account_guard BEFORE UPDATE ON bank_and_cash_accounts_bankaccount
    FOR EACH ROW EXECUTE FUNCTION exotic_reconciled_account_guard();

CREATE FUNCTION exotic_reconciled_bank_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS(SELECT 1 FROM bank_reconciliations_bankreconciliation r JOIN bank_and_cash_accounts_bankaccount a ON a.id=r.bank_account_id
        JOIN ledger_posting p ON p.id=NEW.posting_id WHERE r.business_id=NEW.business_id AND r.status='posted'
        AND a.account_id=NEW.account_id AND p.effective_date<=r.statement_date) THEN
        RAISE EXCEPTION 'Bank movement date belongs to confirmed reconciliation' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER reconciled_bank_line_guard BEFORE INSERT OR UPDATE ON ledger_postingline FOR EACH ROW EXECUTE FUNCTION exotic_reconciled_bank_line_guard();
'''

REVERSE = '''
DROP TRIGGER reconciled_bank_line_guard ON ledger_postingline;
DROP TRIGGER reconciled_account_guard ON bank_and_cash_accounts_bankaccount;
DROP FUNCTION exotic_reconciled_account_guard();
DROP FUNCTION exotic_reconciled_bank_line_guard();
DROP TRIGGER reconciliation_line_check ON bank_reconciliations_reconciliationline;
DROP FUNCTION exotic_reconciliation_line_check();
DROP TRIGGER reconciliation_header_check ON bank_reconciliations_bankreconciliation;
DROP FUNCTION exotic_reconciliation_header_check();
DROP FUNCTION exotic_reconciliation_check(uuid);
DROP TRIGGER reconciliation_line_guard ON bank_reconciliations_reconciliationline;
DROP FUNCTION exotic_reconciliation_line_guard();
DROP TRIGGER reconciliation_guard ON bank_reconciliations_bankreconciliation;
DROP FUNCTION exotic_reconciliation_guard();
DROP TRIGGER exotic_migration_scope ON bank_reconciliations_bankreconciliation;
DROP TRIGGER exotic_migration_scope ON bank_reconciliations_reconciliationline;
ALTER TABLE bank_reconciliations_reconciliationline DROP CONSTRAINT reconciliation_line_document_scope, DROP CONSTRAINT reconciliation_line_posting_scope;
ALTER TABLE bank_reconciliations_bankreconciliation DROP CONSTRAINT reconciliation_bank_scope;
'''


class Migration(migrations.Migration):
    dependencies = [('bank_reconciliations', '0001_initial'), ('legacy_import', '0003_migration_scope_guard')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
