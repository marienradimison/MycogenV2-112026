from django.conf import settings
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone

from .floorplan import ZONE_CHOICES


class LimsModel(models.Model):
    """Base de tous les objets du LIMS : traçabilité + URL générique.

    `url_base` = "<namespace>:<prefix>" utilisé par les vues CRUD (core/crud.py).
    """

    url_base = None

    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("modifié le", auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="créé par", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+", editable=False,
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="modifié par", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+", editable=False,
    )

    class Meta:
        abstract = True

    def get_absolute_url(self):
        return reverse(f"{self.url_base}_detail", args=[self.pk])


def sample_code_order(field="code", descending=True):
    """Tri par N° d'échantillon « AAAA-NNNN » : année, puis numéro (longueur puis texte, 2026-9999 avant 2026-10000)."""
    from django.db.models import F
    from django.db.models.functions import Length, Substr
    keys = [Substr(field, 1, 5), Length(field), F(field), F("pk")]
    return [k.desc() if descending else k.asc() for k in keys]


def sample_code_key(code):
    """Clé Python équivalente à sample_code_order (tri de listes déjà chargées)."""
    code = code or ""
    return code[:5], len(code), code


def data_years(qs, field="code"):
    """Années présentes, les plus récentes en premier : d'après le n° d'échantillon (« 2026-… ») si `field` est un
    code, sinon d'après une date."""
    from django.db.models.functions import Substr
    if field.endswith("code"):
        values = qs.annotate(_y=Substr(field, 1, 4)).values_list("_y", flat=True).distinct()
    else:
        values = [d.year for d in qs.dates(field, "year")]
    return sorted({int(v) for v in values if str(v).isdigit()}, reverse=True)


def filter_year(qs, field, year):
    """Données d'une année : échantillons « année-… » (ou résultats de ces échantillons), ou date de l'année."""
    year = str(year or "").strip()
    if not (year.isdigit() and len(year) == 4):
        return qs
    if field.endswith("code"):
        return qs.filter(**{f"{field}__startswith": f"{year}-"})
    return qs.filter(**{f"{field}__year": int(year)})


def legacy_code(code):
    """Ancien format « 26-0246 » (ou aliquot « 26-0246-2 ») → « 2026-0246 » ; autre texte : inchangé.
    Les étiquettes déjà imprimées au format court restent ainsi lisibles (recherche, douchette, automates)."""
    import re
    code = (code or "").strip()
    return re.sub(r"^(\d{2})-(?=\d{4,}(-\d+)?$)", r"20\1-", code)


def next_code(model, field, prefix, width=5, lock=True):
    """Prochain code séquentiel `<prefix><n>` (ex. 26-0042), calculé numériquement (26-9999 → 26-10000)."""
    qs = model.objects.filter(**{f"{field}__startswith": prefix})
    if lock:
        # select_for_update ne verrouille que les lignes existantes : deux saisies simultanées (premier code de
        # l'année, ou code non unique comme celui du patient) obtiendraient le même numéro. Sous PostgreSQL, un
        # verrou consultatif propre à (table, préfixe), libéré au commit, sérialise l'attribution.
        from django.db import connection
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"{model._meta.db_table}:{prefix}"])
        qs = qs.select_for_update()
    numbers = [int(c[len(prefix):]) for c in qs.values_list(field, flat=True) if c[len(prefix):].isdigit()]
    return f"{prefix}{(max(numbers) + 1) if numbers else 1:0{width}d}"


class CodedModel(LimsModel):
    """Objet avec un code unique généré automatiquement."""

    code_prefix = "X"
    code_width = 5
    auto_code = True   # False : le code reste vide s'il n'est pas saisi
    code = models.CharField("code", max_length=30, unique=True, blank=True)

    class Meta:
        abstract = True

    def build_prefix(self):
        return f"{self.code_prefix}{timezone.localdate():%y}-"

    def save(self, *args, **kwargs):
        if not self.code and self.auto_code:
            with transaction.atomic():
                self.code = next_code(type(self), "code", self.build_prefix(), self.code_width)
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# Référentiels
# ---------------------------------------------------------------------------

