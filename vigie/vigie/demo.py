"""Données de démonstration (source « demo ») pour voir l'interface avant la première collecte.

Ce sont de vrais avis publics de fin 2026, recopiés à la main. Supprimez-les avec
`python -m vigie demo --supprimer`.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from . import db
from .models import APPEL, ATTRIBUTION, Avis

P = ZoneInfo("Europe/Paris")

AVIS = [
    Avis("demo", "talence-salle-450", APPEL,
         "Construction salle polyvalente de diffusion 450 places, Talence",
         acheteur="Commune de Talence", ville="Talence", departements=["33"], cpv=["71221000"],
         procedure="Concours restreint", categorie="Concours MOE",
         description="Concours restreint de maîtrise d'œuvre sur esquisse. Travaux : 6 234 000 € HT. "
                     "Groupement autorisé.",
         date_publication=date(2026, 11, 20), date_limite=datetime(2026, 12, 26, 12, 0, tzinfo=P),
         montant=6234000),
    Avis("demo", "lyon-lamartine", ATTRIBUTION,
         "MOE, Groupe scolaire Lamartine : cour, escalade et chaufferie à Lyon",
         acheteur="Ville de Lyon", ville="Lyon", departements=["69"], cpv=["71221000"],
         categorie="Scolaire & petite enfance", date_publication=date(2026, 11, 25),
         montant=373178, offres=14,
         titulaires=["Insolites Architectures", "SILT", "Pure Ingénierie", "Amplitude Conseil",
                     "Régénération", "Cyprium", "Eegenie"]),
    Avis("demo", "valence-briffaut", ATTRIBUTION,
         "Construction du bâtiment Briffaut Commun et réhabilitation partielle des bâtiments Briffaut A et B",
         ville="Valence", departements=["26"], categorie="Concours MOE",
         date_publication=date(2026, 10, 23), offres=3,
         titulaires=["Brenas Doucerain Architectes"]),
    Avis("demo", "menton-chantemerle", ATTRIBUTION,
         "Réhabilitation technique et énergétique de la résidence Chantemerle (61 logements)",
         ville="Menton", departements=["06"], categorie="Marché MOE",
         date_publication=date(2026, 12, 1), montant=161910, offres=5,
         titulaires=["Marin Architectes"]),
    Avis("demo", "nimes-garons", ATTRIBUTION,
         "Création d'un espace d'hébergement et tertiaire, base de la Sécurité civile de Nîmes-Garons",
         ville="Nîmes", departements=["30"], categorie="Concours MOE",
         date_publication=date(2026, 11, 23), offres=3,
         titulaires=["Atelier d'architecture Emmanuel Nebout"]),
    Avis("demo", "plessis-pate-cuisine", ATTRIBUTION,
         "Restructuration et extension de la cuisine centrale de l'école élémentaire Léon Blum",
         ville="Le Plessis-Pâté", departements=["91"], categorie="Marché MOE",
         date_publication=date(2026, 12, 1), montant=188725, offres=17,
         titulaires=["FAM Architectures"]),
    Avis("demo", "vic-sur-cere-rn122", ATTRIBUTION,
         "Aménagement de la traversée du bourg par la RN 122",
         ville="Vic-sur-Cère", departements=["15"], categorie="Urbanisme & paysage",
         date_publication=date(2026, 11, 10), montant=462672, offres=7,
         titulaires=["Luc Leotoing Paysage Urbanisme"]),
]


def charger() -> int:
    db.init()
    with db.session() as cx:
        for a in AVIS:
            db.upsert(cx, a, "démonstration")
    return len(AVIS)


def supprimer() -> int:
    with db.session() as cx:
        cx.execute("DELETE FROM avis_fts WHERE uid LIKE 'demo:%'")
        return cx.execute("DELETE FROM avis WHERE source='demo'").rowcount
