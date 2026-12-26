"""The office removed the general department (العام).
It is deleted when no member belongs to it; otherwise it is switched off and the
members keep their record until someone moves them to another department."""
from django.db import migrations

NAMES = ["القسم العام", "العام"]


def forward(apps, schema_editor):
    Department = apps.get_model("core", "Department")
    Member = apps.get_model("core", "Member")
    for dep in Department.objects.filter(name__in=NAMES):
        if Member.objects.filter(department=dep).exists():
            dep.is_active = False
            dep.save(update_fields=["is_active"])
        else:
            dep.delete()


def backward(apps, schema_editor):
    Department = apps.get_model("core", "Department")
    dep, _ = Department.objects.get_or_create(name=NAMES[0])
    dep.is_active = True
    dep.save(update_fields=["is_active"])


class Migration(migrations.Migration):
    dependencies = [("core", "0005_drop_accreditation_doc")]
    operations = [migrations.RunPython(forward, backward)]
