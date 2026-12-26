from datetime import timedelta

from django import forms
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone

from apps.core.crud import Crud, field_label
from apps.core.forms import LimsModelForm, lims_formfield

from .models import SOON_DAYS, Equipment, NonConformity, QualityDocument, RoomAccess


class AccessForm(LimsModelForm):
    class Meta:
        model = RoomAccess
        fields = ["room", "user", "person_name", "function", "level", "granted_on", "expires_on",
                  "training_on", "granted_by", "revoked", "notes"]
        formfield_callback = lims_formfield


class DocumentForm(LimsModelForm):
    """« En vigueur » n'est pas proposé : un document le devient par l'approbation signée."""

    class Meta:
        model = QualityDocument
        fields = ["reference", "title", "category", "version", "status", "file", "summary", "author", "reviewer",
                  "distribution", "effective_on", "next_review", "notes"]
        formfield_callback = lims_formfield

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep = {"DRAFT", "REVIEW", "VALID", "ARCHIVED"} | ({"APPROVED"} if self.instance.status == "APPROVED" else set())
        self.fields["status"].choices = [c for c in QualityDocument.STATUS if c[0] in keep]


class NonConformityForm(LimsModelForm):
    """Rubriques du formulaire MYC-FIC 001/02. La déclaration (actions correctives et préventives comprises) est
    ouverte à tous ; la vérification et la clôture n'apparaissent qu'à la modification, réservée à la qualité (SL, RQ/CQ, CDS)."""

    SECTIONS = [
        ("Déclaration", ["detected_on", "reported_by", "process", "category", "source_other"]),
        ("Description et cause", ["description", "root_cause", "severity"]),
        ("Actions immédiates", ["immediate_taken", "immediate_by", "immediate_on", "immediate_action"]),
        ("Actions correctives et préventives (AC / AP)", ["corrective_action", "preventive_action", "due_on",
                                                          "assigned_to"]),
        ("Compléments (facultatif)", ["sample", "equipment", "item_reference", "attachment"]),
    ]
    TREATMENT = [
        ("Vérification et contrôle de remise en conformité", ["verification_action", "verified_by",
                                                              "verification_result", "verified_on"]),
        ("Suivi", ["status", "closed_on"]),
    ]

    immediate_taken = forms.TypedChoiceField(label="Action immédiate", choices=[("False", "Non"), ("True", "Oui")],
                                             coerce=lambda v: v == "True", empty_value=False, required=False)

    class Meta:
        model = NonConformity
        fields = ["detected_on", "reported_by", "process", "category", "source_other", "description", "root_cause",
                  "severity", "immediate_taken", "immediate_by", "immediate_on", "immediate_action", "sample",
                  "equipment", "item_reference", "attachment", "corrective_action", "preventive_action", "due_on",
                  "assigned_to", "verification_action", "verified_by", "verification_result", "verified_on",
                  "status", "closed_on"]
        formfield_callback = lims_formfield

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:   # nouvelle déclaration : pas encore de traitement
            for _, names in self.TREATMENT:
                for name in names:
                    del self.fields[name]
            self.initial["immediate_by"] = self.initial.get("immediate_by") or self.initial.get("reported_by")
            self.initial["immediate_on"] = self.initial.get("immediate_on") or timezone.localdate()

    def sections(self):
        for title, names in self.SECTIONS + self.TREATMENT:
            fields = [self[n] for n in names if n in self.fields]
            if fields:
                yield title, fields

    def clean(self):
        data = super().clean()
        text = {k: (data.get(k) or "").strip() for k in ("source_other", "immediate_action", "corrective_action",
                                                         "preventive_action")}
        if data.get("category") == "OTHER":
            if not text["source_other"]:
                self.add_error("source_other", "Précisez la source de la non-conformité.")
        else:
            data["source_other"] = ""
        if data.get("immediate_taken"):
            if not text["immediate_action"]:
                self.add_error("immediate_action", "Indiquez l'action immédiate réalisée.")
        else:   # « Non » : les champs masqués ne sont pas conservés
            data["immediate_action"], data["immediate_by"], data["immediate_on"] = "", None, None
        if data.get("status") == "CLOSED" and not (text["corrective_action"] or text["preventive_action"]):
            self.add_error("corrective_action", "Indiquez l'action corrective ou préventive avant de clôturer.")
        return data

    def save(self, commit=True):
        if self.instance.validated_at and self.changed_data:   # la signature portait sur l'ancien contenu
            self.instance.validated_by = self.instance.validated_at = None
        return super().save(commit)


