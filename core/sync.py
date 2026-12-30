"""Share data between the office PCs without internet.

Each PC writes a full copy of its records to a shared folder (a network share or a
USB stick) and reads the copies written by the other PCs:

    <folder>/FacultyAffairs-sync/data-<pc id>.json   one file per PC
    <folder>/FacultyAffairs-sync/files/<sha256>       uploaded files, written once

Records are matched by an id that is the same on every PC (``uid``); reference tables
(departments, ranks, document types, rules) are matched by name. When the same record
was changed on two PCs, the most recent change wins. Deletions travel as tombstones.
"""
import json
import re
import shutil
import socket
import threading
import time
import uuid
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.db import transaction
from django.db.migrations.recorder import MigrationRecorder
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import models as m

FORMAT = 1
SUBDIR = "FacultyAffairs-sync"
CONFIG_FILE = "sync.json"

# Reference tables: matched by natural key. Order matters (FK targets first).
REF = {
    "department": (m.Department, ("name",)),
    "academicrank": (m.AcademicRank, ("name",)),
    "documenttype": (m.DocumentType, ("scope", "name")),
    "alertrule": (m.AlertRule, ("rule_type",)),
    "promotionrule": (m.PromotionRule, ("from_rank", "qualification")),
}
# Office data: matched by uid. Order matters (FK targets first).
DATA = {
    "member": m.Member,
    "qualification": m.Qualification,
    "contract": m.Contract,
    "promotion": m.Promotion,
    "action": m.Action,
    "researchoutput": m.ResearchOutput,
    "document": m.Document,
    "documentversion": m.DocumentVersion,
    "changerequest": m.ChangeRequest,
}
SKIP = {"id", "uid", "updated_at", "created_at", "uploaded_at", "verified_at", "file"}
ADMIN_FILE = "admin.json"
LABEL = {m.Department: "department", m.AcademicRank: "academicrank", m.DocumentType: "documenttype",
         m.AlertRule: "alertrule", m.PromotionRule: "promotionrule"}
LABEL.update({model: name for name, model in DATA.items()})

_state = threading.local()
_lock = threading.Lock()  # one sync at a time (automatic or button)
AUTO_MINUTES = 5


# ------------------------------------------------------------------ configuration
def load_config():
    path = settings.DATA_DIR / CONFIG_FILE
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    changed = False
    if not cfg.get("pc_id"):
        cfg["pc_id"] = uuid.uuid4().hex
        changed = True
    if not cfg.get("pc_name"):
        cfg["pc_name"] = socket.gethostname() or "PC"
        changed = True
    cfg.setdefault("folder", "")
    cfg.setdefault("last_sync", None)
    if changed:
        save_config(cfg)
    return cfg


def save_config(cfg):
    (settings.DATA_DIR / CONFIG_FILE).write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                                                 encoding="utf-8")


def schema_version():
    rows = MigrationRecorder.Migration.objects.filter(app="core").values_list("name", flat=True)
    return max(rows) if rows else ""


# ------------------------------------------------------------------ tombstones
@receiver(post_delete)
def _record_deletion(sender, instance, **kwargs):
    if getattr(_state, "importing", False):
        return
    label = LABEL.get(sender)
    if label is None:
        return
    m.SyncDeletion.objects.update_or_create(model=label, key=_key_string(label, instance),
                                            defaults={"deleted_at": timezone.now()})


def _key_string(label, obj):
    return json.dumps(_key(label, obj), ensure_ascii=False)


def _key(label, obj):
    if label in DATA:
        return str(obj.uid)
    _, fields = REF[label]
    out = []
    for name in fields:
        field = obj._meta.get_field(name)
        if field.is_relation:
            target = getattr(obj, name)
            out.append(_key(LABEL[field.related_model], target) if target else None)
        else:
            out.append(getattr(obj, name))
    return out


# ------------------------------------------------------------------ export
def _plain(v):
    if isinstance(v, datetime) or hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def _serialize(label, obj):
    fields = {}
    for f in obj._meta.concrete_fields:
        if f.name in SKIP:
            continue
        if f.is_relation:
            target_label = LABEL.get(f.related_model)
            if target_label is None:  # users: not shared
                continue
            target = getattr(obj, f.name)
            fields[f.name] = _key(target_label, target) if target else None
        else:
            fields[f.name] = _plain(f.value_from_object(obj))
    row = {"key": _key(label, obj), "updated_at": obj.updated_at.isoformat(), "fields": fields}
    if label == "documentversion":
        row["ext"] = Path(obj.file.name).suffix.lower()
    return row


