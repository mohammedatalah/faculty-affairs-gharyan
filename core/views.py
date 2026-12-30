import csv
import io
import mimetypes
import shutil
import sqlite3
import zipfile
from datetime import date, datetime, timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from . import audit
from . import forms as f
from . import models as m


# ------------------------------------------------------------------ access
def edit_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.can_edit:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def manager_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_manager or request.user.role == "tech"):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def data_required(view):
    """Office data: everyone except the technical admin."""
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if request.user.role == "tech" and not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def visible_members(user):
    qs = m.Member.objects.select_related("department", "current_rank")
    if user.role == "coordinator" and not user.is_superuser:
        qs = qs.filter(department_id=user.department_id)
    return qs


def get_member(request, pk):
    return get_object_or_404(visible_members(request.user), pk=pk)


def to_dashboard(request):
    return redirect("dashboard")


# ------------------------------------------------------------------ alerts
def contract_alerts(members, days=None):
    rule = m.AlertRule.objects.filter(rule_type="contract_expiry", is_active=True).first()
    days = days or (rule.max_days if rule else 90)
    limit = date.today() + timedelta(days=days)
    return (m.Contract.objects.filter(member__in=members, status="active", end_date__isnull=False,
                                      end_date__lte=limit, member__is_archived=False)
            .select_related("member", "member__department").order_by("end_date"))


def promotion_alerts(members, days=None):
    rule = m.AlertRule.objects.filter(rule_type="promotion_review", is_active=True).first()
    days = days or (rule.max_days if rule else 180)
    limit = date.today() + timedelta(days=days)
    open_promo = set(m.Promotion.objects.filter(stage__in=["preparing", "committee"])
                     .values_list("member_id", flat=True))
    rows = []
    for mem in members.filter(is_archived=False, employment_status="active"):
        d = mem.expected_promotion_date()
        if d and d <= limit:
            rule = mem.promotion_rule()
            rows.append({"member": mem, "date": d, "rule": rule, "overdue": d < date.today(),
                         "since": mem.current_rank_since(),
                         "in_progress": mem.id in open_promo})
    rows.sort(key=lambda r: r["date"])
    return rows


def action_alerts(members):
    today = date.today()
    qs = (m.Action.objects.filter(member__in=members, status__in=["open", "in_progress"])
          .select_related("member", "assigned_to"))
    rows = []
    for a in qs:
        target = a.target_date or a.due_date or a.end_date
        rows.append({"action": a, "date": target, "late": bool(target and target < today)})
    rows.sort(key=lambda r: (r["date"] is None, r["date"] or today))
    return rows


# ------------------------------------------------------------------ dashboard
@login_required
def dashboard(request):
    if request.user.role == "tech" and not request.user.is_superuser:
        return render(request, "tech_home.html", {"backups": list_backups()})
    members = visible_members(request.user).filter(is_archived=False)
    total = members.count()
    incomplete = [mem for mem in members.prefetch_related("documents", "qualifications")
                  if mem.missing_documents()]
    ctx = {
        "total": total,
        "legacy_assistants": list(members.filter(Q(member_type="assistant") | Q(current_rank__name="معيد"))),
        "incomplete_count": len(incomplete),
        "complete_count": total - len(incomplete),
        "contracts": contract_alerts(members)[:10],
        "promotions": promotion_alerts(members)[:10],
        "actions": action_alerts(members)[:10],
        "by_department": members.values("department__name").annotate(n=Count("id")).order_by("-n"),
        "by_rank": members.values("current_rank__name", "current_rank__sort_order")
                          .annotate(n=Count("id")).order_by("current_rank__sort_order"),
        "today": date.today(),
    }
    return render(request, "dashboard.html", ctx)


# ------------------------------------------------------------------ members
def filtered_members(request):
    qs = visible_members(request.user)
    g = request.GET
    if not g.get("archived"):
        qs = qs.filter(is_archived=False)
    if g.get("q"):
        q = g["q"].strip()
        qs = qs.filter(Q(full_name__icontains=q) | Q(internal_code__icontains=q) |
                       Q(employee_no__icontains=q) | Q(specialization__icontains=q) |
                       Q(paper_file_no__icontains=q))
    for key, field in (("department", "department_id"), ("rank", "current_rank_id"),
                       ("type", "member_type"), ("status", "employment_status"),
                       ("qualification", "highest_qualification")):
        if g.get(key):
            qs = qs.filter(**{field: g[key]})
    return qs


