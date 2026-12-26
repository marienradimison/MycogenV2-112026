"""Import d'échantillons (et de leurs résultats) depuis un fichier Excel ou CSV au format de l'export des échantillons.

Fichiers modèles : `echantillons.xlsx` (26 colonnes : patient et échantillon) et `echantillons-res.xlsx` (mêmes
colonnes + résultats de toutes les analyses). « NA » ou une cellule vide = non renseigné.

- Un échantillon est reconnu par son n° (ex. 2026-0001 ; l'ancien format 26-0001 est accepté) : il est mis à jour avec les valeurs renseignées du fichier
  (les cellules vides ou « NA » ne modifient rien) ; sinon il est créé avec son patient.
- Patient d'un nouvel échantillon : même identifiant externe et même nom, à défaut même nom et même date de
  naissance ; sinon un nouveau patient est créé.
- La colonne « Région » (région de la provenance / CDT dans l'export) n'est pas importée.
- Résultats : créés au statut « Saisi » (à valider dans MYCOGEN) ; un résultat non validé de la même analyse est mis
  à jour ; un résultat déjà validé n'est jamais modifié. WGS : non importé (pipeline à préciser dans MYCOGEN).
"""
import base64
import re
from datetime import datetime, time

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone

from .crud import log
from .models import Facility, Patient, Sample
from .sample_export import CULTURE, DST_RS, GX_MTB, GX_RIF, IDENT, XDR_FIELDS, XDR_RS, columns, upper
from .status import refresh_status
from .tabular import is_empty, norm, parse_date, parse_decimal, read_table, text

MAX_BYTES = 10 * 1024 * 1024
SESSION_KEY = "sample_import"
FILE_KEY = "sample_import_name"


def rev(mapping, *extra):
    """{valeur exportée normalisée: code} (+ correspondances supplémentaires)."""
    out = {norm(v): k for k, v in mapping.items()}
    for e in extra:
        out.update({norm(k): v for k, v in e.items()})
    return out


MTB = rev(GX_MTB, {"tres faible": "VERY_LOW", "faible": "LOW", "traces": "TRACE", "non detecte": "NOT_DETECTED",
                   "mtb non detecte": "NOT_DETECTED", "detecte trace": "TRACE", "detecte tres bas": "VERY_LOW",
                   "detecte bas": "LOW", "detecte moyen": "MEDIUM", "detecte eleve": "HIGH",
                   "detecte tres eleve": "VERY_HIGH", "invalide erreur": "INVALID"})
RIF = rev(GX_RIF, {"resistant": "DETECTED", "sensible": "NOT_DETECTED", "detectee resistant": "DETECTED",
                   "non detectee sensible": "NOT_DETECTED", "indetermine": "INDETERMINATE"})
XDR = rev(XDR_RS, {"detectee": "DETECTED", "non detectee": "NOT_DETECTED", "r": "DETECTED", "s": "NOT_DETECTED"})
CULT = rev(CULTURE, {"positive": "POSITIVE", "negative": "NEGATIVE", "contaminee": "CONTAMINATED",
                     "en cours": "PENDING"})
IDS = rev(IDENT, {"mtbc": "MTBC", "ntm": "NTM", "non mtbc": "NON_MTBC"})
DST_RES = {k: v for k, v in rev(DST_RS, {"r": "R", "s": "S", "i": "I", "nf": "NF"}).items() if v != "NA"}
POSNEG = {"positif": "POS", "pos": "POS", "positive": "POS", "negatif": "NEG", "neg": "NEG", "negative": "NEG",
          "indetermine": "IND", "invalide": "IND", "erreur": "IND"}
QUANT = {"100": "1+", "1+": "1+", "200": "2+", "2+": "2+", "300": "3+", "3+": "3+"}
SEX = {"m": "M", "masculin": "M", "homme": "M", "h": "M", "f": "F", "feminin": "F", "femme": "F"}


def _choice(value, choices):
    n = norm(value)
    for code, label in choices:
        if n in (norm(code), norm(label)):
            return code
    return None


class Row:
    """Une ligne du fichier : valeurs lues, erreurs, avertissements."""

    def __init__(self, line, cells):
        self.line, self.cells = line, cells
        self.errors, self.warnings = [], []

    def get(self, header):
        v = self.cells.get(norm(header))
        return "" if is_empty(v) else text(v)

    def raw(self, header):
        v = self.cells.get(norm(header))
        return None if is_empty(v) else v

    def date(self, header):
        d, err = parse_date(self.raw(header))
        if err:
            self.errors.append(f"{header} : {err}")
        return d

    def decimal(self, header):
        d, err = parse_decimal(self.raw(header))
        if err:
            self.errors.append(f"{header} : {err}")
        return d


