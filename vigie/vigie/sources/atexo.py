"""Profils acheteurs Atexo MPE (PLACE, Maximilien, Mégalis Bretagne et beaucoup d'autres).

Ces plateformes n'ont pas d'API publique : on lit la recherche avancée comme le ferait
un navigateur. Le site est une application PRADO : chaque action est un POST qui
renvoie tous les champs du formulaire de la page précédente (dont PRADO_PAGESTATE)
sur la même session, avec PRADO_POSTBACK_TARGET = le contrôle « cliqué ».

Déroulé (par plateforme) :
  1. GET  /?page=Entreprise.EntrepriseAdvancedSearch&searchAnnCons
  2. POST « lancerRecherche » sur une plage de dates large -> toutes les consultations en cours
  3. POST « listePageSizeTop » = 20 -> 20 résultats par page
  4. POST « DefaultButtonTop » + « numPageTop » = n pour chaque page suivante
  5. Pour les consultations retenues : GET de la fiche pour le code CPV.

Une requête par seconde au plus par défaut (réglable).
"""

import re
from collections.abc import Iterator
from datetime import date, datetime
from math import ceil
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from lxml import html as lhtml

from .. import settings
from ..matching import dans_perimetre
from ..models import APPEL, Avis
from ..referentiel import normalise_dept
from .base import ErreurSource, Source

PARIS = ZoneInfo("Europe/Paris")
PAR_PAGE = 20
P_RECHERCHE = "ctl0$CONTENU_PAGE$AdvancedSearch$"
P_RESULTATS = "ctl0$CONTENU_PAGE$resultSearch$"

MOIS = {"jan": 1, "janv": 1, "fev": 2, "fevr": 2, "mar": 3, "mars": 3, "avr": 4, "mai": 5,
        "juin": 6, "juil": 7, "aou": 8, "aout": 8, "sep": 9, "sept": 9, "oct": 10,
        "nov": 11, "dec": 12}


def _sans_accent(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t) if not unicodedata.combining(c))


def texte(noeud) -> str:
    return " ".join(noeud.text_content().split()) if noeud is not None else ""


def un(noeud, xpath: str):
    r = noeud.xpath(xpath)
    return r[0] if r else None


def date_fr(jour: str, mois: str, annee: str, heure: str | None = None):
    """('19', 'Oct.', '2026', '16:45') -> datetime Europe/Paris ; sans heure -> date."""
    cle = _sans_accent(mois.strip().rstrip(".").lower())
    m = MOIS.get(cle) or MOIS.get(cle[:4]) or MOIS.get(cle[:3])
    if not m:
        raise ValueError(f"mois inconnu : {mois!r}")
    if heure:
        h, mi = heure.split(":")
        return datetime(int(annee), m, int(jour), int(h), int(mi), tzinfo=PARIS)
    return date(int(annee), m, int(jour))


def _bloc_date(noeud):
    j = texte(un(noeud, './/div[normalize-space(@class)="day"]'))
    m = texte(un(noeud, './/div[normalize-space(@class)="month"]'))
    a = texte(un(noeud, './/div[normalize-space(@class)="year"]'))
    return j, m, a


def champs_formulaire(page: str) -> dict[str, str]:
    """Champs à renvoyer au postback suivant (cases et radios cochées seulement)."""
    arbre = lhtml.fromstring(page)
    champs = {}
    for el in arbre.iter("input", "select", "textarea"):
        nom = el.get("name")
        if not nom:
            continue
        if el.tag == "input":
            t = (el.get("type") or "text").lower()
            if t in ("submit", "button", "image", "reset", "file"):
                continue
            if t in ("checkbox", "radio") and el.get("checked") is None:
                continue
            champs[nom] = el.get("value") or ("on" if t in ("checkbox", "radio") else "")
        elif el.tag == "select":
            opts = el.findall(".//option")
            choix = next((o for o in opts if o.get("selected") is not None), opts[0] if opts else None)
            if choix is not None:
                champs[nom] = choix.get("value", texte(choix))
        else:
            champs[nom] = el.text_content()
    return champs


