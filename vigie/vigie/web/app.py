"""Interface web (FastAPI + gabarits Jinja2)."""

import csv
import io
import json
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlencode

from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import db, requetes, settings
from ..collecte import collecte_en_cours, sources_actives, tout_collecter
from ..matching import CRITERES_DEFAUT
from ..models import LIBELLES_TYPE
from ..referentiel import DEPARTEMENTS, REGIONS

log = logging.getLogger("vigie")
ICI = Path(__file__).parent
_basic = HTTPBasic(auto_error=False)


def acces(cred: HTTPBasicCredentials | None = Depends(_basic)):
    if not settings.PASSWORD:
        return
    ok = cred is not None and secrets.compare_digest(cred.username, settings.USERNAME) \
        and secrets.compare_digest(cred.password, settings.PASSWORD)
    if not ok:
        raise HTTPException(401, "Identifiants requis", {"WWW-Authenticate": 'Basic realm="Vigie"'})


@asynccontextmanager
async def cycle(app: FastAPI):
    db.init()
    planif = None
    heures = [h.strip() for h in settings.SCHEDULE_HOURS.split(",") if h.strip()]
    if heures:
        from apscheduler.schedulers.background import BackgroundScheduler
        planif = BackgroundScheduler(timezone="Europe/Paris")
        planif.add_job(tout_collecter, "cron", hour=",".join(heures), minute=5,
                       id="collecte", max_instances=1, coalesce=True)
        planif.start()
        log.info("Collecte planifiée chaque jour à %s h 05", ", ".join(heures))
    yield
    if planif:
        planif.shutdown(wait=False)


app = FastAPI(title="Vigie", lifespan=cycle, dependencies=[Depends(acces)],
              docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ICI / "static"), name="static")
gabarits = Jinja2Templates(directory=ICI / "templates")

MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def f_date(v, heure=False):
    if not v:
        return "—"
    try:
        d = datetime.fromisoformat(str(v)) if "T" in str(v) else date.fromisoformat(str(v)[:10])
    except ValueError:
        return str(v)
    txt = f"{d.day} {MOIS[d.month - 1]} {d.year}"
    if heure and isinstance(d, datetime) and (d.hour or d.minute) and not (d.hour == 23 and d.minute == 59):
        txt += f" à {d.hour:02d} h {d.minute:02d}"
    return txt


def f_euros(v):
    if v is None:
        return "—"
    v = float(v)
    if v >= 1e6:
        return f"{v / 1e6:,.1f} M€".replace(",", " ").replace(".", ",")
    return f"{v:,.0f} €".replace(",", " ")


def f_nombre(v):
    return "—" if v is None else f"{v:,.0f}".replace(",", " ")


gabarits.env.filters.update(date_fr=f_date, euros=f_euros, nombre=f_nombre)
gabarits.env.globals.update(LIBELLES_TYPE=LIBELLES_TYPE, REGIONS=REGIONS, DEPARTEMENTS=DEPARTEMENTS,
                            collecte_en_cours=collecte_en_cours)


def rendu(request: Request, nom: str, **ctx):
    return gabarits.TemplateResponse(request, nom, ctx)


# --------------------------------------------------------------------------- pages
@app.get("/", response_class=HTMLResponse)
def accueil(request: Request):
    with db.session() as cx:
        s = requetes.stats(cx)
        crit = requetes.criteres(cx)
        a_criteres = any(crit.get(k) for k in ("regions", "departements", "mots_cles", "procedures", "montant_min"))
        pour_moi, _ = requetes.lister(cx, "appel", corresp="forte" if a_criteres else "", par_page=8)
        bientot = [a for a in requetes.lister(cx, "appel", tri="limite", par_page=50)[0]
                   if a["jours_restants"] is not None and a["jours_restants"] <= 10][:6]
        attrib, _ = requetes.lister(cx, "attribution", par_page=6)
        sources = requetes.etat_sources(cx)
    return rendu(request, "accueil.html", page="accueil", s=s, pour_moi=pour_moi, bientot=bientot,
                 attrib=attrib, sources=sources, a_criteres=a_criteres)


def _liste(request: Request, type_: str, page_nom: str, gabarit: str, **extra):
    p = request.query_params
    filtres = {k: p.get(k, "") for k in ("q", "region", "dept", "source", "corresp", "tri")}
    filtres["statut"] = p.get("statut", "en_cours" if type_ == "appel" else "tous")
    page = max(int(p.get("page", "1") or 1), 1)
    with db.session() as cx:
        avis, total = requetes.lister(cx, type_, page=page, **filtres)
    pages = (total + 29) // 30
    base = {k: v for k, v in filtres.items() if v}
    lien = lambda n: "?" + urlencode({**base, "page": n})  # noqa: E731
    return rendu(request, gabarit, page=page_nom, avis=avis, total=total, filtres=filtres,
                 num_page=page, nb_pages=pages, lien_page=lien, type_=type_,
                 export="/export.csv?" + urlencode({**base, "type": type_}), **extra)


@app.get("/appels", response_class=HTMLResponse)
def appels(request: Request):
    return _liste(request, "appel", "appels", "liste.html")


