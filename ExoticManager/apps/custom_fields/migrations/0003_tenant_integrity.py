from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('custom_fields', '0002_initial'), ('ledger', '0002_integrity'), ('customers', '0003_customer_control_account_customer_currency_and_more'), ('suppliers', '0002_supplier_billing_address_supplier_control_account_and_more'), ('inventory_items', '0003_inventoryitem_tax_code_inventoryitem_unit_name_and_more'), ('non_inventory_items', '0003_noninventoryitem_tax_code_noninventoryitem_unit_name_and_more')]
    operations = [migrations.RunSQL("""
ALTER TABLE custom_fields_customfieldvalue ADD CONSTRAINT tenant_customfieldvalue_definition FOREIGN KEY (business_id, definition_id) REFERENCES custom_fields_customfielddefinition (business_id, id);
ALTER TABLE custom_fields_customfieldvalue ADD CONSTRAINT tenant_customfieldvalue_customer FOREIGN KEY (business_id, customer_id) REFERENCES customers_customer (business_id, id);
ALTER TABLE custom_fields_customfieldvalue ADD CONSTRAINT tenant_customfieldvalue_supplier FOREIGN KEY (business_id, supplier_id) REFERENCES suppliers_supplier (business_id, id);
ALTER TABLE custom_fields_customfieldvalue ADD CONSTRAINT tenant_customfieldvalue_inventory_item FOREIGN KEY (business_id, inventory_item_id) REFERENCES inventory_items_inventoryitem (business_id, id);
ALTER TABLE custom_fields_customfieldvalue ADD CONSTRAINT tenant_customfieldvalue_non_inventory_item FOREIGN KEY (business_id, non_inventory_item_id) REFERENCES non_inventory_items_noninventoryitem (business_id, id);
ALTER TABLE custom_fields_customfieldvalue ADD CONSTRAINT tenant_customfieldvalue_tax_code FOREIGN KEY (business_id, tax_code_id) REFERENCES taxes_taxcode (business_id, id);
CREATE FUNCTION exotic_custom_field_target_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE field_resource text;
BEGIN
    SELECT resource INTO field_resource FROM custom_fields_customfielddefinition
        WHERE business_id=NEW.business_id AND id=NEW.definition_id;
    IF NOT FOUND OR NOT ((field_resource='customers' AND NEW.customer_id IS NOT NULL)
        OR (field_resource='suppliers' AND NEW.supplier_id IS NOT NULL)
        OR (field_resource='inventory_items' AND NEW.inventory_item_id IS NOT NULL)
        OR (field_resource='non_inventory_items' AND NEW.non_inventory_item_id IS NOT NULL)
        OR (field_resource='taxes' AND NEW.tax_code_id IS NOT NULL)) THEN
        RAISE EXCEPTION 'Custom field target does not match its definition' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER custom_field_target_guard BEFORE INSERT OR UPDATE ON custom_fields_customfieldvalue
FOR EACH ROW EXECUTE FUNCTION exotic_custom_field_target_guard();
""", """
DROP TRIGGER custom_field_target_guard ON custom_fields_customfieldvalue; DROP FUNCTION exotic_custom_field_target_guard();
ALTER TABLE custom_fields_customfieldvalue DROP CONSTRAINT tenant_customfieldvalue_definition;
ALTER TABLE custom_fields_customfieldvalue DROP CONSTRAINT tenant_customfieldvalue_customer;
ALTER TABLE custom_fields_customfieldvalue DROP CONSTRAINT tenant_customfieldvalue_supplier;
ALTER TABLE custom_fields_customfieldvalue DROP CONSTRAINT tenant_customfieldvalue_inventory_item;
ALTER TABLE custom_fields_customfieldvalue DROP CONSTRAINT tenant_customfieldvalue_non_inventory_item;
ALTER TABLE custom_fields_customfieldvalue DROP CONSTRAINT tenant_customfieldvalue_tax_code;
""")]
