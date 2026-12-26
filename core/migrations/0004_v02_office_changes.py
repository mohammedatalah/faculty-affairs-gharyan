"""Changes requested by the office (December 2026). Existing records are kept."""
from django.db import migrations

RENAMES = [
    ("شهادة البكالوريوس / الليسانس مع كشف الدرجات",
     "شهادة البكالوريوس أو الليسانس أو الدبلوم العالي مع كشف الدرجات"),
    ("العقد أو قرار التعيين / التكليف الساري",
     "إذن بالتعاقد وقرار تغيير الصفة والتسوية العلمية"),
    ("شهادة اللياقة الصحية", "الشهادة الصحية"),
]


def forward(apps, schema_editor):
    DocType = apps.get_model("core", "DocumentType")
    Member = apps.get_model("core", "Member")
    Research = apps.get_model("core", "ResearchOutput")

    for old, new in RENAMES:
        DocType.objects.filter(scope="member", name=old).update(name=new)

    # The higher diploma is now part of the first certificate; hide the separate type.
    DocType.objects.filter(scope="member", name="شهادة الدبلوم العالي").update(is_active=False)
    # Good-conduct certificate: not required for now (kept, switched off).
    DocType.objects.filter(scope="member", name="إفادة حسن السيرة").update(is_active=False, is_required=False)

    # CV becomes a required document of the member file.
    cv = DocType.objects.filter(scope="member", name="السيرة الذاتية").first()
    if cv:
        cv.is_required = True
        cv.is_active = True
        cv.save()
    else:
        DocType.objects.create(scope="member", name="السيرة الذاتية", category="السيرة والإنتاج العلمي",
                               is_required=True, sort_order=12)

    contract = DocType.objects.filter(scope="member", name=RENAMES[1][1]).first()
    DocType.objects.get_or_create(
        scope="member", name="استمرارية العمل",
        defaults={"category": "العقود والمباشرة", "is_required": True,
                  "sort_order": (contract.sort_order if contract else 8) + 1})

    # "Other" is no longer a qualification choice.
    Member.objects.filter(highest_qualification="other").update(highest_qualification="")

    # Research: the promotion a paper was used in becomes the rank step it counted towards.
    for r in Research.objects.filter(used_in_promotion__isnull=False).select_related("used_in_promotion"):
        r.used_for_rank_id = r.used_in_promotion.to_rank_id
        r.save(update_fields=["used_for_rank"])


class Migration(migrations.Migration):
    dependencies = [("core", "0003_v02_fields")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