@app.get("/attributions", response_class=HTMLResponse)
def attributions(request: Request):
    return _liste(request, "attribution", "attributions", "liste.html")


@app.get("/favoris", response_class=HTMLResponse)
def favoris(request: Request):
    with db.session() as cx:
        crit = requetes.criteres(cx)
        lignes = cx.execute("SELECT a.*, 1 AS favori, f.note FROM favoris f JOIN avis a ON a.uid=f.uid "
                            "ORDER BY a.date_limite IS NULL, a.date_limite").fetchall()
        avis = [requetes.enrichir(r, crit) for r in lignes]
    return rendu(request, "favoris.html", page="favoris", avis=avis)


@app.get("/avis/{uid:path}", response_class=HTMLResponse)
def fiche(request: Request, uid: str):
    with db.session() as cx:
        a = requetes.avis_par_uid(cx, uid)
    if not a:
        raise HTTPException(404, "Avis introuvable")
    brut = json.dumps(json.loads(a["brut"]), ensure_ascii=False, indent=2) if a.get("brut") else None
    return rendu(request, "avis.html", page="appels" if a["type"] == "appel" else "attributions",
                 a=a, brut=brut)


@app.post("/avis/{uid:path}/favori")
def basculer_favori(uid: str, note: str = Form(""), action: str = Form("basculer")):
    with db.session() as cx:
        existe = cx.execute("SELECT 1 FROM favoris WHERE uid=?", (uid,)).fetchone()
        if action == "note":
            cx.execute("INSERT INTO favoris (uid, note, ajoute) VALUES (?,?,?) "
                       "ON CONFLICT(uid) DO UPDATE SET note=excluded.note", (uid, note.strip(), db.maintenant()))
        elif existe:
            cx.execute("DELETE FROM favoris WHERE uid=?", (uid,))
        else:
            cx.execute("INSERT INTO favoris (uid, note, ajoute) VALUES (?,?,?)", (uid, "", db.maintenant()))
    return RedirectResponse(f"/avis/{uid}", status_code=303)


@app.get("/veille", response_class=HTMLResponse)
def veille(request: Request, ok: str = ""):
    with db.session() as cx:
        crit = requetes.criteres(cx)
    return rendu(request, "veille.html", page="veille", c=crit, ok=ok,
                 smtp=bool(settings.SMTP_HOST))


def _liste_texte(v: str) -> list[str]:
    return [x.strip() for x in v.replace(";", "\n").replace(",", "\n").splitlines() if x.strip()]


@app.post("/veille")
async def enregistrer_veille(request: Request):
    form = await request.form()
    crit = dict(CRITERES_DEFAUT)
    crit["regions"] = [r for r in form.getlist("regions") if r in REGIONS]
    crit["departements"] = [d for d in _liste_texte(form.get("departements", "")) if d in DEPARTEMENTS]
    crit["mots_cles"] = _liste_texte(form.get("mots_cles", ""))
    crit["procedures"] = form.getlist("procedures") + _liste_texte(form.get("procedures_autres", ""))
    mini = (form.get("montant_min") or "").replace(" ", "").replace("€", "")
    crit["montant_min"] = float(mini) if mini.replace(".", "").isdigit() else None
    crit["emails"] = [e for e in _liste_texte(form.get("emails", "")) if "@" in e]
    crit["alertes"] = form.get("alertes") == "on"
    with db.session() as cx:
        db.ecrire_reglage(cx, "criteres", crit)
    return RedirectResponse("/veille?ok=1", status_code=303)


@app.get("/sources", response_class=HTMLResponse)
def sources(request: Request, lance: str = ""):
    with db.session() as cx:
        etat = requetes.etat_sources(cx)
        hist = requetes.historique(cx)
    return rendu(request, "sources.html", page="sources", sources=etat, hist=hist, lance=lance,
                 heures=settings.SCHEDULE_HOURS)


@app.post("/sources/collecter")
def lancer(taches: BackgroundTasks, source: str = Form("")):
    noms = [source] if source in sources_actives() else None
    taches.add_task(tout_collecter, noms)
    return RedirectResponse("/sources?lance=1", status_code=303)


@app.get("/export.csv")
def export(request: Request):
    p = request.query_params
    type_ = p.get("type", "appel")
    filtres = {k: p.get(k, "") for k in ("q", "region", "dept", "source", "corresp", "tri")}
    filtres["statut"] = p.get("statut", "en_cours" if type_ == "appel" else "tous")
    with db.session() as cx:
        avis, _ = requetes.lister(cx, type_, par_page=100000, **filtres)
    tampon = io.StringIO()
    cols = ["titre", "acheteur", "departements", "procedure", "date_publication", "date_limite",
            "montant", "offres", "titulaires", "corresp", "source_libelle", "url"]
    w = csv.writer(tampon, delimiter=";")
    w.writerow(cols)
    for a in avis:
        w.writerow([a.get(c) if a.get(c) is not None else "" for c in cols])
    nom = f"vigie-{type_}s-{date.today()}.csv"
    return StreamingResponse(iter(["﻿" + tampon.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{nom}"'})
