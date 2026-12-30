import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, override_settings

from . import models as m

TMP = Path(tempfile.mkdtemp())


@override_settings(MEDIA_ROOT=TMP / "archive", ARCHIVE_DIR=TMP / "archive", BACKUP_DIR=TMP / "backups",
                   DATA_DIR=TMP)
class FlowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        (TMP / "archive").mkdir(exist_ok=True)
        (TMP / "backups").mkdir(exist_ok=True)
        (TMP / "secret.key").write_text("x")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.manager = m.User.objects.create_user("boss", password="pass12345", role="manager", is_staff=True)
        self.staff = m.User.objects.create_user("clerk", password="pass12345", role="staff")
        self.dep = m.Department.objects.get(name="تقنيات الحاسوب")
        self.other_dep = m.Department.objects.get(name="التقنية الكهربائية")
        self.coord = m.User.objects.create_user("coord", password="pass12345", role="coordinator",
                                                department=self.dep)
        self.tech = m.User.objects.create_user("tech", password="pass12345", role="tech")
        self.rank = m.AcademicRank.objects.get(name="محاضر")
        self.client.login(username="clerk", password="pass12345")

    def make_member(self, **kw):
        data = dict(full_name="عضو تجريبي", department=self.dep, highest_qualification="phd",
                    current_rank=self.rank, rank_date=date.today() - timedelta(days=3 * 365 - 30))
        data.update(kw)
        return m.Member.objects.create(**data)

    def test_seed_data(self):
        self.assertEqual(m.AcademicRank.objects.get(name="أستاذ").job_grade, 14)
        self.assertEqual(m.Department.objects.count(), 6)
        self.assertFalse(m.Department.objects.filter(name__in=["القسم العام", "العام"]).exists())
        self.assertEqual(m.DocumentType.objects.filter(scope="promotion", is_required=True).count(), 10)

    def test_internal_code(self):
        a = self.make_member()
        b = self.make_member(full_name="ثاني")
        self.assertTrue(a.internal_code.startswith("GH-"))
        self.assertNotEqual(a.internal_code, b.internal_code)

    def test_create_member_with_year_only(self):
        r = self.client.post("/members/new/", {
            "full_name": "أحمد علي", "member_type": "faculty", "department": self.dep.pk,
            "highest_qualification": "master", "current_rank": self.rank.pk, "appointment_year": 2015,
            "employment_status": "active"})
        self.assertEqual(r.status_code, 302)
        mem = m.Member.objects.get(full_name="أحمد علي")
        self.assertTrue(mem.appointment_year_only)
        self.assertEqual(mem.appointment_date, date(2015, 1, 1))
        self.assertTrue(m.AuditLog.objects.filter(operation="create", table_name="member").exists())

    def test_expected_promotion_and_dashboard(self):
        mem = self.make_member()
        expected = mem.expected_promotion_date()
        self.assertEqual(expected.year, mem.rank_date.year + 3)  # lecturer + PhD = 3 years
        r = self.client.get("/")
        self.assertContains(r, mem.full_name)

    def test_contract_alert_and_renewal(self):
        mem = self.make_member()
        c = m.Contract.objects.create(member=mem, start_date=date.today() - timedelta(days=300),
                                      end_date=date.today() + timedelta(days=20))
        r = self.client.get("/reports/contracts/?days=30")
        self.assertContains(r, mem.full_name)
        self.client.post(f"/members/{mem.pk}/contract/new/", {
            "contract_type": "contract", "start_date": c.end_date.isoformat(),
            "end_date": (c.end_date + timedelta(days=365)).isoformat(), "status": "active", "renews": c.pk})
        c.refresh_from_db()
        self.assertEqual(c.status, "renewed")

    def test_document_versions_and_missing(self):
        mem = self.make_member()
        birth = m.DocumentType.objects.get(name="شهادة الميلاد")
        self.assertIn(birth, mem.missing_documents())
        up = SimpleUploadedFile("birth.pdf", b"%PDF-1.4 test", content_type="application/pdf")
        r = self.client.post(f"/members/{mem.pk}/documents/new/", {"document_type": birth.pk, "file": up})
        self.assertEqual(r.status_code, 302)
        doc = mem.documents.get()
        self.assertNotIn(birth, mem.missing_documents())
        up2 = SimpleUploadedFile("birth2.pdf", b"%PDF-1.4 newer", content_type="application/pdf")
        self.client.post(f"/documents/{doc.pk}/", {"ver-file": up2, "ver-change_reason": "نسخة أوضح",
                                                   "add_version": "1"})
        self.assertEqual(doc.versions.count(), 2)
        v1 = doc.versions.get(version_no=1)
        self.assertTrue((TMP / "archive" / v1.file.name).exists())
        r = self.client.get(f"/files/{v1.pk}/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(m.AuditLog.objects.filter(operation="download").exists())

    def test_bad_extension_rejected(self):
        mem = self.make_member()
        t = m.DocumentType.objects.first()
        up = SimpleUploadedFile("x.exe", b"MZ", content_type="application/octet-stream")
        r = self.client.post(f"/members/{mem.pk}/documents/new/", {"document_type": t.pk, "file": up})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(mem.documents.exists())

    def test_promotion_approval_updates_rank(self):
        mem = self.make_member()
        to = m.AcademicRank.objects.get(name="أستاذ مساعد")
        r = self.client.post(f"/members/{mem.pk}/promotion/new/", {
            "from_rank": self.rank.pk, "to_rank": to.pk, "stage": "approved"})
        self.assertEqual(r.status_code, 200)  # approval needs a date
        self.client.post(f"/members/{mem.pk}/promotion/new/", {
            "from_rank": self.rank.pk, "to_rank": to.pk, "stage": "approved",
            "effective_date": "2026-10-01"})
        mem.refresh_from_db()
        self.assertEqual(mem.current_rank, to)
        self.assertEqual(mem.rank_date, date(2026, 10, 1))
        p = mem.promotions.get()
        self.assertEqual(len(p.missing_documents()), 10)
        # next promotion counted from the approval: assistant prof (PhD) + 4 years
        self.assertEqual(mem.expected_promotion_date(), date(2030, 10, 1))
        self.assertEqual(self.client.get(f"/promotions/{p.pk}/").status_code, 200)

    def test_coordinator_sees_only_department(self):
        mine = self.make_member(full_name="من قسمي")
        other = self.make_member(full_name="من قسم آخر", department=self.other_dep)
        self.client.login(username="coord", password="pass12345")
        r = self.client.get("/members/")
        self.assertContains(r, "من قسمي")
        self.assertNotContains(r, "من قسم آخر")
        self.assertEqual(self.client.get(f"/members/{other.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/members/{mine.pk}/edit/").status_code, 403)

    def test_tech_cannot_see_members(self):
        self.client.login(username="tech", password="pass12345")
        self.assertEqual(self.client.get("/members/").status_code, 403)
        self.assertEqual(self.client.get("/backup/").status_code, 200)

    def test_audit_is_append_only(self):
        self.make_member()
        log = m.AuditLog.objects.first()
        with self.assertRaises(PermissionError):
            log.save()
        with self.assertRaises(PermissionError):
            log.delete()

    def test_all_pages_render(self):
        mem = self.make_member()
        for tab in ["info", "qualifications", "documents", "contracts", "promotions", "research",
                    "actions", "history"]:
            self.assertEqual(self.client.get(f"/members/{mem.pk}/?tab={tab}").status_code, 200, tab)
        for kind in ["by_department", "by_rank", "missing_docs", "contracts", "promotions", "actions"]:
            self.assertEqual(self.client.get(f"/reports/{kind}/").status_code, 200, kind)
        for kind in ["qualification", "contract", "promotion", "research", "action"]:
            self.assertEqual(self.client.get(f"/members/{mem.pk}/{kind}/new/").status_code, 200, kind)
        self.assertEqual(self.client.get("/members/?export=csv").status_code, 200)
        self.client.login(username="boss", password="pass12345")
        self.assertEqual(self.client.get("/reports/changes/").status_code, 200)
        self.assertEqual(self.client.get("/settings/").status_code, 200)
        self.assertEqual(self.client.get("/settings/core/promotionrule/").status_code, 200)

    def test_import_csv(self):
        csv_text = ("الاسم,القسم,الصفة,المؤهل,الجهة المانحة,البلد,سنة الحصول,الدرجة العلمية,سنة التعيين\n"
                    "عضو مستورد,تقنيات الحاسوب,,دكتوراه,جامعة بوترا,ماليزيا,2020,أستاذ مساعد,2021\n"
                    "عضو خطأ,قسم غير موجود,,ماجستير,,,,محاضر,2012\n")
        up = SimpleUploadedFile("list.csv", csv_text.encode("utf-8-sig"), content_type="text/csv")
        r = self.client.post("/members/import/", {"file": up})
        self.assertContains(r, "أُضيف 1")
        mem = m.Member.objects.get(full_name="عضو مستورد")
        self.assertEqual(mem.highest_qualification, "phd")
        self.assertEqual(mem.contracts.count(), 1)
        self.assertEqual(mem.qualifications.get().award_year, 2020)

    def test_opens_without_sign_in(self):
        m.User.objects.all().delete()
        self.client.logout()
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(m.User.objects.get().role, "manager")
        self.assertEqual(self.client.get("/settings/").status_code, 200)
        self.assertRedirects(self.client.get("/login/"), "/")

    def test_existing_manager_is_used(self):
        self.client.logout()
        self.client.get("/")
        self.assertEqual(int(self.client.session["_auth_user_id"]),
                         m.User.objects.filter(role="manager").order_by("-is_superuser", "pk").first().pk)


@override_settings(MEDIA_ROOT=TMP / "archive", ARCHIVE_DIR=TMP / "archive", BACKUP_DIR=TMP / "backups",
                   DATA_DIR=TMP)
class BackupTests(TransactionTestCase):
    def test_backup(self):
        (TMP / "backups").mkdir(parents=True, exist_ok=True)
        (TMP / "archive").mkdir(parents=True, exist_ok=True)
        (TMP / "secret.key").write_text("x")
        m.User.objects.create_user("boss", password="pass12345", role="manager", is_staff=True)
        self.client.login(username="boss", password="pass12345")
        r = self.client.post("/backup/")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(list((TMP / "backups").glob("backup_*.zip")))


class OfficeChangesTests(TestCase):
    """Changes requested by the office in December 2026."""

    def setUp(self):
        self.user = m.User.objects.create_user("clerk", password="pass12345", role="staff")
        self.client.login(username="clerk", password="pass12345")
        self.dep = m.Department.objects.first()

    def test_qualification_choices(self):
        labels = [l for _, l in m.QUALIFICATION_CHOICES]
        self.assertEqual(labels, ["بكالوريوس", "ليسانس", "دبلوم عالي", "ماجستير", "دكتوراه"])

    def test_document_types(self):
        active = set(m.DocumentType.objects.filter(scope="member", is_active=True, is_required=True)
                     .values_list("name", flat=True))
        self.assertIn("شهادة البكالوريوس أو الليسانس أو الدبلوم العالي مع كشف الدرجات", active)
        self.assertIn("إذن بالتعاقد وقرار تغيير الصفة والتسوية العلمية", active)
        self.assertIn("الشهادة الصحية", active)
        self.assertIn("السيرة الذاتية", active)
        self.assertIn("استمرارية العمل", active)
        self.assertNotIn("إفادة حسن السيرة", active)
        self.assertTrue(m.DocumentType.objects.filter(name="إفادة حسن السيرة", is_active=False).exists())

    def test_old_rank_date_does_not_hide_recent_promotion(self):
        """Promoted to assistant professor in 2023 but the file still has an old rank date."""
        lect = m.AcademicRank.objects.get(name="محاضر")
        asst = m.AcademicRank.objects.get(name="أستاذ مساعد")
        mem = m.Member.objects.create(full_name="س", department=self.dep, highest_qualification="phd",
                                      current_rank=asst, rank_date=date(2019, 10, 19))
        m.Promotion.objects.create(member=mem, from_rank=lect, to_rank=asst, stage="approved",
                                   effective_date=date(2023, 5, 1))
        self.assertEqual(mem.expected_promotion_date(), date(2027, 5, 1))

    def test_research_step_choices(self):
        r = self.client.get(f"/members/{m.Member.objects.create(full_name='ب', department=self.dep).pk}/research/new/")
        for label in ["من محاضر مساعد إلى محاضر", "من محاضر إلى أستاذ مساعد",
                      "من أستاذ مساعد إلى أستاذ مشارك", "من أستاذ مشارك إلى أستاذ"]:
            self.assertContains(r, label)
        self.assertNotContains(r, "من معيد إلى محاضر مساعد")

    def test_action_types(self):
        labels = dict(m.Action.TYPE_CHOICES)
        self.assertEqual(labels["termination"], "تقاعد")
        self.assertEqual(labels["transfer"], "نقل")
        self.assertNotIn("إنهاء خدمة", labels.values())


class GeneralDepartmentMigrationTests(TestCase):
    def test_general_department_kept_inactive_when_used(self):
        import importlib
        from django.apps import apps as global_apps
        mig = importlib.import_module("core.migrations.0006_drop_general_department")
        dep = m.Department.objects.create(name="القسم العام")
        member = m.Member.objects.create(full_name="عضو تجريبي", department=dep)
        mig.forward(global_apps, None)
        dep.refresh_from_db()
        self.assertFalse(dep.is_active)
        member.refresh_from_db()
        self.assertEqual(member.department_id, dep.pk)
        form = __import__("core.forms", fromlist=["MemberForm"]).MemberForm(instance=member)
        self.assertIn(dep, form.fields["department"].queryset)
        other = __import__("core.forms", fromlist=["MemberForm"]).MemberForm()
        self.assertNotIn(dep, other.fields["department"].queryset)


class NoTeachingAssistantsTests(TestCase):
    def test_rank_removed_and_legacy_records_flagged(self):
        self.assertFalse(m.AcademicRank.objects.filter(name="معيد").exists())
        self.assertFalse(m.PromotionRule.objects.filter(from_rank__name="معيد").exists())
        u = m.User.objects.create_user("mgr", password="x12345678", role="manager")
        dep = m.Department.objects.first()
        old = m.Member.objects.create(full_name="سجل قديم", department=dep, member_type="assistant")
        self.client.force_login(u)
        r = self.client.get("/")
        self.assertContains(r, "سجل قديم")
        self.assertNotContains(self.client.get("/members/"), "المعيدون")
        old.refresh_from_db()
        self.assertEqual(old.member_type, "assistant")


class ContractFileTests(TestCase):
    def test_contract_form_accepts_file_and_document_form_hides_empty_contract(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        u = m.User.objects.create_user("mgr2", password="x12345678", role="manager")
        self.client.force_login(u)
        mem = m.Member.objects.create(full_name="عضو", department=m.Department.objects.first())
        r = self.client.get(f"/members/{mem.pk}/documents/new/")
        self.assertNotContains(r, 'name="contract"')
        self.assertContains(r, "تاريخ الاستحقاق")
        self.assertContains(r, "الجهة المانحة")
        self.assertNotContains(r, 'name="promotion"')
        self.assertNotContains(r, 'name="action"')
        f = SimpleUploadedFile("c.pdf", b"%PDF-1.4 test", content_type="application/pdf")
        r = self.client.post(f"/members/{mem.pk}/contract/new/", {
            "contract_type": m.Contract._meta.get_field("contract_type").choices[0][0],
            "start_date": "2025-01-01", "end_date": "2025-12-31",
            "status": "active", "file": f})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        c = m.Contract.objects.get(member=mem)
        self.assertEqual(c.documents.count(), 1)
        self.assertEqual(c.documents.first().versions.count(), 1)


@override_settings(MEDIA_ROOT=TMP / "archive", ARCHIVE_DIR=TMP / "archive", DATA_DIR=TMP)
class SyncTests(TestCase):
    def test_records_from_another_pc_are_merged(self):
        import json, shutil, uuid as _uuid
        from core import sync
        share = TMP / "share"
        shutil.rmtree(share, ignore_errors=True)
        share.mkdir(parents=True)
        cfg = sync.load_config()
        cfg["folder"] = str(share)
        sync.save_config(cfg)
        dep = m.Department.objects.first()
        mine = m.Member.objects.create(full_name="عضو هنا", department=dep)
        # what another PC would write: one member with the same code, different person
        snap = sync.build_snapshot(cfg)
        row = dict(snap["tables"]["member"][0])
        row["key"] = str(_uuid.uuid4())
        row["fields"] = dict(row["fields"], full_name="عضو من جهاز آخر")
        snap["tables"] = {"member": [row]}
        snap["pc_id"], snap["pc_name"] = "other", "جهاز 2"
        (share / sync.SUBDIR).mkdir()
        (share / sync.SUBDIR / "data-other.json").write_text(json.dumps(snap), encoding="utf-8")
        result = sync.sync_now()
        self.assertEqual(result["created"], 1)
        other = m.Member.objects.get(full_name="عضو من جهاز آخر")
        self.assertNotEqual(other.internal_code, mine.internal_code)
        self.assertTrue((share / sync.SUBDIR / f"data-{cfg['pc_id']}.json").exists())
        # running again changes nothing
        self.assertEqual(sync.sync_now()["created"], 0)


@override_settings(DATA_DIR=TMP)
class AutoSyncTests(TestCase):
    def test_missing_folder_is_noted_not_raised(self):
        from core import sync
        cfg = sync.load_config()
        cfg["folder"] = str(TMP / "no-such-shared-pc")
        sync.save_config(cfg)
        sync.auto_sync_once()
        self.assertIn("غير موجود", sync.load_config()["auto_error"])
        r = self.client.get("/sync/")
        self.assertContains(r, "ستُعاد المحاولة")


@override_settings(DATA_DIR=TMP, MEDIA_ROOT=TMP / "archive", ARCHIVE_DIR=TMP / "archive")
class AdminPcTests(TestCase):
    def setUp(self):
        import shutil
        from core import sync
        self.sync = sync
        self.share = TMP / "share-admin"
        shutil.rmtree(self.share, ignore_errors=True)
        self.share.mkdir(parents=True)
        cfg = sync.load_config()
        cfg.update(folder=str(self.share), admin_pc_id="", admin_pc_name="")
        sync.save_config(cfg)
        self.mem = m.Member.objects.create(full_name="عضو", department=m.Department.objects.first())

    def test_archive_on_other_pc_becomes_request_until_approved(self):
        self.client.post(f"/members/{self.mem.pk}/archive/")
        self.mem.refresh_from_db()
        self.assertFalse(self.mem.is_archived)
        req = m.ChangeRequest.objects.get()
        self.assertEqual(req.status, "pending")
        self.assertEqual(self.client.get("/settings/core/department/1/delete/").status_code, 403)
        # this PC becomes the administrative one and approves
        self.sync.claim_admin()
        self.client.post("/approvals/", {"pk": req.pk, "approve": "1"})
        self.mem.refresh_from_db()
        self.assertTrue(self.mem.is_archived)
        self.assertEqual(m.ChangeRequest.objects.get().status, "approved")

    def test_admin_role_cannot_be_taken_while_held(self):
        import json
        (self.share / self.sync.SUBDIR).mkdir(parents=True, exist_ok=True)
        (self.share / self.sync.SUBDIR / self.sync.ADMIN_FILE).write_text(
            json.dumps({"pc_id": "other", "pc_name": "جهاز المدير"}), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.sync.claim_admin()

    def test_restore_edit_from_other_pc(self):
        self.sync.claim_admin()
        self.sync._state.source = "جهاز 2"
        try:
            self.mem.phone = "0911111111"
            self.mem.save()
        finally:
            self.sync._state.source = None
        entry = m.AuditLog.objects.filter(username="مزامنة من جهاز 2", operation="update").get()
        self.assertContains(self.client.get("/approvals/"), "0911111111")
        self.client.post(f"/approvals/restore/{entry.pk}/")
        self.mem.refresh_from_db()
        self.assertEqual(self.mem.phone, "")


@override_settings(DATA_DIR=TMP, MEDIA_ROOT=TMP / "archive", ARCHIVE_DIR=TMP / "archive")
class AdminGapTests(TestCase):
    def setUp(self):
        import shutil
        from core import sync
        self.sync = sync
        self.share = TMP / "share-gap"
        shutil.rmtree(self.share, ignore_errors=True)
        (self.share / sync.SUBDIR).mkdir(parents=True)

    def _cfg(self, **kw):
        cfg = self.sync.load_config()
        cfg.update(kw)
        self.sync.save_config(cfg)
        return cfg

    def test_cannot_claim_without_reachable_folder(self):
        self._cfg(folder="", admin_pc_id="", ever_shared=False)
        with self.assertRaises(ValueError):
            self.sync.claim_admin()
        self._cfg(folder=str(TMP / "unplugged"))
        with self.assertRaises(ValueError):
            self.sync.claim_admin()

    def test_pc_that_shared_before_is_not_admin_without_folder(self):
        self._cfg(folder="", admin_pc_id="", ever_shared=True)
        self.assertFalse(self.sync.is_admin_pc())

    def test_archiving_from_a_non_admin_pc_is_refused_on_import(self):
        import json
        self._cfg(folder=str(self.share), admin_pc_id="", ever_shared=True)
        (self.share / self.sync.SUBDIR / self.sync.ADMIN_FILE).write_text(
            json.dumps({"pc_id": "admin-pc", "pc_name": "المدير"}), encoding="utf-8")
        mem = m.Member.objects.create(full_name="عضو", department=m.Department.objects.first())
        snap = self.sync.build_snapshot(self.sync.load_config())
        row = snap["tables"]["member"][0]
        row["fields"]["is_archived"] = True
        row["updated_at"] = "2099-01-01T00:00:00+00:00"
        snap.update(pc_id="other-pc", pc_name="جهاز 3", tables={"member": [row]}, deletions=[])
        rep = self.sync.Report()
        self.sync._import_snapshot(snap, str(self.share), rep)
        mem.refresh_from_db()
        self.assertFalse(mem.is_archived)
        # the same change written by the administrative PC is accepted
        snap["pc_id"] = "admin-pc"
        self.sync._import_snapshot(snap, str(self.share), rep)
        mem.refresh_from_db()
        self.assertTrue(mem.is_archived)


class HelpPageTests(TestCase):
    def test_help_page(self):
        r = self.client.get("/help/")
        self.assertContains(r, "الإعداد لأول مرة")
        self.assertContains(r, "الجهاز الإداري")
