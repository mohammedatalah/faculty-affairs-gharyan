"""Data model, following the agreed design document (v1)."""
import hashlib
import uuid
from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


# ---------------------------------------------------------------- lookups
class Department(models.Model):
    updated_at = models.DateTimeField(auto_now=True)
    name = models.CharField("اسم القسم", max_length=120, unique=True)
    code = models.CharField("الرمز", max_length=20, blank=True)
    is_active = models.BooleanField("فعّال", default=True)

    class Meta:
        verbose_name = "قسم"
        verbose_name_plural = "الأقسام"
        ordering = ["name"]

    def __str__(self):
        return self.name


class AcademicRank(models.Model):
    updated_at = models.DateTimeField(auto_now=True)
    name = models.CharField("الدرجة العلمية", max_length=60, unique=True)
    job_grade = models.PositiveSmallIntegerField("الدرجة الوظيفية")
    sort_order = models.PositiveSmallIntegerField("الترتيب", default=0)

    class Meta:
        verbose_name = "درجة علمية"
        verbose_name_plural = "الدرجات العلمية"
        ordering = ["sort_order"]

    def __str__(self):
        return self.name

    def previous(self):
        return AcademicRank.objects.filter(sort_order__lt=self.sort_order).order_by("-sort_order").first()

    @property
    def step_label(self):
        prev = self.previous()
        return f"من {prev} إلى {self}" if prev else str(self)

    @classmethod
    def research_targets(cls):
        return cls.objects.exclude(name__in=RESEARCH_EXCLUDED_TARGET_RANKS).filter(sort_order__gt=1)


QUALIFICATION_CHOICES = [
    ("bachelor", "بكالوريوس"),
    ("licentiate", "ليسانس"),
    ("diploma", "دبلوم عالي"),
    ("master", "ماجستير"),
    ("phd", "دكتوراه"),
]

# Ranks a research paper can be counted towards ("used in promotion to ...").
RESEARCH_EXCLUDED_TARGET_RANKS = ["معيد", "محاضر مساعد"]


class PromotionRule(models.Model):
    updated_at = models.DateTimeField(auto_now=True)
    from_rank = models.ForeignKey(AcademicRank, models.PROTECT, related_name="+", verbose_name="من درجة")
    to_rank = models.ForeignKey(AcademicRank, models.PROTECT, related_name="+", verbose_name="إلى درجة")
    qualification = models.CharField("المؤهل", max_length=20, choices=QUALIFICATION_CHOICES)
    min_years = models.PositiveSmallIntegerField("المدة الدنيا (سنوات)", null=True, blank=True)
    min_research = models.CharField("عدد البحوث المطلوب", max_length=20, blank=True)
    source_regulation = models.CharField("المرجع / اللائحة", max_length=200, blank=True)
    notes = models.TextField("ملاحظات", blank=True)
    last_reviewed_at = models.DateField("آخر مراجعة", null=True, blank=True)

    class Meta:
        verbose_name = "قاعدة ترقية"
        verbose_name_plural = "قواعد الترقية"
        unique_together = [("from_rank", "qualification")]

    def __str__(self):
        return f"{self.from_rank} ← {self.to_rank} ({self.get_qualification_display()})"


DOC_SCOPE_CHOICES = [
    ("member", "ملف العضو"),
    ("promotion", "ملف الترقية"),
    ("secondment", "ملف الإيفاد"),
]
APPLIES_TO_CHOICES = [
    ("all", "الكل"),
    ("faculty", "أعضاء هيئة التدريس"),
]
CONDITION_CHOICES = [
    ("", "دائماً"),
    ("foreign_grad", "لخريجي الخارج فقط"),
    ("has_master", "لحملة الماجستير فأعلى"),
    ("has_phd", "لحملة الدكتوراه"),
]


