from importlib import import_module

from django.db import migrations

PREVIOUS = import_module("apps.specialized.migrations.0003_party_integrity")
SOURCES = {
    **PREVIOUS.SOURCES,
    "billable_time_settlement": ("billable_time", "billable_time_billabletimesettlement"),
}
FEE = "late_payment_fees_latepaymentfee"
TIME = "billable_time_billabletimeentry"
SETTLE = "billable_time_billabletimesettlement"
RET = "withholding_tax_receipts_withholdingtaxreceipt"
FK = {
    FEE: {
        "invoice": "sales_invoices_salesinvoice",
        "income_account": "ledger_account",
        "source": "ledger_accountingsource",
    },
    TIME: {
        "customer": "customers_customer",
        "currency": "currencies_businesscurrency",
        "accrued_account": "ledger_account",
        "income_account": "ledger_account",
        "division": "divisions_division",
        "project": "projects_project",
        "source": "ledger_accountingsource",
    },
    SETTLE: {"entry": TIME, "invoice": "sales_invoices_salesinvoice", "source": "ledger_accountingsource"},
    RET: {
        "customer": "customers_customer",
        "currency": "currencies_businesscurrency",
        "receivable_account": "ledger_account",
        "recognized_account": "ledger_account",
        "source": "ledger_accountingsource",
    },
}
SQL = (
    PREVIOUS.functions(SOURCES)
    + "\n".join(
        f"ALTER TABLE {table} ADD CONSTRAINT {table[:27]}_{field}_scope FOREIGN KEY(business_id,{field}_id) REFERENCES {target}(business_id,id);"
        for table, fields in FK.items()
        for field, target in fields.items()
    )
    + "\n"
    + "\n".join(
        f"CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard(); CREATE TRIGGER specialized_document_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_document_immutable(); CREATE CONSTRAINT TRIGGER specialized_document_check AFTER INSERT OR UPDATE OR DELETE ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_specialized_document_check();"
        for table in FK
    )
    + f"""
CREATE FUNCTION exotic_time_relationship_check(entry_key uuid) RETURNS void LANGUAGE plpgsql AS $$ DECLARE item {TIME}%ROWTYPE; BEGIN
    SELECT * INTO item FROM {TIME} WHERE id=entry_key; IF NOT FOUND THEN RETURN; END IF;
    IF EXISTS(SELECT 1 FROM {SETTLE} s LEFT JOIN sales_invoices_salesinvoice i ON i.id=s.invoice_id WHERE s.entry_id=item.id AND s.status='posted'
       AND (item.status<>'posted' OR s.document_date<item.document_date OR (s.mode='invoice' AND (i.status IS DISTINCT FROM 'posted' OR i.party_id IS DISTINCT FROM item.customer_id OR i.currency_id IS DISTINCT FROM item.currency_id OR i.document_date>s.document_date)))) THEN
        RAISE EXCEPTION 'Billable time release disagrees with entry or invoice' USING ERRCODE='23514';
    END IF;
END; $$;
CREATE FUNCTION exotic_time_relationship_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE entry_key uuid; BEGIN
    IF TG_TABLE_NAME='{TIME}' THEN PERFORM exotic_time_relationship_check(COALESCE(NEW.id,OLD.id));
    ELSIF TG_TABLE_NAME='{SETTLE}' THEN PERFORM exotic_time_relationship_check(COALESCE(NEW.entry_id,OLD.entry_id));
    ELSE
        FOR entry_key IN SELECT DISTINCT entry_id FROM {SETTLE} WHERE invoice_id=COALESCE(NEW.id,OLD.id) LOOP PERFORM exotic_time_relationship_check(entry_key); END LOOP;
    END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER billable_time_entry_relationship AFTER INSERT OR UPDATE OR DELETE ON {TIME} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_time_relationship_trigger();
CREATE CONSTRAINT TRIGGER billable_time_settlement_relationship AFTER INSERT OR UPDATE OR DELETE ON {SETTLE} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_time_relationship_trigger();
CREATE CONSTRAINT TRIGGER billable_time_invoice_relationship AFTER UPDATE ON sales_invoices_salesinvoice DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_time_relationship_trigger();
CREATE FUNCTION exotic_withholding_balance(company uuid,customer_key uuid,currency_key uuid,account_key uuid) RETURNS void LANGUAGE plpgsql AS $$ DECLARE invalid boolean; BEGIN
    IF customer_key IS NULL OR currency_key IS NULL OR account_key IS NULL OR NOT EXISTS(SELECT 1 FROM {RET} r WHERE r.business_id=company AND r.customer_id=customer_key AND r.currency_id=currency_key AND r.receivable_account_id=account_key AND r.status IN ('posted','reversed')) THEN RETURN; END IF;
    WITH moves AS (
       SELECT i.document_date AS event_day,i.withholding_total amount FROM sales_invoices_salesinvoice i WHERE i.business_id=company AND i.party_id=customer_key AND i.currency_id=currency_key AND i.withholding_account_id=account_key AND i.status IN ('posted','reversed')
       UNION ALL SELECT p.effective_date,-i.withholding_total FROM sales_invoices_salesinvoice i JOIN ledger_posting p ON p.source_id=i.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE i.business_id=company AND i.party_id=customer_key AND i.currency_id=currency_key AND i.withholding_account_id=account_key AND i.status='reversed'
       UNION ALL SELECT n.document_date,-n.withholding_total FROM credit_notes_creditnote n WHERE n.business_id=company AND n.party_id=customer_key AND n.currency_id=currency_key AND n.withholding_account_id=account_key AND n.status IN ('posted','reversed')
       UNION ALL SELECT p.effective_date,n.withholding_total FROM credit_notes_creditnote n JOIN ledger_posting p ON p.source_id=n.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE n.business_id=company AND n.party_id=customer_key AND n.currency_id=currency_key AND n.withholding_account_id=account_key AND n.status='reversed'
       UNION ALL SELECT r.document_date,-r.amount FROM {RET} r WHERE r.business_id=company AND r.customer_id=customer_key AND r.currency_id=currency_key AND r.receivable_account_id=account_key AND r.status IN ('posted','reversed')
       UNION ALL SELECT p.effective_date,r.amount FROM {RET} r JOIN ledger_posting p ON p.source_id=r.source_id AND p.reversal_of_id IS NOT NULL AND p.is_finalized WHERE r.business_id=company AND r.customer_id=customer_key AND r.currency_id=currency_key AND r.receivable_account_id=account_key AND r.status='reversed'
    ), daily AS(SELECT event_day,sum(amount) amount FROM moves GROUP BY event_day), balances AS(SELECT sum(amount) OVER(ORDER BY event_day) amount FROM daily)
    SELECT EXISTS(SELECT 1 FROM balances WHERE amount<0) INTO invalid;
    IF invalid THEN RAISE EXCEPTION 'Historical withholding certificates exceed receivable balance' USING ERRCODE='23514'; END IF;
END; $$;
CREATE FUNCTION exotic_withholding_balance_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF TG_TABLE_NAME='{RET}' THEN
       PERFORM exotic_withholding_balance(COALESCE(NEW.business_id,OLD.business_id),COALESCE(NEW.customer_id,OLD.customer_id),COALESCE(NEW.currency_id,OLD.currency_id),COALESCE(NEW.receivable_account_id,OLD.receivable_account_id));
    ELSE
       PERFORM exotic_withholding_balance(COALESCE(NEW.business_id,OLD.business_id),COALESCE(NEW.party_id,OLD.party_id),COALESCE(NEW.currency_id,OLD.currency_id),COALESCE(NEW.withholding_account_id,OLD.withholding_account_id));
    END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER withholding_receipt_balance AFTER INSERT OR UPDATE OR DELETE ON {RET} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_withholding_balance_trigger();
CREATE CONSTRAINT TRIGGER withholding_invoice_balance AFTER INSERT OR UPDATE OR DELETE ON sales_invoices_salesinvoice DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_withholding_balance_trigger();
CREATE CONSTRAINT TRIGGER withholding_credit_balance AFTER INSERT OR UPDATE OR DELETE ON credit_notes_creditnote DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_withholding_balance_trigger();
"""
)
REVERSE = (
    f"""
DROP TRIGGER withholding_credit_balance ON credit_notes_creditnote; DROP TRIGGER withholding_invoice_balance ON sales_invoices_salesinvoice; DROP TRIGGER withholding_receipt_balance ON {RET};
DROP FUNCTION exotic_withholding_balance_trigger(); DROP FUNCTION exotic_withholding_balance(uuid,uuid,uuid,uuid);
DROP TRIGGER billable_time_invoice_relationship ON sales_invoices_salesinvoice; DROP TRIGGER billable_time_settlement_relationship ON {SETTLE}; DROP TRIGGER billable_time_entry_relationship ON {TIME};
DROP FUNCTION exotic_time_relationship_trigger(); DROP FUNCTION exotic_time_relationship_check(uuid);
"""
    + "\n".join(
        f"DROP TRIGGER specialized_document_check ON {table}; DROP TRIGGER specialized_document_immutable ON {table}; DROP TRIGGER exotic_migration_guard ON {table};"
        for table in FK
    )
    + "\n"
    + "\n".join(
        f"ALTER TABLE {table} DROP CONSTRAINT {table[:27]}_{field}_scope;"
        for table, fields in FK.items()
        for field in fields
    )
    + PREVIOUS.functions(PREVIOUS.SOURCES)
)


class Migration(migrations.Migration):
    dependencies = [
        ("specialized", "0005_subledger_evidence"),
        ("ledger", "0017_alter_accountingsource_kind_and_more"),
        ("late_payment_fees", "0002_portfolio_integrity"),
        ("billable_time", "0001_initial"),
        ("withholding_tax_receipts", "0001_initial"),
    ]
    operations = [migrations.RunSQL(SQL, REVERSE)]