def build_snapshot(cfg):
    snap = {"format": FORMAT, "schema": schema_version(), "pc_id": cfg["pc_id"], "pc_name": cfg["pc_name"],
            "exported_at": timezone.now().isoformat(), "tables": {}, "deletions": []}
    for label, (model, _) in REF.items():
        snap["tables"][label] = [_serialize(label, o) for o in model.objects.all()]
    for label, model in DATA.items():
        snap["tables"][label] = [_serialize(label, o) for o in model.objects.all()]
    snap["deletions"] = [{"model": d.model, "key": json.loads(d.key), "deleted_at": d.deleted_at.isoformat()}
                         for d in m.SyncDeletion.objects.all()]
    return snap


def export_to(folder, cfg):
    base = Path(folder) / SUBDIR
    files = base / "files"
    files.mkdir(parents=True, exist_ok=True)
    copied = 0
    for v in m.DocumentVersion.objects.all():
        dst = files / v.sha256
        if dst.exists() or not v.file:
            continue
        try:
            src = Path(v.file.path)
        except ValueError:
            continue
        if src.exists():
            tmp = dst.with_suffix(".part")
            shutil.copyfile(src, tmp)
            tmp.replace(dst)
            copied += 1
    snap = build_snapshot(cfg)
    target = base / f"data-{cfg['pc_id']}.json"
    tmp = target.with_suffix(".part")
    tmp.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    tmp.replace(target)
    return copied


# ------------------------------------------------------------------ import
class Report:
    def __init__(self):
        self.created = 0
        self.updated = 0
        self.deleted = 0
        self.files = 0
        self.skipped = []
        self.renumbered = []
        self.sources = []
        self.problems = []

    def as_dict(self):
        return self.__dict__.copy()


def _find(label, key):
    if label in DATA:
        return DATA[label].objects.filter(uid=key).first()
    model, fields = REF[label]
    lookup = {}
    for name, value in zip(fields, key):
        field = model._meta.get_field(name)
        if field.is_relation:
            target = _find(LABEL[field.related_model], value) if value is not None else None
            if value is not None and target is None:
                return None
            lookup[name] = target
        else:
            lookup[name] = value
    return model.objects.filter(**lookup).first()


def _when(text):
    dt = parse_datetime(text)
    if dt is not None and timezone.is_naive(dt):
        dt = timezone.make_aware(dt, dt_timezone.utc)
    return dt


def _apply_fields(obj, fields, report, label):
    """Set fields from a snapshot row. Returns False when a required link is missing."""
    for name, value in fields.items():
        try:
            f = obj._meta.get_field(name)
        except Exception:
            continue  # field from another version
        if f.is_relation:
            if name == "renews":
                continue  # set in a second pass
            target = _find(LABEL[f.related_model], value) if value is not None else None
            if value is not None and target is None and not f.null:
                return False
            setattr(obj, name, target)
        else:
            setattr(obj, f.attname, f.to_python(value) if value is not None else None)
    return True


def _next_code(extra_codes):
    nums = [int(x) for x in re.findall(r"\d+", " ".join(
        list(m.Member.objects.values_list("internal_code", flat=True)) + list(extra_codes)))]
    return f"GH-{(max(nums) if nums else 0) + 1:04d}"


