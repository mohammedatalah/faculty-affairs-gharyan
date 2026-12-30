"""Append-only audit trail of every change, login and download."""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .middleware import get_current_user
from . import models as m

TRACKED = (m.Member, m.Qualification, m.Document, m.DocumentVersion, m.Contract, m.Promotion,
           m.ResearchOutput, m.Action, m.Department, m.AcademicRank, m.PromotionRule,
           m.DocumentType, m.AlertRule, m.User)
SKIP_FIELDS = {"password", "last_login", "updated_at", "created_at", "uid"}


def _plain(v):
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, (Decimal, UUID)):
        return str(v)
    if hasattr(v, "name") and hasattr(v, "url"):  # FieldFile
        return v.name
    return v


def _snapshot(obj):
    data = {}
    for f in obj._meta.concrete_fields:
        if f.name in SKIP_FIELDS:
            continue
        data[f.name] = _plain(getattr(obj, f.attname))
    return data


def log(operation, obj=None, changes=None, user=None, table="", record_id="", label=""):
    user = user if user is not None else get_current_user()
    if user is not None and not getattr(user, "is_authenticated", False):
        user = None
    from .sync import current_source
    source = current_source()
    m.AuditLog.objects.create(
        user=None if source else user,
        username=f"مزامنة من {source}" if source else (getattr(user, "username", "") if user else ""),
        operation=operation,
        table_name=obj._meta.model_name if obj is not None else table,
        record_id=str(obj.pk) if obj is not None else str(record_id),
        record_label=(str(obj) if obj is not None else label)[:250],
        changes=changes or {},
    )


@receiver(pre_save)
def _before(sender, instance, **kwargs):
    if sender not in TRACKED or not instance.pk:
        return
    try:
        old = sender.objects.get(pk=instance.pk)
    except sender.DoesNotExist:
        return
    instance._audit_old = _snapshot(old)


@receiver(post_save)
def _after(sender, instance, created, **kwargs):
    if sender not in TRACKED:
        return
    new = _snapshot(instance)
    if created:
        log("create", instance, {"new": new})
        return
    old = getattr(instance, "_audit_old", {})
    diff = {k: [old.get(k), v] for k, v in new.items() if old.get(k) != v}
    if not diff:
        return
    op = "archive" if diff.get("is_archived") == [False, True] else "update"
    log(op, instance, diff)


@receiver(post_delete)
def _deleted(sender, instance, **kwargs):
    if sender in TRACKED:
        log("delete", instance, {"old": _snapshot(instance)})


@receiver(user_logged_in)
def _login(sender, request, user, **kwargs):
    log("login", user=user, table="user", record_id=user.pk, label=user.username)


@receiver(user_logged_out)
def _logout(sender, request, user, **kwargs):
    if user:
        log("logout", user=user, table="user", record_id=user.pk, label=user.username)


@receiver(user_login_failed)
def _login_failed(sender, credentials, request=None, **kwargs):
    m.AuditLog.objects.create(operation="login", username=str(credentials.get("username", ""))[:150],
                              table_name="user", record_label="محاولة دخول فاشلة",
                              changes={"failed": True})