class Lookups:
    def __init__(self):
        from apps.research.models import Project
        self.facilities = {}
        for f in Facility.objects.all():
            for key in (f.code, f.name, f"{f.code} {f.name}"):
                self.facilities.setdefault(norm(key), f)
        self.projects = {norm(p.code): p for p in Project.objects.prefetch_related("studies", "cases")}

    def facility(self, value):
        return self.facilities.get(norm(value))


# --------------------------------------------------------------------------- échantillon et patient

def sample_values(row, lk):
    """Valeurs de l'échantillon renseignées dans le fichier (seulement les colonnes non vides)."""
    v = {}
    if row.get("Hôte"):
        v["host"] = row.get("Hôte")[:60]
    stype = row.get("Type de prélèvement")
    if stype:
        m = re.fullmatch(r"(.+?) \((.+)\)", stype)   # « Crachat (2 mL) » : type (précision)
        code = _choice(stype, Sample.TYPES) or (m and _choice(m.group(1), Sample.TYPES))
        if code:
            v["sample_type"] = code
            if m and not _choice(stype, Sample.TYPES):
                v["type_detail"] = m.group(2)[:120]
        else:
            v["sample_type"], v["type_detail"] = "OTHER", stype[:120]
            row.warnings.append(f"type « {stype} » inconnu : « Autres » (précision : {stype})")
    if row.get("Forme"):
        site = _choice(row.get("Forme"), Sample.TB_SITES)
        if site:
            v["tb_site"] = site
        else:
            row.warnings.append(f"forme « {row.get('Forme')} » inconnue : ignorée")
    for header, field, n in (("Aspect", "aspect", 60), ("Prescripteur", "requester", 150),
                             ("Contact Prescripteur", "requester_contact", 120)):
        if row.get(header):
            v[field] = row.get(header)[:n]
    if row.raw("Volume (mL)") is not None:
        v["volume_ml"] = row.decimal("Volume (mL)")
    collected = row.date("Date de prélèvement")
    if collected:
        v["collected_at"] = timezone.make_aware(datetime.combine(collected, time(0, 0)))
    received = row.date("Date de réception")
    if received:
        v["received_at"] = timezone.make_aware(datetime.combine(received, time(0, 0)))
    prov = row.get("Provenance / CDT")
    if prov:
        fac = lk.facility(prov) or lk.facility(re.split(r" [—–-] ", prov)[0])
        if fac:
            v["facility"] = fac
        else:
            row.warnings.append(f"provenance « {prov} » inconnue dans les structures / CDT : non renseignée")
    if row.get("Projet"):
        project = lk.projects.get(norm(row.get("Projet")))
        if project:
            v["project"] = project
            v["reason"] = "RES"
            codes = [norm(c) for c in row.get("Étude").split("+")] if row.get("Étude") else []
            studies = [s for c in codes for s in project.studies.all() if norm(s.code) == c]
            if len(studies) < len(codes):
                row.warnings.append(f"étude « {row.get('Étude')} » inconnue dans le projet {project.code}")
            v["_studies"] = studies
            v["study"] = studies[0] if studies else None
            case = row.get("Cas")
            if case:
                found = next((c for c in project.cases.all() if norm(c.name) == norm(case)), None)
                v["case"], v["case_text"] = (found, "") if found else (None, case[:120])
        else:
            row.warnings.append(f"projet « {row.get('Projet')} » inconnu : non renseigné")
    if row.get("Analyses déjà faites"):
        v["prior_analyses"] = parse_prior(row.get("Analyses déjà faites"), row)
    if row.get("Conforme"):
        v["conform"] = norm(row.get("Conforme")) in ("oui", "o", "yes", "1", "true", "vrai", "conforme")
    if row.get("Motif de non-conformité"):
        v["non_conformity"] = row.get("Motif de non-conformité")[:255]
    return v