class Facility(LimsModel):
    url_base = "core:facility"

    TYPES = [
        ("CDT", "Centre de Diagnostic et de Traitement (CDT)"),
        ("CSB", "Centre de Santé de Base"),
        ("CHU", "CHU / Hôpital"),
        ("LAB", "Laboratoire"),
        ("CBC", "Centre de Biologie Clinique"),
        ("RECH", "Site de recherche"),
        ("AUTRE", "Autre"),
    ]
    code = models.CharField("code", max_length=20, unique=True)
    name = models.CharField("nom", max_length=200)
    type = models.CharField("type", max_length=10, choices=TYPES, default="CDT")
    region = models.CharField("région", max_length=100, blank=True)
    district = models.CharField("district", max_length=100, blank=True)
    contact = models.CharField("contact", max_length=200, blank=True)
    active = models.BooleanField("actif", default=True)
    notes = models.CharField("remarques / source", max_length=255, blank=True)

    class Meta:
        verbose_name = "structure de provenance"
        verbose_name_plural = "structures de provenance"
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} — {self.name}"


class Room(LimsModel):
    """Salle de l'unité, placée sur un emplacement (zone) du plan de masse."""

    url_base = "core:room"

    USAGES = [
        ("LAB", "Laboratoire"), ("BSL3", "Laboratoire P3 / confiné"), ("MOL", "Biologie moléculaire"),
        ("RECEP", "Réception des échantillons"), ("STORE", "Stockage / biobanque"), ("OFFICE", "Bureau"),
        ("MEETING", "Salle de réunion"), ("TECH", "Local technique"), ("SANIT", "Sanitaires / vestiaires"),
        ("OTHER", "Autre"),
    ]
    COLORS = {"LAB": "#6eafc4", "BSL3": "#d0574a", "MOL": "#8a6bbf", "RECEP": "#e8a33d", "STORE": "#3f8197",
              "OFFICE": "#7eaa2f", "MEETING": "#c7b04a", "TECH": "#8c9aa1", "SANIT": "#b9c7cc", "OTHER": "#a0a0a0"}

    zone = models.CharField("emplacement sur le plan", max_length=5, unique=True, choices=ZONE_CHOICES,
                            help_text="Repère de la zone sur le plan (N = côté nord, S = côté sud)")
    number = models.CharField("n° de salle", max_length=20, unique=True)
    name = models.CharField("nom", max_length=120, blank=True)
    usage = models.CharField("usage", max_length=7, choices=USAGES, blank=True)
    responsible = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="responsable", on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name="rooms")
    phone_ext = models.CharField("poste téléphonique", max_length=20, blank=True)
    area_m2 = models.DecimalField("surface (m²)", max_digits=6, decimal_places=1, null=True, blank=True)
    access = models.CharField("accès / restrictions", max_length=150, blank=True,
                              help_text="Ex. accès badge, EPI obligatoires")
    active = models.BooleanField("en service", default=True)
    notes = models.TextField("remarques", blank=True)

    class Meta:
        verbose_name = "salle"
        verbose_name_plural = "salles (plan de masse)"
        ordering = ["number"]

    def __str__(self):
        return f"Salle {self.number}" + (f" — {self.name}" if self.name else "")

    @property
    def color(self):
        return self.COLORS.get(self.usage, "#c3ced2")