class DocumentType(models.Model):
    updated_at = models.DateTimeField(auto_now=True)
    category = models.CharField("التصنيف", max_length=80)
    name = models.CharField("نوع الوثيقة", max_length=160)
    scope = models.CharField("الملف", max_length=20, choices=DOC_SCOPE_CHOICES, default="member")
    is_required = models.BooleanField("إلزامية", default=False)
    applies_to = models.CharField("تنطبق على", max_length=20, choices=APPLIES_TO_CHOICES, default="all")
    condition = models.CharField("شرط", max_length=20, choices=CONDITION_CHOICES, blank=True)
    sort_order = models.PositiveSmallIntegerField("الترتيب", default=0)
    is_active = models.BooleanField("مفعّلة", default=True,
                                    help_text="ألغِ التفعيل لإخفاء النوع مؤقتاً دون حذف الوثائق المرفوعة")

    class Meta:
        verbose_name = "نوع وثيقة"
        verbose_name_plural = "أنواع الوثائق"
        ordering = ["scope", "sort_order", "name"]

    def __str__(self):
        return self.name


class AlertRule(models.Model):
    RULE_TYPES = [
        ("contract_expiry", "انتهاء عقد"),
        ("promotion_review", "مراجعة ترقية"),
        ("action_due", "موعد إجراء"),
    ]
    updated_at = models.DateTimeField(auto_now=True)
    rule_type = models.CharField("نوع التنبيه", max_length=30, choices=RULE_TYPES, unique=True)
    days_before = models.CharField("قبل الموعد بـ (أيام، مفصولة بفواصل)", max_length=60, default="90,60,30")
    source_regulation = models.CharField("المرجع", max_length=200, blank=True)
    last_reviewed_at = models.DateField("آخر مراجعة", null=True, blank=True)
    is_active = models.BooleanField("فعّال", default=True)

    class Meta:
        verbose_name = "قاعدة تنبيه"
        verbose_name_plural = "قواعد التنبيه"

    def __str__(self):
        return self.get_rule_type_display()

    @property
    def max_days(self):
        try:
            return max(int(x) for x in self.days_before.split(",") if x.strip())
        except ValueError:
            return 90


# ---------------------------------------------------------------- users
class User(AbstractUser):
    ROLE_CHOICES = [
        ("manager", "مدير المكتب"),
        ("staff", "موظف المكتب"),
        ("coordinator", "منسق قسم"),
        ("tech", "مسؤول تقني"),
    ]
    role = models.CharField("الدور", max_length=20, choices=ROLE_CHOICES, default="staff")
    department = models.ForeignKey(Department, models.SET_NULL, null=True, blank=True,
                                   verbose_name="القسم (للمنسق)")

    class Meta:
        verbose_name = "مستخدم"
        verbose_name_plural = "المستخدمون"

    @property
    def can_edit(self):
        return self.role in ("manager", "staff") or self.is_superuser

    @property
    def can_view_sensitive(self):
        return self.role in ("manager", "staff") or self.is_superuser

    @property
    def is_manager(self):
        return self.role == "manager" or self.is_superuser


