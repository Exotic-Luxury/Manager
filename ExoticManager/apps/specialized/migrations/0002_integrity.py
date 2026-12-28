from django.db import migrations

SOURCE_TABLES={
 'fixed_asset_acquisition':('fixed_assets','fixed_assets_assetacquisition'),
 'fixed_asset_disposal':('fixed_assets','fixed_assets_assetdisposal'),
 'intangible_asset_acquisition':('intangible_assets','intangible_assets_intangibleacquisition'),
 'intangible_asset_disposal':('intangible_assets','intangible_assets_intangibledisposal'),
 'depreciation_entry':('depreciation_entries','depreciation_entries_depreciationentry'),
 'amortization_entry':('amortization_entries','amortization_entries_amortizationentry'),
 'investment_transaction':('investments','investments_investmenttransaction'),
 'investment_valuation':('investments','investments_investmentvaluation'),
 'payslip':('payslips','payslips_payslip'),
 'expense_claim':('expense_claims','expense_claims_expenseclaim'),
 'late_payment_fee':('late_payment_fees','late_payment_fees_latepaymentfee'),
 'billable_time':('billable_time','billable_time_billabletimeentry'),
 'withholding_tax_receipt':('withholding_tax_receipts','withholding_tax_receipts_withholdingtaxreceipt'),
 'capital_transaction':('capital_accounts','capital_accounts_capitaltransaction'),
 'special_account_transaction':('special_accounts','special_accounts_specialaccounttransaction'),
 'production_order':('production_orders','production_orders_productionorder'),
}
DIMENSIONS={'fixed_asset':'fixed_assets_fixedasset','intangible_asset':'intangible_assets_intangibleasset','investment':'investments_investment','employee':'employees_employee','capital_account':'capital_accounts_capitalaccount','special_account':'special_accounts_specialaccount','expense_claim_payer':'expense_claims_expenseclaimspayer'}
DOMAIN=' '.join(f"WHEN '{kind}' THEN '{table}'" for kind,(_,table) in SOURCE_TABLES.items())
RESOURCE=' '.join(f"WHEN '{kind}' THEN '{resource}'" for kind,(resource,_) in SOURCE_TABLES.items())
DIM=' '.join(f"WHEN '{kind}' THEN '{table}'" for kind,table in DIMENSIONS.items())
S='specialized_specializedsource';L='specialized_expectedpostingline';D='specialized_dimensionallocation'
FOREIGN={S:{'source':'ledger_accountingsource'},L:{'operation':S,'account':'ledger_account','currency':'currencies_businesscurrency','division':'divisions_division','project':'projects_project'},D:{'posting_line':'ledger_postingline'}}
SQL='\n'.join(f'ALTER TABLE {table} ADD CONSTRAINT sp_{table.removeprefix("specialized_")}_{field}_scope FOREIGN KEY(business_id,{field}_id) REFERENCES {target}(business_id,id);' for table,fields in FOREIGN.items() for field,target in fields.items())+'\n'+'\n'.join(f'CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();' for table in FOREIGN)+f"""
CREATE FUNCTION exotic_specialized_table(kind text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT CASE kind {DOMAIN} ELSE NULL END $$;
CREATE FUNCTION exotic_specialized_resource(kind text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT CASE kind {RESOURCE} ELSE NULL END $$;
CREATE FUNCTION exotic_dimension_table(kind text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT CASE kind {DIM} ELSE NULL END $$;
CREATE FUNCTION exotic_specialized_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Specialized accounting evidence is immutable' USING ERRCODE='23514'; END; $$;
CREATE TRIGGER specialized_source_immutable BEFORE UPDATE OR DELETE ON {S} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_immutable();
CREATE TRIGGER specialized_line_immutable BEFORE UPDATE OR DELETE ON {L} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_immutable();
CREATE TRIGGER dimension_immutable BEFORE UPDATE OR DELETE ON {D} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_immutable();
CREATE FUNCTION exotic_dimension_guard() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE tab text; found_id uuid; account uuid; BEGIN
    tab:=exotic_dimension_table(NEW.kind); IF tab IS NULL OR to_regclass(tab) IS NULL THEN RAISE EXCEPTION 'Invalid subledger dimension' USING ERRCODE='23503'; END IF;
    EXECUTE format('SELECT id FROM %I WHERE business_id=$1 AND id=$2 FOR KEY SHARE',tab) INTO found_id USING NEW.business_id,NEW.object_id;
    IF found_id IS NULL THEN RAISE EXCEPTION 'Subledger dimension outside company' USING ERRCODE='23503'; END IF;
    IF NEW.kind IN ('fixed_asset','intangible_asset') THEN
        SELECT account_id INTO account FROM ledger_postingline WHERE id=NEW.posting_line_id;
        EXECUTE format('SELECT id FROM %I WHERE business_id=$1 AND id=$2 AND $3 IN (cost_account_id,accumulated_account_id,expense_account_id,disposal_account_id)',tab) INTO found_id USING NEW.business_id,NEW.object_id,account;
        IF found_id IS NULL THEN RAISE EXCEPTION 'Asset posting account does not correspond to asset' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER dimension_guard BEFORE INSERT ON {D} FOR EACH ROW EXECUTE FUNCTION exotic_dimension_guard();
CREATE FUNCTION exotic_check_dimension_reversal(posting_key uuid) RETURNS void LANGUAGE plpgsql AS $$ DECLARE reversal_key uuid; original_key uuid; BEGIN
    SELECT id,reversal_of_id INTO reversal_key,original_key FROM ledger_posting WHERE id=posting_key;
    IF original_key IS NULL THEN SELECT id,reversal_of_id INTO reversal_key,original_key FROM ledger_posting WHERE reversal_of_id=posting_key; END IF;
    IF original_key IS NULL OR reversal_key IS NULL THEN RETURN; END IF;
    IF EXISTS (
        (SELECT p.source_line_id,d.kind,d.object_id FROM {D} d JOIN ledger_postingline p ON p.id=d.posting_line_id WHERE p.posting_id=original_key
          EXCEPT ALL SELECT p.source_line_id,d.kind,d.object_id FROM {D} d JOIN ledger_postingline p ON p.id=d.posting_line_id WHERE p.posting_id=reversal_key)
        UNION ALL
        (SELECT p.source_line_id,d.kind,d.object_id FROM {D} d JOIN ledger_postingline p ON p.id=d.posting_line_id WHERE p.posting_id=reversal_key
          EXCEPT ALL SELECT p.source_line_id,d.kind,d.object_id FROM {D} d JOIN ledger_postingline p ON p.id=d.posting_line_id WHERE p.posting_id=original_key)
    ) THEN RAISE EXCEPTION 'Subledger reversal dimensions differ' USING ERRCODE='23514'; END IF;
END; $$;
CREATE FUNCTION exotic_check_dimension_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE posting_key uuid; source_key uuid; BEGIN
    IF TG_TABLE_NAME='{D}' THEN SELECT posting_id INTO posting_key FROM ledger_postingline WHERE id=NEW.posting_line_id;
    ELSE posting_key:=NEW.id; END IF;
    PERFORM exotic_check_dimension_reversal(posting_key);
    SELECT source_id INTO source_key FROM ledger_posting WHERE id=posting_key;
    IF source_key IS NOT NULL THEN PERFORM exotic_source_consistency(source_key); END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER dimension_reversal_check AFTER INSERT ON {D} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_check_dimension_trigger();
CREATE CONSTRAINT TRIGGER posting_dimension_reversal_check AFTER INSERT OR UPDATE ON ledger_posting DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_check_dimension_trigger();
ALTER FUNCTION exotic_source_consistency(uuid) RENAME TO exotic_prespecialized_source_consistency;
CREATE FUNCTION exotic_source_consistency(source_key uuid) RETURNS void LANGUAGE plpgsql AS $$ DECLARE src ledger_accountingsource%ROWTYPE; operation {S}%ROWTYPE; tab text; doc_source uuid; doc_status text; doc_date date; doc_total numeric; original_key uuid; original_total numeric; reversal_count bigint; BEGIN
    SELECT * INTO src FROM ledger_accountingsource WHERE id=source_key; IF NOT FOUND THEN RETURN; END IF;
    tab:=exotic_specialized_table(src.kind);
    IF tab IS NULL THEN PERFORM exotic_prespecialized_source_consistency(source_key); RETURN; END IF;
    IF to_regclass(tab) IS NULL THEN RAISE EXCEPTION 'Specialized document model unavailable' USING ERRCODE='23503'; END IF;
    SELECT * INTO operation FROM {S} WHERE source_id=source_key;
    IF NOT FOUND OR operation.business_id<>src.business_id OR operation.document_id<>src.document_id OR operation.resource<>exotic_specialized_resource(src.kind) THEN RAISE EXCEPTION 'Specialized source disagrees with document' USING ERRCODE='23514'; END IF;
    EXECUTE format('SELECT source_id,status,document_date,total_base FROM %I WHERE id=$1 AND business_id=$2',tab) INTO doc_source,doc_status,doc_date,doc_total USING src.document_id,src.business_id;
    IF doc_source IS DISTINCT FROM source_key OR doc_status NOT IN ('posted','reversed') THEN RAISE EXCEPTION 'Specialized source document missing or unposted' USING ERRCODE='23514'; END IF;
    SELECT id INTO original_key FROM ledger_posting WHERE source_id=source_key AND reversal_of_id IS NULL AND is_finalized AND effective_date=doc_date;
    IF original_key IS NULL THEN RAISE EXCEPTION 'Specialized posting missing' USING ERRCODE='23514'; END IF;
    SELECT coalesce(sum(debit_base),0) INTO original_total FROM ledger_postingline WHERE posting_id=original_key;
    SELECT count(*) INTO reversal_count FROM ledger_posting WHERE reversal_of_id=original_key AND is_finalized;
    IF original_total IS DISTINCT FROM doc_total OR (doc_status='reversed') IS DISTINCT FROM (reversal_count=1) THEN RAISE EXCEPTION 'Specialized posting metadata mismatch' USING ERRCODE='23514'; END IF;
    IF EXISTS(
      (SELECT e.source_line_id,e.position,e.account_id,e.currency_id,e.debit,e.credit,e.division_id,e.project_id,NULLIF(e.dimension_kind,''),e.dimension_id FROM {L} e WHERE e.operation_id=operation.id
       EXCEPT ALL SELECT p.source_line_id,p.position,p.account_id,p.currency_id,p.debit,p.credit,p.division_id,p.project_id,d.kind,d.object_id FROM ledger_postingline p LEFT JOIN {D} d ON d.posting_line_id=p.id WHERE p.posting_id=original_key)
      UNION ALL
      (SELECT p.source_line_id,p.position,p.account_id,p.currency_id,p.debit,p.credit,p.division_id,p.project_id,d.kind,d.object_id FROM ledger_postingline p LEFT JOIN {D} d ON d.posting_line_id=p.id WHERE p.posting_id=original_key
       EXCEPT ALL SELECT e.source_line_id,e.position,e.account_id,e.currency_id,e.debit,e.credit,e.division_id,e.project_id,NULLIF(e.dimension_kind,''),e.dimension_id FROM {L} e WHERE e.operation_id=operation.id)
    ) THEN RAISE EXCEPTION 'Specialized accounting lines disagree with source' USING ERRCODE='23514'; END IF;
    PERFORM exotic_check_dimension_reversal(original_key);
END; $$;
CREATE FUNCTION exotic_expected_posting_check() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE source_key uuid; BEGIN
    IF TG_TABLE_NAME='{S}' THEN source_key:=NEW.source_id; ELSE SELECT source_id INTO source_key FROM {S} WHERE id=NEW.operation_id; END IF;
    PERFORM exotic_source_consistency(source_key); RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER specialized_source_check AFTER INSERT ON {S} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_expected_posting_check();
CREATE CONSTRAINT TRIGGER specialized_expected_check AFTER INSERT ON {L} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_expected_posting_check();
CREATE FUNCTION exotic_specialized_document_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF OLD.status IN ('posted','reversed') THEN
       IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Posted specialized document is immutable' USING ERRCODE='23514'; END IF;
       IF OLD.status<>'posted' OR NEW.status<>'reversed' OR (to_jsonb(OLD)-'status'-'version'-'updated_at')<>(to_jsonb(NEW)-'status'-'version'-'updated_at') THEN RAISE EXCEPTION 'Invalid specialized document modification' USING ERRCODE='23514'; END IF;
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
END; $$;
CREATE FUNCTION exotic_specialized_document_check() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF COALESCE(NEW.source_id,OLD.source_id) IS NOT NULL THEN PERFORM exotic_source_consistency(COALESCE(NEW.source_id,OLD.source_id)); END IF; RETURN NULL;
END; $$;
"""
REVERSE=f"""
DROP FUNCTION exotic_specialized_document_check(); DROP FUNCTION exotic_specialized_document_immutable();
DROP TRIGGER specialized_expected_check ON {L}; DROP TRIGGER specialized_source_check ON {S}; DROP FUNCTION exotic_expected_posting_check();
DROP FUNCTION exotic_source_consistency(uuid); ALTER FUNCTION exotic_prespecialized_source_consistency(uuid) RENAME TO exotic_source_consistency;
DROP TRIGGER posting_dimension_reversal_check ON ledger_posting; DROP TRIGGER dimension_reversal_check ON {D}; DROP FUNCTION exotic_check_dimension_trigger(); DROP FUNCTION exotic_check_dimension_reversal(uuid);
DROP TRIGGER dimension_guard ON {D}; DROP FUNCTION exotic_dimension_guard();
DROP TRIGGER dimension_immutable ON {D}; DROP TRIGGER specialized_line_immutable ON {L}; DROP TRIGGER specialized_source_immutable ON {S}; DROP FUNCTION exotic_specialized_immutable();
DROP FUNCTION exotic_dimension_table(text); DROP FUNCTION exotic_specialized_resource(text); DROP FUNCTION exotic_specialized_table(text);
"""+'\n'.join(f'DROP TRIGGER exotic_migration_guard ON {table};' for table in FOREIGN)+'\n'+'\n'.join(f'ALTER TABLE {table} DROP CONSTRAINT sp_{table.removeprefix("specialized_")}_{field}_scope;' for table,fields in FOREIGN.items() for field in fields)


class Migration(migrations.Migration):
    dependencies=[('specialized','0001_initial'),('ledger','0014_alter_accountingsource_kind_and_more'),('custom_fields','0005_extended_integrity'),('projects','0002_integrity')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