class AnalysisCode(LimsModel):
    """Bibliothèque des codes d'analyse (GNX-RIF, FLUO-AUR, Cult-LJ…), utilisés dans les tableaux
    et comme liste des analyses demandables à l'enregistrement d'un échantillon."""

    url_base = "core:code"

    KINDS = [
        ("XPERT_ULTRA", "GeneXpert MTB/RIF Ultra"), ("XPERT_XDR", "GeneXpert XDR"),
        ("MICROSCOPY", "Microscopie"), ("CULTURE", "Culture"), ("DST", "Antibiogramme"),
        ("NPOC", "NPOC"), ("LAM", "Test LAM"), ("QFT", "QuantiFERON-TB"), ("WGS", "Séquençage"), ("OTHER", "Autre"),
    ]
    METHODS = [("", "—"), ("FM", "Fluorescence"), ("ZN", "Ziehl-Neelsen"), ("LJ", "LJ"), ("MGIT", "MGIT")]

    CATEGORIES = [("ANALYSIS", "Analyse"), ("RESULT", "Résultat"), ("DRUG", "Antibiotique"),
                  ("SUSCEPT", "Résistance aux antibiotiques"), ("INDIC", "Indicateur (SGQ)"),
                  ("ROLE", "Rôle (permissions)")]
    RESULT_CATEGORIES = ("RESULT", "DRUG", "SUSCEPT")

    category = models.CharField("catégorie", max_length=8, choices=CATEGORIES, default="ANALYSIS")
    code = models.CharField("code", max_length=20, unique=True)
    meaning = models.CharField("signification", max_length=150)
    kind = models.CharField("famille d'analyse", max_length=11, choices=KINDS, blank=True,
                            help_text="Analyses : relie le code aux résultats saisis dans Mycogen")
    group = models.OneToOneField("auth.Group", verbose_name="groupe de permissions", on_delete=models.SET_NULL,
                                 null=True, blank=True, related_name="role_code",
                                 help_text="Rôles : groupe Django portant les permissions du rôle")
    method = models.CharField("méthode / milieu", max_length=4, choices=METHODS, blank=True)
    scope = models.CharField("s'applique à", max_length=120, blank=True,
                             help_text="Codes de résultat : famille d'analyse et méthode / milieu concernées, "
                                       "ex. « Microscopie/Culture — Fluorescence/LJ »")
    order = models.PositiveSmallIntegerField("ordre d'affichage", default=100)
    requestable = models.BooleanField("proposé à l'enregistrement", default=True)
    active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "code d'analyse"
        verbose_name_plural = "bibliothèque de codes"
        ordering = ["order", "code"]

    def __str__(self):
        return f"{self.code} — {self.meaning}"

    @classmethod
    def catalog(cls):
        """{code: AnalysisCode} des codes actifs, dans l'ordre d'affichage (mis en cache par requête)."""
        return {c.code: c for c in cls.objects.filter(active=True, category="ANALYSIS")}

    @classmethod
    def result_catalog(cls):
        """{code: AnalysisCode} des codes de résultat actifs (résultats, antibiotiques, R/S)."""
        return {c.code: c for c in cls.objects.filter(active=True, category__in=cls.RESULT_CATEGORIES)}

    @classmethod
    def for_result(cls, obj, catalog=None):
        """Code correspondant à un résultat saisi (ex. microscopie ZN → « ZN »)."""
        kind, method = result_kind(obj)
        catalog = catalog if catalog is not None else cls.catalog()
        for c in catalog.values():
            if c.kind == kind and (not c.method or c.method == method):
                return c
        return None


def result_kind(obj):
    """(famille, méthode) d'un objet résultat."""
    name = obj._meta.model_name
    if name == "genexperttest":
        return ("XPERT_XDR" if obj.assay == "XDR" else "XPERT_ULTRA"), ""
    if name == "microscopy":
        return "MICROSCOPY", obj.method
    if name == "culture":
        return "CULTURE", obj.medium
    if name == "dst":
        return "DST", obj.method
    if name == "npoctest":
        return "NPOC", ""
    if name == "lamtest":
        return "LAM", ""
    if name == "quantiferon":
        return "QFT", ""
    if name in ("sequencinglibrary", "analysis"):
        return "WGS", ""
    return "OTHER", ""