# ---------------------------------------------------------------- members
class Member(models.Model):
    TYPE_CHOICES = [("faculty", "عضو هيئة تدريس"), ("assistant", "معيد")]
    STATUS_CHOICES = [
        ("active", "مستمر بالعمل"),
        ("secondment", "موفد"),
        ("loan", "معار"),
        ("delegated", "منتدب"),
        ("leave", "في إجازة"),
        ("ended", "متقاعد"),
    ]
    GENDER_CHOICES = [("m", "ذكر"), ("f", "أنثى")]

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # same record on every PC
    internal_code = models.CharField("الرمز الداخلي", max_length=20, unique=True, editable=False)
    employee_no = models.CharField("رقم المنظومة", max_length=40, blank=True)
    paper_file_no = models.CharField("رقم الملف الورقي", max_length=40, blank=True)
    member_type = models.CharField("الصفة", max_length=20, choices=TYPE_CHOICES, default="faculty")
    full_name = models.CharField("الاسم الرباعي", max_length=200)
    national_id = models.CharField("الرقم الوطني", max_length=20, blank=True)
    gender = models.CharField("الجنس", max_length=1, choices=GENDER_CHOICES, blank=True)
    birth_date = models.DateField("تاريخ الميلاد", null=True, blank=True)
    phone = models.CharField("رقم الهاتف (واتساب)", max_length=30, blank=True)
    email = models.EmailField("البريد الإلكتروني", blank=True)
    address = models.CharField("العنوان", max_length=250, blank=True)
    department = models.ForeignKey(Department, models.PROTECT, verbose_name="القسم")
    specialization = models.CharField("التخصص", max_length=160, blank=True)
    highest_qualification = models.CharField("أعلى مؤهل", max_length=20,
                                             choices=QUALIFICATION_CHOICES, blank=True)
    current_rank = models.ForeignKey(AcademicRank, models.PROTECT, null=True, blank=True,
                                     verbose_name="الدرجة العلمية الحالية")
    rank_date = models.DateField("تاريخ الحصول على الدرجة", null=True, blank=True)
    appointment_date = models.DateField("تاريخ التعيين / التعاقد", null=True, blank=True)
    appointment_year_only = models.BooleanField("التاريخ بالسنة فقط", default=False)
    start_date = models.DateField("تاريخ المباشرة", null=True, blank=True)
    employment_status = models.CharField("الحالة الوظيفية", max_length=20,
                                         choices=STATUS_CHOICES, default="active")
    notes = models.TextField("ملاحظات", blank=True)
    is_archived = models.BooleanField("مؤرشف", default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "عضو"
        verbose_name_plural = "الأعضاء"
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name

    def save(self, *args, **kwargs):
        if not self.internal_code:
            last = Member.objects.order_by("-id").first()
            n = (last.id if last else 0) + 1
            code = f"GH-{n:04d}"
            while Member.objects.filter(internal_code=code).exists():
                n += 1
                code = f"GH-{n:04d}"
            self.internal_code = code
        super().save(*args, **kwargs)

    # --- derived information used by alerts and reports
    def promotion_rule(self):
        if not self.current_rank_id or not self.highest_qualification:
            return None
        return PromotionRule.objects.filter(
            from_rank_id=self.current_rank_id, qualification=self.highest_qualification
        ).select_related("to_rank").first()

    def current_rank_since(self):
        """Date the member obtained the current rank.

        Uses the latest approved promotion to the current rank when it is newer than
        the date typed in the member file, so an old date cannot hide a recent promotion.
        """
        best = self.rank_date
        if self.current_rank_id:
            for p in self.promotions.filter(stage="approved", to_rank_id=self.current_rank_id):
                d = p.effective_date or p.decision_date
                if d and (best is None or d > best):
                    best = d
        return best

    def expected_promotion_date(self):
        rule = self.promotion_rule()
        since = self.current_rank_since()
        if not rule or not rule.min_years or not since:
            return None
        try:
            return since.replace(year=since.year + rule.min_years)
        except ValueError:  # 29 Feb
            return since.replace(year=since.year + rule.min_years, day=28)

    def required_document_types(self, scope="member"):
        qs = DocumentType.objects.filter(scope=scope, is_required=True, is_active=True)
        result = []
        quals = set(self.qualifications.values_list("degree", flat=True))
        if self.highest_qualification:
            quals.add(self.highest_qualification)
        foreign = self.qualifications.exclude(country="").exclude(country__in=["ليبيا", "Libya"]).exists()
        for t in qs:
            if t.applies_to != "all" and t.applies_to != self.member_type:
                continue
            if t.condition == "foreign_grad" and not foreign:
                continue
            if t.condition == "has_master" and not quals & {"master", "phd"}:
                continue
            if t.condition == "has_phd" and "phd" not in quals:
                continue
            result.append(t)
        return result

    def missing_documents(self):
        present = set(self.documents.filter(is_archived=False)
                      .exclude(verification_status="rejected")
                      .values_list("document_type_id", flat=True))
        return [t for t in self.required_document_types() if t.id not in present]

    def active_contract(self):
        return self.contracts.filter(status="active").order_by("-end_date").first()


class Qualification(models.Model):
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # same record on every PC
    updated_at = models.DateTimeField(auto_now=True)
    member = models.ForeignKey(Member, models.CASCADE, related_name="qualifications")
    degree = models.CharField("المؤهل", max_length=20, choices=QUALIFICATION_CHOICES)
    field = models.CharField("التخصص", max_length=160, blank=True)
    institution = models.CharField("الجهة المانحة", max_length=200, blank=True)
    country = models.CharField("البلد", max_length=80, blank=True)
    award_year = models.PositiveSmallIntegerField("سنة الحصول", null=True, blank=True)
    equivalency_ref = models.CharField("رقم المعادلة", max_length=80, blank=True)

    class Meta:
        verbose_name = "مؤهل"
        verbose_name_plural = "المؤهلات"
        ordering = ["-award_year"]

    def __str__(self):
        return f"{self.get_degree_display()} - {self.institution}"


# ---------------------------------------------------------------- documents
def archive_path(instance, filename):
    doc = instance.document
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    day = (doc.doc_date or date.today()).strftime("%Y%m%d")
    return (f"{doc.member.internal_code}/{doc.member.internal_code}_type{doc.document_type_id}"
            f"_{day}_v{instance.version_no}.{ext}")


class Document(models.Model):
    VERIFY_CHOICES = [("pending", "غير محققة"), ("verified", "محققة"), ("rejected", "مرفوضة")]

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # same record on every PC
    updated_at = models.DateTimeField(auto_now=True)
    member = models.ForeignKey(Member, models.CASCADE, related_name="documents", verbose_name="العضو")
    document_type = models.ForeignKey(DocumentType, models.PROTECT, verbose_name="نوع الوثيقة")
    title = models.CharField("العنوان / الوصف", max_length=200, blank=True)
    doc_date = models.DateField("تاريخ القرار", null=True, blank=True)
    due_date = models.DateField("تاريخ الاستحقاق", null=True, blank=True)
    decision_no = models.CharField("رقم القرار", max_length=60, blank=True)
    issuer = models.CharField("الجهة المانحة", max_length=160, blank=True)
    verification_status = models.CharField("حالة التحقق", max_length=20,
                                           choices=VERIFY_CHOICES, default="pending")
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)
    promotion = models.ForeignKey("Promotion", models.SET_NULL, null=True, blank=True,
                                  related_name="documents", verbose_name="ملف الترقية")
    contract = models.ForeignKey("Contract", models.SET_NULL, null=True, blank=True,
                                 related_name="documents", verbose_name="العقد")
    action = models.ForeignKey("Action", models.SET_NULL, null=True, blank=True,
                               related_name="documents", verbose_name="الإجراء")
    is_archived = models.BooleanField("مؤرشفة", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "وثيقة"
        verbose_name_plural = "الوثائق"
        ordering = ["document_type__sort_order", "-doc_date"]

    def __str__(self):
        return self.title or str(self.document_type)

    def latest_version(self):
        return self.versions.order_by("-version_no").first()


class DocumentVersion(models.Model):
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # same record on every PC
    updated_at = models.DateTimeField(auto_now=True)
    document = models.ForeignKey(Document, models.CASCADE, related_name="versions")
    version_no = models.PositiveSmallIntegerField("رقم النسخة")
    file = models.FileField("الملف", upload_to=archive_path)
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120, blank=True)
    size_bytes = models.PositiveBigIntegerField(default=0)
    sha256 = models.CharField(max_length=64)
    change_reason = models.CharField("سبب النسخة", max_length=200, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-version_no"]
        unique_together = [("document", "version_no")]

    @staticmethod
    def hash_file(f):
        h = hashlib.sha256()
        for chunk in f.chunks():
            h.update(chunk)
        f.seek(0)
        return h.hexdigest()


# ---------------------------------------------------------------- tracking
class Contract(models.Model):
    TYPE_CHOICES = [("contract", "تعاقد"), ("appointment", "تعيين")]
    STATUS_CHOICES = [("active", "ساري"), ("expired", "منتهٍ"), ("renewed", "مجدد"), ("cancelled", "ملغى")]

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # same record on every PC
    updated_at = models.DateTimeField(auto_now=True)
    member = models.ForeignKey(Member, models.CASCADE, related_name="contracts", verbose_name="العضو")
    contract_type = models.CharField("نوع العقد", max_length=20, choices=TYPE_CHOICES, default="contract")
    start_date = models.DateField("تاريخ البداية", null=True, blank=True)
    end_date = models.DateField("تاريخ النهاية", null=True, blank=True)
    duration_months = models.PositiveSmallIntegerField("المدة (أشهر)", null=True, blank=True)
    renews = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, verbose_name="تجديد للعقد")
    decision_no = models.CharField("رقم القرار", max_length=60, blank=True)
    decision_date = models.DateField("تاريخ القرار", null=True, blank=True)
    status = models.CharField("الحالة", max_length=20, choices=STATUS_CHOICES, default="active")
    notes = models.TextField("ملاحظات", blank=True)

    class Meta:
        verbose_name = "عقد"
        verbose_name_plural = "العقود"
        ordering = ["-start_date"]

    def __str__(self):
        return f"{self.get_contract_type_display()} {self.start_date or ''} - {self.end_date or ''}"

    @property
    def days_left(self):
        if not self.end_date:
            return None
        return (self.end_date - date.today()).days


