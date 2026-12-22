from django import forms

from apps.core.crud import Crud
from apps.core.forms import LimsModelForm, lims_formfield

from .live import tabs as live_tabs

from .models import DST, Culture, GeneXpertTest, LAMTest, Microscopy, NPOCTest
from .mgit import mgit_tabs
from .qft_views import CRUDS as QFT_CRUDS

# result_status n'est pas éditable : il passe à « Validé » uniquement via l'action de validation.
RESULT_FIELDS = ["test_date", "report_date", "performed_by", "comment"]


def culture_extra(c):
    rows = []
    if c.incubation_days is not None:
        rows.append(("Durée d'incubation", f"{c.incubation_days} j"))
    if c.medium == "LJ":
        rows.append(("Tubes", c.tubes_display or "—"))
        rows.append(("Étape", c.stage[1]))
    if c.retreat_of_id:
        rows.append(("Retraitement de la culture du", f"{c.retreat_of.inoculated_on:%d/%m/%Y}"))
    if c.retreat_status == "RETREATED" and c.retreated_on:
        rows.append(("Retraitée le (nouvel ensemencement)", f"{c.retreated_on:%d/%m/%Y}"))
    return rows
class CultureForm(LimsModelForm):
    """Culture LJ ou MGIT, en quatre sections : Culture, Résultat (positivité et cotation si positif), Identification,
    Rendu. Durée d'incubation et délai de positivité calculés (affichés, non saisis). Lot et cotation : LJ seulement."""

    SECTIONS = [
        ("Culture", "bi-moisture", ["sample", "medium", "decontamination", "inoculated_on", "tube_count", "incubator",
                                    "lj_lot", "inoculated_by"]),
        ("Résultat", "bi-clipboard2-check", ["result_date", "result", "incubation_display", "growth_on", "ttp_display",
                                             "growth_units", "lj_grade", "colony_count"]),
        ("Identification", "bi-search", ["id_method", "sd_date", "sd_test", "identification"]),
        ("Rendu", "bi-send-check", ["report_date", "performed_by"]),
        ("Commentaires", "bi-chat-left-text", ["comment"]),
    ]
    POSITIVE_ONLY = ("growth_on", "ttp_display", "lj_grade", "colony_count")
    LJ_ONLY = ("lj_lot", "lj_grade", "colony_count")
    MGIT_ONLY = ("growth_units",)
    DEFAULT_ID_METHOD = "Test SD (MPT64)"

    incubation_display = forms.CharField(label="Durée d'incubation (j)", required=False, disabled=True,
                                         help_text="Calculée : date de sortie − date d'ensemencement")
    ttp_display = forms.CharField(label="Délai de positivité (j)", required=False, disabled=True,
                                  help_text="Calculé : date de positivité − date d'ensemencement")

    class Meta:
        model = Culture
        fields = ["sample", "medium", "decontamination", "inoculated_on", "tube_count", "incubator", "lj_lot",
                  "inoculated_by", "result_date", "result", "growth_on", "growth_units", "lj_grade",
                  "colony_count",
                  "id_method", "sd_date", "sd_test", "identification",
                  "report_date", "performed_by", "comment"]
        formfield_callback = lims_formfield

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields
        f["result_date"].label = "Date de sortie"
        f["result_date"].help_text = "Obligatoire dès qu'un résultat est rendu"
        f["growth_on"].label = "Date de positivité"
        f["growth_on"].help_text = ""
        f["id_method"].label = "Méthode"
        f["id_method"].help_text = ""
        f["sd_date"].label = "Date d'identification"
        f["identification"].label = "Identification"
        f["tube_count"].label = "Nombre de tubes"
        f["tube_count"].required = False
        f["tube_count"].help_text = "Par défaut : 2 (LJ), 1 (MGIT)"
        f["incubator"].label = "Étuve"
        f["lj_lot"].label = "Lot LJ"
        f["inoculated_by"].label = "Ensemencé par"
        f["lj_grade"].label = "Cotation"
        f["colony_count"].label = "Nombre de colonies"
        f["colony_count"].help_text = "Nombre exact pour 1 à 19 colonies"
        f["sd_test"].label = "Résultat"
        f["growth_units"].label = "Unités de croissance (GU)"
        f["growth_units"].help_text = "Growth Units lues sur l'automate MGIT 960"
        medium = self.data.get("medium") if self.is_bound else (self.instance.medium or self.initial.get("medium"))
        if medium == "MGIT":   # lot et cotation : milieu solide LJ seulement
            for name in self.LJ_ONLY:
                del f[name]
        elif medium == "LJ":   # GU : automate MGIT seulement
            for name in self.MGIT_ONLY:
                del f[name]
        if not self.instance.id_method and not self.is_bound:
            self.initial.setdefault("id_method", self.DEFAULT_ID_METHOD)
        if self.instance.pk:
            inc, ttp = self.instance.incubation_days, self.instance.ttp_days
            self.initial["incubation_display"] = "" if inc is None else inc
            self.initial["ttp_display"] = "" if ttp is None else int(ttp)

    def sections(self):
        return [(title, icon, [self[name] for name in names if name in self.fields])
                for title, icon, names in self.SECTIONS]

    def clean(self):
        data = super().clean()
        if not data.get("tube_count"):
            data["tube_count"] = 1 if data.get("medium") == "MGIT" else Culture.LJ_TUBES
        if data.get("medium") != "LJ":
            data["lj_lot"], data["lj_grade"], data["colony_count"] = "", "", None
        elif data.get("result") != "POSITIVE":
            data["lj_grade"], data["colony_count"] = "", None
        if data.get("result") == "POSITIVE" and not data.get("growth_on"):
            self.add_error("growth_on", "Indiquez la date de positivité d'une culture positive.")
        growth, exit_date = data.get("growth_on"), data.get("result_date")
        if growth and exit_date and growth > exit_date:
            self.add_error("growth_on", "La date de positivité est postérieure à la date de sortie.")
        return data


