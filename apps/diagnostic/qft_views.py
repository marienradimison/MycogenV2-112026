"""QuantiFERON-TB Gold Plus : runs ELISA, saisie des DO ou des UI/mL et générateur de fiches de résultats."""
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone

from apps.core.crud import Crud, log
from apps.core.forms import LimsModelForm, lims_formfield
from apps.core.models import Sample
from apps.core.pdf import render_document

from . import qft
from .lj import reading_date
from .models import QFTIncubation, QFTRun, Quantiferon

RESULT_FIELDS = ["test_date", "report_date", "performed_by", "comment"]
OD_FIELDS = ["od_nil", "od_tb1", "od_tb2", "od_mitogen"]
IU_FIELDS = ["nil", "tb1", "tb2", "mitogen"]


class QuantiferonForm(LimsModelForm):
    """Deux modes : DO brutes + run ELISA (UI/mL calculés), ou UI/mL saisis directement."""

    class Meta:
        model = Quantiferon
        fields = ["sample", "run", *OD_FIELDS, "kit_lot", *IU_FIELDS, *RESULT_FIELDS]
        formfield_callback = lims_formfield

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in IU_FIELDS:
            self.fields[name].required = False
            self.fields[name].help_text = "Calculé depuis les DO si un run ELISA est choisi ; sinon à saisir"
        for name in OD_FIELDS:
            self.fields[name].help_text = "Valeur lue (ex. 0,248) ; texte (OVER, > 4) = 4,000"

    def clean(self):
        data = super().clean()
        run, ods = data.get("run"), [data.get(n) for n in OD_FIELDS]
        if any(ods):
            if not run:
                self.add_error("run", "Choisissez le run ELISA pour calculer les UI/mL depuis les DO.")
            elif not all(ods):
                for n in OD_FIELDS:
                    if not data.get(n):
                        self.add_error(n, "Saisissez les 4 DO (Nul, TB1, TB2, Mitogène).")
            else:
                probe = Quantiferon(run=run, **{n: data[n] for n in OD_FIELDS})
                if not probe.compute_from_ods():
                    raise forms.ValidationError("Courbe standard du run incalculable : vérifiez les DO des standards.")
                for n in IU_FIELDS:
                    data[n] = getattr(probe, n)
        elif any(data.get(n) is None for n in IU_FIELDS):
            raise forms.ValidationError("Saisissez les DO brutes avec le run ELISA, ou les 4 valeurs en UI/mL.")
        return data


class QFTIncubationForm(LimsModelForm):
    """Informations avant l'ELISA ; les lots et dates d'expiration reprennent ceux de la dernière incubation."""

    SECTIONS = [("Incubation", "bi-clock-history", ["sample", "incubation_start", "incubation_end", "operator"]),
                ("Tubes QuantiFERON", "bi-eyedropper", ["nil_lot", "nil_expiry", "tb1_lot", "tb1_expiry",
                                                        "tb2_lot", "tb2_expiry", "mit_lot", "mit_expiry"]),
                ("Commentaire", "bi-chat-left-text", ["comment"])]
    LOTS = ["nil_lot", "nil_expiry", "tb1_lot", "tb1_expiry", "tb2_lot", "tb2_expiry", "mit_lot", "mit_expiry"]

    class Meta:
        model = QFTIncubation
        fields = ["sample", "incubation_start", "incubation_end", "operator", "nil_lot", "nil_expiry", "tb1_lot",
                  "tb1_expiry", "tb2_lot", "tb2_expiry", "mit_lot", "mit_expiry", "comment"]
        formfield_callback = lims_formfield

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields
        f["incubation_start"].label = "Date et heure d'incubation"
        f["incubation_end"].label = "Date et heure de sortie d'incubation"
        f["incubation_end"].help_text = "Incubation à 37 °C : 16 à 24 h"
        for key, label in QFTIncubation.TUBES:
            f[f"{key}_lot"].label = f"Lot {label}"
            f[f"{key}_expiry"].label = f"Date exp. {label}"
        if not self.instance.pk and not self.is_bound:
            last = QFTIncubation.objects.order_by("-incubation_start", "-pk").first()
            for name in self.LOTS if last else ():
                self.initial.setdefault(name, getattr(last, name))

    def sections(self):
        return [(title, icon, [self[n] for n in names if n in self.fields]) for title, icon, names in self.SECTIONS]