def _import_snapshot(snap, folder, report):
    files_dir = Path(folder) / SUBDIR / "files"
    admin_id = read_admin(folder)["admin_pc_id"]
    from_admin = bool(admin_id) and snap.get("pc_id") == admin_id
    tables = snap.get("tables", {})
    incoming_codes = [r["fields"].get("internal_code", "") for r in tables.get("member", [])]

    for label in list(REF) + list(DATA):
        model = REF[label][0] if label in REF else DATA[label]
        tomb = {d.key: d.deleted_at for d in m.SyncDeletion.objects.filter(model=label)}
        for row in tables.get(label, []):
            when = _when(row["updated_at"])
            obj = _find(label, row["key"])
            is_new = obj is None
            if is_new:
                dead = tomb.get(json.dumps(row["key"], ensure_ascii=False))
                if dead and dead >= when:
                    continue
                obj = model(uid=row["key"]) if label in DATA else model()
            elif obj.updated_at >= when:
                continue
            was_archived = getattr(obj, "is_archived", None)
            local_stamp = None if is_new else obj.updated_at
            if not _apply_fields(obj, row["fields"], report, label):
                report.skipped.append(f"{model._meta.verbose_name}: {row['fields'].get('full_name') or row['fields'].get('title') or row['fields'].get('name') or ''}")
                continue
            stamp = when
            # Archiving is a removal: only the administrative PC may do it.
            # When such a change is refused, keep the old timestamp so the administrative
            # PC's own copy of the same change still wins when it is read.
            refused = False
            if was_archived is False and getattr(obj, "is_archived", False) and not from_admin:
                obj.is_archived, refused = False, True
            if label == "changerequest" and not from_admin and obj.status != "pending":
                obj.status, obj.decided_at, refused = "pending", None, True  # decisions: admin PC only
            if refused:
                stamp = local_stamp or datetime(2000, 1, 1, tzinfo=dt_timezone.utc)
            if label == "member":
                clash = m.Member.objects.filter(internal_code=obj.internal_code).exclude(uid=obj.uid)
                if clash.exists() or not obj.internal_code:
                    old = obj.internal_code
                    obj.internal_code = _next_code(incoming_codes)
                    report.renumbered.append(f"{obj.full_name}: {old} ← {obj.internal_code}")
                    stamp = timezone.now()  # the new code must reach the other PCs too
            if label == "documentversion":
                if not _place_file(obj, row, files_dir, is_new, report):
                    continue
                stamp = when
            obj.save()
            model.objects.filter(pk=obj.pk).update(updated_at=stamp)
            if is_new:
                report.created += 1
            else:
                report.updated += 1

    # contract renewals point to other contracts: link them once all exist
    for row in tables.get("contract", []):
        value = row["fields"].get("renews")
        obj = m.Contract.objects.filter(uid=row["key"]).first()
        if obj is None:
            continue
        target = m.Contract.objects.filter(uid=value).first() if value else None
        if obj.renews_id != (target.pk if target else None) and obj.updated_at <= _when(row["updated_at"]):
            m.Contract.objects.filter(pk=obj.pk).update(renews=target)

    for d in (snap.get("deletions", []) if from_admin else []):
        label = d["model"]
        if label not in REF and label not in DATA:
            continue
        when = _when(d["deleted_at"])
        key_str = json.dumps(d["key"], ensure_ascii=False)
        obj = _find(label, d["key"])
        if obj is not None and obj.updated_at <= when:
            try:
                obj.delete()
                report.deleted += 1
            except Exception:  # protected by other records: keep it
                continue
        m.SyncDeletion.objects.update_or_create(model=label, key=key_str, defaults={"deleted_at": when})


def _place_file(v, row, files_dir, is_new, report):
    """Attach the uploaded file to a version coming from another PC."""
    if not is_new:
        return True  # file content never changes; only details were updated
    taken = m.DocumentVersion.objects.filter(document=v.document, version_no=v.version_no).exclude(uid=v.uid)
    if taken.exists():
        last = m.DocumentVersion.objects.filter(document=v.document).order_by("-version_no").first()
        v.version_no = last.version_no + 1
    src = files_dir / v.sha256
    if not src.exists():
        report.problems.append(f"ملف غير موجود في مجلد المشاركة: {v.original_name}")
        return False
    with open(src, "rb") as fh:
        v.file.save(f"x{row.get('ext') or ''}", File(fh), save=False)
    report.files += 1
    return True


def possible_duplicates():
    """Members with the same name (likely entered separately on two PCs)."""
    groups = {}
    for mem in m.Member.objects.filter(is_archived=False).only("id", "full_name", "internal_code"):
        name = re.sub(r"\s+", " ", mem.full_name).strip()
        name = name.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
        groups.setdefault(name, []).append(mem)
    return [g for g in groups.values() if len(g) > 1]


def sync_now():
    """Read the other PCs' copies, then write this PC's copy. Returns a report dict."""
    with _lock:
        return _sync_now()


