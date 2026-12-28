from django.db import migrations

RULE='bank_rules_bankrule';LINE='bank_rules_bankruleline';ROW='bank_rules_bankstatementrow'
FOREIGN={RULE:{'bank_account':'bank_and_cash_accounts_bankaccount','customer':'customers_customer','supplier':'suppliers_supplier','division':'divisions_division'},LINE:{'rule':RULE,'account':'ledger_account','project':'projects_project'},ROW:{'bank_account':'bank_and_cash_accounts_bankaccount','rule':RULE,'receipt':'receipts_receipt','payment':'payments_payment'}}
SQL='\n'.join(f'ALTER TABLE {table} ADD CONSTRAINT br_{table.removeprefix("bank_rules_")}_{field}_scope FOREIGN KEY(business_id,{field}_id) REFERENCES {target}(business_id,id);' for table,fields in FOREIGN.items() for field,target in fields.items())+'\n'+'\n'.join(f'CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();' for table in FOREIGN)+f"""
CREATE FUNCTION exotic_bank_rule_conditions() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF jsonb_typeof(NEW.conditions)<>'array' OR jsonb_array_length(NEW.conditions) NOT BETWEEN 1 AND 20 OR EXISTS (SELECT 1 FROM jsonb_array_elements(NEW.conditions) c WHERE jsonb_typeof(c)<>'string' OR length(btrim(c#>>'{{}}'))=0 OR length(c#>>'{{}}')>255) THEN RAISE EXCEPTION 'Invalid bank rule conditions' USING ERRCODE='23514'; END IF;
    IF NEW.other_contact<>'' AND (NEW.customer_id IS NOT NULL OR NEW.supplier_id IS NOT NULL) THEN RAISE EXCEPTION 'Invalid bank rule contact' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER bank_rule_conditions BEFORE INSERT OR UPDATE ON {RULE} FOR EACH ROW EXECUTE FUNCTION exotic_bank_rule_conditions();
CREATE FUNCTION exotic_check_bank_rule(p_key uuid) RETURNS void LANGUAGE plpgsql AS $$ DECLARE rule_row {RULE}%ROWTYPE; line_count bigint; percents numeric; BEGIN
    SELECT * INTO rule_row FROM {RULE} WHERE id=p_key; IF NOT FOUND THEN RETURN; END IF;
    SELECT count(*),COALESCE(sum(amount) FILTER (WHERE mode='percentage'),0) INTO line_count,percents FROM {LINE} WHERE rule_id=p_key;
    IF line_count NOT BETWEEN 1 AND 20 OR percents NOT IN (0,100) OR EXISTS(SELECT 1 FROM {LINE} l LEFT JOIN ledger_account a ON a.id=l.account_id WHERE l.rule_id=p_key AND ((l.account_id IS NOT NULL AND a.role NOT IN ('general','tax')) OR (l.account_id IS NULL AND ((rule_row.customer_id IS NULL AND rule_row.supplier_id IS NULL) OR l.project_id IS NOT NULL)))) THEN RAISE EXCEPTION 'Invalid bank rule allocations' USING ERRCODE='23514'; END IF;
END; $$;
CREATE FUNCTION exotic_bank_rule_allocation_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF TG_TABLE_NAME='{RULE}' THEN PERFORM exotic_check_bank_rule(COALESCE(NEW.id,OLD.id)); ELSE PERFORM exotic_check_bank_rule(COALESCE(NEW.rule_id,OLD.rule_id)); END IF; RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER bank_rule_allocation AFTER INSERT OR UPDATE OR DELETE ON {RULE} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_bank_rule_allocation_trigger();
CREATE CONSTRAINT TRIGGER bank_rule_line_allocation AFTER INSERT OR UPDATE OR DELETE ON {LINE} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_bank_rule_allocation_trigger();
CREATE FUNCTION exotic_bank_statement_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF ROW(OLD.business_id,OLD.bank_account_id,OLD.external_id,OLD.document_date,OLD.description,OLD.amount) IS DISTINCT FROM ROW(NEW.business_id,NEW.bank_account_id,NEW.external_id,NEW.document_date,NEW.description,NEW.amount) THEN RAISE EXCEPTION 'Bank statement source is immutable' USING ERRCODE='23514'; END IF; RETURN NEW;
END; $$;
CREATE TRIGGER bank_statement_immutable BEFORE UPDATE ON {ROW} FOR EACH ROW EXECUTE FUNCTION exotic_bank_statement_immutable();
CREATE FUNCTION exotic_check_statement_row(p_key uuid) RETURNS void LANGUAGE plpgsql AS $$ DECLARE row_value {ROW}%ROWTYPE; valid boolean; BEGIN
    SELECT * INTO row_value FROM {ROW} WHERE id=p_key; IF NOT FOUND OR row_value.rule_id IS NULL THEN RETURN; END IF;
    IF row_value.receipt_id IS NOT NULL THEN SELECT EXISTS(SELECT 1 FROM receipts_receipt WHERE id=row_value.receipt_id AND business_id=row_value.business_id AND bank_account_id=row_value.bank_account_id AND document_date=row_value.document_date AND reference=row_value.external_id AND total=row_value.amount) INTO valid;
    ELSE SELECT EXISTS(SELECT 1 FROM payments_payment WHERE id=row_value.payment_id AND business_id=row_value.business_id AND bank_account_id=row_value.bank_account_id AND document_date=row_value.document_date AND reference=row_value.external_id AND total=-row_value.amount) INTO valid; END IF;
    IF NOT valid THEN RAISE EXCEPTION 'Bank statement document mismatch' USING ERRCODE='23514'; END IF;
END; $$;
CREATE FUNCTION exotic_statement_check_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE key_value uuid; BEGIN
    IF TG_TABLE_NAME='{ROW}' THEN PERFORM exotic_check_statement_row(COALESCE(NEW.id,OLD.id));
    ELSIF TG_TABLE_NAME='receipts_receipt' THEN SELECT id INTO key_value FROM {ROW} WHERE receipt_id=COALESCE(NEW.id,OLD.id); PERFORM exotic_check_statement_row(key_value);
    ELSE SELECT id INTO key_value FROM {ROW} WHERE payment_id=COALESCE(NEW.id,OLD.id); PERFORM exotic_check_statement_row(key_value); END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER bank_statement_check AFTER INSERT OR UPDATE OR DELETE ON {ROW} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_statement_check_trigger();
CREATE CONSTRAINT TRIGGER receipt_statement_check AFTER INSERT OR UPDATE OR DELETE ON receipts_receipt DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_statement_check_trigger();
CREATE CONSTRAINT TRIGGER payment_statement_check AFTER INSERT OR UPDATE OR DELETE ON payments_payment DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_statement_check_trigger();
"""
REVERSE=f"""
DROP TRIGGER payment_statement_check ON payments_payment;
DROP TRIGGER receipt_statement_check ON receipts_receipt;
DROP TRIGGER bank_statement_check ON {ROW};
DROP FUNCTION exotic_statement_check_trigger(); DROP FUNCTION exotic_check_statement_row(uuid);
DROP TRIGGER bank_statement_immutable ON {ROW}; DROP FUNCTION exotic_bank_statement_immutable();
DROP TRIGGER bank_rule_line_allocation ON {LINE}; DROP TRIGGER bank_rule_allocation ON {RULE}; DROP FUNCTION exotic_bank_rule_allocation_trigger(); DROP FUNCTION exotic_check_bank_rule(uuid);
DROP TRIGGER bank_rule_conditions ON {RULE}; DROP FUNCTION exotic_bank_rule_conditions();
"""+'\n'.join(f'DROP TRIGGER exotic_migration_guard ON {table};' for table in FOREIGN)+'\n'+'\n'.join(f'ALTER TABLE {table} DROP CONSTRAINT br_{table.removeprefix("bank_rules_")}_{field}_scope;' for table,fields in FOREIGN.items() for field in fields)


class Migration(migrations.Migration):
    dependencies=[('bank_rules','0001_initial'),('legacy_import','0003_migration_scope_guard')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
