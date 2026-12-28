from django.db import migrations

SQL = r'''
ALTER TABLE inter_account_transfers_interaccounttransfer
    ADD CONSTRAINT transfer_from_scope FOREIGN KEY (business_id,from_bank_id) REFERENCES bank_and_cash_accounts_bankaccount(business_id,id),
    ADD CONSTRAINT transfer_to_scope FOREIGN KEY (business_id,to_bank_id) REFERENCES bank_and_cash_accounts_bankaccount(business_id,id),
    ADD CONSTRAINT transfer_exchange_scope FOREIGN KEY (business_id,exchange_difference_account_id) REFERENCES ledger_account(business_id,id),
    ADD CONSTRAINT transfer_source_scope FOREIGN KEY (business_id,source_id) REFERENCES ledger_accountingsource(business_id,id);
CREATE TRIGGER exotic_migration_scope BEFORE INSERT OR UPDATE OR DELETE ON inter_account_transfers_interaccounttransfer
    FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();

CREATE FUNCTION exotic_transfer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE a record; b record;
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='DELETE' THEN OLD.business_id ELSE NEW.business_id END);
    IF TG_OP='DELETE' THEN
        IF OLD.status<>'draft' THEN RAISE EXCEPTION 'Posted transfer is immutable' USING ERRCODE='23514'; END IF;
        RETURN OLD;
    END IF;
    IF TG_OP='INSERT' AND NEW.status<>'draft' THEN
        RAISE EXCEPTION 'Transfer must begin as draft' USING ERRCODE='23514';
    ELSIF TG_OP='UPDATE' THEN
        IF NEW.business_id<>OLD.business_id OR NEW.id<>OLD.id OR NEW.version<>OLD.version+1
           OR (OLD.status='draft' AND NEW.status NOT IN ('draft','posted'))
           OR (OLD.status<>'draft' AND (OLD.status<>'posted' OR NEW.status<>'reversed' OR
               (to_jsonb(NEW)-ARRAY['status','version','updated_at']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['status','version','updated_at']))) THEN
            RAISE EXCEPTION 'Invalid transfer state transition' USING ERRCODE='23514';
        END IF;
    END IF;
    SELECT x.currency_id,c.decimal_places INTO a FROM bank_and_cash_accounts_bankaccount x
        JOIN currencies_businesscurrency bc ON bc.id=x.currency_id JOIN currencies_currency c ON c.code=bc.currency_id WHERE x.id=NEW.from_bank_id;
    SELECT x.currency_id,c.decimal_places INTO b FROM bank_and_cash_accounts_bankaccount x
        JOIN currencies_businesscurrency bc ON bc.id=x.currency_id JOIN currencies_currency c ON c.code=bc.currency_id WHERE x.id=NEW.to_bank_id;
    IF NEW.sent_amount::text IN ('NaN','Infinity','-Infinity') OR NEW.received_amount::text IN ('NaN','Infinity','-Infinity')
       OR NEW.sent_base::text IN ('NaN','Infinity','-Infinity') OR NEW.received_base::text IN ('NaN','Infinity','-Infinity')
       OR round(NEW.sent_amount,a.decimal_places)<>NEW.sent_amount OR round(NEW.received_amount,b.decimal_places)<>NEW.received_amount
       OR (a.currency_id=b.currency_id AND NEW.sent_amount<>NEW.received_amount) THEN
        RAISE EXCEPTION 'Invalid transfer currency or amount' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER transfer_guard BEFORE INSERT OR UPDATE OR DELETE ON inter_account_transfers_interaccounttransfer
    FOR EACH ROW EXECUTE FUNCTION exotic_transfer_guard();

CREATE FUNCTION exotic_transfer_source_check(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; d inter_account_transfers_interaccounttransfer%ROWTYPE;
    p ledger_posting%ROWTYPE; a bank_and_cash_accounts_bankaccount%ROWTYPE; b bank_and_cash_accounts_bankaccount%ROWTYPE; diff numeric;
BEGIN
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT * INTO d FROM inter_account_transfers_interaccounttransfer WHERE id=s.document_id AND business_id=s.business_id AND source_id=s.id;
    IF NOT FOUND OR s.kind<>'inter_account_transfer' OR d.status NOT IN ('posted','reversed') THEN
        RAISE EXCEPTION 'Transfer source is missing its posted document' USING ERRCODE='23514';
    END IF;
    SELECT * INTO p FROM ledger_posting WHERE source_id=s.id AND reversal_of_id IS NULL AND is_finalized;
    IF NOT FOUND OR p.effective_date<>d.document_date OR (d.status='reversed') IS DISTINCT FROM
        EXISTS(SELECT 1 FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized) THEN
        RAISE EXCEPTION 'Transfer posting is inconsistent' USING ERRCODE='23514';
    END IF;
    SELECT * INTO a FROM bank_and_cash_accounts_bankaccount WHERE id=d.from_bank_id;
    SELECT * INTO b FROM bank_and_cash_accounts_bankaccount WHERE id=d.to_bank_id;
    diff:=d.sent_base-d.received_base;
    IF NOT EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND account_id=a.account_id AND currency_id=a.currency_id
        AND credit=d.sent_amount AND credit_base=d.sent_base AND debit=0)
       OR NOT EXISTS(SELECT 1 FROM ledger_postingline WHERE posting_id=p.id AND account_id=b.account_id AND currency_id=b.currency_id
        AND debit=d.received_amount AND debit_base=d.received_base AND credit=0)
       OR (SELECT count(*) FROM ledger_postingline WHERE posting_id=p.id) <> (CASE WHEN diff=0 THEN 2 ELSE 3 END)
       OR (diff=0 AND d.exchange_difference_account_id IS NOT NULL)
       OR (diff<>0 AND NOT EXISTS(SELECT 1 FROM ledger_postingline l JOIN ledger_account x ON x.id=l.account_id
             JOIN ledger_accountgroup g ON g.id=x.group_id WHERE l.posting_id=p.id AND l.account_id=d.exchange_difference_account_id
             AND x.role='general' AND g.kind IN ('expense','income') AND l.currency_id=p.base_currency_id
             AND l.debit=greatest(diff,0) AND l.credit=greatest(-diff,0))) THEN
        RAISE EXCEPTION 'Transfer amounts disagree with accounting lines' USING ERRCODE='23514';
    END IF;
END; $$;

ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_pretransfer_source_consistency;
CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS(SELECT 1 FROM ledger_accountingsource WHERE id=source_key AND kind='inter_account_transfer') THEN
        PERFORM exotic_transfer_source_check(source_key);
    ELSE
        PERFORM exotic_pretransfer_source_consistency(source_key);
    END IF;
END; $$;
CREATE FUNCTION exotic_transfer_document_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.source_id IS NOT NULL THEN PERFORM exotic_transfer_source_check(NEW.source_id); END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER transfer_document_check AFTER INSERT OR UPDATE ON inter_account_transfers_interaccounttransfer
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_transfer_document_check();
'''

REVERSE = '''
DROP TRIGGER transfer_document_check ON inter_account_transfers_interaccounttransfer;
DROP FUNCTION exotic_transfer_document_check();
DROP FUNCTION exotic_source_consistency(uuid);
ALTER FUNCTION exotic_pretransfer_source_consistency(uuid) RENAME TO exotic_source_consistency;
DROP FUNCTION exotic_transfer_source_check(uuid);
DROP TRIGGER transfer_guard ON inter_account_transfers_interaccounttransfer;
DROP FUNCTION exotic_transfer_guard();
DROP TRIGGER exotic_migration_scope ON inter_account_transfers_interaccounttransfer;
ALTER TABLE inter_account_transfers_interaccounttransfer DROP CONSTRAINT transfer_from_scope, DROP CONSTRAINT transfer_to_scope,
    DROP CONSTRAINT transfer_exchange_scope, DROP CONSTRAINT transfer_source_scope;
'''


class Migration(migrations.Migration):
    dependencies = [('inter_account_transfers', '0001_initial'), ('inventory_items', '0012_preserve_legacy_valuation_method'),
                    ('ledger', '0008_alter_accountingsource_kind_and_more')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