@data_required
def member_list(request):
    qs = filtered_members(request)
    if request.GET.get("export") == "csv":
        return members_csv(request, qs)
    ctx = {"members": qs, "departments": m.Department.objects.filter(Q(is_active=True) | Q(member__isnull=False)).distinct(),
           "ranks": m.AcademicRank.objects.exclude(name="معيد"),
           "statuses": m.Member.STATUS_CHOICES, "quals": m.QUALIFICATION_CHOICES,
           "count": qs.count()}
    return render(request, "members/list.html", ctx)


def members_csv(request, qs):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="members.csv"'
    resp.write("\ufeff")
    w = csv.writer(resp)
    w.writerow(["الرمز", "الاسم", "القسم", "التخصص", "المؤهل", "الدرجة العلمية",
                "الدرجة الوظيفية", "تاريخ الدرجة", "تاريخ التعيين", "الحالة", "الهاتف"])
    for x in qs:
        w.writerow([x.internal_code, x.full_name, x.department,
                    x.specialization, x.get_highest_qualification_display(), x.current_rank or "",
                    x.current_rank.job_grade if x.current_rank else "", x.rank_date or "",
                    x.appointment_date.year if x.appointment_year_only and x.appointment_date
                    else (x.appointment_date or ""),
                    x.get_employment_status_display(),
                    x.phone if request.user.can_view_sensitive else ""])
    audit.log("download", table="member", label=f"تصدير كشف الأعضاء ({qs.count()})")
    return resp


@edit_required
def member_create(request):
    form = f.MemberForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        mem = form.save()
        messages.success(request, f"تمت إضافة {mem} برمز {mem.internal_code}")
        return redirect("member_detail", pk=mem.pk)
    return render(request, "form.html", {"form": form, "title": "إضافة عضو جديد",
                                         "back": "member_list"})


@edit_required
def member_edit(request, pk):
    mem = get_member(request, pk)
    form = f.MemberForm(request.POST or None, instance=mem)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تم حفظ التعديلات")
        return redirect("member_detail", pk=mem.pk)
    return render(request, "form.html", {"form": form, "title": f"تعديل بيانات {mem}",
                                         "member": mem})


@edit_required
def member_archive(request, pk):
    mem = get_member(request, pk)
    if request.method == "POST":
        if not mem.is_archived and not _admin_pc():
            _request_removal(request, "archive_member", mem, str(mem), "")
            return redirect("member_detail", pk=mem.pk)
        mem.is_archived = not mem.is_archived
        mem.save()
        messages.success(request, "تمت أرشفة الملف" if mem.is_archived else "أُعيد تفعيل الملف")
    return redirect("member_detail", pk=mem.pk)


def _admin_pc():
    from .sync import is_admin_pc
    return is_admin_pc()


def _request_removal(request, kind, obj, label, member_label):
    """On a non-administrative PC a removal waits for the administrative PC."""
    from .sync import load_config
    if m.ChangeRequest.objects.filter(kind=kind, target_uid=str(obj.uid), status="pending").exists():
        messages.info(request, "يوجد طلب سابق بانتظار موافقة الجهاز الإداري")
        return
    m.ChangeRequest.objects.create(kind=kind, target_uid=str(obj.uid), target_label=label[:250],
                                   member_label=member_label[:250], requested_pc=load_config()["pc_name"])
    messages.info(request, "أُرسل الطلب إلى الجهاز الإداري، ويبقى السجل كما هو حتى يوافق عليه")



@data_required
def member_detail(request, pk):
    mem = get_member(request, pk)
    tab = request.GET.get("tab", "info")
    audit.log("view", mem)
    ctx = {
        "m": mem, "tab": tab,
        "missing": mem.missing_documents(),
        "required": mem.required_document_types(),
        "documents": mem.documents.filter(is_archived=False).select_related("document_type")
                       .prefetch_related("versions"),
        "archived_docs": mem.documents.filter(is_archived=True).count(),
        "contracts": mem.contracts.all(),
        "promotions": mem.promotions.select_related("from_rank", "to_rank"),
        "research": mem.research.all(),
        "actions": mem.actions.select_related("assigned_to"),
        "qualifications": mem.qualifications.all(),
        "expected_promotion": mem.expected_promotion_date(),
        "promotion_rule": mem.promotion_rule(),
        "research_count": mem.research.filter(is_peer_reviewed=True, used_for_rank__isnull=True).count(),
        "rank_since": mem.current_rank_since(),
        "today": date.today(),
        "pending_archive": m.ChangeRequest.objects.filter(kind="archive_member", target_uid=str(mem.uid),
                                                          status="pending").first(),
        "history": m.AuditLog.objects.filter(
            Q(table_name="member", record_id=str(mem.pk)) |
            Q(record_id__in=[str(d) for d in mem.documents.values_list("id", flat=True)],
              table_name="document")
        ).exclude(operation="view")[:50] if tab == "history" else [],
    }
    return render(request, "members/detail.html", ctx)