class Patient(CodedModel):
    url_base = "core:patient"
    code_prefix = "PT"
    auto_code = False   # identifiant externe : laissé vide s'il n'est pas saisi
    code = models.CharField("identifiant externe", max_length=30, blank=True, db_index=True,
                            help_text="Peut être partagé par plusieurs patients (ex. n° de registre du CDT)")

    SEX = [("M", "Masculin"), ("F", "Féminin"), ("I", "Indéterminé")]
    HIV = [("POS", "Positif"), ("NEG", "Négatif"), ("INC", "Inconnu")]
    TB_HISTORY = [
        ("NEW", "Nouveau cas"),
        ("REL", "Rechute"),
        ("FAIL", "Échec"),
        ("LTFU", "Reprise après perte de vue"),
        ("CONTACT", "Contact"),
        ("OTHER", "Autre"),
        ("UNK", "Inconnu"),
    ]

    last_name = models.CharField("nom", max_length=100)
    first_name = models.CharField("prénoms", max_length=150, blank=True)
    sex = models.CharField("sexe", max_length=1, choices=SEX)
    birth_date = models.DateField("date de naissance", null=True, blank=True)
    age_years = models.PositiveSmallIntegerField("âge (ans)", null=True, blank=True,
                                                 help_text="Si la date de naissance est inconnue")
    national_id = models.CharField("n° CIN / identifiant", max_length=50, blank=True)
    tb_register_number = models.CharField("n° registre TB", max_length=50, blank=True)
    phone = models.CharField("téléphone", max_length=30, blank=True)
    address = models.CharField("adresse", max_length=255, blank=True)
    district = models.CharField("district", max_length=100, blank=True)
    region = models.CharField("région", max_length=100, blank=True)
    hiv_status = models.CharField("statut VIH", max_length=3, choices=HIV, default="INC")
    tb_history = models.CharField("antécédent TB", max_length=10, choices=TB_HISTORY, default="UNK")
    research_consent = models.BooleanField("consentement recherche", default=False)
    notes = models.TextField("remarques", blank=True)

    class Meta:
        verbose_name = "patient"
        verbose_name_plural = "patients"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.full_name} ({self.code})" if self.code else self.full_name

    @property
    def full_name(self):
        return f"{self.last_name} {self.first_name}".strip()

    @staticmethod
    def split_name(full):
        """« RAKOTO Jean Hery » → (« RAKOTO », « Jean Hery ») : les mots en majuscules forment le nom."""
        words = full.split()
        upper = [w for w in words if w.isupper() and len(w) > 1]
        if upper and len(upper) < len(words):
            return " ".join(upper), " ".join(w for w in words if w not in upper)
        return (words[0].upper(), " ".join(words[1:])) if words else ("", "")

    @property
    def age(self):
        if self.birth_date:
            today = timezone.localdate()
            return today.year - self.birth_date.year - (
                (today.month, today.day) < (self.birth_date.month, self.birth_date.day))
        return self.age_years


