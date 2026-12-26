"""The office removed the accreditation document from the member file.
The type is switched off, not deleted, so any uploaded file stays in the archive."""
from django.db import migrations

NAME = "إثبات اعتماد المؤسسة أو البرنامج"


def forward(apps, schema_editor):
    apps.get_model("core", "DocumentType").objects.filter(name=NAME).update(is_active=False, is_required=False)


def backward(apps, schema_editor):
    apps.get_model("core", "DocumentType").objects.filter(name=NAME).update(is_active=True, is_required=True)


class Migration(migrations.Migration):
    dependencies = [("core", "0004_v02_office_changes")]
    operations = [migrations.RunPython(forward, backward)]
