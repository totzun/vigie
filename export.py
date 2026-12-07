"""Version statique (GitHub Pages) : export des données en JSON + purge de la base.

Le site statique (vigie/statique/) lit deux fichiers :
  donnees/avis.json  — appels (en cours et clos depuis 60 jours) et attributions (≈ 3 ans, réglable dans config/vigie.yaml)
  donnees/etat.json  — date de mise à jour, état des sources, historique, critères d'alerte
"""

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import db, settings
from .referentiel import DEPARTEMENTS, REGIONS

STATIQUE = Path(__file__).parent / "statique"
CSS = Path(__file__).parent / "web" / "static" / "style.css"

CHAMPS = ["uid", "source", "type", "titre", "acheteur", "description", "ville", "departements",
          "cpv", "procedure", "categorie", "date_publication", "date_limite", "montant", "offres",
          "titulaires", "url", "raison", "doublon_de", "premiere_vue",
          "travaux", "travaux_extrait", "travaux_source"]


def lire_criteres_alertes(chemin: Path | None = None) -> dict | None:
    chemin = chemin or settings.CONFIG_PATH.parent / "alertes.yaml"
    if not chemin.exists():
        return None
    with open(chemin, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def jours_attributions() -> int:
    return int((settings.config().get("site") or {}).get("attributions_jours", 1100))


def avis_a_exporter(cx) -> list[dict]:
    lignes = cx.execute(
        f"SELECT {', '.join(CHAMPS)} FROM avis WHERE "
        "(type='appel' AND (date_limite IS NULL OR substr(date_limite,1,10) >= date('now','-60 day'))) "
        "OR (type='attribution' AND date_publication >= date('now', ?)) "
        "OR (type NOT IN ('appel','attribution') AND date_publication >= date('now','-60 day')) "
        "ORDER BY date_publication DESC", (f"-{jours_attributions()} day",)).fetchall()
    sortie = []
    for r in lignes:
        a = {k: r[k] for k in CHAMPS if r[k] not in (None, "")}
        if r["type"] == "attribution":  # allège le fichier : champs inutiles pour l'affichage
            for k in ("raison", "premiere_vue", "description", "categorie" if r["source"] == "decp" else "_"):
                a.pop(k, None)
        if a.get("travaux_source") == a["uid"]:
            a.pop("travaux_source")   # montant lu dans l'avis lui-même
        if a.get("description") and len(a["description"]) > 700:
            a["description"] = a["description"][:700].rsplit(" ", 1)[0] + "…"
        a["departements"] = [d for d in (r["departements"] or "").split(",") if d]
        a["cpv"] = [c for c in (r["cpv"] or "").split(",") if c]
        sortie.append(a)
    return sortie


def etat(cx) -> dict:
    from .requetes import etat_sources, historique
    sources = etat_sources(cx)
    for s in sources:
        s["plateformes"] = [p.get("nom") for p in s.get("plateformes", [])]
    return {
        "mis_a_jour": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "depot": os.getenv("GITHUB_REPOSITORY", ""),
        "branche": os.getenv("GITHUB_REF_NAME", "main"),
        "sources": sources,
        "historique": historique(cx, 40),
        "criteres_alertes": lire_criteres_alertes() or {},
        "regions": REGIONS,
        "departements": DEPARTEMENTS,
    }


def exporter(dossier: Path) -> dict:
    dossier = Path(dossier)
    if dossier.exists():
        shutil.rmtree(dossier)
    shutil.copytree(STATIQUE, dossier)
    shutil.copy(CSS, dossier / "style.css")
    (dossier / "donnees").mkdir(exist_ok=True)
    (dossier / ".nojekyll").write_text("")
    with db.session() as cx:
        avis = avis_a_exporter(cx)
        e = etat(cx)
    with open(dossier / "donnees" / "avis.json", "w", encoding="utf-8") as f:
        json.dump(avis, f, ensure_ascii=False, separators=(",", ":"))
    with open(dossier / "donnees" / "etat.json", "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, separators=(",", ":"), default=str)
    return {"avis": len(avis), "taille_ko": (dossier / "donnees" / "avis.json").stat().st_size // 1024}


def purger() -> dict:
    """Garde la base légère (elle est sauvegardée dans le dépôt GitHub)."""
    with db.session() as cx:
        n1 = cx.execute("DELETE FROM avis WHERE type<>'attribution' AND "
                        "COALESCE(substr(date_limite,1,10), date_publication) < date('now','-400 day')").rowcount
        n2 = cx.execute("DELETE FROM avis WHERE type='attribution' AND date_publication < date('now', ?)",
                        (f"-{max(1100, jours_attributions() + 30)} day",)).rowcount
        cx.execute("DELETE FROM avis_fts WHERE uid NOT IN (SELECT uid FROM avis)")
        cx.execute("UPDATE avis SET brut=NULL WHERE brut IS NOT NULL AND premiere_vue < ?",
                   ((datetime.now(timezone.utc).replace(microsecond=0)
                     .isoformat()[:10]),))  # données brutes : seulement pour la collecte du jour
        cx.execute("DELETE FROM collectes WHERE id NOT IN (SELECT id FROM collectes ORDER BY id DESC LIMIT 300)")
    cx = db.connect()
    cx.execute("VACUUM")
    cx.close()
    return {"supprimes": n1 + n2}