class Sample(CodedModel):
    """Prélèvement / échantillon reçu au CNRM. N° au format année-numéro : 26-0001."""

    url_base = "core:sample"
    code_width = 4
    code = models.CharField("N° échantillon", max_length=30, unique=True, blank=True)

    TYPES = [
        ("SPUTUM", "Crachat"),
        ("BAL", "Liquide broncho-alvéolaire (LBA)"),
        ("GASTRIC_LAV", "Tubage gastrique"),
        ("GASTRIC_ASP", "Aspiration gastrique"),
        ("PLEURAL", "Liquide pleural"),
        ("ASCITIC", "Liquide d'ascite"),
        ("PERICARDIAL", "Liquide péricardique"),
        ("SYNOVIAL", "Liquide synovial"),
        ("CSF", "Liquide céphalo-rachidien (LCR)"),
        ("CEREBROSPINAL", "Liquide cérébro-spinal"),
        ("PUS", "Pus"),
        ("BIOPSY", "Biopsie"),
        ("SWAB", "Écouvillon"),
        ("URINE", "Urine"),
        ("STOOL", "Selles"),
        ("OTHER", "Autres"),
    ]
    # Suggestions pour le champ libre « aspect » (crachat, liquides, urines…)
    ASPECTS = ["Salivaire", "Muqueux", "Muco-purulent", "Purulent", "Sanglant", "Hémorragique", "Clair",
               "Trouble", "Jaune", "Citrin", "Louche", "Visqueux"]
    HOSTS = ["Humain", "Bovin", "Porcin", "Ovin", "Caprin", "Canin", "Félin", "Faune sauvage"]
    PULMONARY = {"SPUTUM", "BAL", "GASTRIC_LAV", "GASTRIC_ASP"}
    TB_SITES = [("PULM", "Pulmonaire"), ("EXTRA", "Extra-pulmonaire"), ("LATENT", "TB latente")]
    REASONS = [
        ("DIAG", "Diagnostic"),
        ("FU", "Suivi de traitement"),
        ("DST", "Recherche de résistance"),
        ("SURV", "Surveillance / enquête"),
        ("RES", "Recherche"),
        ("EQA", "Contrôle qualité (EEQ)"),
    ]
    FOLLOWUP = [("", "—"), ("M2", "M2"), ("M3", "M3"), ("M5", "M5"), ("M6", "M6"), ("END", "Fin de traitement")]
    STATUS = [
        ("RECEIVED", "Reçu"),
        ("IN_PROGRESS", "En cours d'analyse"),
        ("PENDING_VALIDATION", "En attente de validation"),
        ("COMPLETED", "Terminé"),
        ("REJECTED", "Rejeté"),
    ]
    CODE_RE = r"^\d{4}-\d{4,}$"   # année-numéro : 2026-0001

    patient = models.ForeignKey(Patient, verbose_name="patient", on_delete=models.PROTECT,
                                null=True, blank=True, related_name="samples")
    facility = models.ForeignKey(Facility, verbose_name="provenance / CDT", on_delete=models.PROTECT,
                                 null=True, blank=True, related_name="samples")
    project = models.ForeignKey("research.Project", verbose_name="projet",
                                on_delete=models.SET_NULL, null=True, blank=True, related_name="samples")
    study = models.ForeignKey("research.Study", verbose_name="étude principale", on_delete=models.SET_NULL,
                              null=True, blank=True, related_name="samples",
                              help_text="Première des études cochées : elle détermine la saisie du cas")
    studies = models.ManyToManyField("research.Study", verbose_name="études", blank=True,
                                     related_name="linked_samples")
    case_text = models.CharField("cas (saisi)", max_length=120, blank=True,
                                 help_text="Pour les études dont le cas est saisi au lieu d'être choisi dans une liste.")
    case = models.ForeignKey("research.ProjectCase", verbose_name="cas", on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="samples")
    external_id = models.CharField("n° bon de demande / réf.", max_length=60, blank=True,
                                   help_text="N° du bon de demande, référence du laboratoire d'origine…")
    host = models.CharField("hôte", max_length=60, blank=True, default="Humain",
                            help_text="Humain, bovin… : hôte dont provient l'échantillon")
    sample_type = models.CharField("type de prélèvement", max_length=13, choices=TYPES, default="SPUTUM")
    tb_site = models.CharField("forme", max_length=6, choices=TB_SITES, blank=True,
                               help_text="Pulmonaire, extra-pulmonaire (proposée d'après le type de prélèvement) "
                                         "ou TB latente")
    type_detail = models.CharField("précision", max_length=120, blank=True,
                                   help_text="Ex. 2 mL, lobe inférieur droit, ganglion cervical…")
    aspect = models.CharField("aspect", max_length=60, blank=True, help_text="Aspect de l'échantillon")
    volume_ml = models.DecimalField("volume (mL)", max_digits=6, decimal_places=2, null=True, blank=True)
    reason = models.CharField("motif", max_length=5, choices=REASONS, default="DIAG")
    followup_month = models.CharField("mois de suivi", max_length=3, choices=FOLLOWUP, blank=True)
    collected_at = models.DateTimeField("date de prélèvement", null=True, blank=True)
    received_at = models.DateTimeField("date de réception", default=timezone.now)
    requester = models.CharField("prescripteur", max_length=150, blank=True)
    requester_contact = models.CharField("contact prescripteur", max_length=120, blank=True,
                                         help_text="Téléphone ou e-mail du prescripteur")
    requested_analyses = models.JSONField("analyses demandées", default=list, blank=True)
    prior_analyses = models.JSONField("analyses déjà faites", default=dict, blank=True,
                                      help_text="FLUO-AUR et GNX-RIF faites par la structure de provenance (date et résultats)")
    conform = models.BooleanField("conforme", default=True)
    non_conformity = models.CharField("motif de non-conformité", max_length=255, blank=True)
    status = models.CharField("statut", max_length=20, choices=STATUS, default="RECEIVED", editable=False)
    notes = models.TextField("remarques", blank=True)
    legacy_ref = models.CharField("réf. ancien LIMS", max_length=40, blank=True, db_index=True, editable=False,
                                  help_text="Identifiant de la fiche reprise de l'ancien LIMS")

    class Meta:
        verbose_name = "échantillon"
        verbose_name_plural = "échantillons"
        ordering = ["-received_at"]
        permissions = [("validate_results", "Peut valider les résultats"),
                       ("view_validation", "Peut consulter et exporter la table de validation")]

    def build_prefix(self):
        return f"{timezone.localdate():%Y}-"

    @classmethod
    def next_code(cls, year=None):
        year = year if year is not None else timezone.localdate().year
        return next_code(cls, "code", f"{year}-", cls.code_width, lock=False)

    @staticmethod
    def normalize_code(raw):
        """« 2026-246 », « 26-0246 », « 26.0246 » → « 2026-0246 » ; None si ce n'est pas un n° d'échantillon."""
        import re
        m = re.fullmatch(r"\s*(\d{4}|\d{2})\s*[.\-/ ]\s*(\d{1,})\s*", str(raw or ""))
        if not m:
            return None
        year = int(m[1]) + (2000 if len(m[1]) == 2 else 0)
        return f"{year}-{int(m[2]):04d}"

    @classmethod
    def find(cls, ref):
        """Échantillon d'un n° saisi ou lu (ancien format « 26-0246 » accepté)."""
        code = cls.normalize_code(ref)
        return cls.objects.filter(code=code).first() if code else None

    @property
    def year(self):
        return int(self.code[:4]) if self.code[:4].isdigit() else None

    def __str__(self):
        return f"{self.code} ({self.get_sample_type_display()})"

    @property
    def type_display(self):
        label = self.get_sample_type_display()
        return f"{label} ({self.type_detail})" if self.type_detail else label

    @property
    def tb_form(self):
        """Forme de tuberculose : saisie à l'enregistrement, sinon déduite du type de prélèvement."""
        return dict(self.TB_SITES)[self.site_code]

    @property
    def site_code(self):
        return self.tb_site or ("PULM" if self.sample_type in self.PULMONARY else "EXTRA")

    @classmethod
    def site_for_type(cls, sample_type):
        return "PULM" if sample_type in cls.PULMONARY else "EXTRA"

    @property
    def studies_list(self):
        """Études de l'échantillon (l'étude principale en premier)."""
        studies = list(self.studies.all()) if self.pk else []
        if self.study_id and self.study_id not in [s.pk for s in studies]:
            studies.insert(0, self.study)
        studies.sort(key=lambda s: (s.pk != self.study_id, s.code))
        return studies

    @property
    def studies_display(self):
        return " + ".join(s.code for s in self.studies_list)

    @property
    def case_display(self):
        return self.case.name if self.case_id else self.case_text

    # Analyses faites par la structure de provenance avant l'envoi (prior_analyses) :
    # {"FLUO-AUR": {"date", "grade", "afb_count", "result"}, "GNX-RIF": {"date", "mtb", "rif"}}
    PRIOR_FLUO_GRADES = [("NEG", "0"), ("SCANTY", "Rare"), ("1+", "1+"), ("2+", "2+"), ("3+", "3+")]
    PRIOR_FLUO_RESULTS = [("NEG", "NEG"), ("POS", "POS")]
    PRIOR_GNX_MTB = [("NOT_DETECTED", "Non détecté"), ("TRACE", "Détecté trace"), ("VERY_LOW", "Détecté très bas"),
                     ("LOW", "Détecté bas"), ("MEDIUM", "Détecté moyen"), ("HIGH", "Détecté élevé"),
                     ("VERY_HIGH", "Détecté très élevé"), ("ERROR", "Erreur"), ("INVALID", "Invalide")]
    PRIOR_GNX_DETECTED = ("TRACE", "VERY_LOW", "LOW", "MEDIUM", "HIGH", "VERY_HIGH")
    PRIOR_GNX_RIF = [("NOT_DETECTED", "Non détectée"), ("DETECTED", "Détectée"), ("INDETERMINATE", "Indéterminée")]

    @property
    def prior_analyses_list(self):
        """[(code, date, résultat lisible)], ex. ("FLUO-AUR", date(2026, 12, 1), "Rare (5 BAAR) — POS")."""
        from datetime import date
        out = []
        for code, v in (self.prior_analyses or {}).items():
            if not isinstance(v, dict):   # ancien format : texte libre
                out.append((code, None, str(v or "")))
                continue
            if code == "FLUO-AUR":
                text = dict(self.PRIOR_FLUO_GRADES).get(v.get("grade"), "")
                if v.get("afb_count"):
                    text += f" ({v['afb_count']} BAAR)"
                if v.get("result"):
                    text += f" — {v['result']}"
            else:
                text = dict(self.PRIOR_GNX_MTB).get(v.get("mtb"), "")
                if v.get("rif"):
                    text += f", RIF {dict(self.PRIOR_GNX_RIF)[v['rif']].lower()}"
            out.append((code, date.fromisoformat(v["date"]) if v.get("date") else None, text))
        return out

    @property
    def prior_analyses_display(self):
        """Ex. « FLUO-AUR du 01/12/2026 : Rare (5 BAAR) — POS ; GNX-RIF : Détecté bas, RIF non détectée »."""
        return " ; ".join(f"{code}{f' du {d:%d/%m/%Y}' if d else ''}{f' : {text}' if text else ''}"
                          for code, d, text in self.prior_analyses_list)

    @property
    def analyses_display(self):
        """Codes des analyses demandées (bibliothèque de codes), ex. « GNX-RIF, FLUO-AUR »."""
        return ", ".join(self.requested_analyses or [])

