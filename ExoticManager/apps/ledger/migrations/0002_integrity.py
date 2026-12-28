from django.db import migrations

SQL = """
CREATE EXTENSION IF NOT EXISTS btree_gist;
ALTER TABLE ledger_accountingperiod
    ADD CONSTRAINT period_no_overlap EXCLUDE USING gist
    (business_id WITH =, daterange(start_date, end_date, '[]') WITH &&);

ALTER TABLE ledger_accountgroup ADD CONSTRAINT tenant_group_parent
    FOREIGN KEY (business_id, parent_id) REFERENCES ledger_accountgroup (business_id, id);
ALTER TABLE ledger_account ADD CONSTRAINT tenant_account_group
    FOREIGN KEY (business_id, group_id) REFERENCES ledger_accountgroup (business_id, id);
ALTER TABLE ledger_posting ADD CONSTRAINT tenant_posting_source
    FOREIGN KEY (business_id, source_id) REFERENCES ledger_accountingsource (business_id, id);
ALTER TABLE ledger_posting ADD CONSTRAINT tenant_posting_period
    FOREIGN KEY (business_id, period_id) REFERENCES ledger_accountingperiod (business_id, id);
ALTER TABLE ledger_posting ADD CONSTRAINT tenant_posting_currency
    FOREIGN KEY (business_id, base_currency_id) REFERENCES currencies_businesscurrency (business_id, id);
ALTER TABLE ledger_posting ADD CONSTRAINT tenant_posting_reversal
    FOREIGN KEY (business_id, reversal_of_id) REFERENCES ledger_posting (business_id, id);
ALTER TABLE ledger_postingline ADD CONSTRAINT tenant_posting_line_header
    FOREIGN KEY (business_id, posting_id) REFERENCES ledger_posting (business_id, id);
ALTER TABLE ledger_postingline ADD CONSTRAINT tenant_posting_line_account
    FOREIGN KEY (business_id, account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE ledger_postingline ADD CONSTRAINT tenant_posting_line_currency
    FOREIGN KEY (business_id, currency_id) REFERENCES currencies_businesscurrency (business_id, id);
ALTER TABLE ledger_postingline ADD CONSTRAINT tenant_posting_line_rate
    FOREIGN KEY (business_id, rate_source_id) REFERENCES currencies_exchangerate (business_id, id);
ALTER TABLE ledger_postingline ADD CONSTRAINT tenant_posting_line_division
    FOREIGN KEY (business_id, division_id) REFERENCES divisions_division (business_id, id);
ALTER TABLE ledger_postingline ADD CONSTRAINT posting_line_finite
    CHECK (debit <> 'NaN'::numeric AND credit <> 'NaN'::numeric AND
           debit_base <> 'NaN'::numeric AND credit_base <> 'NaN'::numeric AND exchange_rate <> 'NaN'::numeric);

CREATE FUNCTION exotic_lock_business(scope_id uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    PERFORM id FROM businesses_business WHERE id = scope_id FOR UPDATE;
END;
$$;

CREATE FUNCTION exotic_period_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP = 'INSERT' THEN NEW.business_id ELSE OLD.business_id END);
    IF TG_OP <> 'INSERT' THEN
        IF OLD.status = 'closed' THEN
            RAISE EXCEPTION 'Closed accounting period is immutable' USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'DELETE' THEN
            IF EXISTS (SELECT 1 FROM ledger_posting WHERE period_id = OLD.id) THEN
                RAISE EXCEPTION 'Accounting period has postings' USING ERRCODE = '23514';
            END IF;
            RETURN OLD;
        END IF;
        IF NEW.business_id <> OLD.business_id OR
           ((NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date)
             AND EXISTS (SELECT 1 FROM ledger_posting WHERE period_id = OLD.id)) THEN
            RAISE EXCEPTION 'Used accounting period dates are immutable' USING ERRCODE = '23514';
        END IF;
    ELSE
        IF NEW.status <> 'open' THEN
            RAISE EXCEPTION 'New accounting period must be open' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER accounting_period_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_accountingperiod
FOR EACH ROW EXECUTE FUNCTION exotic_period_guard();

CREATE FUNCTION exotic_account_group_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_kind text; loop_found boolean;
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP = 'INSERT' THEN NEW.business_id ELSE OLD.business_id END);
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.business_id <> OLD.business_id THEN
            RAISE EXCEPTION 'Account group tenant is immutable' USING ERRCODE = '23514';
        END IF;
        IF NEW.kind <> OLD.kind AND (EXISTS (SELECT 1 FROM ledger_accountgroup WHERE parent_id=OLD.id)
            OR EXISTS (SELECT 1 FROM ledger_account WHERE group_id=OLD.id)) THEN
            RAISE EXCEPTION 'Account group kind is in use' USING ERRCODE = '23514';
        END IF;
        IF (NEW.kind, NEW.parent_id) IS DISTINCT FROM (OLD.kind, OLD.parent_id)
            AND EXISTS (SELECT 1 FROM ledger_posting WHERE business_id=OLD.business_id AND is_finalized) THEN
            RAISE EXCEPTION 'Account group classification is immutable after posting' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF NEW.parent_id IS NOT NULL THEN
        SELECT kind INTO parent_kind FROM ledger_accountgroup WHERE id=NEW.parent_id AND business_id=NEW.business_id;
        IF parent_kind IS DISTINCT FROM NEW.kind THEN
            RAISE EXCEPTION 'Invalid account group parent kind' USING ERRCODE = '23514';
        END IF;
        WITH RECURSIVE ancestors(id, parent_id) AS (
            SELECT id, parent_id FROM ledger_accountgroup WHERE id=NEW.parent_id
            UNION SELECT g.id, g.parent_id FROM ledger_accountgroup g JOIN ancestors a ON a.parent_id=g.id
        ) SELECT EXISTS(SELECT 1 FROM ancestors WHERE id=NEW.id) INTO loop_found;
        IF loop_found OR NEW.parent_id=NEW.id THEN
            RAISE EXCEPTION 'Account group hierarchy cycle' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER account_group_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_accountgroup
FOR EACH ROW EXECUTE FUNCTION exotic_account_group_guard();

CREATE FUNCTION exotic_account_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE group_kind text;
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP = 'INSERT' THEN NEW.business_id ELSE OLD.business_id END);
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.business_id <> OLD.business_id THEN
            RAISE EXCEPTION 'Account tenant is immutable' USING ERRCODE = '23514';
        END IF;
        IF (NEW.code, NEW.group_id, NEW.role) IS DISTINCT FROM (OLD.code, OLD.group_id, OLD.role)
           AND EXISTS (SELECT 1 FROM ledger_postingline WHERE account_id=OLD.id) THEN
            RAISE EXCEPTION 'Account code, group and role are immutable after posting' USING ERRCODE = '23514';
        END IF;
    END IF;
    SELECT kind INTO group_kind FROM ledger_accountgroup WHERE id=NEW.group_id AND business_id=NEW.business_id;
    IF group_kind IS NULL OR
       (NEW.role IN ('bank_cash','receivable','inventory') AND group_kind <> 'asset') OR
       (NEW.role = 'payable' AND group_kind <> 'liability') OR
       (NEW.role = 'tax' AND group_kind NOT IN ('asset','liability')) THEN
        RAISE EXCEPTION 'Account role incompatible with group' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER account_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_account
FOR EACH ROW EXECUTE FUNCTION exotic_account_guard();

CREATE FUNCTION exotic_sequence_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP = 'INSERT' THEN NEW.business_id ELSE OLD.business_id END);
    IF TG_OP = 'DELETE' THEN
        IF OLD.next_value > 1 THEN RAISE EXCEPTION 'Used sequence is immutable' USING ERRCODE = '23514'; END IF;
        RETURN OLD;
    END IF;
    IF right(NEW.prefix, 1) <> '-' THEN
        RAISE EXCEPTION 'Sequence prefix must end with a hyphen' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.business_id <> OLD.business_id OR NEW.kind <> OLD.kind OR
        NEW.next_value < OLD.next_value OR (OLD.next_value > 1 AND
        (NEW.prefix, NEW.width) IS DISTINCT FROM (OLD.prefix, OLD.width))) THEN
        RAISE EXCEPTION 'Sequence cannot be reset or reformatted' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER document_sequence_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_documentsequence
FOR EACH ROW EXECUTE FUNCTION exotic_sequence_guard();

CREATE FUNCTION exotic_source_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(OLD.business_id);
    IF EXISTS(SELECT 1 FROM ledger_posting WHERE source_id=OLD.id) THEN
        RAISE EXCEPTION 'Accounting source is immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER accounting_source_guard BEFORE UPDATE OR DELETE ON ledger_accountingsource
FOR EACH ROW EXECUTE FUNCTION exotic_source_guard();

CREATE FUNCTION exotic_posting_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p ledger_accountingperiod%ROWTYPE; original ledger_posting%ROWTYPE;
        base_code text; precision_value integer;
BEGIN
    IF TG_OP <> 'INSERT' AND OLD.is_finalized THEN
        RAISE EXCEPTION 'Finalized posting is immutable' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    IF TG_OP = 'INSERT' AND NEW.is_finalized THEN
        RAISE EXCEPTION 'Insert posting unfinalized before adding lines' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' AND (to_jsonb(NEW) - ARRAY['is_finalized','updated_at']) IS DISTINCT FROM
        (to_jsonb(OLD) - ARRAY['is_finalized','updated_at']) THEN
        RAISE EXCEPTION 'Posting header cannot be altered' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO p FROM ledger_accountingperiod WHERE id=NEW.period_id AND business_id=NEW.business_id;
    IF NOT FOUND OR p.status <> 'open' OR NEW.effective_date NOT BETWEEN p.start_date AND p.end_date THEN
        RAISE EXCEPTION 'Posting date requires an open accounting period' USING ERRCODE = '23514';
    END IF;
    SELECT c.code, c.decimal_places INTO base_code, precision_value FROM currencies_businesscurrency bc
        JOIN currencies_currency c ON c.code=bc.currency_id JOIN businesses_business b ON b.id=bc.business_id
        WHERE bc.id=NEW.base_currency_id AND bc.business_id=NEW.business_id AND bc.is_active AND b.currency_code=c.code;
    IF NOT FOUND OR NEW.base_decimal_places <> precision_value THEN
        RAISE EXCEPTION 'Invalid posting base currency' USING ERRCODE = '23514';
    END IF;
    IF NEW.reversal_of_id IS NOT NULL THEN
        SELECT * INTO original FROM ledger_posting WHERE id=NEW.reversal_of_id AND is_finalized;
        IF NOT FOUND OR original.reversal_of_id IS NOT NULL OR original.source_id<>NEW.source_id OR
            original.business_id<>NEW.business_id OR original.base_currency_id<>NEW.base_currency_id OR
            original.base_decimal_places<>NEW.base_decimal_places OR NEW.effective_date<original.effective_date THEN
            RAISE EXCEPTION 'Invalid original posting for reversal' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER posting_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_posting
FOR EACH ROW EXECUTE FUNCTION exotic_posting_guard();

CREATE FUNCTION exotic_posting_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE header ledger_posting%ROWTYPE; a ledger_account%ROWTYPE; bc currencies_businesscurrency%ROWTYPE;
        precision_value integer; rate currencies_exchangerate%ROWTYPE; latest_rate uuid;
        target_posting uuid;
BEGIN
    target_posting := CASE WHEN TG_OP='DELETE' THEN OLD.posting_id ELSE NEW.posting_id END;
    IF TG_OP='UPDATE' AND (NEW.posting_id, NEW.business_id) IS DISTINCT FROM (OLD.posting_id, OLD.business_id) THEN
        RAISE EXCEPTION 'Posting line tenant and header are immutable' USING ERRCODE='23514';
    END IF;
    SELECT * INTO header FROM ledger_posting WHERE id=target_posting FOR UPDATE;
    IF NOT FOUND OR header.is_finalized THEN
        RAISE EXCEPTION 'Finalized posting lines are immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    SELECT * INTO a FROM ledger_account WHERE id=NEW.account_id AND business_id=header.business_id;
    IF NOT FOUND OR NEW.business_id<>header.business_id THEN
        RAISE EXCEPTION 'Invalid posting account or tenant' USING ERRCODE='23514';
    END IF;
    SELECT * INTO bc FROM currencies_businesscurrency WHERE id=NEW.currency_id AND business_id=header.business_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'Invalid posting currency' USING ERRCODE='23514'; END IF;
    SELECT decimal_places INTO precision_value FROM currencies_currency WHERE code=bc.currency_id;
    IF precision_value<>NEW.currency_decimal_places OR
        round(NEW.debit, precision_value)<>NEW.debit OR round(NEW.credit, precision_value)<>NEW.credit OR
        round(NEW.debit*NEW.exchange_rate, header.base_decimal_places)<>NEW.debit_base OR
        round(NEW.credit*NEW.exchange_rate, header.base_decimal_places)<>NEW.credit_base THEN
        RAISE EXCEPTION 'Invalid precision or base currency conversion' USING ERRCODE='23514';
    END IF;
    IF header.reversal_of_id IS NULL AND (NOT a.is_active OR NOT bc.is_active OR
        NEW.account_code<>a.code OR NEW.account_name<>a.name OR
        (NEW.division_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM divisions_division
        WHERE id=NEW.division_id AND business_id=header.business_id AND is_active))) THEN
        RAISE EXCEPTION 'Inactive or invalid posting dimensions' USING ERRCODE='23514';
    END IF;
    IF NEW.currency_id=header.base_currency_id THEN
        IF NEW.exchange_rate<>1 OR NEW.rate_source_id IS NOT NULL THEN
            RAISE EXCEPTION 'Base currency rate must be one' USING ERRCODE='23514';
        END IF;
    ELSE
        SELECT * INTO rate FROM currencies_exchangerate WHERE id=NEW.rate_source_id AND
            currency_id=NEW.currency_id AND business_id=header.business_id;
        IF NOT FOUND OR rate.effective_date>header.effective_date OR NEW.exchange_rate<>rate.rate_to_base THEN
            RAISE EXCEPTION 'Invalid recorded exchange rate' USING ERRCODE='23514';
        END IF;
        IF header.reversal_of_id IS NULL THEN
            SELECT id INTO latest_rate FROM currencies_exchangerate WHERE currency_id=NEW.currency_id
                AND effective_date<=header.effective_date ORDER BY effective_date DESC LIMIT 1;
            IF latest_rate IS DISTINCT FROM NEW.rate_source_id THEN
                RAISE EXCEPTION 'Use latest effective exchange rate' USING ERRCODE='23514';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER posting_line_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_postingline
FOR EACH ROW EXECUTE FUNCTION exotic_posting_line_guard();

CREATE FUNCTION exotic_posting_balance_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p ledger_posting%ROWTYPE; line_count integer; debits numeric; credits numeric;
BEGIN
    SELECT * INTO p FROM ledger_posting WHERE id=NEW.id;
    IF NOT FOUND THEN RETURN NULL; END IF;
    SELECT count(*), coalesce(sum(debit_base),0), coalesce(sum(credit_base),0)
        INTO line_count, debits, credits FROM ledger_postingline WHERE posting_id=p.id;
    IF NOT p.is_finalized OR line_count<2 OR debits<>credits OR debits<=0 THEN
        RAISE EXCEPTION 'Posting must be finalized and balanced (debit %, credit %)', debits, credits
            USING ERRCODE='23514', CONSTRAINT='posting_balanced_at_commit';
    END IF;
    IF p.reversal_of_id IS NOT NULL THEN
        IF line_count<>(SELECT count(*) FROM ledger_postingline WHERE posting_id=p.reversal_of_id) OR EXISTS (
            SELECT 1 FROM ledger_postingline n LEFT JOIN ledger_postingline o
            ON o.posting_id=p.reversal_of_id AND n.source_line_id=o.source_line_id
            WHERE n.posting_id=p.id AND (o.id IS NULL OR
            (n.account_id,n.currency_id,n.rate_source_id,n.exchange_rate,n.currency_decimal_places,
             n.debit,n.credit,n.debit_base,n.credit_base,n.division_id,n.position,n.account_code,n.account_name,n.description)
            IS DISTINCT FROM
            (o.account_id,o.currency_id,o.rate_source_id,o.exchange_rate,o.currency_decimal_places,
             o.credit,o.debit,o.credit_base,o.debit_base,o.division_id,o.position,o.account_code,o.account_name,o.description))
        ) THEN RAISE EXCEPTION 'Reversal must mirror original posting exactly' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER posting_balanced_at_commit AFTER INSERT OR UPDATE ON ledger_posting
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_posting_balance_check();

ALTER TABLE currencies_exchangerate ADD CONSTRAINT tenant_exchange_currency
    FOREIGN KEY (business_id, currency_id) REFERENCES currencies_businesscurrency (business_id, id);
ALTER TABLE currencies_exchangerate ADD CONSTRAINT exchange_rate_finite CHECK (rate_to_base <> 'NaN'::numeric);

CREATE FUNCTION exotic_currency_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='UPDATE' AND (NEW.code, NEW.decimal_places) IS DISTINCT FROM (OLD.code, OLD.decimal_places) AND
        EXISTS(SELECT 1 FROM currencies_businesscurrency WHERE currency_id=OLD.code) THEN
        RAISE EXCEPTION 'Enabled currency precision is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER currency_precision_guard BEFORE UPDATE ON currencies_currency
FOR EACH ROW EXECUTE FUNCTION exotic_currency_guard();

CREATE FUNCTION exotic_currency_membership_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE base_code text; scope uuid;
BEGIN
    scope := CASE WHEN TG_OP='INSERT' THEN NEW.business_id ELSE OLD.business_id END;
    PERFORM exotic_lock_business(scope);
    SELECT currency_code INTO base_code FROM businesses_business WHERE id=scope;
    IF TG_OP='DELETE' THEN
        IF OLD.currency_id=base_code THEN RAISE EXCEPTION 'Base currency cannot be removed' USING ERRCODE='23514'; END IF;
        RETURN OLD;
    END IF;
    IF (TG_OP='UPDATE' AND (NEW.currency_id,NEW.business_id) IS DISTINCT FROM (OLD.currency_id,OLD.business_id)) OR
       (NEW.currency_id=base_code AND NOT NEW.is_active) THEN
        RAISE EXCEPTION 'Invalid currency membership change' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER business_currency_guard BEFORE INSERT OR UPDATE OR DELETE ON currencies_businesscurrency
FOR EACH ROW EXECUTE FUNCTION exotic_currency_membership_guard();

CREATE FUNCTION exotic_business_currency_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.currency_code<>OLD.currency_code AND EXISTS(SELECT 1 FROM currencies_businesscurrency WHERE business_id=OLD.id) THEN
        RAISE EXCEPTION 'Established base currency is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER base_currency_guard BEFORE UPDATE OF currency_code ON businesses_business
FOR EACH ROW EXECUTE FUNCTION exotic_business_currency_guard();

CREATE FUNCTION exotic_exchange_rate_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE scope uuid; target_currency uuid; target_date date; limit_date date; code text; base_code text;
BEGIN
    scope:=CASE WHEN TG_OP='INSERT' THEN NEW.business_id ELSE OLD.business_id END;
    target_currency:=CASE WHEN TG_OP='INSERT' THEN NEW.currency_id ELSE OLD.currency_id END;
    target_date:=CASE WHEN TG_OP='INSERT' THEN NEW.effective_date ELSE OLD.effective_date END;
    PERFORM exotic_lock_business(scope);
    SELECT max(end_date) INTO limit_date FROM ledger_accountingperiod WHERE business_id=scope AND status='closed';
    IF limit_date IS NOT NULL AND (target_date<=limit_date OR
        (TG_OP<>'DELETE' AND NEW.effective_date<=limit_date)) THEN
        RAISE EXCEPTION 'Exchange rate affects a closed period' USING ERRCODE='23514';
    END IF;
    SELECT max(p.effective_date) INTO limit_date FROM ledger_posting p JOIN ledger_postingline l ON l.posting_id=p.id
        WHERE l.currency_id=target_currency AND p.is_finalized;
    IF limit_date IS NOT NULL AND (target_date<=limit_date OR
        (TG_OP<>'DELETE' AND NEW.effective_date<=limit_date)) THEN
        RAISE EXCEPTION 'Exchange rate affects historical postings' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    IF TG_OP='UPDATE' AND (NEW.business_id,NEW.currency_id) IS DISTINCT FROM (OLD.business_id,OLD.currency_id) THEN
        RAISE EXCEPTION 'Exchange rate currency is immutable' USING ERRCODE='23514';
    END IF;
    SELECT bc.currency_id,b.currency_code INTO code,base_code FROM currencies_businesscurrency bc
        JOIN businesses_business b ON b.id=bc.business_id WHERE bc.id=NEW.currency_id AND bc.business_id=scope;
    IF NOT FOUND OR code=base_code THEN RAISE EXCEPTION 'Invalid foreign currency' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER exchange_rate_guard BEFORE INSERT OR UPDATE OR DELETE ON currencies_exchangerate
FOR EACH ROW EXECUTE FUNCTION exotic_exchange_rate_guard();
"""

