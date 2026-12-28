from django.db import migrations

SQL = """
CREATE FUNCTION exotic_bank_catalog_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE scope uuid;
BEGIN
    scope:=CASE WHEN TG_OP='INSERT' THEN NEW.business_id ELSE OLD.business_id END;
    PERFORM exotic_lock_business(scope);
    IF TG_OP='DELETE' THEN
        IF EXISTS(SELECT 1 FROM ledger_postingline WHERE account_id=OLD.account_id) THEN
            RAISE EXCEPTION 'Bank account with historical postings cannot be deleted' USING ERRCODE='23514';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP='UPDATE' AND (NEW.account_id,NEW.currency_id) IS DISTINCT FROM (OLD.account_id,OLD.currency_id)
        AND EXISTS(SELECT 1 FROM ledger_postingline WHERE account_id=OLD.account_id) THEN
        RAISE EXCEPTION 'Historical bank account and currency are immutable' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS(SELECT 1 FROM ledger_account WHERE id=NEW.account_id AND business_id=NEW.business_id AND role='bank_cash') OR
       EXISTS(SELECT 1 FROM ledger_postingline WHERE account_id=NEW.account_id AND currency_id<>NEW.currency_id) THEN
        RAISE EXCEPTION 'Invalid bank account or historical currency' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER bank_catalog_guard BEFORE INSERT OR UPDATE OR DELETE ON bank_and_cash_accounts_bankaccount
FOR EACH ROW EXECUTE FUNCTION exotic_bank_catalog_guard();

CREATE FUNCTION exotic_bank_posting_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS(SELECT 1 FROM bank_and_cash_accounts_bankaccount WHERE account_id=NEW.account_id AND
        currency_id<>NEW.currency_id) THEN
        RAISE EXCEPTION 'Posting currency differs from configured bank currency' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER bank_posting_guard BEFORE INSERT OR UPDATE ON ledger_postingline
FOR EACH ROW EXECUTE FUNCTION exotic_bank_posting_guard();
"""
REVERSE = """
DROP TRIGGER bank_posting_guard ON ledger_postingline;
DROP FUNCTION exotic_bank_posting_guard();
DROP TRIGGER bank_catalog_guard ON bank_and_cash_accounts_bankaccount;
DROP FUNCTION exotic_bank_catalog_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("bank_and_cash_accounts","0003_tenant_integrity")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