# ------------------------------------------------------------------ child records
CHILDREN = {
    "qualification": (m.Qualification, f.QualificationForm, "qualifications", "مؤهل"),
    "contract": (m.Contract, f.ContractForm, "contracts", "عقد"),
    "promotion": (m.Promotion, f.PromotionForm, "promotions", "ترقية"),
    "research": (m.ResearchOutput, f.ResearchForm, "research", "بحث"),
    "action": (m.Action, f.ActionForm, "actions", "إجراء"),
}


def _child_form(form_cls, member, *args, **kwargs):
    if form_cls in (f.ContractForm, f.ResearchForm):
        kwargs["member"] = member
    return form_cls(*args, **kwargs)


@edit_required
def child_edit(request, member_pk, kind, pk=None):
    if kind not in CHILDREN:
        raise Http404
    model, form_cls, tab, label = CHILDREN[kind]
    mem = get_member(request, member_pk)
    obj = get_object_or_404(model, pk=pk, member=mem) if pk else model(member=mem)
    initial = {}
    if kind == "promotion" and not pk:
        rule = mem.promotion_rule()
        initial = {"from_rank": mem.current_rank, "to_rank": rule.to_rank if rule else None,
                   "expected_review_date": mem.expected_promotion_date()}
    form = _child_form(form_cls, mem, request.POST or None, request.FILES or None, instance=obj, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            old_stage = model.objects.filter(pk=obj.pk).values_list("stage", flat=True).first() \
                if kind == "promotion" and obj.pk else None
            obj = form.save()
            if kind == "promotion" and obj.stage == "approved" and (
                    old_stage != "approved" or obj.member.current_rank_id == obj.to_rank_id):
                obj.apply_to_member()
                messages.info(request, f"تم تحديث درجة العضو إلى {obj.to_rank} "
                                       f"من تاريخ {obj.effective_date or obj.decision_date}")
            if kind == "contract" and form.cleaned_data.get("file"):
                _attach_contract_file(obj, form.cleaned_data["file"], request.user)
            if kind == "contract" and obj.renews and obj.renews.status == "active":
                obj.renews.status = "renewed"
                obj.renews.save()
        messages.success(request, "تم الحفظ")
        return redirect(f"/members/{mem.pk}/?tab={tab}")
    title = f"{'تعديل' if pk else 'إضافة'} {label} — {mem}"
    return render(request, "form.html", {"form": form, "title": title, "member": mem, "tab": tab,
                                         "multipart": kind == "contract"})


CONTRACT_DOC_TYPE = "إذن بالتعاقد وقرار تغيير الصفة والتسوية العلمية"


def _attach_contract_file(contract, upload, user):
    dtype = (m.DocumentType.objects.filter(name=CONTRACT_DOC_TYPE).first()
             or m.DocumentType.objects.filter(is_active=True, name__contains="تعاقد").first()
             or m.DocumentType.objects.filter(is_active=True, scope="member").first())
    doc = contract.documents.filter(document_type=dtype).first()
    if doc:
        _add_version(doc, upload, user, "ملف عقد جديد")
        doc.verification_status = "pending"
        doc.save()
        return doc
    doc = m.Document.objects.create(member=contract.member, document_type=dtype, contract=contract,
                                    title=f"{contract.get_contract_type_display()} {contract.start_date or ''}".strip(),
                                    doc_date=contract.decision_date, decision_no=contract.decision_no)
    _add_version(doc, upload, user, "النسخة الأولى")
    return doc


@edit_required
def child_delete(request, member_pk, kind, pk):
    if kind not in CHILDREN or kind == "contract" or kind == "promotion":
        raise PermissionDenied  # contracts/promotions keep history; cancel instead
    model, _, tab, _ = CHILDREN[kind]
    mem = get_member(request, member_pk)
    obj = get_object_or_404(model, pk=pk, member=mem)
    if request.method == "POST":
        obj.delete()
        messages.success(request, "تم الحذف")
    return redirect(f"/members/{mem.pk}/?tab={tab}")


@data_required
def promotion_detail(request, pk):
    p = get_object_or_404(m.Promotion.objects.select_related("member", "from_rank", "to_rank"), pk=pk)
    get_member(request, p.member_id)
    rule = m.PromotionRule.objects.filter(from_rank=p.from_rank,
                                          qualification=p.member.highest_qualification).first()
    ctx = {"p": p, "missing": p.missing_documents(),
           "docs": p.documents.filter(is_archived=False).select_related("document_type"),
           "research": p.member.research.filter(used_for_rank=p.to_rank), "rule": rule,
           "available_research": p.member.research.filter(used_for_rank__isnull=True,
                                                          is_peer_reviewed=True)}
    return render(request, "promotion.html", ctx)


# ------------------------------------------------------------------ documents
def can_see_document(user, doc):
    return user.can_view_sensitive or doc.document_type.category not in ("الهوية والأهلية",)


@edit_required
def document_upload(request, member_pk):
    mem = get_member(request, member_pk)
    initial = {}
    for key in ("document_type", "promotion", "contract", "action"):
        if request.GET.get(key):
            initial[key] = request.GET[key]
    form = f.DocumentForm(request.POST or None, request.FILES or None, member=mem, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            doc = form.save(commit=False)
            doc.member = mem
            # Links passed from the promotion or action pages (no longer form fields).
            for key, model in (("promotion", m.Promotion), ("action", m.Action)):
                pk = request.GET.get(key)
                if pk and pk.isdigit():
                    setattr(doc, key, model.objects.filter(pk=pk, member=mem).first())
            doc.save()
            _add_version(doc, form.cleaned_data["file"], request.user, "النسخة الأولى")
        messages.success(request, "تم رفع الوثيقة")
        back = request.GET.get("next") or f"/members/{mem.pk}/?tab=documents"
        return redirect(back)
    return render(request, "form.html", {"form": form, "title": f"رفع وثيقة — {mem}", "member": mem,
                                         "tab": "documents", "multipart": True})


def _add_version(doc, upload, user, reason):
    last = doc.versions.order_by("-version_no").first()
    v = m.DocumentVersion(document=doc, version_no=(last.version_no + 1) if last else 1,
                          original_name=upload.name[:255],
                          mime_type=getattr(upload, "content_type", "") or "",
                          size_bytes=upload.size, sha256=m.DocumentVersion.hash_file(upload),
                          change_reason=reason, uploaded_by=user)
    v.file.save(upload.name, upload, save=False)
    v.save()
    return v


@edit_required
def document_edit(request, pk):
    doc = get_object_or_404(m.Document, pk=pk)
    get_member(request, doc.member_id)
    meta = f.DocumentMetaForm(request.POST or None, instance=doc, prefix="meta")
    ver = f.VersionForm(prefix="ver")
    if request.method == "POST":
        if "add_version" in request.POST:
            ver = f.VersionForm(request.POST, request.FILES, prefix="ver")
            if ver.is_valid():
                _add_version(doc, ver.cleaned_data["file"], request.user, ver.cleaned_data["change_reason"])
                doc.verification_status = "pending"
                doc.save()
                messages.success(request, "أُضيفت نسخة جديدة، والنسخ السابقة محفوظة")
                return redirect("document_edit", pk=doc.pk)
        elif "verify" in request.POST and request.user.is_manager:
            doc.verification_status = request.POST["verify"]
            doc.verified_by = request.user
            doc.verified_at = timezone.now()
            doc.save()
            messages.success(request, "تم تحديث حالة التحقق")
            return redirect("document_edit", pk=doc.pk)
        elif "archive" in request.POST and not doc.is_archived and not _admin_pc():
            _request_removal(request, "archive_document", doc, str(doc), str(doc.member))
            return redirect("document_edit", pk=doc.pk)
        elif "archive" in request.POST:
            doc.is_archived = not doc.is_archived
            doc.save()
            messages.success(request, "تم تحديث حالة الأرشفة")
            return redirect(f"/members/{doc.member_id}/?tab=documents")
        elif meta.is_valid():
            meta.save()
            messages.success(request, "تم حفظ بيانات الوثيقة")
            return redirect("document_edit", pk=doc.pk)
    return render(request, "document.html", {"doc": doc, "meta": meta, "ver": ver,
                                             "versions": doc.versions.select_related("uploaded_by")})


@data_required
def document_download(request, version_pk):
    v = get_object_or_404(m.DocumentVersion.objects.select_related("document", "document__document_type"),
                          pk=version_pk)
    get_member(request, v.document.member_id)
    if not can_see_document(request.user, v.document):
        raise PermissionDenied
    path = settings.ARCHIVE_DIR / v.file.name
    if not path.exists():
        raise Http404("الملف غير موجود في الأرشيف")
    audit.log("download", v.document, {"version": v.version_no})
    ctype = v.mime_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    inline = request.GET.get("view") == "1"
    return FileResponse(open(path, "rb"), content_type=ctype, as_attachment=not inline,
                        filename=path.name)


# ------------------------------------------------------------------ reports
REPORTS = [
    ("by_department", "كشف الأعضاء حسب القسم"),
    ("by_rank", "كشف حسب الدرجة العلمية والمؤهل"),
    ("missing_docs", "الملفات الناقصة"),
    ("contracts", "العقود القريبة من الانتهاء"),
    ("promotions", "الترقيات المتوقع مراجعتها"),
    ("actions", "الإجراءات المفتوحة والمتأخرة"),
    ("changes", "التغييرات خلال فترة"),
]


@data_required
def reports(request, kind=None):
    if not kind:
        return render(request, "reports/index.html", {"reports": REPORTS})
    if kind not in dict(REPORTS):
        raise Http404
    members = visible_members(request.user).filter(is_archived=False)
    ctx = {"kind": kind, "title": dict(REPORTS)[kind], "today": date.today(),
           "departments": m.Department.objects.filter(Q(is_active=True) | Q(member__isnull=False)).distinct()}
    dep = request.GET.get("department")
    if dep:
        members = members.filter(department_id=dep)
    if kind in ("by_department", "by_rank"):
        groups = {}
        order = "department__name" if kind == "by_department" else "current_rank__sort_order"
        for x in members.order_by(order, "full_name"):
            key = str(x.department) if kind == "by_department" else (
                f"{x.current_rank} (الدرجة {x.current_rank.job_grade})" if x.current_rank else "غير محددة")
            groups.setdefault(key, []).append(x)
        ctx["groups"] = groups
    elif kind == "missing_docs":
        rows = []
        for x in members.prefetch_related("documents", "qualifications"):
            miss = x.missing_documents()
            if miss:
                rows.append({"member": x, "missing": miss})
        ctx["rows"] = rows
    elif kind == "contracts":
        days = int(request.GET.get("days") or 90)
        ctx["days"] = days
        ctx["rows"] = contract_alerts(members, days)
    elif kind == "promotions":
        days = int(request.GET.get("days") or 365)
        ctx["days"] = days
        ctx["rows"] = promotion_alerts(members, days)
    elif kind == "actions":
        ctx["rows"] = action_alerts(members)
    elif kind == "changes":
        if not request.user.is_manager:
            raise PermissionDenied
        start = request.GET.get("from") or (date.today() - timedelta(days=30)).isoformat()
        end = request.GET.get("to") or date.today().isoformat()
        ctx.update({"from": start, "to": end})
        ctx["rows"] = m.AuditLog.objects.filter(
            at__date__gte=start, at__date__lte=end).exclude(operation="view")[:1000]
    return render(request, f"reports/{kind if kind in ('changes',) else 'generic'}.html", ctx)


# ------------------------------------------------------------------ backup
def list_backups():
    return sorted(settings.BACKUP_DIR.glob("backup_*.zip"), reverse=True)[:20]


def make_backup():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = settings.BACKUP_DIR / f"backup_{stamp}.zip"
    tmp_db = settings.BACKUP_DIR / f"_db_{stamp}.sqlite"
    from django.db import connection
    connection.ensure_connection()
    dst = sqlite3.connect(tmp_db)
    with dst:
        connection.connection.backup(dst)
    dst.close()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(tmp_db, "faculty.db")
        for p in settings.ARCHIVE_DIR.rglob("*"):
            if p.is_file():
                z.write(p, f"archive/{p.relative_to(settings.ARCHIVE_DIR).as_posix()}")
        z.write(settings.DATA_DIR / "secret.key", "secret.key")
    tmp_db.unlink()
    return target


@manager_required
def backup(request):
    if request.method == "POST":
        target = make_backup()
        audit.log("backup", table="system", label=target.name)
        messages.success(request, f"تم إنشاء النسخة الاحتياطية {target.name}. انسخها إلى قرص خارجي.")
        return redirect("backup")
    return render(request, "backup.html", {"backups": list_backups(),
                                           "folder": settings.BACKUP_DIR})


@manager_required
def backup_download(request, name):
    path = settings.BACKUP_DIR / name
    if not name.startswith("backup_") or not path.exists() or path.parent != settings.BACKUP_DIR:
        raise Http404
    audit.log("download", table="system", label=name)
    return FileResponse(open(path, "rb"), as_attachment=True, filename=name)


# ------------------------------------------------------------------ import
IMPORT_COLUMNS = ["الاسم", "القسم", "المؤهل", "الجهة المانحة", "البلد", "سنة الحصول",
                  "الدرجة العلمية", "سنة التعيين", "التخصص", "الهاتف"]
QUAL_MAP = {"دكتوراه": "phd", "ماجستير": "master", "بكالوريوس": "bachelor", "ليسانس": "licentiate",
            "دبلوم عالي": "diploma", "دبلوم عال": "diploma"}


def _read_rows(upload):
    name = upload.name.lower()
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(upload, read_only=True, data_only=True)
        ws = wb.active
        rows = [[("" if c is None else str(c).strip()) for c in r] for r in ws.iter_rows(values_only=True)]
    else:
        text = upload.read().decode("utf-8-sig", errors="replace")
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text))]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    header = rows[0]
    return [dict(zip(header, r)) for r in rows[1:]]


