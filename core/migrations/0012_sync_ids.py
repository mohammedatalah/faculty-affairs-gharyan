"""Ids shared by the three PCs, so records entered on different PCs can be merged."""
import datetime
import uuid

import django.utils.timezone

from django.db import migrations, models

DATA = ["qualification", "document", "documentversion", "contract", "promotion",
        "researchoutput", "action", "member"]
REF = ["department", "academicrank", "promotionrule", "documenttype", "alertrule"]
OLD = datetime.datetime(2000, 1, 1, tzinfo=datetime.timezone.utc)
NEW_UPDATED = [x for x in DATA + REF if x != "member"]  # member already has updated_at


def fill_uids(apps, schema_editor):
    for name in DATA:
        Model = apps.get_model("core", name)
        for pk in Model.objects.values_list("pk", flat=True):
            Model.objects.filter(pk=pk).update(uid=uuid.uuid4())


class Migration(migrations.Migration):
    dependencies = [("core", "0011_status_retired")]

    operations = (
        [migrations.AddField(name, "uid", models.UUIDField(null=True, editable=False)) for name in DATA]
        + [migrations.AddField(name, "updated_at", models.DateTimeField(auto_now=True, default=OLD),
                               preserve_default=False) for name in NEW_UPDATED]
        + [migrations.RunPython(fill_uids, migrations.RunPython.noop)]
        + [migrations.AlterField(name, "uid", models.UUIDField(default=uuid.uuid4, unique=True, editable=False))
           for name in DATA]
        + [migrations.CreateModel(
            name="SyncDeletion",
            fields=[("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                    ("model", models.CharField(max_length=60)),
                    ("key", models.CharField(max_length=200)),
                    ("deleted_at", models.DateTimeField(default=django.utils.timezone.now))],
            options={"unique_together": {("model", "key")}})]
    )