def nombre_resultats(page: str) -> int:
    arbre = lhtml.fromstring(page)
    for el in arbre.xpath('//*[contains(@id, "resultSearch_nombreElement")]'):
        m = re.search(r"\d+", texte(el))
        if m:
            return int(m[0])
    if "Aucun résultat" in texte(arbre):
        return 0
    raise ErreurSource("compteur de résultats introuvable (page inattendue)")


def lire_resultats(page: str) -> list[dict]:
    """Consultations d'une page de résultats."""
    sortie = []
    for bloc in lhtml.fromstring(page).xpath('//div[contains(@class, "item_consultation")]'):
        ref = un(bloc, './/input[contains(@name, "$refCons")]')
        org = un(bloc, './/input[contains(@name, "$orgCons")]')
        if ref is None or org is None:
            continue
        organisme = texte(un(bloc, './/div[contains(@id, "panelBlocDenomination")]//span[@class="small"]'))
        cp = ville = None
        m = re.fullmatch(r"(.*?)\s*\(\s*(\d[\dAB]*)?\s*-\s*(.*?)\s*\)", organisme)
        if m:
            organisme, cp, ville = m[1], m[2], m[3] or None
        lieux = []
        zone = un(bloc, './/div[contains(@class, "lieux-exe")]')
        if zone is not None:
            lieux = list(dict.fromkeys(re.findall(r"\(([0-9][0-9AB]\d?)\)", texte(zone))))
        limite = None
        cloture = un(bloc, './/div[contains(@class, "cloture-line")]')
        if cloture is not None:
            jour = un(cloture, './/div[contains(@class, "date")]')
            heure = texte(un(cloture, './/div[contains(@class, "time")]'))
            if jour is not None and re.fullmatch(r"\d{1,2}:\d{2}", heure):
                try:
                    limite = date_fr(*_bloc_date(jour), heure)
                except ValueError:
                    pass
        publiee = None
        bloc_ref = un(bloc, './/div[contains(@class, "cons_ref")]//div[contains(@class, "date")]')
        if bloc_ref is not None:
            try:
                publiee = date_fr(*_bloc_date(bloc_ref))
            except ValueError:
                pass
        ligne = un(bloc, './/div[contains(@class, "objet-line")]')
        sortie.append({
            "ref": ref.get("value"),
            "org": org.get("value"),
            "reference": texte(un(ligne, './/div[@class="small pull-left"]')) if ligne is not None else "",
            "intitule": texte(un(ligne, './/div[contains(@class, "truncate")]')) if ligne is not None else "",
            "objet": texte(un(bloc, './/div[contains(@id, "panelBlocObjet")]//span[@class="small"]')),
            "procedure": texte(un(bloc, './/div[@class="cons_procedure"]//span')),
            "categorie": texte(un(bloc, './/div[contains(@class, "cons_categorie")]//span')),
            "organisme": organisme,
            "code_postal": cp,
            "ville": ville,
            "lieux": lieux,
            "date_limite": limite,
            "date_publication": publiee,
        })
    return sortie


def lire_fiche(page: str) -> dict:
    arbre = lhtml.fromstring(page)

    def valeur(libelle):
        return un(arbre, f'//li[label[starts-with(normalize-space(.), "{libelle}")]]/div')

    cpv = re.findall(r"\d{8}", texte(valeur("Code CPV")))
    return {
        "cpv": list(dict.fromkeys(cpv)),
        "entite": texte(valeur("Entité publique")) or None,
        "entite_achat": texte(valeur("Entité d'Achat")) or None,
    }


