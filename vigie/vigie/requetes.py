"""Lectures pour l'interface et les alertes."""

import re
import statistics
from datetime import date, datetime, timedelta, timezone

from . import db
from .matching import CRITERES_DEFAUT, correspondance, niveau
from .referentiel import DEPT_TO_REGION, REGIONS


def criteres(cx) -> dict:
    return {**CRITERES_DEFAUT, **(db.lire_reglage(cx, "criteres", {}) or {})}


def _fts(q: str) -> str:
    """Saisie libre -> requête FTS5 sûre (chaque mot en préfixe, tous requis)."""
    mots = re.findall(r"\w+", q, flags=re.UNICODE)
    return " ".join(f'"{m}"*' for m in mots)


def enrichir(row, crit: dict) -> dict:
    a = dict(row)
    ok, poses, detail = correspondance(a, crit)
    a["corresp"] = niveau(ok, poses)
    a["corresp_detail"] = detail
    a["corresp_ok"], a["corresp_poses"] = ok, poses
    a["jours_restants"] = None
    if a.get("date_limite"):
        try:
            lim = datetime.fromisoformat(a["date_limite"])
            jour = lim.date() if isinstance(lim, datetime) else lim
            a["jours_restants"] = (jour - date.today()).days
        except ValueError:
            pass
    a["departements_liste"] = [d for d in (a.get("departements") or "").split(",") if d]
    a["regions"] = sorted({DEPT_TO_REGION[d] for d in a["departements_liste"] if d in DEPT_TO_REGION})
    a["source_libelle"] = libelle_source(a["source"])
    return a


def libelle_source(source: str) -> str:
    if source.startswith("atexo:"):
        return "Profil acheteur"
    return {"boamp": "BOAMP", "ted": "TED / JOUE", "decp": "DECP", "demo": "Démo"}.get(source, source)


def lister(cx, type_: str, q: str = "", region: str = "", dept: str = "", source: str = "",
           statut: str = "en_cours", corresp: str = "", tri: str = "", page: int = 1,
           par_page: int = 30, doublons: bool = False) -> tuple[list[dict], int]:
    where, params = ["a.type = ?"], [type_]
    if not doublons:
        where.append("a.doublon_de IS NULL")
    if q.strip():
        where.append("a.uid IN (SELECT uid FROM avis_fts WHERE avis_fts MATCH ?)")
        params.append(_fts(q))
    depts = []
    if region and region in REGIONS:
        depts = REGIONS[region]
    if dept:
        depts = [dept]
    if depts:
        where.append("(" + " OR ".join("(',' || a.departements || ',') LIKE ?" for _ in depts) + ")")
        params += [f"%,{d},%" for d in depts]
    if source:
        if source == "atexo":
            where.append("a.source LIKE 'atexo:%'")
        else:
            where.append("a.source = ?")
            params.append(source)
    if type_ == "appel" and statut == "en_cours":
        where.append("(a.date_limite IS NULL OR substr(a.date_limite,1,10) >= date('now'))")
    elif type_ == "appel" and statut == "clos":
        where.append("substr(a.date_limite,1,10) < date('now')")

    ordre = {
        "limite": "a.date_limite IS NULL, a.date_limite ASC",
        "recent": "a.date_publication DESC, a.premiere_vue DESC",
        "montant": "a.montant IS NULL, a.montant DESC",
    }.get(tri or ("limite" if type_ == "appel" and statut == "en_cours" else "recent"))

    sql = f"SELECT a.*, f.uid IS NOT NULL AS favori FROM avis a LEFT JOIN favoris f ON f.uid=a.uid " \
          f"WHERE {' AND '.join(where)} ORDER BY {ordre}"
    lignes = cx.execute(sql, params).fetchall()
    crit = criteres(cx)
    avis = [enrichir(r, crit) for r in lignes]
    if corresp == "forte":
        avis = [a for a in avis if a["corresp"] == "forte"]
    elif corresp == "oui":
        avis = [a for a in avis if a["corresp"] in ("forte", "partielle")]
    total = len(avis)
    debut = (page - 1) * par_page
    return avis[debut:debut + par_page], total


def avis_par_uid(cx, uid: str) -> dict | None:
    row = cx.execute("SELECT a.*, f.uid IS NOT NULL AS favori, f.note AS note FROM avis a "
                     "LEFT JOIN favoris f ON f.uid=a.uid WHERE a.uid=?", (uid,)).fetchone()
    if not row:
        return None
    a = enrichir(row, criteres(cx))
    principal = a["doublon_de"] or a["uid"]
    a["autres_sources"] = [enrichir(r, {}) for r in cx.execute(
        "SELECT * FROM avis WHERE (uid=? OR doublon_de=?) AND uid<>?",
        (principal, principal, uid)).fetchall()]
    return a


def stats(cx) -> dict:
    s = {}
    s["appels_en_cours"] = cx.execute(
        "SELECT count(*) FROM avis WHERE type='appel' AND doublon_de IS NULL AND "
        "(date_limite IS NULL OR substr(date_limite,1,10) >= date('now'))").fetchone()[0]
    s["nouveaux_7j"] = cx.execute(
        "SELECT count(*) FROM avis WHERE type='appel' AND doublon_de IS NULL AND "
        "premiere_vue >= ?", ((datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),)).fetchone()[0]
    attrib = cx.execute(
        "SELECT montant, offres FROM avis WHERE type='attribution' AND "
        "date_publication >= date('now','-365 day')").fetchall()
    s["attributions_12m"] = len(attrib)
    montants = [r["montant"] for r in attrib if r["montant"]]
    offres = [r["offres"] for r in attrib if r["offres"]]
    s["montant_median"] = statistics.median(montants) if montants else None
    s["offres_mediane"] = statistics.median(offres) if offres else None
    return s


def etat_sources(cx) -> list[dict]:
    from . import settings
    from .sources import CONNECTEURS
    sortie = []
    for nom, cls in CONNECTEURS.items():
        conf = settings.source_config(nom)
        der = cx.execute("SELECT * FROM collectes WHERE source=? ORDER BY id DESC LIMIT 1",
                         (nom,)).fetchone()
        motif = "atexo:%" if nom == "atexo" else nom
        nb = cx.execute("SELECT count(*) FROM avis WHERE source LIKE ?", (motif,)).fetchone()[0]
        sortie.append({"nom": nom, "libelle": cls.libelle, "actif": conf.get("actif", False),
                       "derniere": dict(der) if der else None, "nb_avis": nb,
                       "plateformes": conf.get("plateformes", [])})
    return sortie


def historique(cx, limite: int = 30) -> list[dict]:
    return [dict(r) for r in cx.execute("SELECT * FROM collectes ORDER BY id DESC LIMIT ?", (limite,))]
