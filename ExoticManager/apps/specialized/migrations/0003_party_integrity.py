from importlib import import_module

from django.db import migrations

PREVIOUS = import_module("apps.specialized.migrations.0002_integrity")
ADDITIONAL = {
    "employee_settlement": ("employees", "employees_employeepayment"),
    "expense_claim_reimbursement": ("expense_claims", "expense_claims_claimreimbursement"),
}
SOURCES = {**PREVIOUS.SOURCE_TABLES, **ADDITIONAL}
CONTROL = {"employee": "employees_employee", "expense_claim_payer": "expense_claims_expenseclaimspayer"}
FK = {
    "employees_employee": {
        "currency": "currencies_businesscurrency",
        "control_account": "ledger_account",
        "division": "divisions_division",
    },
    "expense_claims_expenseclaimspayer": {
        "currency": "currencies_businesscurrency",
        "control_account": "ledger_account",
        "division": "divisions_division",
    },
    "employees_employeepayment": {
        "employee": "employees_employee",
        "bank_account": "bank_and_cash_accounts_bankaccount",
        "source": "ledger_accountingsource",
    },
    "expense_claims_claimreimbursement": {
        "payer": "expense_claims_expenseclaimspayer",
        "bank_account": "bank_and_cash_accounts_bankaccount",
        "source": "ledger_accountingsource",
    },
    "payslips_payslip": {"employee": "employees_employee", "source": "ledger_accountingsource"},
    "payslips_payslipitem": {"expense_account": "ledger_account", "liability_account": "ledger_account"},
    "payslips_payslipline": {
        "document": "payslips_payslip",
        "item": "payslips_payslipitem",
        "division": "divisions_division",
        "project": "projects_project",
    },
    "expense_claims_expenseclaim": {
        "employee": "employees_employee",
        "payer": "expense_claims_expenseclaimspayer",
        "source": "ledger_accountingsource",
    },
    "expense_claims_expenseclaimline": {
        "document": "expense_claims_expenseclaim",
        "account": "ledger_account",
        "tax_code": "taxes_taxcode",
        "division": "divisions_division",
        "project": "projects_project",
    },
}
DOCS = [
    "employees_employeepayment",
    "expense_claims_claimreimbursement",
    "payslips_payslip",
    "expense_claims_expenseclaim",
]
LINES = {
    "payslips_payslipline": "payslips_payslip",
    "expense_claims_expenseclaimline": "expense_claims_expenseclaim",
}


def functions(sources):
    table_cases = " ".join(f"WHEN '{key}' THEN '{table}'" for key, (_, table) in sources.items())
    resource_cases = " ".join(f"WHEN '{key}' THEN '{resource}'" for key, (resource, _) in sources.items())
    return f"""
CREATE OR REPLACE FUNCTION exotic_specialized_table(kind text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT CASE kind {table_cases} ELSE NULL END $$;
CREATE OR REPLACE FUNCTION exotic_specialized_resource(kind text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT CASE kind {resource_cases} ELSE NULL END $$;
"""


SQL = (
    functions(SOURCES)
    + "\n".join(
        f"ALTER TABLE {table} ADD CONSTRAINT {table[:29]}_{field}_scope FOREIGN KEY (business_id,{field}_id) REFERENCES {target}(business_id,id);"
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
    + "\n"
    + "\n".join(
        f"CREATE TRIGGER specialized_line_guard BEFORE INSERT OR UPDATE OR DELETE ON {line} FOR EACH ROW EXECUTE FUNCTION exotic_asset_entry_line_guard('{doc}');"
        for line, doc in LINES.items()
    )
    + """
CREATE FUNCTION exotic_party_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF EXISTS(SELECT 1 FROM specialized_dimensionallocation WHERE business_id=OLD.business_id AND object_id=OLD.id AND kind=TG_ARGV[0]) THEN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Account party has historical movements' USING ERRCODE='23514'; END IF;
        IF ROW(OLD.currency_id,OLD.control_account_id) IS DISTINCT FROM ROW(NEW.currency_id,NEW.control_account_id) THEN RAISE EXCEPTION 'Party historical currency and account are immutable' USING ERRCODE='23514'; END IF;
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
END; $$;
CREATE FUNCTION exotic_party_dimension_account() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE tab text; control uuid; account uuid; BEGIN
    IF NEW.kind NOT IN ('employee','expense_claim_payer') THEN RETURN NEW; END IF;
    tab:=exotic_dimension_table(NEW.kind);
    EXECUTE format('SELECT control_account_id FROM %I WHERE business_id=$1 AND id=$2 FOR KEY SHARE',tab) INTO control USING NEW.business_id,NEW.object_id;
    SELECT account_id INTO account FROM ledger_postingline WHERE id=NEW.posting_line_id;
    IF control IS DISTINCT FROM account THEN RAISE EXCEPTION 'Party dimension must match control account' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER party_dimension_account BEFORE INSERT ON specialized_dimensionallocation FOR EACH ROW EXECUTE FUNCTION exotic_party_dimension_account();
CREATE FUNCTION exotic_payroll_item_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF ROW(OLD.kind,OLD.expense_account_id,OLD.liability_account_id) IS DISTINCT FROM ROW(NEW.kind,NEW.expense_account_id,NEW.liability_account_id) AND EXISTS(SELECT 1 FROM payslips_payslipline l JOIN payslips_payslip p ON p.id=l.document_id WHERE l.item_id=OLD.id AND p.status<>'draft') THEN RAISE EXCEPTION 'Posted payroll item account is immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER payroll_item_history BEFORE UPDATE ON payslips_payslipitem FOR EACH ROW EXECUTE FUNCTION exotic_payroll_item_guard();
"""
    + "\n".join(
        f"CREATE TRIGGER specialized_party_guard BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_party_guard('{kind}');"
        for kind, table in CONTROL.items()
    )
)
REVERSE = (
    "\n".join(f"DROP TRIGGER specialized_party_guard ON {table};" for table in CONTROL.values())
    + """
DROP TRIGGER payroll_item_history ON payslips_payslipitem; DROP FUNCTION exotic_payroll_item_guard();
DROP TRIGGER party_dimension_account ON specialized_dimensionallocation; DROP FUNCTION exotic_party_dimension_account();
DROP FUNCTION exotic_party_guard();
"""
    + "\n".join(f"DROP TRIGGER specialized_line_guard ON {table};" for table in LINES)
    + "\n"
    + "\n".join(
        f"DROP TRIGGER specialized_document_check ON {table}; DROP TRIGGER specialized_document_immutable ON {table};"
        for table in DOCS
    )
    + "\n"
    + "\n".join(f"DROP TRIGGER exotic_migration_guard ON {table};" for table in FK)
    + "\n"
    + "\n".join(
        f"ALTER TABLE {table} DROP CONSTRAINT {table[:29]}_{field}_scope;"
        for table, fields in FK.items()
        for field in fields
    )
    + functions(PREVIOUS.SOURCE_TABLES)
)


class Migration(migrations.Migration):
    dependencies = [
        ("specialized", "0002_integrity"),
        ("fixed_assets", "0002_asset_integrity"),
        ("ledger", "0015_alter_accountingsource_kind_and_more"),
        ("employees", "0001_initial"),
        ("payslips", "0001_initial"),
        ("expense_claims", "0001_initial"),
    ]
    operations = [migrations.RunSQL(SQL, REVERSE)]