class LAMForm(LimsModelForm):
    """Test LAM : lecture 20 minutes après le dépôt ; contrôle invalide → résultat invalide."""

    class Meta:
        model = LAMTest
        fields = ["sample", "test_date", "control", "result", "report_date", "performed_by", "comment"]
        formfield_callback = lims_formfield

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["test_date"].label = "Date d'analyse"
        self.fields["test_date"].help_text = f"Lecture {LAMTest.READING_MINUTES} minutes après le dépôt"
        self.fields["control"].label = "Contrôle"
        self.fields["result"].label = "Résultat"

    def clean(self):
        data = super().clean()
        if data.get("control") == "INVALID":
            if data.get("result") not in (None, "", "INV"):
                self.add_error("result", "Contrôle invalide : le résultat est « Invalide ».")
            data["result"] = "INV"
        return data


class DSTForm(LimsModelForm):
    """Antibiogramme par groupe : un résultat (R / S / I / NF / NA) par antibiotique du groupe choisi."""

    class Meta:
        model = DST
        fields = ["sample", "culture", "method", "panel", *RESULT_FIELDS]
        formfield_callback = lims_formfield

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        names = dict(DST.DRUGS)
        current = self.instance.results or {}
        self.panel_drugs = {p: [f"res_{d}" for d in drugs] for p, drugs in DST.PANEL_DRUGS.items()}
        for panel, drugs in DST.PANEL_DRUGS.items():
            for d in drugs:
                self.fields[f"res_{d}"] = forms.ChoiceField(
                    label=f"{names[d]} ({d})", required=False, choices=[("", "—")] + DST.RESULTS,
                    initial=current.get(d, ""), widget=forms.Select(attrs={"class": "form-select dst-result",
                                                                           "data-panel": panel}))

    def clean(self):
        data = super().clean()
        panel = data.get("panel") or "FIRST"
        missing = [d for d in DST.PANEL_DRUGS[panel] if not data.get(f"res_{d}")]
        for d in missing:
            self.add_error(f"res_{d}", "Indiquez R, S, I, NF ou NA.")
        return data

    def save(self, commit=True):
        panel = self.cleaned_data["panel"]
        self.instance.results = {d: self.cleaned_data[f"res_{d}"] for d in DST.PANEL_DRUGS[panel]}
        return super().save(commit)


SEARCH = ["sample__code", "sample__patient__last_name", "sample__patient__code"]

XDR_FIELDS = ["inh_result", "fq_result", "amk_result", "kan_result", "cap_result", "eto_result"]


