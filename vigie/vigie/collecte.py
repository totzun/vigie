"""Orchestration d'une collecte : sources -> périmètre -> base -> doublons -> alertes."""

import logging
import threading
from datetime import date, timedelta
from difflib import SequenceMatcher

from . import db, settings
from .matching import dans_perimetre, normalise
from .sources import CONNECTEURS

log = logging.getLogger("vigie")
_verrou = threading.Lock()


def date_depart(cx, nom: str, conf: dict, depuis: date | None) -> date:
    if depuis:
        return depuis
    derniere = db.derniere_collecte_reussie(cx, nom)
    if derniere:
        return derniere.date() - timedelta(days=int(conf.get("chevauchement_jours", 3)))
    return date.today() - timedelta(days=int(conf.get("historique_jours", 30)))


def collecter_source(nom: str, depuis: date | None = None) -> dict:
    conf = settings.source_config(nom)
    perimetre = settings.config().get("perimetre", {})
    source = CONNECTEURS[nom](conf)
    with db.session() as cx:
        id_ = db.debut_collecte(cx, nom)
        lus = retenus = nouveaux = 0
        try:
            depart = date_depart(cx, nom, conf, depuis)
            log.info("%s : collecte depuis le %s", nom, depart)
            for avis in source.collecter(depart):
                lus += 1
                retenu, raison = dans_perimetre(avis, perimetre)
                if not retenu:
                    continue
                retenus += 1
                if db.upsert(cx, avis, raison):
                    nouveaux += 1
                if lus % 500 == 0:
                    cx.commit()
            statut = "partiel" if source.avertissements else "ok"
            message = "\n".join(source.avertissements[:20]) or None
        except Exception as e:  # noqa: BLE001 — on consigne toute erreur de source
            log.exception("%s : échec", nom)
            statut, message = "erreur", f"{type(e).__name__} : {e}"
        db.fin_collecte(cx, id_, statut, lus, retenus, nouveaux, message)
    log.info("%s : %s — %s lus, %s retenus, %s nouveaux", nom, statut, lus, retenus, nouveaux)
    return {"source": nom, "statut": statut, "lus": lus, "retenus": retenus,
            "nouveaux": nouveaux, "message": message}


def sources_actives() -> list[str]:
    return [n for n in CONNECTEURS if settings.source_config(n).get("actif", False)]


def tout_collecter(noms: list[str] | None = None, depuis: date | None = None,
                   alertes: bool = True) -> list[dict]:
    if not _verrou.acquire(blocking=False):
        log.warning("Une collecte est déjà en cours : demande ignorée")
        return []
    try:
        db.init()
        resultats = [collecter_source(n, depuis) for n in (noms or sources_actives())]
        marquer_doublons()
        if alertes:
            from .alertes import envoyer_alertes
            try:
                envoyer_alertes()
            except Exception:  # noqa: BLE001
                log.exception("Envoi des alertes impossible")
        return resultats
    finally:
        _verrou.release()


def collecte_en_cours() -> bool:
    return _verrou.locked()


# ---------------------------------------------------------------------------
# Doublons : un même appel publié au BOAMP, au JOUE et sur un profil acheteur.
# Même date limite (au jour près) + titres proches -> l'avis le plus ancien
# devient la référence, les autres pointent vers lui.
# ---------------------------------------------------------------------------

PRIORITE = {"boamp": 0, "ted": 1}


def _rang(row) -> tuple:
    return (PRIORITE.get(row["source"], 2), row["premiere_vue"])


def marquer_doublons() -> int:
    marques = 0
    with db.session() as cx:
        lignes = cx.execute(
            "SELECT uid, source, titre, acheteur, substr(date_limite,1,10) AS jour, premiere_vue "
            "FROM avis WHERE type='appel' AND date_limite IS NOT NULL AND doublon_de IS NULL "
            "AND date_limite >= date('now','-60 day')").fetchall()
        par_jour: dict[str, list] = {}
        for l in lignes:
            par_jour.setdefault(l["jour"], []).append(l)
        for groupe in par_jour.values():
            if len(groupe) < 2:
                continue
            groupe.sort(key=_rang)
            for i, a in enumerate(groupe):
                for b in groupe[i + 1:]:
                    if a["source"] == b["source"]:
                        continue
                    ta, tb = normalise(a["titre"]), normalise(b["titre"])
                    if SequenceMatcher(None, ta, tb).ratio() >= 0.72:
                        cx.execute("UPDATE avis SET doublon_de=? WHERE uid=? AND doublon_de IS NULL",
                                   (a["uid"], b["uid"]))
                        marques += 1
    return marques
