from django.db import migrations

SQL = """
ALTER TABLE journal_entries_journalentry ADD CONSTRAINT tenant_journal_source
    FOREIGN KEY (business_id, source_id) REFERENCES ledger_accountingsource (business_id, id);
ALTER TABLE journal_entries_journalentryline ADD CONSTRAINT tenant_journal_line_header
    FOREIGN KEY (business_id, journal_entry_id) REFERENCES journal_entries_journalentry (business_id, id);
ALTER TABLE journal_entries_journalentryline ADD CONSTRAINT tenant_journal_line_account
    FOREIGN KEY (business_id, account_id) REFERENCES ledger_account (business_id, id);
ALTER TABLE journal_entries_journalentryline ADD CONSTRAINT tenant_journal_line_currency
    FOREIGN KEY (business_id, currency_id) REFERENCES currencies_businesscurrency (business_id, id);
ALTER TABLE journal_entries_journalentryline ADD CONSTRAINT tenant_journal_line_division
    FOREIGN KEY (business_id, division_id) REFERENCES divisions_division (business_id, id);
ALTER TABLE journal_entries_journalentryline ADD CONSTRAINT journal_line_finite
    CHECK (debit <> 'NaN'::numeric AND credit <> 'NaN'::numeric);

CREATE FUNCTION exotic_journal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exotic_lock_business(CASE WHEN TG_OP='INSERT' THEN NEW.business_id ELSE OLD.business_id END);
    IF TG_OP='INSERT' THEN
        IF NEW.status<>'draft' THEN RAISE EXCEPTION 'Journal must start as draft' USING ERRCODE='23514'; END IF;
        RETURN NEW;
    END IF;
    IF TG_OP='DELETE' THEN
        IF OLD.status<>'draft' THEN RAISE EXCEPTION 'Posted journal is immutable' USING ERRCODE='23514'; END IF;
        RETURN OLD;
    END IF;
    IF NEW.business_id<>OLD.business_id OR
        (OLD.status='draft' AND NEW.status NOT IN ('draft','posted')) OR
        (OLD.status<>'draft' AND (OLD.status<>'posted' OR NEW.status<>'reversed' OR NEW.version<>OLD.version+1 OR
         (to_jsonb(NEW)-ARRAY['status','version','updated_at']) IS DISTINCT FROM
         (to_jsonb(OLD)-ARRAY['status','version','updated_at']))) THEN
        RAISE EXCEPTION 'Invalid journal transition or immutable posted document' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER journal_guard BEFORE INSERT OR UPDATE OR DELETE ON journal_entries_journalentry
FOR EACH ROW EXECUTE FUNCTION exotic_journal_guard();

CREATE FUNCTION exotic_journal_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE header journal_entries_journalentry%ROWTYPE; target uuid;
BEGIN
    target:=CASE WHEN TG_OP='DELETE' THEN OLD.journal_entry_id ELSE NEW.journal_entry_id END;
    IF TG_OP='UPDATE' AND (NEW.business_id,NEW.journal_entry_id) IS DISTINCT FROM (OLD.business_id,OLD.journal_entry_id) THEN
        RAISE EXCEPTION 'Journal line header is immutable' USING ERRCODE='23514';
    END IF;
    SELECT * INTO header FROM journal_entries_journalentry WHERE id=target FOR UPDATE;
    IF NOT FOUND OR header.status<>'draft' THEN
        RAISE EXCEPTION 'Posted journal lines are immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER journal_line_guard BEFORE INSERT OR UPDATE OR DELETE ON journal_entries_journalentryline
FOR EACH ROW EXECUTE FUNCTION exotic_journal_line_guard();
"""
REVERSE = """
DROP TRIGGER journal_line_guard ON journal_entries_journalentryline;
DROP FUNCTION exotic_journal_line_guard();
DROP TRIGGER journal_guard ON journal_entries_journalentry;
DROP FUNCTION exotic_journal_guard();
ALTER TABLE journal_entries_journalentryline DROP CONSTRAINT journal_line_finite, DROP CONSTRAINT tenant_journal_line_division,
 DROP CONSTRAINT tenant_journal_line_currency, DROP CONSTRAINT tenant_journal_line_account, DROP CONSTRAINT tenant_journal_line_header;
ALTER TABLE journal_entries_journalentry DROP CONSTRAINT tenant_journal_source;
"""


class Migration(migrations.Migration):
    dependencies = [("journal_entries", "0002_initial"), ("ledger", "0002_integrity")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