def _year(v):
    try:
        y = int(float(str(v).strip()))
        return y if 1950 <= y <= 2100 else None
    except (TypeError, ValueError):
        return None


@edit_required
def import_members(request):
    form = f.ImportForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == "POST" and form.is_valid():
        rows = _read_rows(form.cleaned_data["file"])
        created, skipped, errors = 0, 0, []
        deps = {d.name: d for d in m.Department.objects.all()}
        ranks = {r.name: r for r in m.AcademicRank.objects.all()}
        with transaction.atomic():
            for i, r in enumerate(rows, 2):
                name = (r.get("الاسم") or "").strip()
                if not name:
                    continue
                dep_name = (r.get("القسم") or "").strip()
                dep = deps.get(dep_name) or next((d for n, d in deps.items() if dep_name and dep_name in n), None)
                if not dep:
                    errors.append(f"سطر {i}: القسم «{dep_name}» غير معروف")
                    continue
                if m.Member.objects.filter(full_name=name, department=dep).exists():
                    skipped += 1
                    continue
                qual = QUAL_MAP.get((r.get("المؤهل") or "").strip(), "")
                rank = ranks.get((r.get("الدرجة العلمية") or "").strip())
                ay = _year(r.get("سنة التعيين"))
                mem = m.Member(full_name=name, department=dep,
                               member_type="faculty",
                               highest_qualification=qual, current_rank=rank,
                               specialization=r.get("التخصص") or "", phone=r.get("الهاتف") or "",
                               appointment_date=date(ay, 1, 1) if ay else None,
                               appointment_year_only=bool(ay))
                mem.save()
                if qual:
                    m.Qualification.objects.create(
                        member=mem, degree=qual, institution=r.get("الجهة المانحة") or "",
                        country=r.get("البلد") or "", award_year=_year(r.get("سنة الحصول")))
                if ay:
                    m.Contract.objects.create(member=mem, contract_type="contract",
                                              start_date=date(ay, 1, 1),
                                              notes="من الاستيراد الأولي: السنة فقط")
                created += 1
        audit.log("import", table="member", label=f"استيراد {created} عضو")
        result = {"created": created, "skipped": skipped, "errors": errors}
    return render(request, "import.html", {"form": form, "result": result, "columns": IMPORT_COLUMNS})


