"""Petits outils de lecture partagés par les connecteurs."""

import json
import re
from datetime import date, datetime

CPV_RE = re.compile(r"\b(\d{8})(?:-\d)?\b")


def liste(v) -> list:
    """Valeur simple, liste, ou chaîne JSON de liste -> liste."""
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.startswith("["):
        try:
            return json.loads(v)
        except ValueError:
            pass
    return [v]


def premier(v):
    l = liste(v)
    return l[0] if l else None


def lire_date(v) -> date | None:
    """'2026-12-01', '2026-12-01T00:00:00+01:00', '20261201', '2026-12-01+01:00'."""
    v = premier(v)
    if not v:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})", s)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def lire_datetime(v) -> datetime | None:
    v = premier(v)
    if not v:
        return None
    if isinstance(v, datetime):
        return v
    s = str(v).strip().replace("Z", "+00:00")
    # TED : '2026-12-26+01:00' (date seule avec fuseau)
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})([+-]\d{2}:\d{2})", s)
    if m:
        s = f"{m[1]}T23:59:00{m[2]}"
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        d = lire_date(s)
        return datetime(d.year, d.month, d.day, 23, 59) if d else None


def lire_nombre(v) -> float | None:
    v = premier(v)
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d,.\-]", "", str(v)).replace(",", ".")
    try:
        return float(s) if s else None
    except ValueError:
        return None


def chercher_cles(obj, motif: re.Pattern, profondeur: int = 0) -> list:
    """Toutes les valeurs dont la clé correspond au motif, à n'importe quelle profondeur."""
    trouves = []
    if profondeur > 25:
        return trouves
    if isinstance(obj, dict):
        for k, v in obj.items():
            if motif.search(str(k)):
                trouves.append(v)
            trouves.extend(chercher_cles(v, motif, profondeur + 1))
    elif isinstance(obj, list):
        for v in obj:
            trouves.extend(chercher_cles(v, motif, profondeur + 1))
    return trouves


def textes(v) -> list[str]:
    """Aplatis une valeur (str, dict {'#text': …}, listes) en chaînes."""
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, (int, float)):
        return [str(v)]
    if isinstance(v, dict):
        out = []
        for k in ("#text", "$", "value", "text"):
            if k in v:
                out.extend(textes(v[k]))
        if not out:
            for x in v.values():
                out.extend(textes(x))
        return out
    if isinstance(v, list):
        out = []
        for x in v:
            out.extend(textes(x))
        return out
    return []


def cpv_dans(obj) -> list[str]:
    """Codes CPV trouvés sous les clés « cpv » / « ItemClassificationCode »."""
    motif = re.compile(r"cpv|ItemClassificationCode", re.I)
    codes = []
    for v in chercher_cles(obj, motif):
        for t in textes(v):
            codes.extend(CPV_RE.findall(t))
    return list(dict.fromkeys(codes))
