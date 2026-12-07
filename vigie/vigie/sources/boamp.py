"""BOAMP — API officielle de la DILA (plateforme Opendatasoft, sans clé).

Jeu de données `boamp` : une ligne par avis, avec les champs indexés (objet,
acheteur, dates, départements, descripteurs…) et deux champs JSON en texte,
`gestion` et `donnees`, qui portent l'avis complet (CPV, titulaires, montants).
"""

import json
import re
from collections.abc import Iterator
from datetime import date, timedelta

from ..models import APPEL, ATTRIBUTION, AUTRE, PREINFO, RECTIFICATIF, Avis
from ..referentiel import normalise_dept
from .base import Source
from .outils import chercher_cles, cpv_dans, liste, lire_date, lire_datetime, lire_nombre, textes

API = "https://boamp-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/boamp/records"
PAGE = 100
OFFSET_MAX = 9900  # limite Opendatasoft (offset + limit <= 10 000)
URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)


def _cle(d: dict, *noms):
    """Lecture tolérante : `dateparution`, `date_parution`, `dateParution`…"""
    index = {re.sub(r"[_\-]", "", k).lower(): k for k in d}
    for n in noms:
        k = index.get(re.sub(r"[_\-]", "", n).lower())
        if k is not None and d[k] not in (None, ""):
            return d[k]
    return None


def type_avis(nature: str | None, libelle: str | None) -> str:
    n = f"{nature or ''} {libelle or ''}".upper()
    if "ATTRIBUTION" in n or "RESULTAT" in n or "RÉSULTAT" in n:
        return ATTRIBUTION
    if "RECTIF" in n or "ANNULATION" in n:
        return RECTIFICATIF
    if "PRE-INFORMATION" in n or "PRÉ-INFORMATION" in n or "PERIODIQUE" in n:
        return PREINFO
    if "APPEL" in n or "QUALIFICATION" in n or "CONCOURS" in n:
        return APPEL
    return AUTRE


def _json(v):
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str) and v[:1] in "{[":
        try:
            return json.loads(v)
        except ValueError:
            return None
    return None


def normaliser(rec: dict) -> Avis:
    idweb = str(_cle(rec, "idweb", "id") or "")
    nature = _cle(rec, "nature")
    nature_lib = _cle(rec, "nature_libelle", "nature_categorise_libelle")
    donnees = _json(_cle(rec, "donnees")) or {}

    depts = []
    for v in liste(_cle(rec, "code_departement", "code_departement_prestation")):
        d = normalise_dept(str(v))
        if d:
            depts.append(d)

    descripteurs = [str(x) for x in liste(_cle(rec, "descripteur_libelle"))]
    titulaires = [str(x) for x in liste(_cle(rec, "titulaire")) if x]
    if not titulaires and donnees:
        noms = chercher_cles(donnees, re.compile(r"^(titulaire|denomination|RegistrationName)$", re.I))
        titulaires = list(dict.fromkeys(t for v in noms for t in textes(v) if len(t) > 2))[:10]

    montant = None
    if donnees:
        for v in chercher_cles(donnees, re.compile(r"^(montant|valeurTotale|TotalAmount|"
                                                   r"PayableAmount|valeur)$", re.I)):
            for t in textes(v):
                montant = lire_nombre(t)
                if montant:
                    break
            if montant:
                break

    description = None
    if donnees:  # objet détaillé, où l'acheteur écrit notamment le montant des travaux
        blocs = chercher_cles(donnees, re.compile(r"description|objet_complet|caracteristiques|quantite", re.I))
        morceaux = list(dict.fromkeys(t.strip() for v in blocs for t in textes(v) if len(t.strip()) > 30))
        description = " · ".join(morceaux)[:1500] or None

    url_documents = None
    if donnees:  # adresse des documents de la consultation (profil acheteur)
        zones = chercher_cles(donnees, re.compile(r"CallForTendersDocumentReference|URL_DOCUMENT|"
                                                   r"ADRESSE_DOCUMENT|URL_PROFIL", re.I)) or [donnees]
        for z in zones:
            for t in textes(z):
                m = URL_RE.search(t)
                if m and not re.search(r"boamp\.fr|europa\.eu|legifrance", m.group(0)):
                    url_documents = m.group(0).rstrip(".,;)")
                    break
            if url_documents:
                break
    lies = [f"boamp:{x}" for x in liste(_cle(rec, "annonce_lie")) if x]

    url = _cle(rec, "url_avis") or f'https://www.boamp.fr/pages/avis/?q=idweb:"{idweb}"'
    return Avis(
        source="boamp",
        source_id=idweb,
        type=type_avis(nature, nature_lib),
        titre=str(_cle(rec, "objet") or "(sans objet)"),
        description=description,
        acheteur=_cle(rec, "nomacheteur", "nom_acheteur"),
        departements=depts,
        cpv=cpv_dans(donnees) if donnees else [],
        procedure=_cle(rec, "procedure_libelle", "procedure_categorise", "type_procedure"),
        categorie=" · ".join(filter(None, [nature_lib, *descripteurs])) or None,
        date_publication=lire_date(_cle(rec, "dateparution")),
        date_limite=lire_datetime(_cle(rec, "datelimitereponse")),
        montant=montant,
        titulaires=titulaires,
        url=url,
        brut={k: v for k, v in rec.items() if k not in ("donnees", "gestion")},
        url_documents=url_documents,
        procedure_id=_cle(rec, "contractfolderid"),
        avis_lies=lies,
    )


