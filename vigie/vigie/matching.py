"""Filtrage : périmètre de collecte (config) et correspondance avec « Ma veille »."""

import re
import unicodedata

from .models import Avis
from .referentiel import DEPT_TO_REGION


def normalise(texte: str | None) -> str:
    """Minuscules, sans accents, œ -> oe, apostrophes unifiées, espaces simples."""
    if not texte:
        return ""
    t = texte.replace("œ", "oe").replace("Œ", "oe").replace("’", "'").replace("`", "'")
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", t).strip()


def _contient(texte: str, terme: str) -> bool:
    """Terme entier (bornes de mot) pour les sigles courts, sous-chaîne sinon."""
    terme = normalise(terme)
    if not terme:
        return False
    if len(terme) <= 4:
        return re.search(rf"\b{re.escape(terme)}\b", texte) is not None
    return terme in texte


def texte_avis(avis: Avis) -> str:
    return normalise(" ".join(filter(None, [avis.titre, avis.description, avis.categorie])))


def dans_perimetre(avis: Avis, perimetre: dict) -> tuple[bool, str]:
    """(retenu, raison). Retenu si un CPV du périmètre, ou un mot-clé sans exclusion."""
    prefixes = [str(p) for p in perimetre.get("cpv_prefixes", [])]
    for code in avis.cpv:
        if any(str(code).startswith(p) for p in prefixes):
            return True, f"CPV {code}"
    texte = texte_avis(avis)
    if any(_contient(texte, e) for e in perimetre.get("exclusions", [])):
        return False, "exclusion"
    for mot in perimetre.get("mots_cles", []):
        if _contient(texte, mot):
            return True, f"mot-clé « {mot} »"
    return False, ""


# ---------------------------------------------------------------------------
# « Ma veille » : critères personnels, réglés dans l'interface
# ---------------------------------------------------------------------------

CRITERES_DEFAUT = {
    "regions": [],          # noms de régions
    "departements": [],     # codes, en plus des régions
    "mots_cles": [],        # programmes : « scolaire », « logement », « musée »…
    "procedures": [],       # mots cherchés dans la procédure : « concours », « adaptée »…
    "montant_min": None,
    "emails": [],           # destinataires des alertes
    "alertes": True,
}


def correspondance(avis: dict, criteres: dict) -> tuple[int, int, list[str]]:
    """(critères satisfaits, critères posés, détail). `avis` = ligne de la base."""
    poses, ok, detail = 0, 0, []
    depts = set(filter(None, (avis.get("departements") or "").split(",")))

    zones = set(criteres.get("departements") or [])
    for r in criteres.get("regions") or []:
        zones |= {d for d, reg in DEPT_TO_REGION.items() if reg == r}
    if zones:
        poses += 1
        if depts & zones:
            ok += 1
            detail.append("zone")

    texte = normalise(" ".join(filter(None, [avis.get("titre"), avis.get("description"),
                                             avis.get("categorie")])))
    mots = criteres.get("mots_cles") or []
    if mots:
        poses += 1
        trouves = [m for m in mots if _contient(texte, m)]
        if trouves:
            ok += 1
            detail.append("programme : " + ", ".join(trouves))

    procs = criteres.get("procedures") or []
    if procs:
        poses += 1
        texte_proc = normalise(" ".join(filter(None, [avis.get("procedure"), avis.get("titre"),
                                                       avis.get("categorie")])))
        if any(_contient(texte_proc, p) for p in procs):
            ok += 1
            detail.append("procédure")

    mini = criteres.get("montant_min")
    if mini:
        poses += 1
        if avis.get("montant") and avis["montant"] >= float(mini):
            ok += 1
            detail.append("montant")

    return ok, poses, detail


def niveau(ok: int, poses: int) -> str:
    if poses == 0:
        return "aucun"
    if ok == poses:
        return "forte"
    if ok > 0:
        return "partielle"
    return "faible"