def nonconformity_context(obj, request):
    hidden = {"id", "code", "created_by", "updated_by", "created_at", "updated_at"} | (set() if obj.title else {"title"})
    names = ["code"] + [f.name for f in obj._meta.concrete_fields if f.name not in hidden]
    return {"details": [(field_label(NonConformity, n), n) for n in names],
            "can_sign": obj.can_be_validated and request.user.has_perm("quality.change_nonconformity")}


def document_context(obj, request):
    from apps.core.signature import caption, signature_html
    return {
        "approver_signature": signature_html(obj.approved_by) if obj.approved_at else "",
        "approver_caption": caption(obj.approved_by) if obj.approved_by else "",
        "can_approve": request.user.has_perm("quality.approve_qualitydocument") and obj.status in QualityDocument.APPROVABLE,
        "my_signature": signature_html(request.user),
        "versions": QualityDocument.objects.filter(reference=obj.reference).exclude(pk=obj.pk).order_by("-version"),
    }


ROOM_LINKS = [("Accès aux salles", "quality:access_list", "bi-person-badge"), ("Salles", "core:room_list", "bi-door-open"),
              ("Plan de masse", "core:floorplan", "bi-map")]

CRUDS = [
    Crud(
        NonConformity, "nonconformity",
        fields=NonConformityForm.Meta.fields,
        form_class=NonConformityForm,
        form_template="quality/nonconformity_form.html",
        detail_template="quality/nonconformity_detail.html",
        extra_context=nonconformity_context,
        list_display=["code", "detected_on", ("label", "Description"), "category", "severity", "process",
                      "reported_by", "status", "due_on"],
        search_fields=["code", "title", "description", "process", "item_reference", "sample__code", "equipment__name",
                       "reported_by__last_name", "reported_by__first_name", "reported_by__username"],
        list_filter=["status", "category", "severity"],
        date_filters=["detected_on"],
        year_field="detected_on",   # année de constat (l'échantillon concerné est facultatif)
        icon="bi-exclamation-triangle",
    ),
    Crud(
        QualityDocument, "document",
        fields=DocumentForm.Meta.fields,
        form_class=DocumentForm,
        list_display=["reference", "title", "category", "version", "status", "effective_on", "next_review",
                      "approved_by"],
        search_fields=["reference", "title", "summary", "distribution"],
        list_filter=["category", "status"],
        icon="bi-file-earmark-text",
        detail_template="quality/document_detail.html",
        extra_context=document_context,
    ),
    Crud(
        Equipment, "equipment",
        fields=["room", "name", "category", "inventory_number", "brand", "model_name", "serial_number", "status",
                "critical", "commissioned_on", "responsible", "responsible_name", "supplier",
                "maintenance_interval_months",
                "last_maintenance", "next_maintenance", "calibration_interval_months", "last_calibration",
                "next_calibration", "notes"],
        list_display=["name", "room", "category", "inventory_number", "status", "next_maintenance",
                      "next_calibration", ("referent_display", "Référent")],
        search_fields=["name", "inventory_number", "serial_number", "brand", "model_name", "room__number"],
        list_filter=["status", "category", "room", "critical"],
        icon="bi-tools",
        header_links=[("Surveillance des matériels", "quality:monitoring", "bi-shield-check"),
                      ("Importer / exporter (Excel)", "quality:equipment_import", "bi-file-earmark-excel")],
    ),
    Crud(
        RoomAccess, "access",
        fields=AccessForm.Meta.fields,
        form_class=AccessForm,
        list_display=[("person", "Personne"), "room", "function", "level", "granted_on", "expires_on",
                      "training_on", "revoked"],
        search_fields=["user__last_name", "user__first_name", "user__username", "person_name", "function",
                       "room__number", "room__name"],
        list_filter=["room", "level", "revoked"],
        icon="bi-person-badge",
        header_links=ROOM_LINKS[1:],
    ),
]