REVERSE = """
DROP TRIGGER exchange_rate_guard ON currencies_exchangerate;
DROP FUNCTION exotic_exchange_rate_guard();
DROP TRIGGER base_currency_guard ON businesses_business;
DROP FUNCTION exotic_business_currency_guard();
DROP TRIGGER business_currency_guard ON currencies_businesscurrency;
DROP FUNCTION exotic_currency_membership_guard();
DROP TRIGGER currency_precision_guard ON currencies_currency;
DROP FUNCTION exotic_currency_guard();
ALTER TABLE currencies_exchangerate DROP CONSTRAINT exchange_rate_finite, DROP CONSTRAINT tenant_exchange_currency;
DROP TRIGGER posting_balanced_at_commit ON ledger_posting;
DROP FUNCTION exotic_posting_balance_check();
DROP TRIGGER posting_line_guard ON ledger_postingline;
DROP FUNCTION exotic_posting_line_guard();
DROP TRIGGER posting_guard ON ledger_posting;
DROP FUNCTION exotic_posting_guard();
DROP TRIGGER accounting_source_guard ON ledger_accountingsource;
DROP FUNCTION exotic_source_guard();
DROP TRIGGER document_sequence_guard ON ledger_documentsequence;
DROP FUNCTION exotic_sequence_guard();
DROP TRIGGER account_guard ON ledger_account;
DROP FUNCTION exotic_account_guard();
DROP TRIGGER account_group_guard ON ledger_accountgroup;
DROP FUNCTION exotic_account_group_guard();
DROP TRIGGER accounting_period_guard ON ledger_accountingperiod;
DROP FUNCTION exotic_period_guard();
DROP FUNCTION exotic_lock_business(uuid);
ALTER TABLE ledger_postingline DROP CONSTRAINT posting_line_finite, DROP CONSTRAINT tenant_posting_line_division,
    DROP CONSTRAINT tenant_posting_line_rate, DROP CONSTRAINT tenant_posting_line_currency,
    DROP CONSTRAINT tenant_posting_line_account, DROP CONSTRAINT tenant_posting_line_header;
ALTER TABLE ledger_posting DROP CONSTRAINT tenant_posting_reversal, DROP CONSTRAINT tenant_posting_currency,
    DROP CONSTRAINT tenant_posting_period, DROP CONSTRAINT tenant_posting_source;
ALTER TABLE ledger_account DROP CONSTRAINT tenant_account_group;
ALTER TABLE ledger_accountgroup DROP CONSTRAINT tenant_group_parent;
ALTER TABLE ledger_accountingperiod DROP CONSTRAINT period_no_overlap;
"""


class Migration(migrations.Migration):
    dependencies = [("ledger", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