def _sync_now():
    cfg = load_config()
    folder = cfg.get("folder", "").strip()
    report = Report()
    if not folder:
        raise ValueError("حدّد مجلد المشاركة أولاً")
    base = Path(folder)
    if not base.is_dir():
        raise ValueError("مجلد المشاركة غير موجود أو غير متاح الآن (تأكد من توصيل الفلاشة أو الشبكة)")
    mine = schema_version()
    for path in sorted((base / SUBDIR).glob("data-*.json")) if (base / SUBDIR).is_dir() else []:
        if path.stem == f"data-{cfg['pc_id']}":
            continue
        try:
            snap = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report.problems.append(f"تعذرت قراءة الملف {path.name}")
            continue
        name = snap.get("pc_name") or path.stem
        if snap.get("format") != FORMAT or snap.get("schema") != mine:
            report.problems.append(f"الجهاز «{name}» يعمل بإصدار مختلف من المنظومة. ثبّت نفس الإصدار على كل الأجهزة ثم أعد المزامنة.")
            continue
        _state.importing = True
        _state.source = name
        try:
            with transaction.atomic():
                _import_snapshot(snap, folder, report)
        finally:
            _state.importing = False
            _state.source = None
        when = _when(snap.get("exported_at", "")) if snap.get("exported_at") else None
        report.sources.append(f"{name} ({timezone.localtime(when):%Y-%m-%d %H:%M})" if when else name)
    report.files_written = export_to(folder, cfg)
    cfg.update(read_admin(folder))
    cfg["last_sync"] = timezone.now().isoformat()
    cfg["ever_shared"] = True
    cfg["auto_error"] = ""
    save_config(cfg)
    return report.as_dict()


def auto_sync_once():
    """One automatic run. Never raises: a missing folder (shared PC switched off,
    USB stick unplugged) is just noted and retried next time."""
    from django.db import connection
    cfg = load_config()
    if not cfg.get("folder"):
        return
    if _lock.locked():
        return
    try:
        sync_now()
        cfg = load_config()
        cfg["auto_error"] = ""
    except Exception as e:  # noqa: BLE001 - keep the loop alive whatever happens
        cfg = load_config()
        cfg["auto_error"] = str(e)
    cfg["auto_last_try"] = timezone.now().isoformat()
    save_config(cfg)
    connection.close()


def start_auto_sync(minutes=AUTO_MINUTES):
    def loop():
        time.sleep(20)  # let the server start first
        while True:
            auto_sync_once()
            time.sleep(minutes * 60)
    threading.Thread(target=loop, name="auto-sync", daemon=True).start()


# ------------------------------------------------------------------ administrative PC
def current_source():
    """Name of the PC whose changes are being imported right now (for the audit log)."""
    return getattr(_state, "source", None)


def read_admin(folder):
    try:
        info = json.loads((Path(folder) / SUBDIR / ADMIN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    return {"admin_pc_id": info.get("pc_id", ""), "admin_pc_name": info.get("pc_name", "")}


def is_admin_pc(cfg=None):
    """The PC that approves removals. A PC used alone (no shared folder) decides for itself."""
    cfg = cfg or load_config()
    if not cfg.get("folder"):
        # A PC used alone decides for itself, but not one that has already shared data.
        return not cfg.get("ever_shared")
    return bool(cfg.get("admin_pc_id")) and cfg.get("admin_pc_id") == cfg["pc_id"]


def claim_admin():
    """Make this PC the administrative one. Only possible while no other PC holds the role."""
    cfg = load_config()
    folder = cfg.get("folder")
    if not folder or not Path(folder).is_dir():
        raise ValueError("مجلد المشاركة غير متاح الآن")
    current = read_admin(folder)
    if current["admin_pc_id"] and current["admin_pc_id"] != cfg["pc_id"]:
        raise ValueError(f"الجهاز الإداري هو «{current['admin_pc_name']}». يجب أن يتخلى عن الدور من جهازه أولاً.")
    base = Path(folder) / SUBDIR
    base.mkdir(parents=True, exist_ok=True)
    if not current["admin_pc_id"]:
        # Exclusive create: if two PCs press the button at the same moment, only one wins.
        try:
            with open(base / ADMIN_FILE, "x", encoding="utf-8") as fh:
                json.dump({"pc_id": cfg["pc_id"], "pc_name": cfg["pc_name"],
                           "since": timezone.now().isoformat()}, fh, ensure_ascii=False)
        except FileExistsError:
            pass
    cfg.update(read_admin(folder))
    cfg["ever_shared"] = True
    save_config(cfg)
    if cfg["admin_pc_id"] != cfg["pc_id"]:
        raise ValueError(f"الجهاز الإداري هو «{cfg['admin_pc_name']}»")
    return
    save_config(cfg)


def release_admin():
    cfg = load_config()
    if not is_admin_pc(cfg) or not cfg.get("folder"):
        raise ValueError("هذا الجهاز ليس الجهاز الإداري")
    try:
        (Path(cfg["folder"]) / SUBDIR / ADMIN_FILE).unlink()
    except FileNotFoundError:
        pass
    cfg["admin_pc_id"] = cfg["admin_pc_name"] = ""
    save_config(cfg)
