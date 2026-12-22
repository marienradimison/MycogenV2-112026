"""SGQ / Matériels : import et export Excel de la liste des matériels.

Le fichier suit le modèle `materiel_tidy.xlsx` (une ligne par matériel, 19 colonnes). Réimporter le fichier met la
liste à jour : un matériel est retrouvé par son n° OPTIM, à défaut par son n° de série, à défaut par sa désignation
et sa salle ; les matériels absents du fichier ne sont ni modifiés ni supprimés.
"""
import base64
import io
import re

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.core.crud import log
from apps.core.models import Room
from apps.core.tabular import EMPTY, norm, parse_date, text

from .models import Equipment

# (en-tête du modèle, champ, libellé de la colonne)
COLUMNS = [
    ("designation", "name", "Désignation"),
    ("salle", "room", "Salle"),
    ("categorie", "category", "Catégorie"),
    ("numero_optim", "inventory_number", "N° OPTIM"),
    ("marque", "brand", "Marque"),
    ("modele", "model_name", "Modèle"),
    ("numero_serie", "serial_number", "N° de série"),
    ("etat", "status", "État"),
    ("dms", "commissioned_on", "DMS (mise en service)"),
    ("referent", "responsible", "Référent"),
    ("fournisseur", "supplier", "Fournisseur"),
    ("equipement_critique", "critical", "Équipement critique"),
    ("periodicite_maintenance", "maintenance_interval_months", "Périodicité maintenance"),
    ("date_derniere_maintenance", "last_maintenance", "Dernière maintenance"),
    ("date_prochaine_maintenance", "next_maintenance", "Prochaine maintenance"),
    ("periodicite_etalonnage_qualification", "calibration_interval_months", "Périodicité étalonnage / qualification"),
    ("date_dernier_etalonnage_qualification", "last_calibration", "Dernier étalonnage / qualification"),
    ("date_prochain_etalonnage_qualification", "next_calibration", "Prochain étalonnage / qualification"),
    ("remarques", "notes", "Remarques"),
]
# autres intitulés acceptés (fichier « materiel.xlsx » aux en-têtes lisibles, variantes courantes)
ALIASES = {
    "n_optim": "numero_optim", "optim": "numero_optim", "n_inventaire": "numero_optim",
    "n_d_inventaire": "numero_optim", "numero_inventaire": "numero_optim",
    "n_de_serie": "numero_serie", "n_serie": "numero_serie", "numero_de_serie": "numero_serie",
    "date_mise_en_service": "dms", "mise_en_service": "dms", "date_de_mise_en_service": "dms",
    "critique": "equipement_critique", "fournisseur_maintenance": "fournisseur",
    "derniere_maintenance": "date_derniere_maintenance", "prochaine_maintenance": "date_prochaine_maintenance",
    "periodicite_etalonnage": "periodicite_etalonnage_qualification",
    "dernier_etalonnage_qualification": "date_dernier_etalonnage_qualification",
    "prochain_etalonnage_qualification": "date_prochain_etalonnage_qualification",
    "dernier_etalonnage": "date_dernier_etalonnage_qualification",
    "prochain_etalonnage": "date_prochain_etalonnage_qualification",
    "remarque": "remarques", "observations": "remarques", "commentaires": "remarques",
}
REQUIRED = ("designation", "salle")
MAX_BYTES = 5 * 1024 * 1024
SESSION_KEY = "equipment_import"

