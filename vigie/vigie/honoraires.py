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

# « 4 286 000 », « 3.761.000,00 », « 2 900 000.00 », « 6,2 »
NOMBRE = r"(\d{1,3}(?:[ .]\d{3})+(?:[.,]\d{1,2})?(?!\d)|\d+(?:[.,]\d+)?)"
UNITE = r"\s*(m€|millions?\s*(?:d'|de\s*)?(?:€|euros?)|k€|€|euros?|eur\b)"
CONTEXTE = re.compile(
    r"(?:montant|enveloppe|cout|budget|estimation|estime|affectee|previsionnel\w*)"
    r"[^.;:]{0,90}?travaux[^.;]{0,90}?" + NOMBRE + UNITE
    + r"|travaux\s*(?:\(?\s*h\.?t\.?\s*\)?)?\s*:\s*" + NOMBRE + UNITE
    + r"|travaux\s+(?:est|sont|s'eleve\w*|se\s+porte|a\s+ete|de\s+l'operation)[^.;]{0,60}?"
    + NOMBRE + UNITE)
# Montants qui ne sont pas « le » coût des travaux : plafonds, fourchettes, accords-cadres
EXCLU = re.compile(r"montant\s+(?:maximum|minimum)|maximum\s+de\s+(?:commande|chaque)|minimum|par\s+periode"
                   r"|par\s+an\b|annuel|accord-cadre|bons?\s+de\s+commande"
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
    elif re.fullmatch(r"\d+\.\d{3}\.\d{1,2}", s):        # 2.900.00 (rare) : décimales
        s = s.replace(".", "", 1)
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


def relire(cx) -> int:
    """Relit le texte des avis encore sans montant de travaux (utile quand la lecture
    s'améliore : les avis déjà en base en profitent aussi)."""
    n = 0
    for r in cx.execute("SELECT uid, titre, description FROM avis WHERE travaux IS NULL").fetchall():
        v, extrait = extraire_travaux(" ".join(filter(None, [r["titre"], r["description"]])))
        if v:
            cx.execute("UPDATE avis SET travaux=?, travaux_extrait=?, travaux_source=uid WHERE uid=?",
                       (v, extrait, r["uid"]))
            n += 1
    return n


def relier(cx) -> int:
    """Donne aux attributions sans montant de travaux celui d'un autre avis du même marché.
    Dans l'ordre : même identifiant de procédure (eForms), avis d'origine cité par
    l'attribution, puis même acheteur et titre proche. Renvoie le nombre d'avis complétés."""
    relire(cx)
    complets = 0

    def copier(uid, src):
        cx.execute("UPDATE avis SET travaux=?, travaux_extrait=?, travaux_source=? WHERE uid=?",
                   (src["travaux"], src["travaux_extrait"], src["uid"], uid))

    # 1. Liens certains : identifiant de procédure, puis avis cités
    for r in cx.execute("SELECT uid, procedure_id, avis_lies FROM avis WHERE travaux IS NULL "
                        "AND type='attribution' AND (procedure_id IS NOT NULL OR avis_lies IS NOT NULL)"
                        ).fetchall():
        src = None
        if r["procedure_id"]:
            src = cx.execute("SELECT uid, travaux, travaux_extrait FROM avis WHERE procedure_id=? "
                             "AND travaux IS NOT NULL AND travaux_source=uid AND uid<>? LIMIT 1",
                             (r["procedure_id"], r["uid"])).fetchone()
        if src is None and r["avis_lies"]:
            lies = [u for u in r["avis_lies"].split(",") if u]
            src = cx.execute(f"SELECT uid, travaux, travaux_extrait FROM avis WHERE uid IN "
                             f"({','.join('?' * len(lies))}) AND travaux IS NOT NULL LIMIT 1", lies).fetchone()
        if src is not None:
            copier(r["uid"], src)
            complets += 1

    # 2. Rapprochement : même acheteur, titre proche
    sources: dict[str, list] = {}
    for r in cx.execute("SELECT uid, acheteur, titre, travaux, travaux_extrait FROM avis "
                        "WHERE travaux IS NOT NULL AND travaux_source = uid AND acheteur IS NOT NULL"):
        sources.setdefault(_norm(r["acheteur"]), []).append((r["uid"], _norm(r["titre"]), r))
    for r in cx.execute("SELECT uid, acheteur, titre FROM avis WHERE travaux IS NULL "
                        "AND type='attribution' AND montant IS NOT NULL AND acheteur IS NOT NULL").fetchall():
        candidats = sources.get(_norm(r["acheteur"]))
        if not candidats:
            continue
        titre = _norm(r["titre"])
        score, meilleur = max(((SequenceMatcher(None, titre, t).ratio(), c) for u, t, c in candidats
                               if u != r["uid"]), key=lambda x: x[0], default=(0, None))
        if meilleur is not None and score >= 0.6:
            copier(r["uid"], meilleur)
            complets += 1
    return complets
