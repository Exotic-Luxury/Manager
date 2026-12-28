from django.db import migrations

SQL = """
ALTER TABLE backups_restorejob ADD CONSTRAINT backups_restore_tenant_fk
FOREIGN KEY (business_id, backup_id) REFERENCES backups_backupjob (business_id, id);
ALTER TABLE backups_backupjob ADD CONSTRAINT backups_success_archive_check CHECK (
    status <> 'succeeded' OR (file_size IS NOT NULL AND file_size > 0 AND source_database <> '' AND sha256 ~ '^[a-f0-9]{64}$' AND jsonb_typeof(fingerprint)='object' AND fingerprint <> '{}'::jsonb)
);
ALTER TABLE backups_restorejob ADD CONSTRAINT backups_success_restore_check CHECK (
    status <> 'succeeded' OR (target_database ~ '^exotic_recovery_[a-f0-9]{24}_[0-9]{1,5}$' AND verification @> '{"fingerprints_match": true}'::jsonb)
);
CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON backups_backupjob
FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON backups_restorejob
FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
"""
REVERSE = """
DROP TRIGGER exotic_migration_guard ON backups_restorejob;
DROP TRIGGER exotic_migration_guard ON backups_backupjob;
ALTER TABLE backups_restorejob DROP CONSTRAINT backups_success_restore_check;
ALTER TABLE backups_backupjob DROP CONSTRAINT backups_success_archive_check;
ALTER TABLE backups_restorejob DROP CONSTRAINT backups_restore_tenant_fk;
"""


class Migration(migrations.Migration):
    dependencies = [('backups','0001_initial'),('legacy_import','0003_migration_scope_guard')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