def parse_prior(value, row):
    """« FLUO-AUR du 05/10/2026 : Rare (5 BAAR) — POS ; GNX-RIF : Détecté bas, RIF non détectée » → dict."""
    out = {}
    for chunk in [c.strip() for c in value.split(";") if c.strip()]:
        m = re.match(r"(FLUO-AUR|GNX-RIF)(?: du (\d{2}/\d{2}/\d{4}))?(?: ?: ?(.*))?$", chunk, re.I)
        if not m:
            row.warnings.append(f"analyse déjà faite « {chunk} » non reconnue : ignorée")
            continue
        code, d, res = m.group(1).upper(), m.group(2), (m.group(3) or "").strip()
        entry = {"date": datetime.strptime(d, "%d/%m/%Y").date().isoformat()} if d else {}
        if code == "FLUO-AUR":
            g = re.match(r"(0|Rare|1\+|2\+|3\+)(?: \((\d+) BAAR\))?", res, re.I)
            if g:
                entry["grade"] = {"0": "NEG", "rare": "SCANTY"}.get(g.group(1).lower(), g.group(1))
                if g.group(2):
                    entry["afb_count"] = int(g.group(2))
                entry["result"] = "NEG" if entry["grade"] == "NEG" else "POS"
        else:
            parts = [p.strip() for p in res.split(",")]
            mtb = _choice(parts[0], Sample.PRIOR_GNX_MTB) if parts and parts[0] else None
            if mtb:
                entry["mtb"] = mtb
                if len(parts) > 1 and norm(parts[1]).startswith("rif"):
                    rif = _choice(parts[1][3:].strip(), Sample.PRIOR_GNX_RIF)
                    if rif:
                        entry["rif"] = rif
        out[code] = entry
    return out


def patient_values(row):
    v = {}
    name = row.get("Nom et Prénom")
    if name:
        v["last_name"], v["first_name"] = Patient.split_name(name)
    if row.get("Identifiant externe"):
        v["code"] = row.get("Identifiant externe")[:30]
    birth = row.date("Date de naissance")
    if birth:
        v["birth_date"] = birth
    age = row.raw("Age")
    if age is not None and not birth:
        try:
            v["age_years"] = int(float(str(age).replace(",", ".")))
        except ValueError:
            row.warnings.append(f"âge « {text(age)} » non reconnu")
    if row.get("Sexe"):
        sex = SEX.get(norm(row.get("Sexe")))
        if sex:
            v["sex"] = sex
        else:
            row.warnings.append(f"sexe « {row.get('Sexe')} » non reconnu")
    if row.get("Adresse"):   # « Région » = région de la provenance (export) : non reprise dans le patient
        v["address"] = row.get("Adresse")[:255]
    if row.get("Statut VIH"):
        hiv = _choice(row.get("Statut VIH"), Patient.HIV)
        if hiv:
            v["hiv_status"] = hiv
    return v


def find_patient(pv):
    name = norm(f"{pv.get('last_name', '')} {pv.get('first_name', '')}")
    qs = Patient.objects.filter(last_name__iexact=pv.get("last_name", ""))
    if pv.get("code"):
        qs = qs.filter(code=pv["code"])
    elif pv.get("birth_date"):
        qs = qs.filter(birth_date=pv["birth_date"])
    else:
        return None
    return next((p for p in qs if norm(p.full_name) == name), None)


# --------------------------------------------------------------------------- résultats