class Promotion(models.Model):
    STAGE_CHOICES = [
        ("not_started", "لم يبدأ"),
        ("preparing", "قيد التجهيز"),
        ("committee", "لدى اللجنة"),
        ("approved", "معتمد"),
        ("rejected", "مرفوض"),
    ]
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # same record on every PC
    updated_at = models.DateTimeField(auto_now=True)
    member = models.ForeignKey(Member, models.CASCADE, related_name="promotions", verbose_name="العضو")
    from_rank = models.ForeignKey(AcademicRank, models.PROTECT, related_name="+", verbose_name="من درجة")
    to_rank = models.ForeignKey(AcademicRank, models.PROTECT, related_name="+", verbose_name="إلى درجة")
    expected_review_date = models.DateField("الموعد المتوقع للمراجعة (تقديري)", null=True, blank=True)
    stage = models.CharField("المرحلة", max_length=20, choices=STAGE_CHOICES, default="preparing")
    submitted_date = models.DateField("تاريخ تقديم الملف", null=True, blank=True)
    decision_no = models.CharField("رقم القرار", max_length=60, blank=True)
    decision_date = models.DateField("تاريخ القرار", null=True, blank=True)
    effective_date = models.DateField("تاريخ النفاذ", null=True, blank=True)
    notes = models.TextField("ملاحظات", blank=True)

    class Meta:
        verbose_name = "ترقية"
        verbose_name_plural = "الترقيات"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.member} : {self.from_rank} ← {self.to_rank}"

    def missing_documents(self):
        present = set(self.documents.filter(is_archived=False)
                      .values_list("document_type_id", flat=True))
        return [t for t in DocumentType.objects.filter(scope="promotion", is_required=True, is_active=True)
                if t.id not in present]

    def apply_to_member(self):
        """On approval, move the member to the new rank from the promotion's own date."""
        m = self.member
        m.current_rank = self.to_rank
        m.rank_date = self.effective_date or self.decision_date
        m.save()