STATUS_WORDS = [  # (mots normalisés, état)
    (("reforme", "rebut", "declasse"), "RETIRED"),
    (("quarantaine", "hors_usage"), "QUARANTINE"),
    (("panne", "hors_service", "defectueux", "hs", "non_fonctionnel", "en_arret"), "DOWN"),
    (("maintenance", "reparation"), "MAINT"),
    (("service", "fonctionnel", "ok", "bon", "operationnel", "marche", "actif"), "OK"),
]
CATEGORY_WORDS = [
    (("psm", "hotte", "poste_de_securite", "securite_microbiologique"), "PSM"),
    (("centrifug",), "CENTRIF"),
    (("etuve", "incubat", "bain_marie"), "INCUB"),
    (("refrigerat", "congelat", "frigo", "chambre_froide"), "COLD"),
    (("microscop",), "MICRO"),
    (("automate", "analyseur", "genexpert", "mgit", "lecteur_elisa", "elisa"), "ANALYZER"),
    (("thermocycl", "pcr"), "PCR"),
    (("sequenc", "minion", "miseq", "illumina", "nanopore"), "SEQ"),
    (("autoclave",), "AUTOCLAVE"),
    (("balance",), "BALANCE"),
    (("pipet", "petit_materiel", "vortex", "agitateur"), "PIPETTE"),
    (("extincteur", "douche", "lave_oeil", "securite"), "SAFETY"),
    (("informatique", "ordinateur", "imprimante", "onduleur", "ecran"), "IT"),
    (("mobilier", "table", "chaise", "armoire", "paillasse"), "FURNITURE"),
]
PERIOD_WORDS = {"mensuel": 1, "mensuelle": 1, "bimestriel": 2, "bimestrielle": 2, "trimestriel": 3,
                "trimestrielle": 3, "semestriel": 6, "semestrielle": 6, "annuel": 12, "annuelle": 12,
                "bisannuel": 24, "bisannuelle": 24, "biennal": 24, "biennale": 24}


def parse_months(value):
    """12, « 6 mois », « 1 an », « Annuelle », « 2 semaines »… → (mois, erreur)."""
    if value in (None, ""):
        return None, None
    if isinstance(value, (int, float)):
        return (int(value), None) if value > 0 else (None, None)
    s = norm(value)
    if s in EMPTY:
        return None, None
    if s in PERIOD_WORDS:
        return PERIOD_WORDS[s], None
    m = re.fullmatch(r"(\d+)(?:_?(mois|m|ans?|annees?|semaines?|jours?|j))?", s)
    if m:
        n, unit = int(m.group(1)), m.group(2) or "mois"
        if unit.startswith(("an", "annee")):
            return n * 12, None
        if unit.startswith("semaine"):
            return max(1, round(n / 4.345)), None
        if unit in ("j",) or unit.startswith("jour"):
            return max(1, round(n / 30.4)), None
        return n, None
    return None, f"périodicité « {text(value)} » non reconnue (ex. 6 mois, 1 an, annuelle)"


def match_choice(value, choices, words):
    """Code d'après le code, le libellé ou des mots-clés ; None si inconnu."""
    n = norm(value)
    for code, label in choices:
        if n in (norm(code), norm(label)):
            return code
    for keys, code in words:
        if any(k == n or k in n.split("_") or (len(k) > 3 and k in n) for k in keys):
            return code
    return None


def parse_bool(value):
    return norm(value) in ("oui", "o", "x", "yes", "y", "1", "true", "vrai", "critique")


class Lookup:
    """Salles et utilisateurs, chargés une fois."""

    def __init__(self):
        self.rooms = {}
        for r in Room.objects.all():
            for key in (r.number, r.name, f"{r.number} {r.name}", f"salle {r.number}"):
                if norm(key):
                    self.rooms.setdefault(norm(key), r)
        self.users = {}
        for u in get_user_model().objects.all():
            for key in (u.username, f"{u.first_name} {u.last_name}", f"{u.last_name} {u.first_name}",
                        u.get_full_name()):
                if norm(key):
                    self.users.setdefault(norm(key), u)

    def room(self, value):
        n = norm(value)
        return self.rooms.get(n) or self.rooms.get(re.sub(r"^salle_", "", n))

    def user(self, value):
        return self.users.get(norm(value))