def parse_results(row, user):
    """[(code, modèle, filtre, valeurs)] des analyses renseignées ; erreurs ajoutées à la ligne."""
    from apps.diagnostic.models import DST, Culture, GeneXpertTest, LAMTest, Microscopy, NPOCTest, Quantiferon

    out = []
    for code, headers, _, match, _ in columns():
        cells = [row.raw(h) for h in headers]
        if all(c is None for c in cells):
            continue
        if code == "WGS":
            row.warnings.append("WGS : non importé (à saisir dans Bioinformatique)")
            continue
        errs_before = len(row.errors)
        get = dict(zip(headers, [text(c) if c is not None else "" for c in cells]))
        when = row.date(headers[0])
        rendu = row.date(next(h for h in headers if h.startswith("Date rendu"))) \
            if any(h.startswith("Date rendu") for h in headers) else None
        v = {"report_date": rendu} if rendu else {}
        if code in ("GNX-RIF", "GNX-XDR"):
            model = GeneXpertTest
            mtb = MTB.get(norm(get[code]))
            if not mtb:
                row.errors.append(f"{code} : résultat « {get[code]} » non reconnu")
            v.update(assay="ULTRA" if code == "GNX-RIF" else "XDR", mtb_result=mtb)
            if code == "GNX-RIF":
                v["rif_result"] = RIF.get(norm(get["Resistance RIF"]), "NA") if get["Resistance RIF"] else "NA"
            else:
                for drug, field in XDR_FIELDS:
                    val = get[f"GNX-XDR-{drug}"]
                    v[field] = XDR.get(norm(val), "NA") if val else "NA"
        elif code in ("FLUO-AUR", "ZN"):
            model = Microscopy
            res, quant = norm(get[code]), get[f"Quant-{code}"].strip().upper()
            v["method"] = "FM" if code == "FLUO-AUR" else "ZN"
            if res.startswith("non_interpretable"):
                v["grade"] = "NA"
            elif res in ("negatif", "neg") or quant == "0":
                v["grade"] = "NEG"
            elif quant.startswith("RARE"):
                v["grade"] = "SCANTY"
                n = re.search(r"\d+", quant)
                v["afb_count"] = int(n.group()) if n else None
            elif quant in QUANT:
                v["grade"] = QUANT[quant]
            else:
                row.errors.append(f"{code} : quantification « {quant or '?'} » non reconnue (0, RARE, 100, 200, 300)")
        elif code in ("Cult-LJ", "Cult-MGIT"):
            model = Culture
            lj = code == "Cult-LJ"
            result = CULT.get(norm(get[code]))
            if not result:
                row.errors.append(f"{code} : résultat « {get[code]} » non reconnu")
            v.update(medium="LJ" if lj else "MGIT", result=result,
                     result_date=row.date("Date sortie Cult-LJ" if lj else "Date sortie Cult-MGIT"))
            if result and result != "PENDING" and not v["result_date"]:
                row.errors.append(f"{code} : date de sortie manquante pour un résultat rendu")
            ident = get["Identification" if lj else "Identification MGIT"]
            if ident:
                v["identification"] = IDS.get(norm(ident))
                if not v["identification"]:
                    row.errors.append(f"{code} : identification « {ident} » non reconnue")
            if lj:
                cot = get["Cotation-Cult-LJ"].strip().upper()
                if cot.isdigit() and 0 < int(cot) < 20:
                    v.update(lj_grade="1-19", colony_count=int(cot))
                elif cot in QUANT:
                    v["lj_grade"] = QUANT[cot]
                elif cot.startswith("RARE"):
                    v["lj_grade"] = "1-19"
                elif cot not in ("", "0"):
                    row.errors.append(f"Cult-LJ : cotation « {cot} » non reconnue")
            else:
                gu = row.decimal("GU Cult-MGIT")
                v["growth_units"] = int(gu) if gu is not None else None
        elif code in ("DST-LJ", "DST-MGIT"):
            model = DST
            method = "LJ" if code == "DST-LJ" else "MGIT"
            panel = next((p for p, label in DST.PANELS if norm(upper(label)) == norm(get[f"Groupe {code}"])
                          or norm(p) == norm(get[f"Groupe {code}"])), None)
            results = {}
            for drug, _ in DST.DRUGS:
                val = get[f"{code}-{drug}"]
                if val and DST_RES.get(norm(val)):
                    results[drug] = DST_RES[norm(val)]
                elif val and norm(val) not in ("na", "non_applicable"):
                    row.errors.append(f"{code}-{drug} : « {val} » non reconnu (RESISTANT, SENSIBLE…)")
            v.update(method=method, panel=panel or ("SECOND" if any(d not in ("STR", "INH", "RIF", "EMB", "PZA")
                                                                     for d in results) else "FIRST"),
                     results=results)
        elif code == "NPOC":
            model = NPOCTest
            res = POSNEG.get(norm(get["NPOC"]))
            v["mtb_result"] = {"POS": "DETECTED", "NEG": "NOT_DETECTED", "IND": "INVALID"}.get(res)
            if not v["mtb_result"]:
                row.errors.append(f"NPOC : résultat « {get['NPOC']} » non reconnu")
            v["signal_value"] = row.decimal("Signal NPOC (Tt/Ct)")
        elif code == "LAM":
            model = LAMTest
            res = POSNEG.get(norm(get["LAM"]))
            v["result"] = {"POS": "POS", "NEG": "NEG", "IND": "INV"}.get(res)
            v["control"] = _choice(get["Contrôle LAM"], LAMTest.CONTROLS) if get["Contrôle LAM"] else None
            if not v["result"] or not v["control"]:
                row.errors.append("LAM : résultat et contrôle (VALIDE / INVALIDE) attendus")
        elif code == "QFT":
            model = Quantiferon
            for tube, header in (("nil", "QFT-Nil"), ("tb1", "QFT-TB1"), ("tb2", "QFT-TB2"),
                                 ("mitogen", "QFT-Mitogène")):
                v[tube] = row.decimal(header)
            if any(v[t] is None for t in ("nil", "tb1", "tb2", "mitogen")):
                row.errors.append("QFT : les 4 valeurs Nil, TB1, TB2 et Mitogène (UI/mL) sont attendues")
        else:
            continue
        if not when:
            row.errors.append(f"{code} : date ({headers[0]}) manquante")
        elif model is Culture:
            v["inoculated_on"] = when
        else:
            v["test_date"] = when
        perm = f"{model._meta.app_label}.add_{model._meta.model_name}"
        if not user.has_perm(perm):
            row.errors.append(f"{code} : vous n'avez pas le droit d'ajouter ce résultat")
        if len(row.errors) == errs_before:
            out.append((code, model, match, v))
    return out


