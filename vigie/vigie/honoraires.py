"""Montant des travaux et taux d'honoraires de maîtrise d'œuvre.

Le montant des travaux n'est dans aucun champ structuré des avis : les acheteurs
l'écrivent dans la description (« L'enveloppe financière affectée aux travaux est de
4 286 000 € HT »). On le lit dans le texte, puis on le relie aux attributions du même
marché (même acheteur, titre proche) pour calculer :

    taux d'honoraires = montant attribué à la MOE ÷ montant des travaux
"""

import re
import unicodedata
from difflib import SequenceMatcher

TAUX_MIN, TAUX_MAX = 0.005, 0.30          # en dehors : mission partielle, erreur de saisie…
TRAVAUX_MIN, TRAVAUX_MAX = 30_000, 1e9

NOMBRE = r"(\d{1,3}(?:[ .]\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)"
UNITE = r"\s*(m€|millions?\s*(?:d'|de\s*)?(?:€|euros?)|k€|€|euros?|eur\b)"
CONTEXTE = re.compile(
    r"(?:montant|enveloppe|cout|budget|estimation|estime|affectee|previsionnel\w*)"
    r"[^.;:]{0,90}?travaux[^.;]{0,90}?" + NOMBRE + UNITE
    + r"|travaux\s*(?:\(?\s*h\.?t\.?\s*\)?)?\s*:\s*" + NOMBRE + UNITE
    + r"|travaux\s+(?:est|sont|s'eleve\w*|se\s+porte|a\s+ete|de\s+l'operation)[^.;]{0,60}?"
    + NOMBRE + UNITE)
# Montants qui ne sont pas « le » coût des travaux : plafonds, fourchettes, accords-cadres
EXCLU = re.compile(r"maximum|minimum|par\s+periode|par\s+an\b|annuel|accord-cadre|bons?\s+de\s+commande"
                   r"|inferieur|superieur|moins\s+de|plus\s+de|entre\s")


def _norm(t: str | None) -> str:
    t = (t or "").replace("œ", "oe").replace("’", "'").replace(" ", " ").replace(" ", " ")
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t.lower()).strip()


def _valeur(nombre: str, unite: str) -> float | None:
    s = nombre.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", s):   # 3.761.000,00
        s = s.replace(".", "")
    s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    u = unite.strip()
    if u.startswith("m"):
        v *= 1e6
    elif u.startswith("k"):
        v *= 1e3
    return v


def extraire_travaux(texte: str | None) -> tuple[float | None, str | None]:
    """(montant des travaux, extrait du texte) ou (None, None)."""
    t = _norm(texte)
    if "travaux" not in t:
        return None, None
    for m in CONTEXTE.finditer(t):
        extrait = m.group(0)
        if EXCLU.search(extrait):
            continue
        groupes = m.groups()
        nombre = next(g for g in groupes[0::2] if g)
        unite = next(g for g in groupes[1::2] if g)
        v = _valeur(nombre, unite)
        if v and TRAVAUX_MIN <= v <= TRAVAUX_MAX:
            return v, extrait[-200:]
    return None, None


def taux(montant: float | None, travaux: float | None) -> float | None:
    if not montant or not travaux:
        return None
    r = montant / travaux
    return r if TAUX_MIN <= r <= TAUX_MAX else None


def relier(cx) -> int:
    """Donne aux avis sans montant de travaux celui d'un autre avis du même marché :
    même acheteur (nom normalisé) et titre proche. Renvoie le nombre d'avis complétés."""
    sources: dict[str, list] = {}
    for r in cx.execute("SELECT uid, acheteur, titre, travaux, travaux_extrait FROM avis "
                        "WHERE travaux IS NOT NULL AND travaux_source = uid AND acheteur IS NOT NULL"):
        sources.setdefault(_norm(r["acheteur"]), []).append((r["uid"], _norm(r["titre"]), r))
    if not sources:
        return 0
    complets = 0
    for r in cx.execute("SELECT uid, acheteur, titre FROM avis WHERE travaux IS NULL "
                        "AND type='attribution' AND montant IS NOT NULL AND acheteur IS NOT NULL").fetchall():
        candidats = sources.get(_norm(r["acheteur"]))
        if not candidats:
            continue
        titre = _norm(r["titre"])
        score, meilleur = max(((SequenceMatcher(None, titre, t).ratio(), c) for u, t, c in candidats
                               if u != r["uid"]), key=lambda x: x[0], default=(0, None))
        if meilleur is not None and score >= 0.6:
            cx.execute("UPDATE avis SET travaux=?, travaux_extrait=?, travaux_source=? WHERE uid=?",
                       (meilleur["travaux"], meilleur["travaux_extrait"], meilleur["uid"], r["uid"]))
            complets += 1
    return complets