class ResearchOutput(models.Model):
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # same record on every PC
    updated_at = models.DateTimeField(auto_now=True)
    member = models.ForeignKey(Member, models.CASCADE, related_name="research", verbose_name="العضو")
    title = models.CharField("عنوان البحث", max_length=300)
    journal = models.CharField("المجلة / المؤتمر", max_length=200, blank=True)
    published_date = models.DateField("تاريخ النشر", null=True, blank=True)
    is_peer_reviewed = models.BooleanField("محكّم", default=True)
    not_from_thesis = models.BooleanField("غير مشتق من الرسالة", default=True)
    used_in_promotion = models.ForeignKey(Promotion, models.SET_NULL, null=True, blank=True,
                                          related_name="research", verbose_name="ملف الترقية")
    used_for_rank = models.ForeignKey(AcademicRank, models.SET_NULL, null=True, blank=True,
                                      related_name="+", verbose_name="استُخدم في الترقية")

    class Meta:
        verbose_name = "بحث"
        verbose_name_plural = "البحوث المنشورة"
        ordering = ["-published_date"]

    def __str__(self):
        return self.title


class Action(models.Model):
    TYPE_CHOICES = [
        ("transfer", "نقل"),
        ("delegation", "ندب"),
        ("loan", "إعارة"),
        ("leave", "إجازة"),
        ("secondment", "إيفاد"),
        ("sabbatical", "تفرغ علمي"),
        ("allowance", "علاوة / تسوية"),
        ("termination", "تقاعد"),
        ("other", "أخرى"),
    ]
    STATUS_CHOICES = [("open", "مفتوح"), ("in_progress", "قيد الإجراء"),
                      ("closed", "مغلق"), ("cancelled", "ملغى")]

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # same record on every PC
    updated_at = models.DateTimeField(auto_now=True)
    member = models.ForeignKey(Member, models.CASCADE, related_name="actions", verbose_name="العضو")
    action_type = models.CharField("نوع الإجراء", max_length=20, choices=TYPE_CHOICES)
    start_date = models.DateField("تاريخ البداية", null=True, blank=True)
    end_date = models.DateField("تاريخ النهاية", null=True, blank=True)
    due_date = models.DateField("تاريخ الاستحقاق", null=True, blank=True)
    executed_date = models.DateField("تاريخ التنفيذ الفعلي", null=True, blank=True)
    decision_no = models.CharField("رقم القرار", max_length=60, blank=True)
    decision_date = models.DateField("تاريخ القرار", null=True, blank=True)
    required_step = models.CharField("الإجراء المطلوب", max_length=250, blank=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                    related_name="+", verbose_name="المسؤول")
    target_date = models.DateField("الموعد المستهدف", null=True, blank=True)
    status = models.CharField("الحالة", max_length=20, choices=STATUS_CHOICES, default="open")
    closed_date = models.DateField("تاريخ الإغلاق", null=True, blank=True)
    notes = models.TextField("ملاحظات", blank=True)

    class Meta:
        verbose_name = "إجراء"
        verbose_name_plural = "الإجراءات"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.get_action_type_display()} - {self.member}"


