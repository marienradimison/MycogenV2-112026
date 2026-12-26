"""Retours du 30/11/2026 : validation, documents qualité, run ELISA (saisie IU/mL), culture MGIT (sortie)."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Patient, Sample
from apps.quality.models import QualityDocument

from .models import Culture, Microscopy, QFTRun, Quantiferon

STANDARDS = {"s1_od1": D("1.005"), "s1_od2": D("1.005"), "s2_od1": D("0.290"), "s2_od2": D("0.284"),
             "s3_od1": D("0.079"), "s3_od2": D("0.079"), "s4_od1": D("0.007"), "s4_od2": D("0.007")}


class FeedbackNov30Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("adm", "a@example.org", "x", first_name="Marien")
        cls.sample = Sample.objects.create(code="2026-8001", patient=Patient.objects.create(last_name="TEST", sex="M"))

    def setUp(self):
        self.client.force_login(self.admin)

    def test_validation_button_on_top_and_rendered_date_filter(self):
        old = Microscopy.objects.create(sample=self.sample, grade="NEG", test_date="2026-01-10")
        new = Microscopy.objects.create(sample=self.sample, grade="1+", test_date="2026-11-01")
        html = self.client.get(reverse("core:validation")).content.decode()
        self.assertLess(html.index("Valider la sélection"), html.index('id="validation-form"'))   # en haut
        self.assertIn('form="validation-form"', html)
        page = self.client.get(reverse("core:validation"), {"du": "2026-10-01", "au": "2026-11-30"}).content.decode()
        self.assertIn(f'value="microscopy:{new.pk}"', page)
        self.assertNotIn(f'value="microscopy:{old.pk}"', page)
        # résultat validé : filtré sur sa date de validation (date de rendu)
        old.validate(self.admin)
        rows = self.client.get(reverse("core:validation"), {"statut": "tous", "du": timezone.localdate().isoformat()}).context["rows"]
        self.assertIn(old, [r["obj"] for r in rows])

    def test_quality_document_validated_status(self):
        doc = QualityDocument.objects.create(reference="MYC-SOP-9", title="SOP", status="VALID")
        self.assertEqual(doc.get_status_display(), "Validé")
        page = self.client.get(reverse("quality:document_update", args=[doc.pk])).content.decode()
        self.assertIn('value="VALID"', page)
        self.assertContains(self.client.get(doc.get_absolute_url()), "Approuver et signer")

    def test_elisa_run_wording_and_manual_iu_entry(self):
        run = QFTRun.objects.create(run_id="ELISA-1", operator=self.admin, kit_lot="L1", **STANDARDS)
        self.assertEqual(str(run), "Run ELISA ELISA-1")
        self.assertContains(self.client.get(reverse("diagnostic:qftrun_list")), "Runs ELISA")
        r = self.client.post(reverse("diagnostic:qftrun_add_results", args=[run.pk]), {
            "mode": "iu", "sample": ["2026-8001"], "v_nil": ["0,10"], "v_tb1": ["0.95"], "v_tb2": ["0.20"],
            "v_mitogen": [">10"]}, follow=True)
        self.assertContains(r, "1 résultat(s) ajouté(s)")
        q = Quantiferon.objects.get(run=run)
        self.assertEqual((q.nil, q.tb1, q.od_nil), (D("0.10"), D("0.95"), ""))
        self.assertEqual(q.interpretation, "POS")
        self.assertContains(self.client.get(run.get_absolute_url()), "0,85")       # TB1-Nil calculé

    def test_mgit_form_and_exit(self):
        today = timezone.localdate()
        form = self.client.get(reverse("diagnostic:culture_create") + "?medium=MGIT").content.decode()
        for text in ("1 — Culture", "2 — Résultat", "3 — Identification", "4 — Rendu", "Date de sortie",
                     "Durée d&#x27;incubation (j)", "Date de positivité", "Délai de positivité (j)", "Date d&#x27;identification",
                     'value="Test SD (MPT64)"', "Date de rendu", "Réalisé par", "Unités de croissance (GU)"):
            self.assertIn(text, form)
        for absent in ("field-lj_grade", "field-colony_count", "field-lj_lot", "field-zn_confirmation"):   # MGIT : ni lot ni cotation LJ
            self.assertNotIn(absent, form)
        r = self.client.post(reverse("diagnostic:culture_create"), {
            "sample": self.sample.pk, "medium": "MGIT", "decontamination": "NALC",
            "inoculated_on": (today - timedelta(days=12)).isoformat(), "growth_on": (today - timedelta(days=5)).isoformat(),
            "result": "POSITIVE", "result_date": today.isoformat(), "lj_grade": "2+", "colony_count": "40",
            "growth_units": "1200"})
        self.assertContains(r, "inférieure ou égale à 999")   # GU : 0 à 999
        r = self.client.post(reverse("diagnostic:culture_create"), {
            "sample": self.sample.pk, "medium": "MGIT", "decontamination": "NALC",
            "inoculated_on": (today - timedelta(days=12)).isoformat(), "growth_on": (today - timedelta(days=5)).isoformat(),
            "result": "POSITIVE", "result_date": today.isoformat(), "lj_grade": "2+", "colony_count": "40",
            "growth_units": "135"})
        self.assertEqual(r.status_code, 302)
        c = Culture.objects.get(medium="MGIT", result="POSITIVE")
        self.assertEqual((c.ttp_days, c.incubation_days, c.lj_grade, c.colony_count, c.growth_units),
                         (D(7), 12, "", None, 135))
        page = self.client.get(c.get_absolute_url()).content.decode()
        self.assertIn("Date de sortie culture", page)
        self.assertIn("Unités de croissance (GU)", page)
        lj = self.client.get(reverse("diagnostic:culture_create") + "?medium=LJ").content.decode()
        self.assertNotIn("field-growth_units", lj)   # GU : automate MGIT seulement
        self.assertNotIn("Cotation LJ", page)
        # sortie culture : positive (pousse), négative à 42 j, refus d'une négative trop précoce
        pos = Culture.objects.create(sample=self.sample, medium="MGIT", inoculated_on=today - timedelta(days=10))
        neg = Culture.objects.create(sample=self.sample, medium="MGIT", inoculated_on=today - timedelta(days=43))
        early = Culture.objects.create(sample=self.sample, medium="MGIT", inoculated_on=today - timedelta(days=20))
        page = self.client.get(reverse("diagnostic:mgit_exit")).content.decode()
        self.assertIn("Sortie culture", page)
        self.assertIn("≥42 jours", page)
        r = self.client.post(reverse("diagnostic:mgit_exit"), {
            "date": today.isoformat(), "cultures": [pos.pk, neg.pk, early.pk],
            f"result_{pos.pk}": "POSITIVE", f"growth_{pos.pk}": (today - timedelta(days=3)).isoformat(),
            f"result_{neg.pk}": "NEGATIVE", f"result_{early.pk}": "NEGATIVE"}, follow=True)
        self.assertContains(r, "2 culture(s) MGIT sortie(s)")
        self.assertContains(r, "négative avant 42 jours")
        pos.refresh_from_db(); neg.refresh_from_db(); early.refresh_from_db()
        self.assertEqual((pos.result, pos.ttp_days, pos.incubation_days), ("POSITIVE", D(7), 10))
        self.assertEqual((neg.result, neg.incubation_days), ("NEGATIVE", 43))
        self.assertEqual(early.result, "PENDING")
        self.assertContains(self.client.get(reverse("diagnostic:culture_list") + "?medium=MGIT"), "Sortie culture")


class ElisaRunFormTests(TestCase):
    """Nouveau run ELISA en une page (modèle « Fiche résultat QuantiFERON®-TB Gold Plus »)."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("adm", "a@example.org", "x", first_name="Marien")
        p = Patient.objects.create(last_name="RANAIVOSON", first_name="Francois", sex="M", code="P-TASA-008")
        cls.sample = Sample.objects.create(code="2026-5483", patient=p, requester="Dr R")

    def setUp(self):
        self.client.force_login(self.admin)

    def data(self, **extra):
        d = {"run_date": "2026-11-04", "operator": self.admin.pk, "kit_lot": "58108959", "action": "print",
             "s1_mean": "1,005", "s1_cv": "4,2", "s1_qc": "PASS", "s2_mean": "0,287", "s2_cv": "8,9", "s2_qc": "PASS",
             "s3_mean": "0,079", "s3_qc": "PASS", "s4_mean": "0,007", "s4_qc": "PASS",
             "sample": ["2026-5483"], "od_nil": ["0,031"], "od_tb1": ["0.248"], "od_tb2": ["0.178"], "od_mitogen": ["OVER"]}
        d.update(extra)
        return d

    def test_page_and_sample_lookup(self):
        page = self.client.get(reverse("diagnostic:qftrun_new")).content.decode()
        for text in ("Informations sur le test", "Standards", "Patients", "Saisir la pente et l'interception manuellement",
                     "Générer / Imprimer la fiche", "Charger l'exemple", "Nouvelle saisie", "Ajouter un patient"):
            self.assertIn(text, page)
        self.assertIn(reverse("diagnostic:qftrun_new"), self.client.get(reverse("diagnostic:qftrun_list")).content.decode())
        info = self.client.get(reverse("diagnostic:qft_sample_info"), {"code": "2026-5483"}).json()
        self.assertEqual((info["patient"], info["requester"]), ("RANAIVOSON Francois", "Dr R"))
        self.assertFalse(self.client.get(reverse("diagnostic:qft_sample_info"), {"code": "00-0000"}).json()["found"])

    def test_generate_run_from_means(self):
        r = self.client.post(reverse("diagnostic:qftrun_new"), self.data())
        run = QFTRun.objects.get()
        self.assertRedirects(r, reverse("diagnostic:qftrun_sheets", args=[run.pk]), fetch_redirect_response=False)
        self.assertEqual(run.run_id, "QFT-2026-11-04")
        self.assertTrue(run.curve.valid)
        self.assertAlmostEqual(run.curve.slope, 0.9173, places=3)
        q = run.results.get()
        self.assertEqual((q.nil, q.tb1, q.tb2, q.interpretation), (D("0.09"), D("0.86"), D("0.60"), "POS"))
        sheet = self.client.get(reverse("diagnostic:qftrun_sheets", args=[run.pk])).content.decode()
        for text in ("Test ELISA valide", "4,2", "Non applicable", "Réussi", "POSITIF"):
            self.assertIn(text, sheet)

    def test_manual_curve_errors_and_qc_failure(self):
        r = self.client.post(reverse("diagnostic:qftrun_new"), self.data(sample=["99-9999"]))
        self.assertContains(r, "introuvable")
        self.assertContains(r, 'value="1,005"')                      # saisie conservée
        self.assertFalse(QFTRun.objects.exists())
        r = self.client.post(reverse("diagnostic:qftrun_new"), self.data(
            s1_mean="", s2_mean="", s3_mean="", manual_curve="on", slope="0,9173", intercept="-1,2601", s2_qc="FAIL",
            action="save"))
        run = QFTRun.objects.get()
        self.assertRedirects(r, run.get_absolute_url(), fetch_redirect_response=False)
        self.assertFalse(run.curve.valid)                             # un standard en échec
        self.assertEqual(run.results.get().tb1, D("0.86"))            # courbe saisie manuellement

    def test_kit_expiry_kept_off_the_sheet(self):
        self.client.post(reverse("diagnostic:qftrun_new"), self.data(kit_expiry="2026-10-31"), follow=True)
        run = QFTRun.objects.get()
        self.assertTrue(run.kit_expired)                                   # périmé à la date du test (04/11)
        self.assertContains(self.client.get(run.get_absolute_url()), "périmé à la date du test")
        sheet = self.client.get(reverse("diagnostic:qftrun_sheets", args=[run.pk])).content.decode()
        self.assertNotIn("31/10/2026", sheet)
        self.assertNotIn("expiration", sheet.lower())
        self.assertIn("RANAIVOSON FRANCOIS | 2026-5483 | P-TASA-008", sheet)
        self.assertIn("Logo_ipm.png", sheet)                                 # IPM à gauche
        self.assertNotIn("MycobacteriaUnit.png", sheet)   # logo de l'unité désactivé (validation hiérarchique)