def read_rows(data):
    """Lignes du classeur : (n° de ligne Excel, {en-tête normalisé: valeur}), et erreurs bloquantes."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception:
        return [], ["Fichier illisible : enregistrez-le au format Excel (.xlsx)."]
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        for i, row in enumerate(rows[:10]):
            heads = [ALIASES.get(norm(c), norm(c)) for c in row]
            if "designation" in heads:
                missing = [h for h in REQUIRED if h not in heads]
                if missing:
                    return [], [f"Colonne(s) manquante(s) : {', '.join(missing)}."]
                known = {key for key, *_ in COLUMNS}
                out = []
                for j, r in enumerate(rows[i + 1:], start=i + 2):
                    if not any(text(c) for c in r):
                        continue
                    out.append((j, {h: r[k] for k, h in enumerate(heads) if h in known and k < len(r)}))
                return out, []
    return [], ["Aucune colonne « designation » trouvée dans les 10 premières lignes du fichier."]


def analyse(data):
    """Prévisualisation : une entrée par ligne (action create / update / same / error), et erreurs de fichier."""
    rows, errors = read_rows(data)
    if errors:
        return [], errors
    lookup, seen, result = Lookup(), {}, []
    for line, cells in rows:
        errs, warns, v = [], [], {}
        v["name"] = text(cells.get("designation"))[:150]
        if not v["name"]:
            errs.append("désignation vide")
        room_text = text(cells.get("salle"))
        v["room"] = lookup.room(room_text) if room_text else None
        if not room_text:
            errs.append("salle vide")
        elif v["room"] is None:
            errs.append(f"salle « {room_text} » inconnue (à créer dans SGQ → Accès aux salles)")
        cat = text(cells.get("categorie"))
        v["category"] = match_choice(cat, Equipment.CATEGORIES, CATEGORY_WORDS) if cat else "OTHER"
        if v["category"] is None:
            v["category"] = "OTHER"
            warns.append(f"catégorie « {cat} » inconnue : « Autre »")
        for key, field, max_len in (("numero_optim", "inventory_number", 60), ("marque", "brand", 80),
                                    ("modele", "model_name", 80), ("numero_serie", "serial_number", 80),
                                    ("fournisseur", "supplier", 150)):
            v[field] = text(cells.get(key))[:max_len]
        v["notes"] = text(cells.get("remarques"))
        status = text(cells.get("etat"))
        v["status"] = match_choice(status, Equipment.STATUS, STATUS_WORDS) if status else "OK"
        if v["status"] is None:
            v["status"] = "OK"
            warns.append(f"état « {status} » inconnu : « En service »")
        v["critical"] = parse_bool(cells.get("equipement_critique"))
        ref = text(cells.get("referent"))
        v["responsible"] = lookup.user(ref) if ref else None
        v["responsible_name"] = "" if v["responsible"] or not ref else ref[:120]
        if ref and not v["responsible"]:
            warns.append(f"référent « {ref} » sans compte MYCOGEN : nom gardé tel quel")
        for key, field in (("dms", "commissioned_on"), ("date_derniere_maintenance", "last_maintenance"),
                           ("date_prochaine_maintenance", "next_maintenance"),
                           ("date_dernier_etalonnage_qualification", "last_calibration"),
                           ("date_prochain_etalonnage_qualification", "next_calibration")):
            v[field], err = parse_date(cells.get(key))
            if err:
                errs.append(err)
        for key, field in (("periodicite_maintenance", "maintenance_interval_months"),
                           ("periodicite_etalonnage_qualification", "calibration_interval_months")):
            v[field], err = parse_months(cells.get(key))
            if err:
                errs.append(err)
        # matériel existant : n° OPTIM, puis n° de série, puis désignation + salle
        if v["inventory_number"]:
            key, qs = ("optim", norm(v["inventory_number"])), Equipment.objects.filter(
                inventory_number__iexact=v["inventory_number"])
        elif v["serial_number"]:
            key, qs = ("serie", norm(v["serial_number"])), Equipment.objects.filter(
                serial_number__iexact=v["serial_number"])
        else:
            key, qs = ("nom", norm(v["name"]), getattr(v["room"], "pk", None)), Equipment.objects.filter(
                name__iexact=v["name"], room=v["room"]) if v["room"] else Equipment.objects.none()
        if key in seen:
            errs.append(f"même matériel que la ligne {seen[key]}")
        seen.setdefault(key, line)
        found = list(qs[:2])
        if len(found) > 1:
            errs.append("plusieurs matériels de MYCOGEN correspondent : identifiant à préciser")
        obj = found[0] if len(found) == 1 else None
        changes = {}
        if obj and not errs:
            for field, value in v.items():
                if field in ("next_maintenance",) and v["last_maintenance"] and v["maintenance_interval_months"]:
                    continue   # recalculée à l'enregistrement
                if field in ("next_calibration",) and v["last_calibration"] and v["calibration_interval_months"]:
                    continue
                if getattr(obj, field) != value:
                    changes[field] = value
        action = "error" if errs else ("create" if obj is None else ("update" if changes else "same"))
        result.append({"line": line, "values": v, "obj": obj, "action": action, "errors": errs,
                       "warnings": warns, "changes": changes,
                       "changed_labels": [Equipment._meta.get_field(f).verbose_name for f in changes]})
    return result, []


def apply(rows, user):
    counts = {"create": 0, "update": 0}
    with transaction.atomic():
        for r in rows:
            if r["action"] == "create":
                obj = Equipment(**r["values"], created_by=user, updated_by=user)
                obj.save()
                log(user, "CREATE", obj, {"import": "Excel"})
            elif r["action"] == "update":
                obj = r["obj"]
                for field, value in r["changes"].items():
                    setattr(obj, field, value)
                obj.updated_by = user
                obj.save()
                log(user, "UPDATE", obj, {f: str(v) for f, v in r["changes"].items()} | {"import": "Excel"})
            else:
                continue
            counts[r["action"]] += 1
    return counts


@login_required
@permission_required(("quality.add_equipment", "quality.change_equipment"), raise_exception=True)
def equipment_import(request):
    rows, errors = [], []
    if request.method == "POST" and request.POST.get("action") == "confirm":
        data = request.session.get(SESSION_KEY)
        if not data:
            messages.error(request, "Fichier à importer introuvable : déposez-le à nouveau.")
            return redirect("quality:equipment_import")
        rows, errors = analyse(base64.b64decode(data))
        if not errors:
            counts = apply(rows, user=request.user)
            request.session.pop(SESSION_KEY, None)
            skipped = sum(r["action"] == "error" for r in rows)
            messages.success(request, f"Import terminé : {counts['create']} matériel(s) ajouté(s), "
                                      f"{counts['update']} mis à jour"
                                      + (f", {skipped} ligne(s) en erreur ignorée(s)." if skipped else "."))
            return redirect("quality:equipment_list")
    elif request.method == "POST":
        upload = request.FILES.get("file")
        if not upload:
            errors.append("Choisissez un fichier Excel (.xlsx).")
        elif upload.size > MAX_BYTES:
            errors.append("Fichier trop volumineux (5 Mo au plus).")
        else:
            data = upload.read()
            rows, errors = analyse(data)
            if not errors:
                request.session[SESSION_KEY] = base64.b64encode(data).decode()
    counts = {a: sum(r["action"] == a for r in rows) for a in ("create", "update", "same", "error")}
    in_file = {r["obj"].pk for r in rows if r["obj"]}
    absent = Equipment.objects.exclude(pk__in=in_file).count() if rows else 0
    return render(request, "quality/equipment_import.html", {
        "rows": rows, "errors": errors, "counts": counts, "absent": absent,
        "filename": getattr(request.FILES.get("file"), "name", ""),
        "can_apply": bool(rows) and (counts["create"] or counts["update"]),
    })


def cell_value(obj, field):
    value = getattr(obj, field)
    if field == "room":
        return value.number if value else ""
    if field == "category":
        return obj.get_category_display()
    if field == "status":
        return obj.get_status_display()
    if field == "critical":
        return "Oui" if value else "Non"
    if field == "responsible":
        return value.get_full_name() or value.username if value else obj.responsible_name
    if field.endswith("_months"):
        return f"{value} mois" if value else ""
    return value if value is not None else ""


@login_required
@permission_required("quality.view_equipment", raise_exception=True)
def equipment_export(request):
    """Liste des matériels au format du modèle d'import (?vide=1 : modèle vide)."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "materiel"
    ws.append([key for key, *_ in COLUMNS])
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF0")
    if not request.GET.get("vide"):
        for obj in Equipment.objects.select_related("room", "responsible").order_by("room__number", "name"):
            ws.append([cell_value(obj, field) for _, field, _ in COLUMNS])
    for i, (key, field, _) in enumerate(COLUMNS, start=1):
        width = max([len(key)] + [len(str(c.value or "")) for c in ws[get_column_letter(i)][1:200]])
        ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 12), 45)
        if field in ("commissioned_on", "last_maintenance", "next_maintenance", "last_calibration",
                     "next_calibration"):
            for c in ws[get_column_letter(i)][1:]:
                c.number_format = "DD/MM/YYYY"
    ws.freeze_panes = "B2"
    buf = io.BytesIO()
    wb.save(buf)
    name = "materiel_modele.xlsx" if request.GET.get("vide") else f"materiel_{timezone.localdate():%Y-%m-%d}.xlsx"
    resp = HttpResponse(buf.getvalue(),
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp
