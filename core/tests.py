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
        self.assertEqual(m.Department.objects.count(), 7)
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
        self.client.post(f"/members/{mem.pk}/promotion/new/", {
            "from_rank": self.rank.pk, "to_rank": to.pk, "stage": "approved",
            "effective_date": "2026-10-01"})
        mem.refresh_from_db()
        self.assertEqual(mem.current_rank, to)
        self.assertEqual(mem.rank_date, date(2026, 10, 1))
        p = mem.promotions.get()
        self.assertEqual(len(p.missing_documents()), 10)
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

    def test_first_run(self):
        m.User.objects.all().delete()
        self.client.logout()
        self.assertRedirects(self.client.get("/login/"), "/setup/")
        self.client.post("/setup/", {"username": "mgr", "first_name": "م", "last_name": "ك",
                                     "password1": "Strong-pass-123", "password2": "Strong-pass-123"})
        self.assertEqual(m.User.objects.get().role, "manager")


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
