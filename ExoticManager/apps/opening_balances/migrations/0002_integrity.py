from django.db import migrations

SQL = """
ALTER TABLE opening_balances_openingbalanceimport ADD CONSTRAINT tenant_opening_source
    FOREIGN KEY (business_id, source_id) REFERENCES ledger_accountingsource (business_id, id);
ALTER TABLE opening_balances_openingbalanceline ADD CONSTRAINT tenant_opening_line_header
    FOREIGN KEY (business_id, opening_balance_id) REFERENCES opening_balances_openingbalanceimport (business_id, id);
ALTER TABLE opening_balances_openingbalanceline ADD CONSTRAINT tenant_opening_line_account
    FOREIGN KEY (business_id, account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE opening_balances_openingbalanceline ADD CONSTRAINT tenant_opening_line_currency
    FOREIGN KEY (business_id, currency_id) REFERENCES currencies_businesscurrency (business_id, id);
ALTER TABLE opening_balances_openingbalanceline ADD CONSTRAINT tenant_opening_line_division
    FOREIGN KEY (business_id, division_id) REFERENCES divisions_division (business_id, id);
ALTER TABLE opening_balances_openingbalanceline ADD CONSTRAINT opening_line_finite
    CHECK (debit <> 'NaN'::numeric AND credit <> 'NaN'::numeric);

CREATE FUNCTION exotic_opening_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='INSERT' THEN NEW.business_id ELSE OLD.business_id END);
    IF TG_OP='INSERT' THEN
        IF NEW.source_id IS NOT NULL OR EXISTS(SELECT 1 FROM ledger_posting WHERE business_id=NEW.business_id AND is_finalized) THEN
            RAISE EXCEPTION 'Opening balance must precede postings' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP='DELETE' THEN
        IF OLD.source_id IS NOT NULL THEN RAISE EXCEPTION 'Opening balance is immutable' USING ERRCODE='23514'; END IF;
        RETURN OLD;
    END IF;
    IF OLD.business_id<>NEW.business_id OR (OLD.source_id IS NOT NULL AND
        (NEW.version<>OLD.version+1 OR (to_jsonb(NEW)-ARRAY['version','updated_at']) IS DISTINCT FROM
         (to_jsonb(OLD)-ARRAY['version','updated_at'])) ) THEN
        RAISE EXCEPTION 'Opening balance is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER opening_guard BEFORE INSERT OR UPDATE OR DELETE ON opening_balances_openingbalanceimport
FOR EACH ROW EXECUTE FUNCTION exotic_opening_guard();

CREATE FUNCTION exotic_opening_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE header opening_balances_openingbalanceimport%ROWTYPE; target uuid;
BEGIN
    target:=CASE WHEN TG_OP='DELETE' THEN OLD.opening_balance_id ELSE NEW.opening_balance_id END;
    IF TG_OP='UPDATE' AND (NEW.business_id,NEW.opening_balance_id) IS DISTINCT FROM (OLD.business_id,OLD.opening_balance_id) THEN
        RAISE EXCEPTION 'Opening line header is immutable' USING ERRCODE='23514';
    END IF;
    SELECT * INTO header FROM opening_balances_openingbalanceimport WHERE id=target FOR UPDATE;
    IF NOT FOUND OR header.source_id IS NOT NULL THEN
        RAISE EXCEPTION 'Posted opening balance lines are immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER opening_line_guard BEFORE INSERT OR UPDATE OR DELETE ON opening_balances_openingbalanceline
FOR EACH ROW EXECUTE FUNCTION exotic_opening_line_guard();

CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s ledger_accountingsource%ROWTYPE; p ledger_posting%ROWTYPE;
        j journal_entries_journalentry%ROWTYPE; o opening_balances_openingbalanceimport%ROWTYPE;
        reversed boolean; doc_count integer; posting_count integer;
BEGIN
    IF source_key IS NULL THEN RETURN; END IF;
    SELECT * INTO s FROM ledger_accountingsource WHERE id=source_key;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT * INTO p FROM ledger_posting WHERE source_id=s.id AND reversal_of_id IS NULL AND is_finalized;
    IF NOT FOUND THEN RAISE EXCEPTION 'Accounting source requires an original posting' USING ERRCODE='23514'; END IF;
    SELECT EXISTS(SELECT 1 FROM ledger_posting WHERE reversal_of_id=p.id AND is_finalized) INTO reversed;
    SELECT count(*) INTO posting_count FROM ledger_postingline WHERE posting_id=p.id;
    IF s.kind='journal_entry' THEN
        SELECT * INTO j FROM journal_entries_journalentry WHERE id=s.document_id AND business_id=s.business_id;
        IF NOT FOUND OR j.source_id IS DISTINCT FROM s.id OR j.reference<>p.reference OR j.entry_date<>p.effective_date OR
           (j.status='reversed')<>reversed OR j.status NOT IN ('posted','reversed') OR p.description<>j.description THEN
            RAISE EXCEPTION 'Journal and accounting source differ' USING ERRCODE='23514';
        END IF;
        SELECT count(*) INTO doc_count FROM journal_entries_journalentryline WHERE journal_entry_id=j.id;
        IF doc_count<>posting_count OR EXISTS(
            SELECT 1 FROM journal_entries_journalentryline d LEFT JOIN ledger_postingline l
            ON l.posting_id=p.id AND l.source_line_id=d.id WHERE d.journal_entry_id=j.id AND
            (l.id IS NULL OR (d.account_id,d.currency_id,d.debit,d.credit,d.division_id,d.description,d.position)
             IS DISTINCT FROM (l.account_id,l.currency_id,l.debit,l.credit,l.division_id,l.description,l.position))
        ) THEN RAISE EXCEPTION 'Journal lines and posting lines differ' USING ERRCODE='23514'; END IF;
    ELSIF s.kind='opening_balance' THEN
        SELECT * INTO o FROM opening_balances_openingbalanceimport WHERE id=s.document_id AND business_id=s.business_id;
        IF NOT FOUND OR o.source_id IS DISTINCT FROM s.id OR o.reference<>p.reference OR o.effective_date<>p.effective_date OR
            p.description<>o.description THEN RAISE EXCEPTION 'Opening balance and source differ' USING ERRCODE='23514'; END IF;
        SELECT count(*) INTO doc_count FROM opening_balances_openingbalanceline WHERE opening_balance_id=o.id;
        IF doc_count<>posting_count OR EXISTS(
            SELECT 1 FROM opening_balances_openingbalanceline d LEFT JOIN ledger_postingline l
            ON l.posting_id=p.id AND l.source_line_id=d.id WHERE d.opening_balance_id=o.id AND
            (l.id IS NULL OR (d.account_id,d.currency_id,d.debit,d.credit,d.division_id,d.description,d.position)
             IS DISTINCT FROM (l.account_id,l.currency_id,l.debit,l.credit,l.division_id,l.description,l.position))
        ) THEN RAISE EXCEPTION 'Opening lines and posting lines differ' USING ERRCODE='23514'; END IF;
    ELSE RAISE EXCEPTION 'Unimplemented accounting source kind' USING ERRCODE='23514';
    END IF;
END;
$$;

CREATE FUNCTION exotic_source_from_source() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM exotic_source_consistency(NEW.id); RETURN NULL; END;
$$;
CREATE FUNCTION exotic_source_from_posting() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM exotic_source_consistency(NEW.source_id); RETURN NULL; END;
$$;
CREATE FUNCTION exotic_source_from_journal() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE current_source uuid;
BEGIN
    SELECT source_id INTO current_source FROM journal_entries_journalentry WHERE id=NEW.id;
    PERFORM exotic_source_consistency(current_source);
    RETURN NULL;
END;
$$;
CREATE FUNCTION exotic_source_from_opening() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE current_source uuid;
BEGIN
    SELECT source_id INTO current_source FROM opening_balances_openingbalanceimport WHERE id=NEW.id;
    IF FOUND THEN
        IF current_source IS NULL THEN RAISE EXCEPTION 'Opening balance must be posted' USING ERRCODE='23514'; END IF;
        PERFORM exotic_source_consistency(current_source);
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER source_document_check AFTER INSERT OR UPDATE ON ledger_accountingsource
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_source_from_source();
CREATE CONSTRAINT TRIGGER posting_document_check AFTER INSERT OR UPDATE ON ledger_posting
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_source_from_posting();
CREATE CONSTRAINT TRIGGER journal_posting_check AFTER INSERT OR UPDATE ON journal_entries_journalentry
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_source_from_journal();
CREATE CONSTRAINT TRIGGER opening_posting_check AFTER INSERT OR UPDATE ON opening_balances_openingbalanceimport
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_source_from_opening();
"""
REVERSE = """
DROP TRIGGER opening_posting_check ON opening_balances_openingbalanceimport;
DROP TRIGGER journal_posting_check ON journal_entries_journalentry;
DROP TRIGGER posting_document_check ON ledger_posting;
DROP TRIGGER source_document_check ON ledger_accountingsource;
DROP FUNCTION exotic_source_from_opening();
DROP FUNCTION exotic_source_from_journal();
DROP FUNCTION exotic_source_from_posting();
DROP FUNCTION exotic_source_from_source();
DROP FUNCTION exotic_source_consistency(uuid);
DROP TRIGGER opening_line_guard ON opening_balances_openingbalanceline;
DROP FUNCTION exotic_opening_line_guard();
DROP TRIGGER opening_guard ON opening_balances_openingbalanceimport;
DROP FUNCTION exotic_opening_guard();
ALTER TABLE opening_balances_openingbalanceline DROP CONSTRAINT opening_line_finite,
 DROP CONSTRAINT tenant_opening_line_division,DROP CONSTRAINT tenant_opening_line_currency,
 DROP CONSTRAINT tenant_opening_line_account,DROP CONSTRAINT tenant_opening_line_header;
ALTER TABLE opening_balances_openingbalanceimport DROP CONSTRAINT tenant_opening_source;
"""


class Migration(migrations.Migration):
    dependencies=[("opening_balances","0001_initial"),("ledger","0002_integrity"),("journal_entries","0003_integrity")]
    operations=[migrations.RunSQL(SQL,REVERSE)]