@login_required
@permission_required("quality.view_equipment", raise_exception=True)
def monitoring(request):
    """Tableau de surveillance du responsable matériel et qualité."""
    today = timezone.localdate()
    soon = today + timedelta(days=SOON_DAYS)
    eq = Equipment.objects.exclude(status="RETIRED").select_related("room", "responsible")
    acc = RoomAccess.objects.filter(revoked=False).select_related("room", "user")
    sections = [
        ("danger", "bi-exclamation-octagon", "Matériels en panne ou hors usage",
         eq.filter(status__in=["DOWN", "QUARANTINE"]), "equipment"),
        ("danger", "bi-wrench-adjustable", "Maintenances en retard", eq.filter(next_maintenance__lt=today), "equipment"),
        ("danger", "bi-rulers", "Étalonnages / qualifications en retard", eq.filter(next_calibration__lt=today), "equipment"),
        ("warning", "bi-calendar-event", f"Maintenances dans les {SOON_DAYS} jours",
         eq.filter(next_maintenance__gte=today, next_maintenance__lte=soon), "equipment"),
        ("warning", "bi-calendar-check", f"Étalonnages dans les {SOON_DAYS} jours",
         eq.filter(next_calibration__gte=today, next_calibration__lte=soon), "equipment"),
        ("warning", "bi-gear", "Matériels en maintenance", eq.filter(status="MAINT"), "equipment"),
        ("danger", "bi-person-x", "Accès expirés (non révoqués)", acc.filter(expires_on__lt=today), "access"),
        ("warning", "bi-person-exclamation", f"Accès expirant dans les {SOON_DAYS} jours",
         acc.filter(expires_on__gte=today, expires_on__lte=soon), "access"),
        ("info", "bi-mortarboard", "Accès sans formation enregistrée", acc.filter(training_on__isnull=True), "access"),
        ("info", "bi-question-circle", "Matériels critiques sans échéance de maintenance",
         eq.filter(critical=True, next_maintenance__isnull=True), "equipment"),
    ]
    from apps.diagnostic.models import TemperatureLog
    temps = [t for t in TemperatureLog.objects.filter(measured_at__gte=timezone.now() - timedelta(days=7))
             .select_related("incubator", "incubator__room") if t.out_of_range]
    sections.insert(3, ("danger", "bi-thermometer-high", "Températures d'étuve hors plage (7 jours)", temps, "temperature"))
    sections = [(lvl, icon, title, list(qs[:200]), kind) for lvl, icon, title, qs, kind in sections]  # noqa: E501
    from apps.core.models import Room
    rooms = Room.objects.filter(active=True).order_by("number")
    stats = {
        "equipment": eq.count(), "ok": eq.filter(status="OK").count(),
        "alerts": sum(len(rows) for lvl, _, _, rows, _ in sections if lvl == "danger"),
        "accesses": acc.filter(Q(expires_on__isnull=True) | Q(expires_on__gte=today)).count(),
        "rooms_without_access": rooms.exclude(accesses__revoked=False).count(),
    }
    return render(request, "quality/monitoring.html", {"sections": sections, "stats": stats, "today": today})


SGQ_TABS = [
    ("methodes", "Performance par méthode", "bi-table"),
    ("concordances", "Concordances", "bi-intersect"),
    ("globale", "Performance globale (DT)", "bi-bullseye"),
    ("delais", "Délais de rendu", "bi-stopwatch"),
    ("definitions", "Définitions", "bi-book"),
]


@login_required
@permission_required("quality.view_sgq", raise_exception=True)
def sgq(request):
    """SGQ — statistiques d'activité et indicateurs de performance du laboratoire, par mois."""
    import csv

    from django.http import HttpResponse
    from django.urls import reverse

    from apps.core.models import AnalysisCode, Sample
    from apps.research.models import Project

    from . import sgq as engine

    today = timezone.localdate()
    first = Sample.objects.order_by("received_at").values_list("received_at", flat=True).first()
    years = list(range(today.year, min(timezone.localtime(first).year if first else today.year, today.year) - 1, -1))
    try:
        year = int(request.GET.get("annee") or today.year)
    except ValueError:
        year = today.year
    if year not in years:
        year = today.year
    projects = Project.objects.order_by("code")
    project = projects.filter(pk=request.GET.get("projet")).first() if (request.GET.get("projet") or "").isdigit() else None
    validated_only = request.GET.get("valides") == "1"
    data = engine.compute(year, project, validated_only)

    if request.GET.get("export") == "csv":
        name = f"SGQ_{year}{'_' + project.code if project else ''}{'_valides' if validated_only else ''}.csv"
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{name}"'
        resp.write("﻿")  # BOM UTF-8 : Excel affiche correctement les accents
        w = csv.writer(resp, delimiter=";", lineterminator="\r\n")
        for row in engine.csv_rows(data, year):
            w.writerow(row)
        return resp

    tab = request.GET.get("onglet") if request.GET.get("onglet") in dict((k, 1) for k, *_ in SGQ_TABS) else "methodes"
    params = request.GET.copy()
    params.pop("export", None)
    tabs = []
    for key, label, icon in SGQ_TABS:
        params["onglet"] = key
        tabs.append((key, label, icon, f"?{params.urlencode()}", key == tab))
    params["onglet"] = tab
    params["export"] = "csv"
    return render(request, "quality/sgq.html", {
        "data": data, "year": year, "years": years, "projects": projects, "project": project,
        "validated_only": validated_only, "tab": tab, "tabs": tabs, "months": engine.MONTHS,
        "method_tables": [t for t in data["tables"] if not t["dual"]],
        "concordance_tables": [t for t in data["tables"] if t["dual"]],
        "export_url": f"{reverse('quality:sgq')}?{params.urlencode()}",
        "library_codes": AnalysisCode.objects.filter(active=True, code__in=engine.GLOSSARY).order_by("order"),
    })


