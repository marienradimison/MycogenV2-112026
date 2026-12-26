"""N° d'échantillon « année-numéro » (2026-0001) et données classées par année."""
import importlib

from django.apps import apps as global_apps
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.biobank.models import BiobankItem, StorageBox, StorageUnit
from apps.core.models import Patient, Sample, legacy_code
from apps.core import tests as core_tests
from apps.diagnostic.models import Microscopy


class SampleCodeYearTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("adm-an", "an@example.org", "x")

    def setUp(self):
        self.client.force_login(self.admin)

    def test_normalize_and_find(self):
        self.assertEqual(Sample.normalize_code("26-0246"), "2026-0246")
        self.assertEqual(Sample.normalize_code(" 2026.246 "), "2026-0246")
        self.assertEqual(Sample.normalize_code("2027-10000"), "2027-10000")
        self.assertIsNone(Sample.normalize_code("PT26-00042"))
        self.assertEqual(legacy_code("26-0246-2"), "2026-0246-2")
        self.assertEqual(legacy_code("SCH-2026-01"), "SCH-2026-01")
        s = Sample.objects.create(code="2026-0246")
        self.assertEqual((Sample.find("26-0246"), Sample.find("2026-0246"), Sample.find("x")), (s, s, None))
        self.assertEqual(s.year, 2026)

    def test_register_accepts_short_code(self):
        r = self.client.post(reverse("core:register"), core_tests.SmokeTests.wizard_data(self, code="26-9701"))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Sample.objects.filter(code="2026-9701").exists())
        r = self.client.post(reverse("core:register"), core_tests.SmokeTests.wizard_data(self, code="9701"))
        self.assertContains(r, "ex. 2026-0001")

    def test_migration_renames_samples_and_aliquots(self):
        mig = importlib.import_module("apps.core.migrations.0034_sample_code_annee")
        s = Sample.objects.create(code="2026-0246", patient=Patient.objects.create(last_name="X", sex="M"))
        other = Sample.objects.create(code="2026-0300")
        box = StorageBox.objects.create(unit=StorageUnit.objects.create(name="U1", type="-80"), item_type="ISOLATE")
        a = BiobankItem.objects.create(item_type="ISOLATE", sample=s, box=box, position="a01")
        b = BiobankItem.objects.create(item_type="ISOLATE", sample=s, box=box, position="a02")
        Sample.objects.filter(pk=s.pk).update(code="26-0246")       # données d'avant la migration
        BiobankItem.objects.filter(pk=a.pk).update(code="26-0246")
        BiobankItem.objects.filter(pk=b.pk).update(code="26-0246-2")
        mig.forward(global_apps, None)
        a.refresh_from_db(), b.refresh_from_db(), s.refresh_from_db(), other.refresh_from_db()
        self.assertEqual((s.code, a.code, b.code, other.code), ("2026-0246", "2026-0246", "2026-0246-2", "2026-0300"))
        mig.backward(global_apps, None)
        b.refresh_from_db(), s.refresh_from_db()
        self.assertEqual((s.code, b.code), ("26-0246", "26-0246-2"))

    def test_year_filter_lists_exports_validation_dashboard(self):
        old, new = Sample.objects.create(code="2025-0007"), Sample.objects.create(code="2026-0008")
        Microscopy.objects.create(sample=old, method="ZN", grade="NEG")
        Microscopy.objects.create(sample=new, method="ZN", grade="1+")
        url = reverse("core:sample_list")
        page = self.client.get(url + "?annee=2026")
        self.assertEqual([o.code for o in page.context["object_list"]], ["2026-0008"])
        self.assertContains(page, '<option value="2025"')
        self.assertContains(page, "Année : toutes")
        csv = self.client.get(url + "?annee=2025&export=csv")
        self.assertIn('_2025.csv"', csv["Content-Disposition"])
        body = csv.content.decode("utf-8-sig")
        self.assertIn("2025-0007", body)
        self.assertNotIn("2026-0008", body)
        micro = self.client.get(reverse("diagnostic:microscopy_list") + "?annee=2025").context["object_list"]
        self.assertEqual([m.sample.code for m in micro], ["2025-0007"])
        rows = self.client.get(reverse("core:validation") + "?annee=2026").context["rows"]
        self.assertEqual([r["obj"].sample.code for r in rows], ["2026-0008"])
        exp = self.client.get(reverse("core:validation") + "?annee=2026&export=csv")
        self.assertIn("global_2026", exp["Content-Disposition"])
        dash = self.client.get(reverse("core:dashboard") + "?annee=2025")
        self.assertEqual((dash.context["year"], dash.context["stats"]["micro_year"], dash.context["stats"]["micro_pos"]),
                         (2025, 1, 0))
        self.assertContains(dash, "Microscopies BAAR+ (2025)")
        # listes sans lien avec un échantillon : pas de filtre Année
        self.assertNotContains(self.client.get(reverse("core:facility_list")), 'name="annee"')
