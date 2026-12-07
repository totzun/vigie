"""TED (Journal officiel de l'UE) — API de recherche v3, publique, sans clé.

POST https://api.ted.europa.eu/v3/notices/search avec une requête « experte »
(même syntaxe que la recherche experte du site TED) et la liste des champs voulus.
Le mode ITERATION permet de tout parcourir avec un jeton de page suivante.
"""

import re
from collections.abc import Iterator
from datetime import date

from ..models import APPEL, ATTRIBUTION, AUTRE, PREINFO, Avis
from ..referentiel import normalise_dept
from .base import ErreurSource, Source
from .outils import liste, lire_date, lire_datetime, lire_nombre, textes

API = "https://api.ted.europa.eu/v3/notices/search"
PAGE = 100

CHAMPS = [
    "publication-number", "publication-date", "notice-title", "notice-type",
    "buyer-name", "buyer-city", "place-of-performance", "classification-cpv",
    "deadline-receipt-tender-date-lot", "deadline-receipt-request",
    "procedure-type", "winner-name", "tender-value", "links",
]
CHAMPS_MINIMUM = ["publication-number", "publication-date", "notice-title", "notice-type",
                  "buyer-name", "classification-cpv"]
# Titre et description donnés par l'acheteur. Indispensables pour les avis à l'ancien
# format (jusqu'à début 2024), dont le titre TED est générique : « France-Lyon: Études
# techniques ». Demandés à part : si l'API les refuse, on continue sans eux.
CHAMPS_DESCRIPTIFS = ["title-proc", "description-proc", "title-lot"]
# Identifiant de procédure (commun à l'appel et à l'attribution) et adresse des documents.
CHAMPS_LIENS = ["procedure-identifier", "document-url-lot"]
# Du plus complet au plus sûr : si l'API refuse un champ, on descend d'un palier.
PALIERS = [CHAMPS + CHAMPS_DESCRIPTIFS + CHAMPS_LIENS, CHAMPS + CHAMPS_DESCRIPTIFS, CHAMPS, CHAMPS_MINIMUM]

TITRE_GENERIQUE = re.compile(r"^[A-ZÀ-Ý][\w'’ .-]*-[^:]{1,60}:\s")


def multilingue(v, langue: str = "fra") -> str | None:
    """{'fra': ['…'], 'eng': ['…']} -> texte français, sinon anglais, sinon le premier."""
    if v is None:
        return None
    if isinstance(v, dict):
        for k in (langue, langue.upper(), "eng", "ENG"):
            if k in v and v[k]:
                t = textes(v[k])
                if t:
                    return t[0]
        for x in v.values():
            t = textes(x)
            if t:
                return t[0]
        return None
    t = textes(v)
    return t[0] if t else None


def type_avis(notice_type: str | None) -> str:
    t = (notice_type or "").lower()
    if t.startswith("can") or "award" in t or t in ("veat",):
        return ATTRIBUTION
    if t.startswith("cn") or t.startswith("subco") or "contract-notice" in t:
        return APPEL
    if t.startswith("pin"):
        return PREINFO
    return AUTRE


def lien(n: dict, numero: str) -> str:
    links = n.get("links") or {}
    for cle in ("html", "htmlDirect"):
        v = links.get(cle)
        if isinstance(v, dict):
            for k in ("FRA", "fra", "ENG", "eng"):
                if v.get(k):
                    return v[k]
    return f"https://ted.europa.eu/fr/notice/-/detail/{numero}"