@login_required
@permission_required("quality.approve_qualitydocument", raise_exception=True)
def document_approve(request, pk):
    """Approbation signée d'un document qualité (POST) : il passe « en vigueur », l'ancienne version est archivée."""
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from apps.core.crud import log

    doc = get_object_or_404(QualityDocument, pk=pk)
    if request.method != "POST":
        return redirect(doc.get_absolute_url())
    if doc.status not in QualityDocument.APPROVABLE:
        messages.warning(request, "Ce document n'est pas en attente d'approbation.")
    elif not doc.file:
        messages.error(request, "Ajoutez le fichier du document avant de l'approuver.")
    else:
        doc.approve(request.user, request.POST.get("comment", ""))
        log(request.user, "VALIDATE", doc, {"statut": "En vigueur", "commentaire": doc.approval_comment})
        messages.success(request, f"« {doc} » approuvé et signé : il est en vigueur.")
    return redirect(doc.get_absolute_url())


@login_required
@permission_required("quality.view_nonconformity", raise_exception=True)
def nonconformity_sheet(request, pk):
    """Fiche de non-conformité remplie, au format du formulaire MYC-FIC 001/02 (HTML imprimable ou PDF)."""
    from django.shortcuts import get_object_or_404

    from apps.core.pdf import render_document

    nc = get_object_or_404(NonConformity.objects.select_related(
        "reported_by", "immediate_by", "assigned_to", "verified_by", "validated_by", "sample", "equipment"), pk=pk)
    labels = dict(NonConformity.SOURCES)
    columns = [["BUILDING", "SAMPLE", "FORM", "EQUIPMENT"], ["SUPPLY", "REAGENT", "IT", "PROCEDURE"],
               ["CLAIM", "AUDIT_INT", "AUDIT_EXT", "IMPROVEMENT"]]
    ctx = {
        "nc": nc, "back_url": nc.get_absolute_url(),
        "sources": [[(labels[c], c == nc.category) for c in col] for col in columns],
        "risks": [(label, code == nc.severity) for code, label in NonConformity.RISKS],
        "results": [(label, code == nc.verification_result) for code, label in NonConformity.VERIFICATION],
        # la signature d'une personne n'est apposée que si elle a elle-même saisi la déclaration
        "sign_immediate": bool(nc.immediate_by_id and nc.immediate_by_id == nc.created_by_id),
    }
    return render_document(request, "documents/nonconformity_sheet.html", ctx, f"Fiche_{nc.code}.pdf")


@login_required
@permission_required("quality.change_nonconformity", raise_exception=True)
def nonconformity_validate(request, pk):
    """Validation signée du superviseur (POST), une fois la fiche clôturée ou non retenue."""
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from apps.core.crud import log

    nc = get_object_or_404(NonConformity, pk=pk)
    if request.method == "POST":
        if nc.can_be_validated:
            nc.validate(request.user)
            log(request.user, "VALIDATE", nc, {"statut": nc.get_status_display()})
            messages.success(request, f"Fiche {nc.code} validée et signée.")
        else:
            messages.warning(request, "Cette fiche est déjà validée, ou son traitement n'est pas terminé.")
    return redirect(nc.get_absolute_url())
