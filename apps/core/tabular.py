"""Lecture de fichiers tabulaires importés (Excel .xlsx ou CSV « ; » de l'export MYCOGEN) et conversion des valeurs."""
import csv
import io
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

EMPTY = {"", "na", "n_a", "nd", "non_applicable", "sans_objet", "aucun", "aucune", "none"}


def norm(value):
    """« N° de série » → « n_de_serie »."""
    s = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return re.sub(r"\s+", " ", str(value)).strip()


def is_empty(value):
    s = text(value)
    return norm(s) in EMPTY or s in ("-", "—")


def parse_date(value):
    """Date Excel, jj/mm/aaaa, aaaa-mm-jj ou mm/aaaa → (date, erreur)."""
    if value in (None, ""):
        return None, None
    if isinstance(value, datetime):
        return value.date(), None
    if isinstance(value, date):
        return value, None
    if isinstance(value, (int, float)) and 20000 < value < 80000:   # n° de série de date Excel
        return date(1899, 12, 30) + timedelta(days=int(value)), None
    s = text(value)
    if is_empty(s):
        return None, None
    s = s.split(" ")[0] if re.match(r"\d{1,4}[/-]\d{1,2}[/-]\d{1,4} \d", s) else s   # « 12/03/2026 08:00 »
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y", "%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date(), None
        except ValueError:
            continue
    return None, f"date « {s} » non reconnue (jj/mm/aaaa)"


def parse_decimal(value):
    """« 0,35 », 0.35 → (Decimal, erreur)."""
    if value in (None, "") or is_empty(value):
        return None, None
    if isinstance(value, (int, float)):
        return Decimal(str(value)), None
    s = text(value).replace(" ", "").replace(",", ".")
    try:
        return Decimal(s), None
    except InvalidOperation:
        return None, f"nombre « {text(value)} » non reconnu"


def read_table(data, filename, key_header):
    """Lignes d'un classeur .xlsx (1re feuille contenant l'en-tête) ou d'un CSV « ; » :
    ([(n° de ligne, {en-tête normalisé: valeur})], [erreurs bloquantes]). L'en-tête est la première ligne (parmi les
    10 premières) contenant `key_header` (normalisé)."""
    if filename.lower().endswith(".csv"):
        try:
            content = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = data.decode("cp1252")
        dialect = ";" if content[:2000].count(";") >= content[:2000].count(",") else ","
        sheets = [list(csv.reader(io.StringIO(content), delimiter=dialect))]
    else:
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        except Exception:
            return [], ["Fichier illisible : enregistrez-le au format Excel (.xlsx) ou CSV."]
        sheets = [list(ws.iter_rows(values_only=True)) for ws in wb.worksheets]
    for rows in sheets:
        for i, row in enumerate(rows[:10]):
            heads = [norm(c) for c in row]
            if key_header in heads:
                out = []
                for j, r in enumerate(rows[i + 1:], start=i + 2):
                    if not any(text(c) for c in r):
                        continue
                    out.append((j, {h: r[k] for k, h in enumerate(heads) if h and k < len(r)}))
                return out, []
    return [], [f"En-tête introuvable : aucune colonne « {key_header} » dans les 10 premières lignes."]