def incubation_context(obj, request):
    rows = []
    if obj.duration_hours is not None:
        rows.append(("Durée d'incubation", f"{obj.duration_hours:g} h".replace(".", ",")))
    for w in obj.warnings:
        rows.append(("Attention", w))
    return {"extra_details": rows}


def qft_run_context(run, request):
    curve = run.curve
    results = list(run.results.select_related("sample", "sample__patient").order_by("sample__code"))
    return {
        "curve": curve, "results": [(q, qft.sheet_rows(q)) for q in results],
        "can_add_results": request.user.has_perm("diagnostic.add_quantiferon"),
        "slope": f"{curve.slope:.4f}".replace(".", ",") if curve.slope is not None else "—",
        "intercept": f"{curve.intercept:.4f}".replace(".", ",") if curve.intercept is not None else "—",
        "r": f"{curve.r:.2f}".replace(".", ",") if curve.r is not None else "—",
        "blank_rows": range(8),
    }


CRUDS = [
    Crud(
        QFTIncubation, "qftincubation",
        fields=QFTIncubationForm.Meta.fields,
        form_class=QFTIncubationForm,
        form_template="diagnostic/qft_incubation_form.html",
        list_display=["sample", "sample__patient", "incubation_start", "incubation_end", "operator", "nil_lot",
                      "tb1_lot", "tb2_lot", "mit_lot"],
        search_fields=["sample__code", "sample__patient__last_name", "sample__patient__code", "nil_lot", "tb1_lot",
                       "tb2_lot", "mit_lot"],
        list_filter=["operator"],
        date_filters=["incubation_start"],
        icon="bi-clock-history",
        extra_context=incubation_context,
        header_links=[("Runs ELISA et fiches de résultats", "diagnostic:qftrun_list", "bi-grid-3x3-gap"),
                      ("Résultats QuantiFERON", "diagnostic:quantiferon_list", "bi-activity")],
    ),
    Crud(
        QFTRun, "qftrun",
        fields=["run_id", "run_date", "operator", "kit_lot", "kit_expiry", 's1_mean', 's1_cv', 's1_qc', 's2_mean', 's2_cv', 's2_qc', 's3_mean', 's3_cv', 's3_qc', 's4_mean', 's4_cv', 's4_qc',
                "manual_curve", "slope", "intercept", "notes"],
        create_url="diagnostic:qftrun_new",
        list_display=["run_id", "run_date", "operator", "kit_lot", ("n_results", "Échantillons")],
        search_fields=["run_id", "kit_lot", "results__sample__code"],
        list_filter=["operator"],
        icon="bi-grid-3x3-gap",
        detail_template="diagnostic/qft_run.html",
        extra_context=qft_run_context,
        header_links=[("Incubations (avant ELISA)", "diagnostic:qftincubation_list", "bi-clock-history"),
                      ("Résultats QuantiFERON", "diagnostic:quantiferon_list", "bi-activity")],
    ),
    Crud(
        Quantiferon, "quantiferon",
        parent="run",
        fields=QuantiferonForm.Meta.fields,
        form_class=QuantiferonForm,
        list_display=["sample", "sample__patient", "test_date", "run", "nil", "tb1", "tb2", "mitogen",
                      "interpretation", "result_status"],
        search_fields=["sample__code", "sample__patient__last_name", "sample__patient__code", "kit_lot",
                       "run__run_id"],
        list_filter=["interpretation", "result_status", "run"],
        icon="bi-activity",
        extra_context=lambda obj, request: {"doc_links": [
            ("Fiche de résultats QFT", reverse("diagnostic:quantiferon_sheet", args=[obj.pk]), "bi-file-earmark-medical")]},
        header_links=[("Incubations (avant ELISA)", "diagnostic:qftincubation_list", "bi-clock-history"),
                      ("Runs ELISA et fiches de résultats", "diagnostic:qftrun_list", "bi-grid-3x3-gap")],
    ),
]


