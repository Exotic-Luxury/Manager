from django.db import migrations

SQL = """
CREATE OR REPLACE FUNCTION exotic_source_from_opening() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE current_source uuid; stock_posted boolean;
BEGIN
    SELECT source_id,stock_finalized INTO current_source,stock_posted FROM opening_balances_openingbalanceimport WHERE id=NEW.id;
    IF FOUND THEN
        IF current_source IS NULL THEN
            IF NOT stock_posted THEN RAISE EXCEPTION 'Opening balance must be posted' USING ERRCODE='23514'; END IF;
            PERFORM exotic_opening_inventory_check(NEW.id);
        ELSE
            PERFORM exotic_source_consistency(current_source);
        END IF;
    END IF;
    RETURN NULL;
END; $$;
"""
REVERSE = """
CREATE OR REPLACE FUNCTION exotic_source_from_opening() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE current_source uuid;
BEGIN
    SELECT source_id INTO current_source FROM opening_balances_openingbalanceimport WHERE id=NEW.id;
    IF FOUND THEN
        IF current_source IS NULL THEN RAISE EXCEPTION 'Opening balance must be posted' USING ERRCODE='23514'; END IF;
        PERFORM exotic_source_consistency(current_source);
    END IF;
    RETURN NULL;
END; $$;
"""


class Migration(migrations.Migration):
    dependencies = [("opening_balances", "0004_inventory_integrity")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
