"""Alertes e-mail : un récapitulatif des nouveaux appels qui correspondent à « Ma veille »."""

import logging
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from html import escape
from urllib.parse import quote

from . import db, settings
from .matching import CRITERES_DEFAUT
from .requetes import criteres, enrichir

log = logging.getLogger("vigie")


def nouveaux_correspondants(cx, depuis: str, crit: dict | None = None) -> list[dict]:
    crit = crit if crit is not None else criteres(cx)
    lignes = cx.execute(
        "SELECT * FROM avis WHERE type='appel' AND doublon_de IS NULL AND premiere_vue > ? "
        "AND (date_limite IS NULL OR substr(date_limite,1,10) >= date('now')) "
        "ORDER BY date_limite", (depuis,)).fetchall()
    avis = [enrichir(r, crit) for r in lignes]
    return [a for a in avis if a["corresp"] == "forte"]


def composer(avis: list[dict]) -> tuple[str, str, str]:
    sujet = f"Vigie — {len(avis)} nouvel appel" + ("s" if len(avis) > 1 else "") + " pour votre veille"
    lignes_txt, lignes_html = [], []
    for a in avis:
        lim = (a.get("date_limite") or "")[:10]
        jr = a.get("jours_restants")
        delai = f"J-{jr}" if jr is not None else "date limite non précisée"
        lien = f"{settings.BASE_URL}/avis/{a['uid']}"
        lignes_txt.append(f"- {a['titre']}\n  {a.get('acheteur') or ''} · {lim} ({delai})\n  {lien}")
        lignes_html.append(
            f"<tr><td style='padding:12px 0;border-bottom:1px solid #ddd'>"
            f"<div style='font:12px monospace;color:#555'>{escape(a['source_libelle'])} · "
            f"{escape(', '.join(a['departements_liste']))} · {escape(delai)}</div>"
            f"<a href='{escape(lien)}' style='font:600 16px sans-serif;color:#111'>{escape(a['titre'])}</a>"
            f"<div style='font:14px sans-serif;color:#444'>{escape(a.get('acheteur') or '')}"
            f" — limite le {escape(lim)}</div></td></tr>")
    texte = "Nouveaux appels correspondant à votre veille :\n\n" + "\n\n".join(lignes_txt)
    html = ("<div style='max-width:640px'><h2 style='font:800 22px sans-serif'>"
            f"{escape(sujet)}</h2><table style='width:100%;border-collapse:collapse'>"
            + "".join(lignes_html) + "</table></div>")
    return sujet, texte, html


def envoyer(destinataires: list[str], sujet: str, texte: str, html: str) -> None:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = sujet, settings.SMTP_FROM, ", ".join(destinataires)
    msg.set_content(texte)
    msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=30) as s:
        if settings.SMTP_STARTTLS:
            s.starttls()
        if settings.SMTP_USER:
            s.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        s.send_message(msg)


def creer_ticket_github(avis: list[dict]) -> None:
    """Alerte sans configuration : un ticket dans le dépôt, que GitHub notifie par e-mail."""
    import httpx
    depot, jeton = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    proprietaire = os.getenv("GITHUB_REPOSITORY_OWNER", depot.split("/")[0])
    site = os.getenv("VIGIE_BASE_URL", "").rstrip("/")
    lignes = []
    for a in avis:
        jr = a.get("jours_restants")
        delai = f"J-{jr}" if jr is not None else "date limite non précisée"
        lien = f"{site}/#/avis/{quote(a['uid'], safe='')}" if site else (a.get("url") or "")
        lignes.append(f"- **[{a['titre']}]({lien})**  \n  {a.get('acheteur') or ''} · "
                      f"{', '.join(a['departements_liste'])} · limite le {(a.get('date_limite') or '')[:10]} ({delai})"
                      f" · {a['source_libelle']}")
    sujet = f"{len(avis)} nouvel appel" + ("s" if len(avis) > 1 else "") + " pour votre veille"
    corps = (f"@{proprietaire} — nouveaux appels qui remplissent tous vos critères :\n\n"
             + "\n".join(lignes) + "\n\n_Fermez ce ticket une fois lu. Critères : config/alertes.yaml_")
    r = httpx.post(f"https://api.github.com/repos/{depot}/issues",
                   headers={"Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json"},
                   json={"title": f"Vigie — {sujet}", "body": corps}, timeout=30)
    r.raise_for_status()


def criteres_alertes(cx) -> dict:
    """Version GitHub : config/alertes.yaml ; version serveur : page « Ma veille »."""
    from .export import lire_criteres_alertes
    if os.getenv("GITHUB_ACTIONS"):
        return {**CRITERES_DEFAUT, **(lire_criteres_alertes() or {})}
    return criteres(cx)


def envoyer_alertes() -> int:
    with db.session() as cx:
        crit = criteres_alertes(cx)
        maintenant = datetime.now(timezone.utc).isoformat(timespec="seconds")
        depuis = db.lire_reglage(cx, "derniere_alerte")
        if not depuis:  # premier passage : on ne renvoie pas tout l'historique
            db.ecrire_reglage(cx, "derniere_alerte", maintenant)
            return 0
        if not crit.get("alertes"):
            return 0
        par_github = bool(os.getenv("GITHUB_TOKEN") and os.getenv("GITHUB_REPOSITORY"))
        par_mail = bool(settings.SMTP_HOST and crit.get("emails"))
        if not (par_github or par_mail):
            log.info("Alertes : aucun canal configuré (SMTP ou GitHub), rien n'est envoyé")
            return 0
        avis = nouveaux_correspondants(cx, depuis, crit)
        if avis:
            if par_github:
                creer_ticket_github(avis)
            if par_mail:
                envoyer(crit["emails"], *composer(avis))
            log.info("Alerte envoyée : %s avis", len(avis))
        db.ecrire_reglage(cx, "derniere_alerte", maintenant)
        return len(avis)