@login_required
@permission_required("diagnostic.add_quantiferon", raise_exception=True)
def run_add_results(request, pk):
    """Saisie groupée d'un run ELISA : une ligne par échantillon, avec les 4 DO brutes (UI/mL calculés par la courbe)
    ou directement les 4 résultats en UI/mL (mode « iu ») ; les différences et l'interprétation sont calculées."""
    run = get_object_or_404(QFTRun, pk=pk)
    if request.method != "POST":
        return redirect(run.get_absolute_url())
    codes = request.POST.getlist("sample")
    iu_mode = request.POST.get("mode") == "iu"
    fields = IU_FIELDS if iu_mode else OD_FIELDS
    columns = {n: request.POST.getlist(f"v_{n}") or request.POST.getlist(n) for n in fields}
    created, updated, errors = 0, 0, []
    with transaction.atomic():
        for i, code in enumerate(codes):
            code = code.strip()
            ods = {n: (columns[n][i] if i < len(columns[n]) else "").strip() for n in fields}
            if not code and not any(ods.values()):
                continue
            sample = Sample.objects.filter(code=code).first()
            if not sample:
                errors.append(f"{code or '(vide)'} : échantillon introuvable")
                continue
            if not all(ods.values()):
                errors.append(f"{code} : les 4 {'résultats (UI/mL)' if iu_mode else 'DO'} sont obligatoires")
                continue
            if iu_mode:
                try:
                    values = {n: Decimal(v.replace(",", ".").replace(">", "").strip()) for n, v in ods.items()}
                except InvalidOperation:
                    errors.append(f"{code} : valeur UI/mL non numérique")
                    continue
            q = Quantiferon.objects.filter(sample=sample, run=run).first()
            if q and q.is_validated:
                errors.append(f"{code} : résultat déjà validé, non modifié")
                continue
            is_new = q is None
            q = q or Quantiferon(sample=sample, run=run, test_date=run.run_date,
                                 performed_by=run.operator or request.user, created_by=request.user)
            if iu_mode:   # résultats saisis : pas de DO brutes
                for n in OD_FIELDS:
                    setattr(q, n, "")
                q.od_over = ""
                for n, v in values.items():
                    setattr(q, n, v)
                q.kit_lot = q.kit_lot or run.kit_lot
            else:
                for n, v in ods.items():
                    setattr(q, n, v[:10])
                if not q.compute_from_ods():
                    errors.append(f"{code} : courbe standard incalculable")
                    continue
            q.updated_by = request.user
            q.save()
            log(request.user, "CREATE" if is_new else "UPDATE", q)
            created += is_new
            updated += not is_new
    if created or updated:
        messages.success(request, f"{created} résultat(s) ajouté(s), {updated} mis à jour.")
    for e in errors:
        messages.error(request, e)
    return redirect(run.get_absolute_url())


def sheet_context(q):
    raw = []
    for name in OD_FIELDS:
        od, _ = qft.parse_od(getattr(q, name))
        raw.append(f"{od:.3f}".replace(".", ",") if od is not None else "—")
    patient = q.sample.patient
    parts = [patient.full_name.upper() if patient else "", q.sample.code, patient.code if patient else ""]
    return {"q": q, "row": qft.sheet_rows(q), "curve": q.run.curve if q.run_id else None, "sample": q.sample,
            "patient": patient, "raw": raw, "identifiant": " | ".join(p for p in parts if p)}


