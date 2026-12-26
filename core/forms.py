from django.db.models import Q
from django import forms
from django.contrib.auth.forms import AuthenticationForm

from . import models as m


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class StyledMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field, forms.DateField):
                field.widget = DateInput()
            w = field.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs["class"] = "check"
            else:
                w.attrs["class"] = "input"
            if isinstance(w, forms.Textarea):
                w.attrs["rows"] = 3
            # Django's default empty choice is English ("Select an option").
            if isinstance(field, forms.ModelChoiceField) and field.empty_label is not None \
                    and not str(field.empty_label).strip("- ").startswith(("لا", "لم", "اختر")):
                field.empty_label = "— اختر —"
            elif isinstance(field, forms.TypedChoiceField) and field.choices and field.choices[0][0] == "":
                field.choices = [("", "— اختر —")] + list(field.choices)[1:]


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "اسم المستخدم"
        self.fields["password"].label = "كلمة المرور"
        for f in self.fields.values():
            f.widget.attrs["class"] = "input"


class MemberForm(StyledMixin, forms.ModelForm):
    appointment_year = forms.IntegerField(
        label="أو سنة التعيين فقط", required=False, min_value=1950, max_value=2100,
        help_text="إن لم يُعرف اليوم والشهر")

    class Meta:
        model = m.Member
        fields = ["full_name", "department", "specialization", "highest_qualification",
                  "current_rank", "rank_date", "appointment_date", "appointment_year", "start_date",
                  "employment_status", "employee_no", "paper_file_no", "national_id", "gender",
                  "birth_date", "phone", "email", "address", "notes"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        inst = self.instance
        # Inactive departments are hidden, except the one this member is still in.
        self.fields["department"].queryset = m.Department.objects.filter(
            Q(is_active=True) | Q(pk=inst.department_id or 0))
        # Teaching assistants are no longer handled by the system.
        self.fields["current_rank"].queryset = m.AcademicRank.objects.filter(
            ~Q(name="معيد") | Q(pk=inst.current_rank_id or 0))
        if inst.pk and inst.appointment_year_only and inst.appointment_date:
            self.initial["appointment_year"] = inst.appointment_date.year
            self.initial["appointment_date"] = None

    def clean(self):
        data = super().clean()
        year = data.get("appointment_year")
        if year and not data.get("appointment_date"):
            from datetime import date
            data["appointment_date"] = date(year, 1, 1)
            self.instance.appointment_year_only = True
        elif data.get("appointment_date"):
            self.instance.appointment_year_only = False
        return data


class QualificationForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = m.Qualification
        fields = ["degree", "field", "institution", "country", "award_year", "equivalency_ref"]


ALLOWED_EXT = {"pdf", "jpg", "jpeg", "png", "tif", "tiff", "doc", "docx", "xls", "xlsx"}


def validate_upload(f):
    ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
    if ext not in ALLOWED_EXT:
        raise forms.ValidationError("نوع الملف غير مسموح. المسموح: PDF، Word، Excel، الصور")
    if f.size > 50 * 1024 * 1024:
        raise forms.ValidationError("حجم الملف أكبر من 50 ميجابايت")


DOC_FIELDS = ["document_type", "title", "doc_date", "due_date", "decision_no", "issuer", "contract"]


def _contract_field(form, member):
    """The contract link is offered only when the member already has contracts.
    A contract's own file is attached from the contract form."""
    qs = m.Contract.objects.filter(member=member) if member else m.Contract.objects.none()
    if qs.exists():
        form.fields["contract"].queryset = qs
        form.fields["contract"].empty_label = "لا ترتبط بعقد"
        form.fields["contract"].label = "ترتبط بعقد (اختياري)"
    else:
        del form.fields["contract"]


class ContractForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = m.Contract
        fields = ["contract_type", "start_date", "end_date", "duration_months", "decision_no",
                  "decision_date", "status", "renews", "notes"]

    file = forms.FileField(label="ملف العقد (اختياري)", required=False, validators=[validate_upload],
                           help_text="يُحفظ في وثائق العضو ويُربط بهذا العقد")

    def __init__(self, *args, member=None, **kwargs):
        super().__init__(*args, **kwargs)
        member = member or getattr(self.instance, "member", None)
        qs = m.Contract.objects.filter(member=member) if member else m.Contract.objects.none()
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            self.fields["renews"].queryset = qs
            self.fields["renews"].empty_label = "ليس تجديداً لعقد سابق"
        else:
            del self.fields["renews"]  # first contract: nothing to renew

    def clean(self):
        data = super().clean()
        s, e = data.get("start_date"), data.get("end_date")
        if s and e and e < s:
            self.add_error("end_date", "تاريخ النهاية قبل تاريخ البداية")
        return data


class PromotionForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = m.Promotion
        fields = ["from_rank", "to_rank", "stage", "expected_review_date", "submitted_date",
                  "decision_no", "decision_date", "effective_date", "notes"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        inst = self.instance
        for name in ("from_rank", "to_rank"):
            self.fields[name].queryset = m.AcademicRank.objects.filter(
                ~Q(name="معيد") | Q(pk=getattr(inst, name + "_id", None) or 0))

    def clean(self):
        data = super().clean()
        if data.get("stage") == "approved" and not (data.get("effective_date") or data.get("decision_date")):
            self.add_error("effective_date",
                           "أدخل تاريخ النفاذ أو تاريخ القرار، فمنه يُحسب موعد الترقية القادمة")
        return data


class ResearchForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = m.ResearchOutput
        fields = ["title", "journal", "published_date", "is_peer_reviewed", "not_from_thesis",
                  "used_for_rank"]

    def __init__(self, *args, member=None, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["used_for_rank"]
        field.queryset = m.AcademicRank.research_targets()
        field.label_from_instance = lambda r: r.step_label
        field.empty_label = "لم يُستخدم بعد"


class ActionForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = m.Action
        fields = ["action_type", "status", "start_date", "end_date", "due_date", "executed_date",
                  "decision_no", "decision_date", "required_step", "assigned_to", "target_date",
                  "closed_date", "notes"]



class DocumentForm(StyledMixin, forms.ModelForm):
    file = forms.FileField(label="الملف", validators=[validate_upload])

    class Meta:
        model = m.Document
        fields = DOC_FIELDS

    def __init__(self, *args, member=None, **kwargs):
        super().__init__(*args, **kwargs)
        _contract_field(self, member)
        self.fields["document_type"].queryset = m.DocumentType.objects.filter(is_active=True)
        self.fields["document_type"].label_from_instance = (
            lambda t: f"{t.get_scope_display()} — {t.category} — {t.name}")


class DocumentMetaForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = m.Document
        fields = DOC_FIELDS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _contract_field(self, self.instance.member)


class VersionForm(StyledMixin, forms.Form):
    file = forms.FileField(label="الملف الجديد", validators=[validate_upload])
    change_reason = forms.CharField(label="سبب النسخة الجديدة", max_length=200)


class ImportForm(StyledMixin, forms.Form):
    file = forms.FileField(label="ملف Excel أو CSV")
