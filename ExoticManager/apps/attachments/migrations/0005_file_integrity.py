from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("attachments", "0004_document_links")]
    operations = [
        migrations.RunSQL(
            """ALTER TABLE attachments_storedfile ADD CONSTRAINT stored_file_content_valid
               CHECK (size=octet_length(content) AND sha256=encode(sha256(content),'hex'));""",
            "ALTER TABLE attachments_storedfile DROP CONSTRAINT stored_file_content_valid;",
        ),
    ]