# ---------------------------------------------------------------------------
# Résultat d'analyse (base abstraite) avec circuit de validation
# ---------------------------------------------------------------------------

class TestResult(LimsModel):
    STATUS = [("DRAFT", "Saisi"), ("VALIDATED", "Validé"), ("CANCELLED", "Annulé")]

    sample = models.ForeignKey(Sample, verbose_name="échantillon", on_delete=models.PROTECT,
                               related_name="%(class)s_set")
    test_date = models.DateField("date d'analyse", default=timezone.localdate)
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="réalisé par",
                                     on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    result_status = models.CharField("statut", max_length=10, choices=STATUS, default="DRAFT")
    report_date = models.DateField("date de rendu", null=True, blank=True,
                                   help_text="Date de remise du résultat ; vide : date de validation")
    validated_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="validé par",
                                     on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="+", editable=False)
    validated_at = models.DateTimeField("validé le", null=True, blank=True, editable=False)
    validation_comment = models.TextField("commentaire du validateur", blank=True, editable=False)
    comment = models.TextField("commentaire", blank=True)

    validatable = True

    @property
    def has_result(self):
        """Faux tant que l'analyse n'a pas de résultat (ex. culture encore en étuve) : non validable."""
        return getattr(self, "result", None) != "PENDING"

    class Meta:
        abstract = True
        ordering = ["-test_date", "-id"]

    def validate(self, user, comment=""):
        self.result_status = "VALIDATED"
        self.validated_by = user
        self.validated_at = timezone.now()
        self.validation_comment = (comment or "").strip()
        fields = ["result_status", "validated_by", "validated_at", "validation_comment", "updated_at"]
        if not self.report_date:   # date de rendu non saisie : celle de la validation
            self.report_date = timezone.localtime(self.validated_at).date()
            fields.append("report_date")
        self.save(update_fields=fields)

    def unvalidate(self, user):
        """Annule la validation : le résultat redevient « Saisi » (validateur, date et commentaire effacés).
        La trace (qui, quand, motif) est conservée dans le journal d'activité."""
        self.result_status = "DRAFT"
        self.validated_by = None
        self.validated_at = None
        self.validation_comment = ""
        self.updated_by = user
        self.save(update_fields=["result_status", "validated_by", "validated_at", "validation_comment", "updated_by",
                                 "updated_at"])

    @property
    def is_validated(self):
        return self.result_status == "VALIDATED"


