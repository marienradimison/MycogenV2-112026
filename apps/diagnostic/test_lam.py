"""Test LAM : saisie, contrôle invalide, validation, fiche échantillon, documents, export."""
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AnalysisCode, Sample

from .models import LAMTest


class LAMTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("init_mycogen", verbosity=0)
        cls.admin = User.objects.create_superuser("adm-lam", "lam@example.org", "x")
        cls.sample = Sample.objects.create(requested_analyses=["LAM"])

    def setUp(self):
        self.client.force_login(self.admin)

    def post(self, **kw):
        data = {"sample": self.sample.pk, "test_date": "2026-12-10", "control": "VALID", "result": "POS",
                "report_date": "2026-12-10", "performed_by": self.admin.pk, "comment": ""}
        data.update(kw)
        return self.client.post(reverse("diagnostic:lam_create"), data)

    def test_code_and_form(self):
        code = AnalysisCode.objects.get(code="LAM")
        self.assertEqual((code.kind, code.requestable), ("LAM", True))
        page = self.client.get(reverse("diagnostic:lam_create")).content.decode()
        for text in ("Date d&#x27;analyse", "Lecture 20 minutes après le dépôt", "Contrôle", "Valide", "Invalide",
                     "Négatif", "Positif", "Date de rendu", "Réalisé par", "Commentaire"):
            self.assertIn(text, page)
        self.assertContains(self.client.get(reverse("diagnostic:lam_list")), "Test LAM")

    def test_save_and_invalid_control(self):
        self.assertEqual(self.post().status_code, 302)
        lam = LAMTest.objects.get()
        self.assertEqual((lam.control, lam.result, lam.performed_by), ("VALID", "POS", self.admin))
        r = self.post(control="INVALID", result="POS")                      # contrôle invalide : refusé si positif
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Contrôle invalide")
        self.assertEqual(self.post(control="INVALID", result="INV").status_code, 302)
        self.assertEqual(LAMTest.objects.filter(control="INVALID", result="INV").count(), 1)

    def test_validation_sample_and_documents(self):
        self.post(result="NEG")
        lam = LAMTest.objects.get()
        rows = self.client.get(reverse("core:validation") + "?analyse=lam").context["rows"]
        self.assertEqual([r["obj"] for r in rows], [lam])
        self.assertEqual(rows[0]["summary"], "LAM : Négatif · contrôle valide")
        detail = self.client.get(self.sample.get_absolute_url()).content.decode()
        self.assertIn("Test LAM", detail)
        sheet = self.client.get(reverse("core:bench_sheet", args=[self.sample.pk])).content.decode()
        self.assertIn("4B. TEST LAM", sheet)
        self.assertIn('<b class="res-neg">Négatif</b>', sheet)
        lam.validate(self.admin)
        report = self.client.get(reverse("core:sample_report", args=[self.sample.pk])).content.decode()
        self.assertIn("TEST LAM", report.upper())
        csv = self.client.get(reverse("core:sample_list") + f"?q={self.sample.code}&export=csv").content.decode("utf-8-sig")
        head, line = csv.splitlines()[:2]
        row = dict(zip(head.split(";"), line.split(";")))
        self.assertEqual((row["LAM"], row["Contrôle LAM"]), ("NEGATIF", "VALIDE"))

    def test_roles(self):
        tl = User.objects.create_user("tl-lam", password="x")
        tl.groups.add(Group.objects.get(role_code__code="TL"))
        self.assertTrue(tl.has_perm("diagnostic.add_lamtest"))
        al = User.objects.create_user("al-lam", password="x")
        al.groups.add(Group.objects.get(role_code__code="AL"))
        self.assertFalse(al.has_perm("diagnostic.view_lamtest"))
