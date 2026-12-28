from django.db import migrations

SQL = """
ALTER TABLE taxes_taxrate ADD CONSTRAINT tenant_taxrate_code
    FOREIGN KEY (business_id,tax_code_id) REFERENCES taxes_taxcode(business_id,id);
ALTER TABLE taxes_taxcomponent ADD CONSTRAINT tenant_taxcomponent_rate
    FOREIGN KEY (business_id,rate_id) REFERENCES taxes_taxrate(business_id,id);
ALTER TABLE taxes_taxcomponent ADD CONSTRAINT tenant_taxcomponent_account
    FOREIGN KEY (business_id,account_id) REFERENCES ledger_account(business_id,id);
ALTER TABLE taxes_taxcomponent ADD CONSTRAINT tax_percentage_finite CHECK (percentage <> 'NaN'::numeric);

CREATE FUNCTION exotic_tax_rate_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP<>'INSERT' AND OLD.is_finalized THEN
        RAISE EXCEPTION 'Published tax rate is immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    PERFORM exotic_lock_business(NEW.business_id);
    IF EXISTS(SELECT 1 FROM ledger_accountingperiod WHERE business_id=NEW.business_id
        AND status='closed' AND end_date>=NEW.effective_date) THEN
        RAISE EXCEPTION 'Tax rate affects a closed period' USING ERRCODE='23514';
    END IF;
    IF TG_OP='INSERT' AND NEW.is_finalized THEN
        RAISE EXCEPTION 'Add tax components before finalizing' USING ERRCODE='23514';
    END IF;
    IF TG_OP='UPDATE' AND (to_jsonb(NEW)-ARRAY['is_finalized','updated_at']) IS DISTINCT FROM
       (to_jsonb(OLD)-ARRAY['is_finalized','updated_at']) THEN
        RAISE EXCEPTION 'Tax rate header is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER tax_rate_guard BEFORE INSERT OR UPDATE OR DELETE ON taxes_taxrate
FOR EACH ROW EXECUTE FUNCTION exotic_tax_rate_guard();

CREATE FUNCTION exotic_tax_component_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r taxes_taxrate%ROWTYPE; target uuid;
BEGIN
    target:=CASE WHEN TG_OP='DELETE' THEN OLD.rate_id ELSE NEW.rate_id END;
    IF TG_OP='UPDATE' AND (NEW.rate_id,NEW.business_id) IS DISTINCT FROM (OLD.rate_id,OLD.business_id) THEN
        RAISE EXCEPTION 'Tax component header is immutable' USING ERRCODE='23514';
    END IF;
    SELECT * INTO r FROM taxes_taxrate WHERE id=target FOR UPDATE;
    IF NOT FOUND OR r.is_finalized THEN
        RAISE EXCEPTION 'Published tax components are immutable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    IF NEW.account_id IS NOT NULL AND NOT EXISTS(
        SELECT 1 FROM ledger_account WHERE id=NEW.account_id AND business_id=NEW.business_id AND role='tax' AND is_active
    ) THEN RAISE EXCEPTION 'Invalid tax account' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER tax_component_guard BEFORE INSERT OR UPDATE OR DELETE ON taxes_taxcomponent
FOR EACH ROW EXECUTE FUNCTION exotic_tax_component_guard();

CREATE FUNCTION exotic_tax_rate_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r taxes_taxrate%ROWTYPE; n integer; pct numeric; neg numeric;
BEGIN
    SELECT * INTO r FROM taxes_taxrate WHERE id=NEW.id;
    IF NOT FOUND THEN RETURN NULL; END IF;
    SELECT count(*), coalesce(sum(percentage),0), coalesce(sum(percentage) FILTER (WHERE percentage<0),0)
        INTO n,pct,neg FROM taxes_taxcomponent WHERE rate_id=r.id;
    IF NOT r.is_finalized OR
        (r.mode='zero' AND (n<>0 OR r.reverse_charge)) OR
        (r.mode='total' AND (n<>1 OR pct<>100 OR r.reverse_charge)) OR
        (r.mode='standard' AND (n<1 OR neg< -100)) OR
        r.mode NOT IN ('zero','total','standard') THEN
        RAISE EXCEPTION 'Invalid finalized tax rate or components' USING ERRCODE='23514';
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER tax_rate_finalized_check AFTER INSERT OR UPDATE ON taxes_taxrate
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_tax_rate_check();
"""
REVERSE = """
DROP TRIGGER tax_rate_finalized_check ON taxes_taxrate;
DROP FUNCTION exotic_tax_rate_check();
DROP TRIGGER tax_component_guard ON taxes_taxcomponent;
DROP FUNCTION exotic_tax_component_guard();
DROP TRIGGER tax_rate_guard ON taxes_taxrate;
DROP FUNCTION exotic_tax_rate_guard();
ALTER TABLE taxes_taxcomponent DROP CONSTRAINT tax_percentage_finite,DROP CONSTRAINT tenant_taxcomponent_account,
 DROP CONSTRAINT tenant_taxcomponent_rate;
ALTER TABLE taxes_taxrate DROP CONSTRAINT tenant_taxrate_code;
"""
class Migration(migrations.Migration):
    dependencies=[("taxes","0002_taxrate_is_finalized"),("ledger","0002_integrity")]
    operations=[migrations.RunSQL(SQL,REVERSE)]