# ---------------------------------------------------------------- audit
class AuditLog(models.Model):
    OPS = [("login", "دخول"), ("logout", "خروج"), ("view", "عرض"), ("create", "إضافة"),
           ("update", "تعديل"), ("archive", "أرشفة"), ("delete", "حذف"), ("download", "تنزيل"),
           ("backup", "نسخ احتياطي"), ("import", "استيراد")]
    at = models.DateTimeField(default=timezone.now, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")
    username = models.CharField(max_length=150, blank=True)
    operation = models.CharField(max_length=20, choices=OPS)
    table_name = models.CharField(max_length=60, blank=True)
    record_id = models.CharField(max_length=40, blank=True)
    record_label = models.CharField(max_length=250, blank=True)
    changes = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "عملية"
        verbose_name_plural = "سجل العمليات"
        ordering = ["-at"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("سجل العمليات للإضافة فقط")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("سجل العمليات للإضافة فقط")


class SyncDeletion(models.Model):
    """A record deleted on this PC, so the deletion reaches the other PCs too."""
    model = models.CharField(max_length=60)
    key = models.CharField(max_length=200)
    deleted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("model", "key")]


class ChangeRequest(models.Model):
    """A removal asked for on another PC, waiting for the administrative PC."""
    KIND_CHOICES = [("archive_member", "أرشفة ملف عضو"), ("archive_document", "أرشفة وثيقة")]
    STATUS_CHOICES = [("pending", "بانتظار الموافقة"), ("approved", "تمت الموافقة"), ("rejected", "مرفوض")]

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)
    kind = models.CharField("الطلب", max_length=30, choices=KIND_CHOICES)
    target_uid = models.CharField(max_length=40)
    target_label = models.CharField("السجل", max_length=250)
    member_label = models.CharField("العضو", max_length=250, blank=True)
    requested_pc = models.CharField("الجهاز", max_length=120)
    requested_at = models.DateTimeField("وقت الطلب", default=timezone.now)
    status = models.CharField("الحالة", max_length=20, choices=STATUS_CHOICES, default="pending")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]

    def target(self):
        model = Member if self.kind == "archive_member" else Document
        return model.objects.filter(uid=self.target_uid).first()
