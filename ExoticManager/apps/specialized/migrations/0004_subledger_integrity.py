from django.db import migrations

INV = "investments_investment"
MOV = "investments_investmentmovement"
TRAN = "investments_investmenttransaction"
VAL = "investments_investmentvaluation"
CAP = "capital_accounts_capitalaccount"
SUB = "capital_accounts_capitalsubaccount"
CAT = "capital_accounts_capitalallocation"
CT = "capital_accounts_capitaltransaction"
SPA = "special_accounts_specialaccount"
ST = "special_accounts_specialaccounttransaction"
FK = {
    INV: {
        **{
            field: "ledger_account"
            for field in ("cost_account", "valuation_account", "realized_account", "unrealized_account")
        },
        "division": "divisions_division",
    },
    MOV: {"investment": INV, "posting_line": "ledger_postingline"},
    TRAN: {"investment": INV, "offset_account": "ledger_account", "source": "ledger_accountingsource"},
    VAL: {"investment": INV, "source": "ledger_accountingsource"},
    CAP: {
        "currency": "currencies_businesscurrency",
        "control_account": "ledger_account",
        "division": "divisions_division",
    },
    SUB: {},
    CAT: {"posting_line": "ledger_postingline", "subaccount": SUB},
    CT: {
        "account": CAP,
        "subaccount": SUB,
        "offset_account": "ledger_account",
        "source": "ledger_accountingsource",
        "division": "divisions_division",
        "project": "projects_project",
    },
    SPA: {
        "currency": "currencies_businesscurrency",
        "control_account": "ledger_account",
        "division": "divisions_division",
        "tax_code": "taxes_taxcode",
    },
    ST: {
        "account": SPA,
        "offset_account": "ledger_account",
        "source": "ledger_accountingsource",
        "division": "divisions_division",
        "project": "projects_project",
        "tax_code": "taxes_taxcode",
    },
}
DOCS = [TRAN, VAL, CT, ST]
SQL = (
    "\n".join(
        f"ALTER TABLE {table} ADD CONSTRAINT {table[:28]}_{field}_scope FOREIGN KEY (business_id,{field}_id) REFERENCES {target}(business_id,id);"
        for table, fields in FK.items()
        for field, target in fields.items()
    )
    + "\n"
    + "\n".join(
        f"CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();"
        for table in FK
    )
    + "\n"
    + "\n".join(
        f"CREATE TRIGGER specialized_document_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_document_immutable(); CREATE CONSTRAINT TRIGGER specialized_document_check AFTER INSERT OR UPDATE OR DELETE ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_specialized_document_check();"
        for table in DOCS
    )
    + f"""
CREATE TRIGGER capital_account_history BEFORE UPDATE OR DELETE ON {CAP} FOR EACH ROW EXECUTE FUNCTION exotic_party_guard('capital_account');
CREATE TRIGGER special_account_history BEFORE UPDATE OR DELETE ON {SPA} FOR EACH ROW EXECUTE FUNCTION exotic_party_guard('special_account');
CREATE FUNCTION exotic_investment_history() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF EXISTS(SELECT 1 FROM specialized_dimensionallocation WHERE business_id=OLD.business_id AND kind='investment' AND object_id=OLD.id) THEN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Investment has historical movements' USING ERRCODE='23514'; END IF;
        IF ROW(OLD.cost_account_id,OLD.valuation_account_id) IS DISTINCT FROM ROW(NEW.cost_account_id,NEW.valuation_account_id) THEN RAISE EXCEPTION 'Investment historical accounts are immutable' USING ERRCODE='23514'; END IF;
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
END; $$;
CREATE TRIGGER investment_history BEFORE UPDATE OR DELETE ON {INV} FOR EACH ROW EXECUTE FUNCTION exotic_investment_history();
CREATE FUNCTION exotic_subledger_dimension_account() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE account uuid; found_id uuid; tab text; BEGIN
    IF NEW.kind NOT IN ('investment','capital_account','special_account') THEN RETURN NEW; END IF;
    SELECT account_id INTO account FROM ledger_postingline WHERE id=NEW.posting_line_id;
    tab:=exotic_dimension_table(NEW.kind);
    IF NEW.kind='investment' THEN
        EXECUTE format('SELECT id FROM %I WHERE business_id=$1 AND id=$2 AND $3 IN(cost_account_id,valuation_account_id)',tab) INTO found_id USING NEW.business_id,NEW.object_id,account;
    ELSE
        EXECUTE format('SELECT id FROM %I WHERE business_id=$1 AND id=$2 AND control_account_id=$3',tab) INTO found_id USING NEW.business_id,NEW.object_id,account;
    END IF;
    IF found_id IS NULL THEN RAISE EXCEPTION 'Subledger control account does not match dimension' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER subledger_dimension_account BEFORE INSERT ON specialized_dimensionallocation FOR EACH ROW EXECUTE FUNCTION exotic_subledger_dimension_account();
CREATE FUNCTION exotic_investment_movement_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF NOT EXISTS(SELECT 1 FROM specialized_dimensionallocation d JOIN ledger_postingline p ON p.id=d.posting_line_id JOIN {INV} i ON i.id=d.object_id
         WHERE d.kind='investment' AND d.object_id=NEW.investment_id AND d.posting_line_id=NEW.posting_line_id AND d.business_id=NEW.business_id AND p.account_id=i.cost_account_id
           AND ((p.debit_base>0 AND NEW.quantity>0) OR (p.credit_base>0 AND NEW.quantity<0))) THEN RAISE EXCEPTION 'Investment movement does not match cost posting' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER investment_movement_guard BEFORE INSERT ON {MOV} FOR EACH ROW EXECUTE FUNCTION exotic_investment_movement_guard();
CREATE TRIGGER investment_movement_immutable BEFORE UPDATE OR DELETE ON {MOV} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_immutable();
CREATE FUNCTION exotic_capital_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF NOT EXISTS(SELECT 1 FROM specialized_dimensionallocation WHERE kind='capital_account' AND posting_line_id=NEW.posting_line_id AND business_id=NEW.business_id) THEN RAISE EXCEPTION 'Capital category requires a capital posting' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER capital_allocation_guard BEFORE INSERT ON {CAT} FOR EACH ROW EXECUTE FUNCTION exotic_capital_allocation_guard();
CREATE TRIGGER capital_allocation_immutable BEFORE UPDATE OR DELETE ON {CAT} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_immutable();
CREATE FUNCTION exotic_additional_reversal_check(posting_key uuid) RETURNS void LANGUAGE plpgsql AS $$ DECLARE original_key uuid; reversal_key uuid; BEGIN
    SELECT reversal_of_id,id INTO original_key,reversal_key FROM ledger_posting WHERE id=posting_key;
    IF original_key IS NULL THEN SELECT reversal_of_id,id INTO original_key,reversal_key FROM ledger_posting WHERE reversal_of_id=posting_key; END IF;
    IF original_key IS NULL OR reversal_key IS NULL THEN RETURN; END IF;
    IF EXISTS(
       (SELECT p.source_line_id,m.investment_id,m.quantity FROM {MOV} m JOIN ledger_postingline p ON p.id=m.posting_line_id WHERE p.posting_id=original_key
        EXCEPT ALL SELECT p.source_line_id,m.investment_id,-m.quantity FROM {MOV} m JOIN ledger_postingline p ON p.id=m.posting_line_id WHERE p.posting_id=reversal_key)
       UNION ALL
       (SELECT p.source_line_id,m.investment_id,-m.quantity FROM {MOV} m JOIN ledger_postingline p ON p.id=m.posting_line_id WHERE p.posting_id=reversal_key
        EXCEPT ALL SELECT p.source_line_id,m.investment_id,m.quantity FROM {MOV} m JOIN ledger_postingline p ON p.id=m.posting_line_id WHERE p.posting_id=original_key)
    ) OR EXISTS(
       (SELECT p.source_line_id,c.subaccount_id FROM {CAT} c JOIN ledger_postingline p ON p.id=c.posting_line_id WHERE p.posting_id=original_key
        EXCEPT ALL SELECT p.source_line_id,c.subaccount_id FROM {CAT} c JOIN ledger_postingline p ON p.id=c.posting_line_id WHERE p.posting_id=reversal_key)
       UNION ALL
       (SELECT p.source_line_id,c.subaccount_id FROM {CAT} c JOIN ledger_postingline p ON p.id=c.posting_line_id WHERE p.posting_id=reversal_key
        EXCEPT ALL SELECT p.source_line_id,c.subaccount_id FROM {CAT} c JOIN ledger_postingline p ON p.id=c.posting_line_id WHERE p.posting_id=original_key)
    ) THEN RAISE EXCEPTION 'Specialized reversal units or categories differ' USING ERRCODE='23514'; END IF;
END; $$;
CREATE FUNCTION exotic_additional_reversal_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE posting_key uuid; BEGIN
    IF TG_TABLE_NAME='ledger_posting' THEN posting_key:=NEW.id;
    ELSE SELECT posting_id INTO posting_key FROM ledger_postingline WHERE id=NEW.posting_line_id; END IF;
    PERFORM exotic_additional_reversal_check(posting_key); RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER posting_additional_reversal AFTER INSERT OR UPDATE ON ledger_posting DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_additional_reversal_trigger();
CREATE CONSTRAINT TRIGGER investment_movement_reversal AFTER INSERT ON {MOV} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_additional_reversal_trigger();
CREATE CONSTRAINT TRIGGER capital_allocation_reversal AFTER INSERT ON {CAT} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_additional_reversal_trigger();
"""
)
REVERSE = (
    f"""
DROP TRIGGER capital_allocation_reversal ON {CAT}; DROP TRIGGER investment_movement_reversal ON {MOV}; DROP TRIGGER posting_additional_reversal ON ledger_posting;
DROP FUNCTION exotic_additional_reversal_trigger(); DROP FUNCTION exotic_additional_reversal_check(uuid);
DROP TRIGGER capital_allocation_immutable ON {CAT}; DROP TRIGGER capital_allocation_guard ON {CAT}; DROP FUNCTION exotic_capital_allocation_guard();
DROP TRIGGER investment_movement_immutable ON {MOV}; DROP TRIGGER investment_movement_guard ON {MOV}; DROP FUNCTION exotic_investment_movement_guard();
DROP TRIGGER subledger_dimension_account ON specialized_dimensionallocation; DROP FUNCTION exotic_subledger_dimension_account();
DROP TRIGGER investment_history ON {INV}; DROP FUNCTION exotic_investment_history();
DROP TRIGGER special_account_history ON {SPA}; DROP TRIGGER capital_account_history ON {CAP};
"""
    + "\n".join(
        f"DROP TRIGGER specialized_document_check ON {table}; DROP TRIGGER specialized_document_immutable ON {table};"
        for table in DOCS
    )
    + "\n"
    + "\n".join(f"DROP TRIGGER exotic_migration_guard ON {table};" for table in FK)
    + "\n"
    + "\n".join(
        f"ALTER TABLE {table} DROP CONSTRAINT {table[:28]}_{field}_scope;"
        for table, fields in FK.items()
        for field in fields
    )
)


class Migration(migrations.Migration):
    dependencies = [
        ("specialized", "0003_party_integrity"),
        ("ledger", "0016_alter_accountingsource_kind_and_more"),
        ("investments", "0001_initial"),
        ("capital_accounts", "0001_initial"),
        ("special_accounts", "0001_initial"),
    ]
    operations = [migrations.RunSQL(SQL, REVERSE)]
