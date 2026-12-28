from django.db import migrations

SQL = """
UPDATE integrations_webhookdelivery SET cycle_attempts=attempts,
    completed_at=CASE WHEN status IN ('failed','succeeded') THEN updated_at ELSE NULL END;
UPDATE integrations_webhookattempt SET finished_at=updated_at WHERE finished_at IS NULL;
ALTER TABLE integrations_webhookdelivery ADD CONSTRAINT delivery_lease_consistency CHECK (
    (status='processing' AND lease_token IS NOT NULL AND lease_until IS NOT NULL AND completed_at IS NULL)
 OR (status='pending' AND lease_token IS NULL AND lease_until IS NULL AND completed_at IS NULL)
 OR (status IN ('failed','succeeded') AND lease_token IS NULL AND lease_until IS NULL AND completed_at IS NOT NULL)
);
CREATE FUNCTION exotic_webhook_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='UPDATE' AND (NEW.event_id,NEW.subscription_id) IS DISTINCT FROM (OLD.event_id,OLD.subscription_id) THEN
        RAISE EXCEPTION 'Webhook delivery identity is immutable' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS(SELECT 1 FROM integrations_domainevent e JOIN integrations_webhooksubscription s ON s.business_id=e.business_id
        WHERE e.id=NEW.event_id AND s.id=NEW.subscription_id) THEN
        RAISE EXCEPTION 'Webhook delivery tenant mismatch' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER webhook_delivery_scope BEFORE INSERT OR UPDATE ON integrations_webhookdelivery
FOR EACH ROW EXECUTE FUNCTION exotic_webhook_scope();
CREATE FUNCTION exotic_domain_event_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (to_jsonb(NEW)-ARRAY['notified_at','updated_at']) IS DISTINCT FROM
       (to_jsonb(OLD)-ARRAY['notified_at','updated_at']) THEN
        RAISE EXCEPTION 'Confirmed domain event is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER domain_event_guard BEFORE UPDATE ON integrations_domainevent FOR EACH ROW EXECUTE FUNCTION exotic_domain_event_guard();
CREATE FUNCTION exotic_webhook_subscription_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.business_id<>OLD.business_id THEN RAISE EXCEPTION 'Webhook subscription tenant is immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER webhook_subscription_guard BEFORE UPDATE ON integrations_webhooksubscription FOR EACH ROW EXECUTE FUNCTION exotic_webhook_subscription_guard();
"""
REVERSE = """
DROP TRIGGER webhook_subscription_guard ON integrations_webhooksubscription;
DROP FUNCTION exotic_webhook_subscription_guard();
DROP TRIGGER domain_event_guard ON integrations_domainevent;
DROP FUNCTION exotic_domain_event_guard();
DROP TRIGGER webhook_delivery_scope ON integrations_webhookdelivery;
DROP FUNCTION exotic_webhook_scope();
ALTER TABLE integrations_webhookdelivery DROP CONSTRAINT delivery_lease_consistency;
"""


def settings_defaults(apps,schema_editor):
    alias=schema_editor.connection.alias
    model=apps.get_model("integrations","WebhookSettings").objects.using(alias)
    for business in apps.get_model("businesses","Business").objects.using(alias).iterator():
        model.get_or_create(business_id=business.pk)


class Migration(migrations.Migration):
    dependencies=[("integrations","0003_webhooksettings")]
    operations=[migrations.RunPython(settings_defaults,migrations.RunPython.noop),migrations.RunSQL(SQL,REVERSE)]