# ---------------------------------------------------------------------------
# Compte utilisateur : préférences, support
# ---------------------------------------------------------------------------

class UserProfile(models.Model):
    THEMES = [("light", "Clair"), ("dark", "Sombre"), ("auto", "Automatique (système)")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    photo = models.ImageField("photo de profil", upload_to="avatars/", blank=True)
    theme = models.CharField("thème", max_length=5, choices=THEMES, default="light")
    job_title = models.CharField("poste", max_length=100, blank=True,
                                 help_text="Titre affiché (ex. Technicienne de laboratoire). N'accorde aucun droit : "
                                           "les permissions viennent des rôles.")
    phone = models.CharField("téléphone", max_length=30, blank=True)
    signature = models.ImageField("signature", upload_to="signatures/", blank=True,
                                  help_text="Image de la signature manuscrite (PNG à fond transparent de préférence). "
                                            "Apposée sur les résultats validés, les documents qualité et les communiqués.")
    signature_label = models.CharField("mention sous la signature", max_length=150, blank=True,
                                       help_text="Ex. « Dr Rakoto, Médecin biologiste ». Par défaut : nom et poste.")

    class Meta:
        verbose_name = "profil utilisateur"
        verbose_name_plural = "profils utilisateurs"

    def __str__(self):
        return f"Profil de {self.user}"

    @property
    def signature_caption(self):
        if self.signature_label:
            return self.signature_label
        name = self.user.get_full_name() or self.user.username
        return f"{name}, {self.job_title}" if self.job_title else name

    @property
    def initials(self):
        u = self.user
        letters = (u.first_name[:1] + u.last_name[:1]) or u.username[:2]
        return letters.upper()


class BugReport(models.Model):
    SEVERITY = [("LOW", "Mineur"), ("MEDIUM", "Gênant"), ("HIGH", "Bloquant")]
    STATUS = [("OPEN", "Ouvert"), ("IN_PROGRESS", "En cours"), ("RESOLVED", "Résolu"), ("CLOSED", "Fermé")]

    created_at = models.DateTimeField("signalé le", auto_now_add=True)
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="signalé par", on_delete=models.SET_NULL,
                                 null=True, related_name="bug_reports")
    title = models.CharField("titre", max_length=150)
    description = models.TextField("description", help_text="Ce que vous faisiez, ce qui s'est passé, ce qui était attendu")
    page = models.CharField("page concernée", max_length=300, blank=True)
    severity = models.CharField("gravité", max_length=6, choices=SEVERITY, default="MEDIUM")
    screenshot = models.ImageField("capture d'écran", upload_to="bugs/", blank=True)
    status = models.CharField("statut", max_length=12, choices=STATUS, default="OPEN")
    response = models.TextField("réponse de l'administrateur", blank=True)

    class Meta:
        verbose_name = "rapport de bug"
        verbose_name_plural = "rapports de bug"
        ordering = ["-created_at"]

    def __str__(self):
        return f"#{self.pk} {self.title}"