@login_required
@permission_required("diagnostic.view_quantiferon", raise_exception=True)
def result_sheet(request, pk):
    """Fiche « Résultats QuantiFERON®-TB Gold Plus » d'un échantillon (HTML imprimable ou PDF)."""
    q = get_object_or_404(Quantiferon.objects.select_related("sample", "sample__patient", "run", "run__operator",
                                                             "performed_by", "validated_by"), pk=pk)
    ctx = {"sheets": [sheet_context(q)], "sample": q.sample, "back_url": q.get_absolute_url(),
           "now": timezone.now()}
    return render_document(request, "documents/qft_sheet.html", ctx, f"QFT_{q.sample.code}.pdf")


@login_required
@permission_required("diagnostic.view_quantiferon", raise_exception=True)
def run_sheets(request, pk):
    """Toutes les fiches de résultats d'un run ELISA, une page par échantillon."""
    run = get_object_or_404(QFTRun, pk=pk)
    results = run.results.select_related("sample", "sample__patient", "performed_by", "validated_by") \
        .order_by("sample__code")
    if request.GET.get("valides") == "1":
        results = results.filter(result_status="VALIDATED")
    ctx = {"sheets": [sheet_context(q) for q in results], "back_url": run.get_absolute_url(), "now": timezone.now(),
           "sample": None}
    return render_document(request, "documents/qft_sheet.html", ctx, f"QFT_{run.run_id}.pdf")



# ---------------------------------------------------------------- nouveau run ELISA (saisie en une page)

def parse_decimal(value):
    text = (value or "").strip().replace(",", ".")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError(value)


def next_run_id(day):
    base = f"QFT-{day:%Y-%m-%d}"
    if not QFTRun.objects.filter(run_id=base).exists():
        return base
    n = 2
    while QFTRun.objects.filter(run_id=f"{base}-{n}").exists():
        n += 1
    return f"{base}-{n}"


@login_required
@permission_required("diagnostic.add_qftrun", raise_exception=True)
def sample_info(request):
    """Patient, projet et prescripteur d'un échantillon (remplissage automatique du formulaire de run ELISA)."""
    from django.http import JsonResponse
    s = Sample.objects.select_related("patient", "project", "study").filter(code=(request.GET.get("code") or "").strip()).first()
    if not s:
        return JsonResponse({"found": False})
    studies = s.studies_list
    return JsonResponse({"found": True, "patient": s.patient.full_name if s.patient_id else "",
                         "external_id": s.patient.code if s.patient_id else "",
                         "project": " + ".join(str(x) for x in studies) if studies else (str(s.project) if s.project_id else ""), "requester": s.requester})


