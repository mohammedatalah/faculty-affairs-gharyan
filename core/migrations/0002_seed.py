"""Initial reference data agreed with the office (design doc v1)."""
from django.db import migrations

DEPARTMENTS = ["التقنية الكهربائية", "التقنية الكيميائية", "الطاقات المتجددة", "الإدارة الهندسية",
               "تقنيات الحاسوب", "التقنية المعمارية", "القسم العام"]

# Article 168 of the regulation
RANKS = [("معيد", 9), ("محاضر مساعد", 10), ("محاضر", 11), ("أستاذ مساعد", 12),
         ("أستاذ مشارك", 13), ("أستاذ", 14)]

# (from, to, qualification, years, research)
RULES = [
    ("محاضر مساعد", "محاضر", "master", 4, "1"),
    ("محاضر", "أستاذ مساعد", "phd", 3, "3"),
    ("محاضر", "أستاذ مساعد", "master", 4, "3"),
    ("أستاذ مساعد", "أستاذ مشارك", "phd", 4, "4-5"),
    ("أستاذ مساعد", "أستاذ مشارك", "master", 6, "4-5"),
    ("أستاذ مشارك", "أستاذ", "phd", None, ""),
]

# (category, name, scope, required, applies_to, condition)
DOC_TYPES = [
    ("المؤهلات العلمية", "شهادة البكالوريوس / الليسانس مع كشف الدرجات", "member", True, "all", ""),
    ("المؤهلات العلمية", "شهادة الماجستير مع كشف الدرجات", "member", True, "all", "has_master"),
    ("المؤهلات العلمية", "شهادة الدكتوراه", "member", True, "all", "has_phd"),
    ("المؤهلات العلمية", "شهادة الدبلوم العالي", "member", False, "all", ""),
    ("المؤهلات العلمية", "شهادة معادلة المؤهل", "member", True, "all", "foreign_grad"),
    ("المؤهلات العلمية", "إثبات اعتماد المؤسسة أو البرنامج", "member", True, "all", "foreign_grad"),
    ("العقود والمباشرة", "العقد أو قرار التعيين / التكليف الساري", "member", True, "all", ""),
    ("العقود والمباشرة", "محضر أو إفادة مباشرة العمل", "member", True, "all", ""),
    ("الهوية والأهلية", "شهادة الميلاد", "member", True, "all", ""),
    ("الهوية والأهلية", "إفادة حسن السيرة", "member", True, "all", ""),
    ("الهوية والأهلية", "شهادة اللياقة الصحية", "member", True, "all", ""),
    ("القرارات الإدارية", "قرار ترقية", "member", False, "all", ""),
    ("القرارات الإدارية", "قرار نقل / ندب / إعارة", "member", False, "all", ""),
    ("الإجازات والإيفاد", "قرار إجازة / تفرغ / إيفاد", "member", False, "all", ""),
    ("السيرة والإنتاج العلمي", "السيرة الذاتية", "member", False, "all", ""),
    ("الدورات والمؤتمرات", "شهادة دورة / ورشة / مؤتمر", "member", False, "all", ""),
    ("المراسلات", "مراسلة إدارية", "member", False, "all", ""),
    ("ملف الترقية", "طلب كتابي مؤرخ ومعتمد من القسم العلمي", "promotion", True, "all", ""),
    ("ملف الترقية", "نموذج طلب الترقية", "promotion", True, "all", ""),
    ("ملف الترقية", "قرار التعيين (لأول ترقية) أو قرار آخر ترقية", "promotion", True, "all", ""),
    ("ملف الترقية", "نسخة من أصل البحوث المنشورة", "promotion", True, "all", ""),
    ("ملف الترقية", "نموذج إيداع الإنتاج العلمي", "promotion", True, "all", ""),
    ("ملف الترقية", "محضر اجتماع القسم المعتمد", "promotion", True, "all", ""),
    ("ملف الترقية", "السيرة الذاتية الحديثة", "promotion", True, "all", ""),
    ("ملف الترقية", "ملخص رسالة الماجستير / أطروحة الدكتوراه معتمد", "promotion", True, "all", ""),
    ("ملف الترقية", "إقرار بأن البحوث غير مشتقة من الرسالة", "promotion", True, "all", ""),
    ("ملف الترقية", "مباشرة العمل للسنة الحالية", "promotion", True, "all", ""),
    ("ملف الإيفاد", "مستندات مكتب البعثات", "secondment", False, "all", ""),
]


def seed(apps, schema_editor):
    Department = apps.get_model("core", "Department")
    Rank = apps.get_model("core", "AcademicRank")
    Rule = apps.get_model("core", "PromotionRule")
    DocType = apps.get_model("core", "DocumentType")
    AlertRule = apps.get_model("core", "AlertRule")

    for name in DEPARTMENTS:
        Department.objects.get_or_create(name=name)
    ranks = {}
    for i, (name, grade) in enumerate(RANKS, 1):
        ranks[name], _ = Rank.objects.get_or_create(name=name, defaults={"job_grade": grade, "sort_order": i})
    for frm, to, q, years, research in RULES:
        Rule.objects.get_or_create(from_rank=ranks[frm], qualification=q,
                                   defaults={"to_rank": ranks[to], "min_years": years,
                                             "min_research": research,
                                             "source_regulation": "ضوابط مكتب شؤون أعضاء هيئة التدريس"})
    for i, (cat, name, scope, req, applies, cond) in enumerate(DOC_TYPES, 1):
        DocType.objects.get_or_create(name=name, scope=scope, defaults={
            "category": cat, "is_required": req, "applies_to": applies, "condition": cond, "sort_order": i})
    AlertRule.objects.get_or_create(rule_type="contract_expiry", defaults={"days_before": "90,60,30"})
    AlertRule.objects.get_or_create(rule_type="promotion_review", defaults={"days_before": "180,90"})
    AlertRule.objects.get_or_create(rule_type="action_due", defaults={"days_before": "30,7"})


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