class Boamp(Source):
    nom = "boamp"
    version = 3  # v3 : identifiant de procédure, avis liés, adresse du dossier de consultation
    libelle = "BOAMP"

    def _page(self, where: str, offset: int) -> dict:
        params = {"where": where, "limit": PAGE, "offset": offset, "order_by": "idweb"}
        return self.requete("GET", API, params=params).json()

    def _parcourir(self, where: str, etiquette: str) -> Iterator[Avis]:
        offset, total = 0, None
        while True:
            data = self._page(where, offset)
            total = data.get("total_count", 0) if total is None else total
            resultats = data.get("results") or []
            for rec in resultats:
                try:
                    yield normaliser(rec)
                except Exception as e:  # un avis illisible ne bloque pas la collecte
                    self.avertir(f"avis illisible ({rec.get('idweb')}) : {e!r}")
            offset += PAGE
            if not resultats or offset >= total:
                break
            if offset > OFFSET_MAX:
                self.avertir(f"{etiquette} : plus de {OFFSET_MAX} avis, la fin est ignorée")
                break

    def collecter(self, depuis: date) -> Iterator[Avis]:
        jour = depuis
        while jour <= date.today():
            yield from self._parcourir(f"dateparution = date'{jour.isoformat()}'", str(jour))
            jour += timedelta(days=1)

    def collecter_attributions(self, debut: date, fin: date) -> Iterator[Avis]:
        """Historique : seulement les résultats de marché publiés entre `debut` (inclus)
        et `fin` (exclu), filtrés côté BOAMP, par semaines (par jours si une semaine
        dépasse la limite de pagination)."""
        a = debut
        while a < fin:
            b = min(fin, a + timedelta(days=7))
            where = (f"dateparution >= date'{a.isoformat()}' AND dateparution < date'{b.isoformat()}'"
                     " AND nature = 'ATTRIBUTION'")
            total = self._page(where, 0).get("total_count", 0)
            if total > OFFSET_MAX and (b - a).days > 1:
                yield from self.collecter_attributions_jours(a, b)
            else:
                yield from self._parcourir(where, f"{a} → {b}")
            a = b

    def collecter_attributions_jours(self, debut: date, fin: date) -> Iterator[Avis]:
        jour = debut
        while jour < fin:
            yield from self._parcourir(f"dateparution = date'{jour.isoformat()}' AND nature = 'ATTRIBUTION'",
                                       str(jour))
            jour += timedelta(days=1)

    def diagnostic(self) -> str:
        data = self.requete("GET", API, params={"limit": 1, "order_by": "dateparution desc"}).json()
        rec = (data.get("results") or [{}])[0]
        return (f"OK — {data.get('total_count')} avis au total, dernier publié le "
                f"{_cle(rec, 'dateparution')} ; champs : {', '.join(sorted(rec))[:400]}")