@login_required
@permission_required("diagnostic.add_qftrun", raise_exception=True)
def run_new(request):
    """Nouveau run ELISA en une page (modèle « Fiche résultat QuantiFERON®-TB Gold Plus ») : informations du test,
    standards (moyenne, %CV, QC), courbe calculée ou saisie, puis un bloc par patient (4 DO) ; « Générer / Imprimer »
    enregistre le run et les résultats, puis ouvre les fiches (une page A4 par patient)."""
    from django.contrib.auth import get_user_model
    from django.shortcuts import render

    users = get_user_model().objects.filter(is_active=True).order_by("first_name", "last_name", "username")
    errors, post = [], request.POST
    if request.method == "POST":
        day = reading_date(post.get("run_date")) or timezone.localdate()
        values = {}
        try:
            for i in range(1, 5):
                values[f"s{i}_mean"] = parse_decimal(post.get(f"s{i}_mean"))
                values[f"s{i}_cv"] = parse_decimal(post.get(f"s{i}_cv"))
                qc = post.get(f"s{i}_qc", "")
                values[f"s{i}_qc"] = qc if qc in ("PASS", "FAIL") else ""
            manual = post.get("manual_curve") == "on"
            slope, intercept = parse_decimal(post.get("slope")), parse_decimal(post.get("intercept"))
        except ValueError as exc:
            errors.append(f"Valeur non numérique : « {exc} »")
            manual, slope, intercept = False, None, None
        if manual and (slope is None or intercept is None):
            errors.append("Saisissez la pente et l'interception, ou décochez la saisie manuelle.")
        if not manual and any(values.get(f"s{i}_mean") is None for i in (1, 2, 3)):
            errors.append("Saisissez la DO moyenne des standards S1, S2 et S3 (ou la pente et l'interception).")
        run_id = (post.get("run_id") or "").strip()
        if run_id and QFTRun.objects.filter(run_id=run_id).exists():
            errors.append(f"Le run « {run_id} » existe déjà.")
        rows = []
        for i, code in enumerate(post.getlist("sample")):
            code = code.strip()
            ods = {n: (post.getlist(n)[i] if i < len(post.getlist(n)) else "").strip() for n in OD_FIELDS}
            if not code and not any(ods.values()):
                continue
            sample = Sample.objects.filter(code=code).first()
            if not sample:
                errors.append(f"Patient {i + 1} : échantillon « {code or '?'} » introuvable.")
            elif not all(ods.values()):
                errors.append(f"Patient {i + 1} ({code}) : saisissez les 4 DO.")
            else:
                rows.append((sample, ods))
        if not rows and not errors:
            errors.append("Ajoutez au moins un patient (n° d'échantillon et 4 DO).")
        operator = users.filter(pk=post.get("operator")).first() if (post.get("operator") or "").isdigit() else None
        if not errors:   # la courbe doit permettre de convertir les DO en UI/mL
            probe = QFTRun(manual_curve=manual, slope=slope, intercept=intercept, **values)
            if not probe.curve.slope:
                errors.append("Courbe standard incalculable : vérifiez les DO moyennes, ou la pente et l'interception.")
        if not errors:
            with transaction.atomic():
                run = QFTRun.objects.create(
                    run_id=run_id or next_run_id(day), run_date=day, operator=operator or request.user,
                    kit_lot=(post.get("kit_lot") or "").strip()[:30], notes=(post.get("notes") or "")[:2000],
                    kit_expiry=reading_date(post.get("kit_expiry")),
                    manual_curve=manual, slope=slope if manual else None, intercept=intercept if manual else None,
                    created_by=request.user, updated_by=request.user, **values)
                log(request.user, "CREATE", run)
                if run.kit_expired:
                    messages.warning(request, f"Attention : kit périmé depuis le {run.kit_expiry:%d/%m/%Y} à la date du test.")
                if not run.curve.valid:
                    messages.warning(request, "Test ELISA non valide : les fiches l'indiqueront.")
                for sample, ods in rows:
                    q = Quantiferon(sample=sample, run=run, test_date=day, performed_by=run.operator,
                                    report_date=reading_date(post.get("report_date")),
                                    created_by=request.user, updated_by=request.user,
                                    **{n: v[:10] for n, v in ods.items()})
                    q.save()   # UI/mL calculés depuis les DO et la courbe du run
                    log(request.user, "CREATE", q)
            messages.success(request, f"{run} enregistré : {len(rows)} résultat(s).")
            if post.get("action") == "save":
                return redirect(run.get_absolute_url())
            return redirect(reverse("diagnostic:qftrun_sheets", args=[run.pk]))

    patients = []
    if request.method == "POST":   # on réaffiche la saisie après une erreur
        for i, code in enumerate(post.getlist("sample")):
            patients.append({"sample": code, **{n: (post.getlist(n)[i] if i < len(post.getlist(n)) else "")
                                                for n in OD_FIELDS}})
    return render(request, "diagnostic/qft_run_new.html", {
        "errors": errors, "post": post, "users": users, "patients": patients or [{}],
        "today": timezone.localdate(), "qc_choices": QFTRun.QC_RESULTS,
        "standards": [(i, name, conc, post.get(f"s{i}_mean", ""), post.get(f"s{i}_cv", ""), post.get(f"s{i}_qc", ""))
                      for i, (name, conc) in enumerate(qft.STANDARDS, start=1)],
        "crud": next(c for c in CRUDS if c.prefix == "qftrun"),
    })
