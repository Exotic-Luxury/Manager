from django.db import migrations

ASSET='fixed_assets_fixedasset';COMPONENT='fixed_assets_assetcomponent';ACQ='fixed_assets_assetacquisition';DISP='fixed_assets_assetdisposal'
IN='intangible_assets_intangibleasset';IN_ACQ='intangible_assets_intangibleacquisition';IN_DISP='intangible_assets_intangibledisposal'
DEP='depreciation_entries_depreciationentry';DEP_LINE='depreciation_entries_depreciationline';AMO='amortization_entries_amortizationentry';AMO_LINE='amortization_entries_amortizationline'
ACCOUNT_FIELDS={f'{name}_account':'ledger_account' for name in ('cost','accumulated','expense','disposal')}
FK={ASSET:{**ACCOUNT_FIELDS,'division':'divisions_division'},IN:{**ACCOUNT_FIELDS,'division':'divisions_division'},COMPONENT:{'asset':ASSET},ACQ:{'asset':ASSET,'offset_account':'ledger_account','component':COMPONENT,'source':'ledger_accountingsource'},DISP:{'asset':ASSET,'proceeds_account':'ledger_account','source':'ledger_accountingsource'},IN_ACQ:{'asset':IN,'offset_account':'ledger_account','source':'ledger_accountingsource'},IN_DISP:{'asset':IN,'proceeds_account':'ledger_account','source':'ledger_accountingsource'},DEP:{'source':'ledger_accountingsource'},DEP_LINE:{'document':DEP,'asset':ASSET,'division':'divisions_division'},AMO:{'source':'ledger_accountingsource'},AMO_LINE:{'document':AMO,'asset':IN,'division':'divisions_division'}}
DOCS=[ACQ,DISP,IN_ACQ,IN_DISP,DEP,AMO]
SQL='\n'.join(f'ALTER TABLE {table} ADD CONSTRAINT {table[:25]}_{field}_tenant_fk FOREIGN KEY(business_id,{field}_id) REFERENCES {target}(business_id,id);' for table,fields in FK.items() for field,target in fields.items())+'\n'+'\n'.join(f'CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();' for table in FK)+'\n'+'\n'.join(f'CREATE TRIGGER specialized_document_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION exotic_specialized_document_immutable(); CREATE CONSTRAINT TRIGGER specialized_document_check AFTER INSERT OR UPDATE OR DELETE ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_specialized_document_check();' for table in DOCS)+f"""
CREATE FUNCTION exotic_asset_account_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF TG_OP='UPDATE' AND ROW(OLD.cost_account_id,OLD.accumulated_account_id) IS DISTINCT FROM ROW(NEW.cost_account_id,NEW.accumulated_account_id) AND EXISTS(SELECT 1 FROM specialized_dimensionallocation WHERE business_id=OLD.business_id AND object_id=OLD.id AND kind=TG_ARGV[0]) THEN RAISE EXCEPTION 'Asset historical accounts are immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER fixed_asset_account_guard BEFORE UPDATE ON {ASSET} FOR EACH ROW EXECUTE FUNCTION exotic_asset_account_guard('fixed_asset');
CREATE TRIGGER intangible_asset_account_guard BEFORE UPDATE ON {IN} FOR EACH ROW EXECUTE FUNCTION exotic_asset_account_guard('intangible_asset');
CREATE FUNCTION exotic_asset_entry_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE doc_status text; BEGIN
    EXECUTE format('SELECT status FROM %I WHERE id=$1',TG_ARGV[0]) INTO doc_status USING COALESCE(NEW.document_id,OLD.document_id);
    IF doc_status IS NOT NULL AND doc_status<>'draft' THEN RAISE EXCEPTION 'Posted asset entry lines are immutable' USING ERRCODE='23514'; END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
END; $$;
CREATE TRIGGER depreciation_line_guard BEFORE INSERT OR UPDATE OR DELETE ON {DEP_LINE} FOR EACH ROW EXECUTE FUNCTION exotic_asset_entry_line_guard('{DEP}');
CREATE TRIGGER amortization_line_guard BEFORE INSERT OR UPDATE OR DELETE ON {AMO_LINE} FOR EACH ROW EXECUTE FUNCTION exotic_asset_entry_line_guard('{AMO}');
"""
REVERSE=f"""
DROP TRIGGER fixed_asset_account_guard ON {ASSET}; DROP TRIGGER intangible_asset_account_guard ON {IN}; DROP FUNCTION exotic_asset_account_guard();
DROP TRIGGER depreciation_line_guard ON {DEP_LINE}; DROP TRIGGER amortization_line_guard ON {AMO_LINE}; DROP FUNCTION exotic_asset_entry_line_guard();
"""+'\n'.join(f'DROP TRIGGER specialized_document_check ON {table}; DROP TRIGGER specialized_document_immutable ON {table};' for table in DOCS)+'\n'+'\n'.join(f'DROP TRIGGER exotic_migration_guard ON {table};' for table in FK)+'\n'+'\n'.join(f'ALTER TABLE {table} DROP CONSTRAINT {table[:25]}_{field}_tenant_fk;' for table,fields in FK.items() for field in fields)


class Migration(migrations.Migration):
    dependencies=[('fixed_assets','0001_initial'),('intangible_assets','0001_initial'),('depreciation_entries','0002_initial'),('amortization_entries','0002_initial'),('specialized','0002_integrity')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