def same_value(obj, field, value):
    """Dates de réception / prélèvement : seul le jour compte (le fichier ne donne pas l'heure)."""
    current = getattr(obj, field)
    if field in ("received_at", "collected_at") and current and value:
        return timezone.localtime(current).date() == timezone.localtime(value).date()
    return current == value


def same(obj, values):
    return all(getattr(obj, k) == v for k, v in values.items())


# --------------------------------------------------------------------------- analyse / application

def analyse(data, filename, user):
    rows, errors = read_table(data, filename, "n_echantillon")
    if errors:
        return [], errors
    lk, seen, result = Lookups(), {}, []
    for line, cells in rows:
        row = Row(line, cells)
        code = Sample.normalize_code(row.get("N° Échantillon")) or row.get("N° Échantillon")
        if not re.fullmatch(Sample.CODE_RE, code):
            row.errors.append(f"n° d'échantillon « {code} » invalide (ex. 2026-0001)")
        elif code in seen:
            row.errors.append(f"n° {code} déjà présent ligne {seen[code]}")
        seen.setdefault(code, line)
        sample = Sample.objects.select_related("patient").filter(code=code).first() if code else None
        sv, pv = sample_values(row, lk), patient_values(row)
        if sample is None:
            for field, label in (("last_name", "nom et prénom"),):
                if not pv.get(field):
                    row.errors.append(f"{label} manquant pour un nouvel échantillon")
            if "sample_type" not in sv:
                row.errors.append("type de prélèvement manquant pour un nouvel échantillon")
            if "received_at" not in sv:
                row.errors.append("date de réception manquante pour un nouvel échantillon")
        results = parse_results(row, user)
        patient = sample.patient if sample else (find_patient(pv) if pv.get("last_name") else None)
        s_changes = {k: v for k, v in sv.items() if not k.startswith("_") and (sample is None or not same_value(sample, k, v))}
        if sample and "_studies" in sv and {s.pk for s in sv["_studies"]} != {s.pk for s in sample.studies_list}:
            s_changes["_studies"] = sv["_studies"]
        p_changes = {k: v for k, v in pv.items() if patient is None or getattr(patient, k) != v}
        res_actions = []
        for rcode, model, match, values in results:
            existing = None
            if sample:
                existing = model.objects.filter(sample=sample, **match).order_by("-pk").first()
            if existing is None:
                res_actions.append((rcode, model, match, values, None, "create"))
            elif same(existing, values):
                res_actions.append((rcode, model, match, values, existing, "same"))
            elif existing.is_validated:
                res_actions.append((rcode, model, match, values, existing, "locked"))
            else:
                res_actions.append((rcode, model, match, values, existing, "update"))
        if row.errors:
            action = "error"
        elif sample is None:
            action = "create"
        elif s_changes or p_changes or any(a[5] in ("create", "update") for a in res_actions):
            action = "update"
        else:
            action = "same"
        result.append({
            "line": line, "code": code, "sample": sample, "patient": patient, "action": action,
            "name": " ".join(filter(None, [pv.get("last_name"), pv.get("first_name")])) or (
                sample.patient.full_name if sample and sample.patient_id else ""),
            "new_patient": sample is None and patient is None, "sv": sv, "pv": pv,
            "s_changes": s_changes, "p_changes": p_changes, "results": res_actions,
            "errors": row.errors, "warnings": row.warnings,
            "results_display": [(a[0], {"create": "ajout", "update": "mise à jour", "same": "inchangé",
                                        "locked": "déjà validé : non modifié"}[a[5]], a[5]) for a in res_actions],
        })
    return result, []