class PasswordResetRequest(models.Model):
    STATUS = [("OPEN", "En attente"), ("DONE", "Traitée"), ("REJECTED", "Refusée")]

    created_at = models.DateTimeField("demandé le", auto_now_add=True)
    username = models.CharField("identifiant saisi", max_length=150)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="utilisateur", on_delete=models.CASCADE,
                             null=True, blank=True, related_name="reset_requests")
    message = models.CharField("message", max_length=255, blank=True)
    status = models.CharField("statut", max_length=8, choices=STATUS, default="OPEN")
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="traitée par", on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name="+")
    handled_at = models.DateTimeField("traitée le", null=True, blank=True)

    class Meta:
        verbose_name = "demande de réinitialisation"
        verbose_name_plural = "demandes de réinitialisation de mot de passe"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.username} ({self.get_status_display()})"


class ActivityLog(models.Model):
    """Journal d'audit des actions utilisateurs."""

    ACTIONS = [("CREATE", "Création"), ("UPDATE", "Modification"), ("DELETE", "Suppression"),
               ("VALIDATE", "Validation"), ("UNVALIDATE", "Annulation de validation")]
    timestamp = models.DateTimeField("date", auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="utilisateur",
                             on_delete=models.SET_NULL, null=True)
    action = models.CharField("action", max_length=10, choices=ACTIONS)
    model = models.CharField("objet", max_length=100)
    object_id = models.CharField("id", max_length=40)
    object_repr = models.CharField("description", max_length=255)
    changes = models.JSONField("modifications", default=dict, blank=True)

    class Meta:
        verbose_name = "journal d'activité"
        verbose_name_plural = "journal d'activité"
        ordering = ["-timestamp"]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.user} {self.action} {self.object_repr}"