def normaliser(n: dict) -> Avis:
    numero = str(n.get("publication-number"))
    depts, villes = [], []
    for code in liste(n.get("place-of-performance")):
        d = normalise_dept(str(code))
        if d:
            depts.append(d)
    titulaires = [multilingue(x) if isinstance(x, dict) else x
                  for x in liste(n.get("winner-name"))]
    if isinstance(n.get("winner-name"), dict):
        titulaires = list(dict.fromkeys(
            t for vals in n["winner-name"].values() for t in textes(vals)))
    valeurs = [lire_nombre(x) for x in liste(n.get("tender-value"))]
    valeurs = [v for v in valeurs if v]
    limites = [lire_datetime(x) for x in liste(n.get("deadline-receipt-tender-date-lot"))
               + liste(n.get("deadline-receipt-request"))]
    limites = [x for x in limites if x]
    ville = multilingue(n.get("buyer-city"))
    titre = multilingue(n.get("notice-title")) or "(sans titre)"
    titre_acheteur = multilingue(n.get("title-proc")) or multilingue(n.get("title-lot"))
    description = multilingue(n.get("description-proc"))
    if titre_acheteur and TITRE_GENERIQUE.match(titre):
        # ancien format : on garde « France-Lyon: Études techniques » en catégorie
        titre, description = titre_acheteur, " · ".join(filter(None, [titre, description]))
    elif titre_acheteur and titre_acheteur not in titre:
        description = " · ".join(filter(None, [titre_acheteur, description]))
    return Avis(
        source="ted",
        source_id=numero,
        type=type_avis(premier_texte(n.get("notice-type"))),
        titre=titre,
        description=description,
        acheteur=multilingue(n.get("buyer-name")),
        ville=ville,
        departements=depts,
        cpv=[str(c) for c in liste(n.get("classification-cpv"))],
        procedure=premier_texte(n.get("procedure-type")),
        categorie="TED · " + (premier_texte(n.get("notice-type")) or ""),
        date_publication=lire_date(n.get("publication-date")),
        date_limite=min(limites) if limites else None,
        montant=sum(valeurs) if valeurs else None,
        titulaires=[t for t in titulaires if t],
        url=lien(n, numero),
        brut=n,
        url_documents=premier_texte(n.get("document-url-lot")),
        procedure_id=premier_texte(n.get("procedure-identifier")),
    )


def premier_texte(v) -> str | None:
    t = textes(v)
    return t[0] if t else None


class Ted(Source):
    nom = "ted"
    version = 4  # v4 : identifiant de procédure et adresse des documents
    libelle = "TED (JOUE)"

    def requete_experte(self, depuis: date) -> str:
        pays = " ".join(self.conf.get("pays") or ["FRA"])
        cpv = " ".join(self.conf.get("cpv") or ["71200000"])
        return (f"(buyer-country IN ({pays}) OR place-of-performance IN ({pays}))"
                f" AND classification-cpv IN ({cpv})"
                f" AND publication-date>={depuis:%Y%m%d}")

    def _chercher(self, requete: str, champs: list[str]) -> Iterator[dict]:
        corps = {"query": requete, "fields": champs, "limit": PAGE,
                 "scope": "ALL", "paginationMode": "ITERATION"}
        while True:
            data = self.requete("POST", API, json=corps).json()
            notices = data.get("notices") or []
            yield from notices
            jeton = data.get("iterationNextToken")
            if not notices or not jeton:
                return
            corps = {**corps, "iterationNextToken": jeton}

    def _collecter_requete(self, requete: str) -> Iterator[Avis]:
        notices = None
        palier = getattr(self, "_palier", 0)
        while True:
            try:
                notices = list(self._chercher(requete, PALIERS[palier]))
                break
            except ErreurSource as e:
                if "HTTP 400" not in str(e) or palier == len(PALIERS) - 1:
                    raise
                # Un nom de champ refusé par l'API : on réessaie avec moins de champs,
                # et on s'en souvient pour les requêtes suivantes.
                palier += 1
                self._palier = palier
                self.avertir(f"champs refusés, nouvel essai avec moins de champs ({e})")
        for n in notices:
            try:
                yield normaliser(n)
            except Exception as e:
                self.avertir(f"avis illisible ({n.get('publication-number')}) : {e!r}")

    def collecter(self, depuis: date) -> Iterator[Avis]:
        yield from self._collecter_requete(self.requete_experte(depuis))

    def collecter_attributions(self, debut: date, fin: date) -> Iterator[Avis]:
        """Historique : avis publiés entre `debut` (inclus) et `fin` (exclu) ; seuls les
        avis d'attribution sont gardés."""
        requete = self.requete_experte(debut) + f" AND publication-date<{fin:%Y%m%d}"
        for avis in self._collecter_requete(requete):
            if avis.type == ATTRIBUTION:
                yield avis

    def diagnostic(self) -> str:
        corps = {"query": self.requete_experte(date.today().replace(day=1)),
                 "fields": CHAMPS, "limit": 1, "page": 1}
        data = self.requete("POST", API, json=corps).json()
        return f"OK — {data.get('totalNoticeCount', '?')} avis ce mois-ci dans le périmètre CPV"