class Atexo(Source):
    nom = "atexo"
    libelle = "Profils acheteurs (Atexo)"

    def __init__(self, conf=None, client=None):
        conf = {"pause_secondes": 1.0, **(conf or {})}
        super().__init__(conf, client)

    def _postback(self, url: str, page: str, cible: str, **valeurs) -> str:
        form = champs_formulaire(page)
        form.update(valeurs)
        form["PRADO_POSTBACK_TARGET"] = cible
        return self.requete("POST", url, data=form).text

    def consultations(self, base: str) -> Iterator[dict]:
        url = f"{base}/?page=Entreprise.EntrepriseAdvancedSearch&searchAnnCons"
        page = self.requete("GET", url).text
        dans_dix_ans = date.today().replace(year=date.today().year + 10, day=1)
        page = self._postback(url, page, f"{P_RECHERCHE}lancerRecherche", **{
            f"{P_RECHERCHE}dateMiseEnLigneStart": "01/01/2000",
            f"{P_RECHERCHE}dateMiseEnLigneEnd": f"{dans_dix_ans:%d/%m/%Y}",
        })
        total = nombre_resultats(page)
        if total == 0:
            return
        page = self._postback(url, page, f"{P_RESULTATS}listePageSizeTop",
                              **{f"{P_RESULTATS}listePageSizeTop": str(PAR_PAGE)})
        pages = min(ceil(total / PAR_PAGE), int(self.conf.get("pages_max", 400)))
        vus = set()
        for n in range(1, pages + 1):
            if n > 1:
                page = self._postback(url, page, f"{P_RESULTATS}DefaultButtonTop",
                                      **{f"{P_RESULTATS}numPageTop": str(n)})
            lues = lire_resultats(page)
            if not lues:
                break
            for c in lues:
                if c["ref"] not in vus:
                    vus.add(c["ref"])
                    yield c
        if len(vus) < total:
            self.avertir(f"{base} : {len(vus)} consultations lues sur {total} annoncées")

    def collecter(self, depuis: date) -> Iterator[Avis]:
        perimetre = settings.config().get("perimetre", {})
        for plateforme in self.conf.get("plateformes", []):
            base = plateforme["url"].rstrip("/")
            hote = urlparse(base).hostname
            try:
                for c in self.consultations(base):
                    avis = Avis(
                        source=f"atexo:{hote}",
                        source_id=c["ref"],
                        type=APPEL,
                        titre=c["intitule"] or c["objet"] or c["reference"],
                        description=c["objet"] if c["objet"] != c["intitule"] else None,
                        acheteur=c["organisme"],
                        ville=c["ville"],
                        departements=[d for d in [*(normalise_dept(x) for x in c["lieux"]),
                                                  normalise_dept(c["code_postal"])] if d],
                        procedure=c["procedure"],
                        categorie=f"{plateforme.get('nom', hote)} · {c['categorie']}",
                        date_publication=c["date_publication"],
                        date_limite=c["date_limite"],
                        url=f"{base}/entreprise/consultation/{c['ref']}?orgAcronyme={c['org']}",
                        brut={**c, "plateforme": plateforme.get("nom", hote)},
                    )
                    avis.url_documents = avis.url
                    retenu, _ = dans_perimetre(avis, perimetre)
                    if not retenu:
                        continue
                    try:  # fiche : code CPV et acheteur exact (PLACE)
                        fiche = lire_fiche(self.requete("GET", avis.url).text)
                        avis.cpv = fiche["cpv"]
                        if fiche["entite_achat"]:
                            segment = fiche["entite_achat"].rsplit(" / ", 1)[-1]
                            avis.acheteur = segment.partition(" - ")[2] or segment
                        elif fiche["entite"]:
                            avis.acheteur = fiche["entite"]
                    except ErreurSource as e:
                        self.avertir(f"fiche {avis.url} : {e}")
                    yield avis
            except ErreurSource as e:
                self.avertir(f"{plateforme.get('nom', hote)} : {e}")

    def diagnostic(self) -> str:
        lignes = []
        for p in self.conf.get("plateformes", []):
            base = p["url"].rstrip("/")
            url = f"{base}/?page=Entreprise.EntrepriseAdvancedSearch&searchAnnCons"
            try:
                page = self.requete("GET", url, essais=2).text
                ok = "PRADO_PAGESTATE" in page
                lignes.append(f"{p.get('nom')} : {'OK' if ok else 'page inattendue'}")
            except ErreurSource as e:
                lignes.append(f"{p.get('nom')} : ERREUR {e}")
        return " | ".join(lignes)
