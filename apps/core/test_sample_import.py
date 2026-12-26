"""Import d'échantillons (et de résultats) depuis un fichier Excel / CSV au format de l'export."""
import io
from datetime import date
from decimal import Decimal as D

import openpyxl
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Facility, Patient, Sample
from apps.core.sample_export import SAMPLE_HEADERS, columns


def workbook(rows, results=True):
    heads = SAMPLE_HEADERS + ([h for _, hs, *_ in columns() for h in hs] if results else [])
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(heads)
    for r in rows:
        ws.append([r.get(h, "NA") for h in heads])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.name = "echantillons-res.xlsx" if results else "echantillons.xlsx"
    return buf


class SampleImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("init_mycogen", verbosity=0)
        cls.admin = User.objects.create_superuser("adm", "a@example.org", "x", first_name="Marien")
        cls.cdt = Facility.objects.create(code="CDT-TEST", name="CDT de test", region="Analamanga")

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse("core:sample_import")

    def base(self, **kw):
        row = {"N° échantillon": "2026-9001", "Identifiant externe": "EXT-1", "Nom et Prénom": "RAKOTO Jean",
               "Date de naissance": "02/03/1985", "Sexe": "Masculin", "Adresse": "Antanety",
               "Provenance / CDT": "CDT-TEST — CDT de test", "Prescripteur": "Dr R", "Hôte": "Humain",
               "Type de prélèvement": "Crachat", "Forme": "Pulmonaire", "Volume (mL)": "2,5",
               "Date de réception": "10/12/2026", "Conforme": "Oui", "Statut VIH": "Négatif",
               "Analyses déjà faites": "FLUO-AUR du 05/12/2026 : Rare (5 BAAR) — POS"}
        row.update(kw)
        return row

    def test_samples_only_then_update(self):
        self.assertIn(self.url, self.client.get(reverse("core:sample_list")).content.decode())
        f = workbook([self.base(), self.base(**{"N° échantillon": "2026-9002", "Type de prélèvement": "NA"}),
                      self.base(**{"N° échantillon": "9002"})], results=False)
        r = self.client.post(self.url, {"file": f, "action": "preview"})
        self.assertContains(r, "1 à ajouter")
        self.assertContains(r, "type de prélèvement manquant")
        self.assertContains(r, "n° d&#x27;échantillon « 9002 » invalide")
        self.assertFalse(Sample.objects.filter(code="2026-9001").exists())
        self.assertRedirects(self.client.post(self.url, {"action": "confirm"}), reverse("core:sample_list"))
        s = Sample.objects.get(code="2026-9001")
        self.assertEqual((s.patient.last_name, s.patient.first_name, s.patient.code, s.patient.sex),
                         ("RAKOTO", "Jean", "EXT-1", "M"))
        self.assertEqual((s.facility, s.sample_type, s.tb_site, s.volume_ml, timezone.localtime(s.received_at).date()),
                         (self.cdt, "SPUTUM", "PULM", D("2.5"), date(2026, 12, 10)))
        self.assertEqual(s.prior_analyses["FLUO-AUR"], {"date": "2026-12-05", "grade": "SCANTY", "afb_count": 5,
                                                        "result": "POS"})
        # même fichier : inchangé ; puis mise à jour d'une colonne, les « NA » ne modifient rien
        f = workbook([self.base()], results=False)
        self.assertContains(self.client.post(self.url, {"file": f, "action": "preview"}), "1 inchangé(s)")
        f = workbook([{"N° échantillon": "2026-9001", "Aspect": "Muqueux"}], results=False)
        self.assertContains(self.client.post(self.url, {"file": f, "action": "preview"}), "1 à mettre à jour")
        self.client.post(self.url, {"action": "confirm"})
        s.refresh_from_db()
        self.assertEqual((s.aspect, s.sample_type, s.patient.address), ("Muqueux", "SPUTUM", "Antanety"))
        # nouvel échantillon du même patient (même identifiant et même nom)
        self.client.post(self.url, {"file": workbook([self.base(**{"N° échantillon": "2026-9003"})], results=False),
                                    "action": "preview"})
        self.client.post(self.url, {"action": "confirm"})
        self.assertEqual(Sample.objects.get(code="2026-9003").patient, s.patient)
        self.assertEqual(Patient.objects.filter(code="EXT-1").count(), 1)

    def test_results_imported_as_draft_and_round_trip(self):
        from apps.diagnostic.models import Culture, GeneXpertTest, Microscopy, Quantiferon
        row = self.base(**{"Date GNX-RIF": "11/12/2026", "GNX-RIF": "BAS", "Resistance RIF": "NON DETECTEE",
                           "Date FLUO-AUR": "11/12/2026", "FLUO-AUR": "POSITIF", "Quant-FLUO-AUR": "200",
                           "Date Cult-MGIT": "11/12/2026", "Cult-MGIT": "POSITIF", "GU Cult-MGIT": "140",
                           "Date sortie Cult-MGIT": "20/12/2026", "Identification MGIT": "CMTB",
                           "Date QFT": "12/12/2026", "QFT": "POSITIF", "QFT-Nil": "0,09", "QFT-TB1": "0,86",
                           "QFT-TB2": "0,6", "QFT-Mitogène": "10", "Date WGS": "15/12/2026", "Lignée": "L4"})
        bad = self.base(**{"N° échantillon": "2026-9004", "Date ZN": "11/12/2026", "ZN": "POSITIF",
                           "Quant-ZN": "beaucoup"})
        r = self.client.post(self.url, {"file": workbook([row, bad]), "action": "preview"})
        self.assertContains(r, "4 résultat(s) à enregistrer")
        self.assertContains(r, "WGS : non importé")
        self.assertContains(r, "quantification « BEAUCOUP » non reconnue")
        self.client.post(self.url, {"action": "confirm"})
        s = Sample.objects.get(code="2026-9001")
        gx = GeneXpertTest.objects.get(sample=s)
        self.assertEqual((gx.assay, gx.mtb_result, gx.rif_result, gx.result_status), ("ULTRA", "LOW", "NOT_DETECTED", "DRAFT"))
        self.assertEqual(Microscopy.objects.get(sample=s).grade, "2+")
        c = Culture.objects.get(sample=s)
        self.assertEqual((c.medium, c.result, c.growth_units, c.identification, c.ttp_days), ("MGIT", "POSITIVE", 140, "MTBC", 9))
        self.assertEqual(Quantiferon.objects.get(sample=s).interpretation, "POS")
        self.assertEqual(sorted(s.requested_analyses), sorted(["GNX-RIF", "FLUO-AUR", "Cult-MGIT", "QFT"]))
        self.assertFalse(Sample.objects.filter(code="2026-9004").exists())
        # résultat validé : jamais modifié
        GeneXpertTest.objects.filter(pk=gx.pk).update(result_status="VALIDATED")
        row["GNX-RIF"] = "MOYEN"
        r = self.client.post(self.url, {"file": workbook([row]), "action": "preview"})
        self.assertContains(r, "déjà validé : non modifié")
        # aller-retour : l'export CSV réimporté ne change rien
        csv = self.client.get(reverse("core:sample_list") + "?export=csv").content
        f = io.BytesIO(csv)
        f.name = "echantillons.csv"
        r = self.client.post(self.url, {"file": f, "action": "preview"})
        self.assertContains(r, "0 à ajouter")
        self.assertContains(r, "0 à mettre à jour")
        self.assertContains(r, "Aucun échantillon à ajouter ou à mettre à jour.")