@edit_required
def import_template(request):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="import_template.csv"'
    resp.write("\ufeff")
    csv.writer(resp).writerow(IMPORT_COLUMNS)
    return resp


# ------------------------------------------------------------------ sharing between PCs
@data_required
def sync_page(request):
    from . import sync
    cfg = sync.load_config()
    result = None
    if request.method == "POST" and request.user.can_edit:
        if "save" in request.POST:
            cfg["folder"] = request.POST.get("folder", "").strip().strip('"')
            cfg["pc_name"] = request.POST.get("pc_name", "").strip() or cfg["pc_name"]
            sync.save_config(cfg)
            messages.success(request, "تم حفظ الإعدادات")
            return redirect("sync")
        if "claim_admin" in request.POST or "release_admin" in request.POST:
            try:
                if "claim_admin" in request.POST:
                    sync.claim_admin()
                    messages.success(request, "أصبح هذا الجهاز هو الجهاز الإداري")
                else:
                    sync.release_admin()
                    messages.success(request, "تخلّى هذا الجهاز عن دور الجهاز الإداري")
            except (ValueError, OSError) as e:
                messages.error(request, str(e))
            return redirect("sync")
        if "sync" in request.POST:
            try:
                result = sync.sync_now()
                cfg = sync.load_config()
                messages.success(request, "تمت المزامنة")
            except ValueError as e:
                messages.error(request, str(e))
            except OSError as e:
                messages.error(request, f"تعذر الوصول إلى مجلد المشاركة: {e}")
    last = cfg.get("last_sync")
    tried = cfg.get("auto_last_try")
    return render(request, "sync.html", {"cfg": cfg, "result": result, "auto_minutes": sync.AUTO_MINUTES,
                                         "auto_last_try": datetime.fromisoformat(tried) if tried else None,
                                         "last_sync": datetime.fromisoformat(last) if last else None,
                                         "duplicates": sync.possible_duplicates()})


