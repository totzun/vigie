"""Modèle commun à toutes les sources : un avis normalisé."""

from dataclasses import asdict, dataclass, field
from datetime import date, datetime

# Types d'avis
APPEL = "appel"              # appel d'offres / concours en cours de consultation
ATTRIBUTION = "attribution"  # résultat de marché (lauréat, montant)
PREINFO = "preinfo"          # avis de pré-information
RECTIFICATIF = "rectificatif"
AUTRE = "autre"

LIBELLES_TYPE = {
    APPEL: "Appel d'offres",
    ATTRIBUTION: "Attribution",
    PREINFO: "Pré-information",
    RECTIFICATIF: "Rectificatif",
    AUTRE: "Autre",
}


@dataclass
class Avis:
    source: str                    # boamp, ted, decp, atexo:<hôte>
    source_id: str                 # identifiant dans la source
    type: str                      # APPEL, ATTRIBUTION…
    titre: str
    acheteur: str | None = None
    description: str | None = None
    ville: str | None = None
    departements: list[str] = field(default_factory=list)
    cpv: list[str] = field(default_factory=list)
    procedure: str | None = None
    categorie: str | None = None   # libellé de nature / descripteurs / catégorie de la source
    date_publication: date | None = None
    date_limite: datetime | None = None
    montant: float | None = None   # montant attribué ou estimé (€ HT)
    offres: int | None = None
    titulaires: list[str] = field(default_factory=list)
    url: str | None = None
    brut: dict | None = None       # données d'origine (débogage, fiche détaillée)
    url_documents: str | None = None   # page où télécharger le dossier de consultation
    procedure_id: str | None = None    # identifiant de procédure commun à l'appel et à l'attribution
    avis_lies: list[str] = field(default_factory=list)  # uid des avis antérieurs cités

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.source_id}"

    def as_dict(self) -> dict:
        d = asdict(self)
        d["uid"] = self.uid
        return d