class GeneXpertForm(LimsModelForm):
    """GNX-RIF (Ultra) : seule la rifampicine ; GNX-XDR : INH, FLQ, AMK, KAN, CAP, ETH (pas de RIF)."""

    class Meta:
        model = GeneXpertTest
        fields = ["sample", "assay", "cartridge_lot", "instrument", "mtb_result", "rif_result", *XDR_FIELDS,
                  "error_code", *RESULT_FIELDS]
        formfield_callback = lims_formfield

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ["rif_result", *XDR_FIELDS]:   # masqués selon le test : « Non applicable » par défaut
            self.fields[name].required = False

    def clean(self):
        data = super().clean()
        for name in ["rif_result", *XDR_FIELDS]:
            data[name] = data.get(name) or "NA"
        if data.get("assay") == "ULTRA":
            for name in XDR_FIELDS:
                data[name] = "NA"
        elif data.get("assay") == "XDR":
            data["rif_result"] = "NA"
        return data

CRUDS = [
    Crud(
        GeneXpertTest, "genexpert",
        fields=GeneXpertForm.Meta.fields,
        form_class=GeneXpertForm,
        form_template="diagnostic/genexpert_form.html",
        list_display=["sample", "sample__patient", "assay", "test_date", "mtb_result", "rif_result",
                      "inh_result", "fq_result", "result_status"],
        search_fields=SEARCH + ["cartridge_lot"],
        list_filter=["assay", "mtb_result", "rif_result", "result_status"],
        icon="bi-cpu",
        list_tabs=lambda: live_tabs("genexpert", "list"),
    ),
    Crud(
        NPOCTest, "npoc",
        fields=["sample", "assay", "device_serial", "kit_lot", "mtb_result", "signal_value", "error_code",
                *RESULT_FIELDS],
        list_display=["sample", "sample__patient", "assay", "test_date", "mtb_result", "signal_value",
                      "result_status"],
        search_fields=SEARCH + ["kit_lot", "device_serial"],
        list_filter=["mtb_result", "result_status"],
        icon="bi-lightning-charge",
        list_tabs=lambda: live_tabs("npoc", "list"),
    ),
    Crud(
        LAMTest, "lam",
        fields=LAMForm.Meta.fields,
        form_class=LAMForm,
        list_display=["sample", "sample__patient", "test_date", "control", "result", "report_date",
                      "result_status"],
        search_fields=SEARCH,
        list_filter=["control", "result", "result_status"],
        date_filters=["test_date"],
        icon="bi-droplet-half",
    ),
    Crud(
        Microscopy, "microscopy",
        fields=["sample", "method", "slide_number", "grade", "afb_count", *RESULT_FIELDS],
        list_display=["sample", "sample__patient", "method", "test_date", "grade", "afb_count", "result_status"],
        search_fields=SEARCH + ["slide_number"],
        list_filter=["method", "grade", "result_status"],
        icon="bi-eye",
    ),
    Crud(
        Culture, "culture",
        # pas de « date d'analyse » : pour une culture, c'est la date d'ensemencement (mise en étuve)
        fields=CultureForm.Meta.fields,
        form_class=CultureForm,
        form_template="diagnostic/culture_form.html",
        list_display=["sample", "sample__patient", "inoculated_on", ("tubes_display", "Tubes"), "result",
                      "result_date", "ttp_days", "identification", "result_status"],
        search_fields=SEARCH + ["tube_number"],
        list_filter=["result", "identification", "result_status"],
        date_filters=["inoculated_on"],
        hidden_filters=["medium"],   # fixé par le menu : Culture LJ / Culture MGIT
        list_tabs=lambda request: mgit_tabs("list") if request.GET.get("medium") == "MGIT" else None,
        list_title=lambda request: {"LJ": "Culture LJ", "MGIT": "Culture MGIT"}.get(request.GET.get("medium")),
        icon="bi-moisture",
        extra_context=lambda obj, request: {"extra_details": culture_extra(obj)},
    ),
    Crud(
        DST, "dst",
        fields=["sample", "culture", "method", "panel", *RESULT_FIELDS],
        form_class=DSTForm,
        form_template="diagnostic/dst_form.html",
        extra_context=lambda obj, request: {"extra_details": [(n, f"{r} — {lbl}" if r else "—")
                                                             for _, n, r, lbl in obj.drug_results]},
        list_display=["sample", "sample__patient", "method", "panel", ("results_display", "Résultats"),
                      "result_status"],
        search_fields=SEARCH,
        list_filter=["method", "panel", "result_status"],
        icon="bi-capsule",
    ),
]
CRUDS += QFT_CRUDS   # plaques ELISA et résultats QuantiFERON (qft_views.py)