# ------------------------------------------------------------------ administrative PC
def admin_pc_required(view):
    @wraps(view)
    @data_required
    def wrapper(request, *args, **kwargs):
        if not _admin_pc():
            messages.error(request, "هذه الصفحة على الجهاز الإداري فقط")
            return redirect("dashboard")
        return view(request, *args, **kwargs)
    return wrapper


@data_required
def approvals(request):
    is_admin = _admin_pc()
    if request.method == "POST" and is_admin:
        req = get_object_or_404(m.ChangeRequest, pk=request.POST.get("pk"), status="pending")
        if "approve" in request.POST:
            target = req.target()
            if target is not None:
                target.is_archived = True
                target.save()
            req.status = "approved"
            messages.success(request, f"تمت الموافقة: {req.get_kind_display()} — {req.target_label}")
        else:
            req.status = "rejected"
            messages.info(request, f"رُفض الطلب، والسجل باقٍ كما هو: {req.target_label}")
        req.decided_at = timezone.now()
        req.save()
        return redirect("approvals")
    return render(request, "approvals.html", {
        "is_admin": is_admin,
        "pending": m.ChangeRequest.objects.filter(status="pending"),
        "done": m.ChangeRequest.objects.exclude(status="pending")[:30],
        "edits": m.AuditLog.objects.filter(username__startswith="مزامنة من ", operation__in=["update", "archive"])
                 .order_by("-at")[:100] if is_admin else [],
    })


RESTORABLE = {"member": m.Member, "qualification": m.Qualification, "document": m.Document,
              "contract": m.Contract, "promotion": m.Promotion, "researchoutput": m.ResearchOutput,
              "action": m.Action}


@admin_pc_required
def restore_edit(request, pk):
    """Put back the values a change replaced (the restored values then sync to the other PCs)."""
    entry = get_object_or_404(m.AuditLog, pk=pk, operation__in=["update", "archive"])
    model = RESTORABLE.get(entry.table_name)
    obj = model.objects.filter(pk=entry.record_id).first() if model else None
    if request.method == "POST" and obj is not None:
        for name, pair in (entry.changes or {}).items():
            try:
                field = obj._meta.get_field(name)
            except Exception:
                continue
            old = pair[0] if isinstance(pair, (list, tuple)) else None
            if field.is_relation:
                setattr(obj, field.attname, old)
            else:
                setattr(obj, field.attname, field.to_python(old) if old is not None else None)
        obj.save()
        messages.success(request, f"استُرجعت القيم السابقة: {obj}")
    elif obj is None:
        messages.error(request, "السجل لم يعد موجوداً")
    return redirect("approvals")


@login_required
def help_page(request):
    return render(request, "help.html")
