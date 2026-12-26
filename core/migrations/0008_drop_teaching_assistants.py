"""The office no longer handles teaching assistants (المعيدون).
Reference data for them is removed. The rank «معيد» is deleted only when nothing
uses it; members already entered as assistants are kept and listed on the dashboard."""
from django.db import migrations

RANK = "معيد"


def forward(apps, schema_editor):
    Rank = apps.get_model("core", "AcademicRank")
    Rule = apps.get_model("core", "PromotionRule")
    DocType = apps.get_model("core", "DocumentType")
    Member = apps.get_model("core", "Member")
    Promotion = apps.get_model("core", "Promotion")
    Research = apps.get_model("core", "ResearchOutput")

    DocType.objects.filter(applies_to="assistant").update(is_active=False, is_required=False)
    rank = Rank.objects.filter(name=RANK).first()
    if not rank:
        return
    Rule.objects.filter(from_rank=rank).delete()
    Rule.objects.filter(to_rank=rank).delete()
    in_use = (Member.objects.filter(current_rank=rank).exists()
              or Promotion.objects.filter(from_rank=rank).exists()
              or Promotion.objects.filter(to_rank=rank).exists()
              or Research.objects.filter(used_for_rank=rank).exists())
    if not in_use:
        rank.delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0007_wording")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