def apply(rows, user):
    counts = {"create": 0, "update": 0, "results": 0}
    with transaction.atomic():
        for r in rows:
            if r["action"] not in ("create", "update"):
                continue
            patient = r["patient"]
            if patient is None:
                patient = Patient(created_by=user, sex="I")
            if patient.pk is None or r["p_changes"]:
                for k, v in r["pv"].items():
                    setattr(patient, k, v)
                patient.updated_by = user
                patient.save()
                log(user, "CREATE" if r["patient"] is None else "UPDATE", patient, {"import": "fichier"})
            sample = r["sample"]
            values = {k: v for k, v in r["sv"].items() if not k.startswith("_")}
            if sample is None:
                sample = Sample(code=r["code"], patient=patient, created_by=user, updated_by=user, **values)
                sample.save()
                sample.studies.set(r["sv"].get("_studies", []))
                log(user, "CREATE", sample, {"import": "fichier"})
                counts["create"] += 1
            elif r["s_changes"] or any(a[5] in ("create", "update") for a in r["results"]):
                for k, v in r["s_changes"].items():
                    if not k.startswith("_"):
                        setattr(sample, k, v)
                sample.updated_by = user
                sample.save()
                if "_studies" in r["s_changes"]:
                    sample.studies.set(r["s_changes"]["_studies"])
                log(user, "UPDATE", sample, {k: str(v) for k, v in r["s_changes"].items()} | {"import": "fichier"})
                counts["update"] += 1
            requested = list(sample.requested_analyses or [])
            for rcode, model, match, v, existing, action in r["results"]:
                if action not in ("create", "update"):
                    continue
                obj = existing or model(sample=sample, created_by=user, **match)
                for k, val in v.items():
                    setattr(obj, k, val)
                obj.updated_by = user
                if action == "create" and not obj.comment:
                    obj.comment = "Importé depuis un fichier"
                obj.save()
                log(user, "CREATE" if action == "create" else "UPDATE", obj, {"import": "fichier"})
                counts["results"] += 1
                if rcode not in requested:
                    requested.append(rcode)
            if requested != list(sample.requested_analyses or []):
                sample.requested_analyses = requested
                sample.save(update_fields=["requested_analyses"])
            refresh_status(sample)
    return counts


@login_required
@permission_required(("core.add_sample", "core.change_sample"), raise_exception=True)
def sample_import(request):
    rows, errors = [], []
    if request.method == "POST" and request.POST.get("action") == "confirm":
        data = request.session.get(SESSION_KEY)
        if not data:
            messages.error(request, "Fichier à importer introuvable : déposez-le à nouveau.")
            return redirect("core:sample_import")
        rows, errors = analyse(base64.b64decode(data), request.session.get(FILE_KEY, ""), request.user)
        if not errors:
            try:
                counts = apply(rows, request.user)
            except ValidationError as exc:
                messages.error(request, f"Import interrompu, rien n'a été enregistré : {'; '.join(exc.messages)}")
                return redirect("core:sample_import")
            request.session.pop(SESSION_KEY, None)
            skipped = sum(r["action"] == "error" for r in rows)
            messages.success(request, f"Import terminé : {counts['create']} échantillon(s) ajouté(s), "
                                      f"{counts['update']} mis à jour, {counts['results']} résultat(s) enregistré(s) "
                                      f"au statut « Saisi »" + (f" ; {skipped} ligne(s) en erreur ignorée(s)." if skipped else "."))
            return redirect("core:sample_list")
    elif request.method == "POST":
        upload = request.FILES.get("file")
        if not upload:
            errors.append("Choisissez un fichier Excel (.xlsx) ou CSV.")
        elif upload.size > MAX_BYTES:
            errors.append("Fichier trop volumineux (10 Mo au plus).")
        else:
            data = upload.read()
            rows, errors = analyse(data, upload.name, request.user)
            if not errors:
                request.session[SESSION_KEY] = base64.b64encode(data).decode()
                request.session[FILE_KEY] = upload.name
    counts = {a: sum(r["action"] == a for r in rows) for a in ("create", "update", "same", "error")}
    counts["results"] = sum(a[5] in ("create", "update") for r in rows if r["action"] != "error" for a in r["results"])
    return render(request, "core/sample_import.html", {
        "rows": rows, "errors": errors, "counts": counts,
        "filename": getattr(request.FILES.get("file"), "name", ""),
        "can_apply": bool(counts["create"] or counts["update"]),
    })
