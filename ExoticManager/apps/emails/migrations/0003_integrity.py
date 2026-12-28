from django.db import migrations

SQL="""
ALTER TABLE emails_emaildelivery ADD CONSTRAINT email_delivery_message_scope FOREIGN KEY(business_id,message_id) REFERENCES emails_emailmessage(business_id,id);
ALTER TABLE emails_emaildelivery ADD CONSTRAINT email_pdf_integrity CHECK (octet_length(pdf)>0 AND pdf_sha256=encode(sha256(pdf),'hex') AND request_hash~'^[a-f0-9]{64}$');
CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON emails_emaildelivery FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE TRIGGER exotic_migration_guard BEFORE INSERT OR UPDATE OR DELETE ON emails_emailtemplate FOR EACH ROW EXECUTE FUNCTION exotic_migration_scope_guard();
CREATE FUNCTION exotic_email_message_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF NEW.legacy_id IS NULL AND NOT exotic_document_resource_exists(NEW.business_id,NEW.document_resource,NEW.document_id) THEN
        RAISE EXCEPTION 'Invalid operational email document' USING ERRCODE='23503';
    END IF;
    IF TG_OP='UPDATE' AND OLD.legacy_id IS NULL AND (to_jsonb(OLD)-'sent_at'-'updated_at')<>(to_jsonb(NEW)-'sent_at'-'updated_at') THEN
        RAISE EXCEPTION 'Operational email content is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER email_message_guard BEFORE INSERT OR UPDATE ON emails_emailmessage FOR EACH ROW EXECUTE FUNCTION exotic_email_message_guard();
CREATE FUNCTION exotic_email_delivery_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF TG_OP='UPDATE' AND ((to_jsonb(OLD)-'status'-'error'-'attempted_at'-'finished_at'-'updated_at')<>(to_jsonb(NEW)-'status'-'error'-'attempted_at'-'finished_at'-'updated_at')
        OR OLD.status IN ('sent','failed','uncertain') OR NOT ((OLD.status='pending' AND NEW.status='sending') OR (OLD.status='sending' AND NEW.status IN ('sent','failed','uncertain')))) THEN
        RAISE EXCEPTION 'Invalid email delivery transition' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER email_delivery_guard BEFORE UPDATE ON emails_emaildelivery FOR EACH ROW EXECUTE FUNCTION exotic_email_delivery_guard();
CREATE FUNCTION exotic_check_email_state() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE message_key uuid; message_record emails_emailmessage%ROWTYPE; delivery_record emails_emaildelivery%ROWTYPE; BEGIN
    IF TG_TABLE_NAME='emails_emailmessage' THEN message_key:=COALESCE(NEW.id,OLD.id); ELSE message_key:=COALESCE(NEW.message_id,OLD.message_id); END IF;
    SELECT * INTO message_record FROM emails_emailmessage WHERE id=message_key;
    IF NOT FOUND OR message_record.legacy_id IS NOT NULL THEN RETURN NULL; END IF;
    SELECT * INTO delivery_record FROM emails_emaildelivery WHERE message_id=message_key;
    IF NOT FOUND OR (delivery_record.status='sent') IS DISTINCT FROM (message_record.sent_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Operational email delivery mismatch' USING ERRCODE='23514';
    END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER email_message_state AFTER INSERT OR UPDATE OR DELETE ON emails_emailmessage DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_check_email_state();
CREATE CONSTRAINT TRIGGER email_delivery_state AFTER INSERT OR UPDATE OR DELETE ON emails_emaildelivery DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exotic_check_email_state();
"""
REVERSE="""
DROP TRIGGER email_delivery_state ON emails_emaildelivery;
DROP TRIGGER email_message_state ON emails_emailmessage;
DROP FUNCTION exotic_check_email_state();
DROP TRIGGER email_delivery_guard ON emails_emaildelivery;
DROP FUNCTION exotic_email_delivery_guard();
DROP TRIGGER email_message_guard ON emails_emailmessage;
DROP FUNCTION exotic_email_message_guard();
DROP TRIGGER exotic_migration_guard ON emails_emailtemplate;
DROP TRIGGER exotic_migration_guard ON emails_emaildelivery;
ALTER TABLE emails_emaildelivery DROP CONSTRAINT email_pdf_integrity;
ALTER TABLE emails_emaildelivery DROP CONSTRAINT email_delivery_message_scope;
"""


class Migration(migrations.Migration):
    dependencies=[('emails','0002_emaildelivery_emailtemplate_and_more'),('document_templates','0002_integrity')]
    operations=[migrations.RunSQL(SQL,REVERSE)]
