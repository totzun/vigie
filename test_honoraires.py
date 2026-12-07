"""Montant des travaux lu dans le texte, liaison appel -> attribution, taux d'honoraires."""

import os
import tempfile

os.environ.setdefault("VIGIE_DATA_DIR", tempfile.mkdtemp())

import pytest  # noqa: E402

from vigie import db, honoraires, settings  # noqa: E402
from vigie.models import APPEL, ATTRIBUTION, Avis  # noqa: E402


@pytest.mark.parametrize("texte, attendu", [
    ("L'enveloppe financière affectée aux travaux est de 4 286 000,00 € HT.", 4_286_000),
    ("Montant prévisionnel du coût des travaux est, en valeur juin 2024, de 7.700.000 euros", 7_700_000),
    ("Coût travaux : 2 250 000 euro", 2_250_000),
    ("Le budget travaux s'élève à 6,2 M€ HT", 6_200_000),
    ("Enveloppe travaux : 850 k€", 850_000),
    ("Travaux : 6 234 000 € HT. Groupement autorisé.", 6_234_000),
])
def test_extraire(texte, attendu):
    assert honoraires.extraire_travaux(texte)[0] == attendu


@pytest.mark.parametrize("texte", [
    "Accord-cadre de travaux, montant maximum de commande par période : 100.000 euro",
    "Montant travaux inférieur à 850 000 euro",
    "Mission de maîtrise d'œuvre pour 40 logements",
    "Le montant des travaux est de 12 euros",          # invraisemblable
])
def test_ignorer(texte):
    assert honoraires.extraire_travaux(texte) == (None, None)


def test_taux():
    assert honoraires.taux(373_178, 4_200_000) == pytest.approx(0.0888, abs=1e-3)
    assert honoraires.taux(20_000, 50_000_000) is None and honoraires.taux(None, 1) is None


def test_liaison_et_migration(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "h.sqlite3")
    db.init()
    with db.session() as cx:
        db.upsert(cx, Avis("ted", "1", APPEL, "MOE réhabilitation de 120 logements résidence Bellevue",
                           acheteur="ALLIADE HABITAT",
                           description="L'enveloppe affectée aux travaux est de 4 000 000 € HT"), "t")
        db.upsert(cx, Avis("decp", "x", ATTRIBUTION, "MOE rehabilitation 120 logements residence Bellevue",
                           acheteur="Alliade Habitat", montant=360_000), "t")
        db.upsert(cx, Avis("decp", "y", ATTRIBUTION, "Entretien des espaces verts",
                           acheteur="Alliade Habitat", montant=50_000), "t")
        assert honoraires.relier(cx) == 1
        r = cx.execute("SELECT travaux, travaux_source FROM avis WHERE uid='decp:x'").fetchone()
        assert (r["travaux"], r["travaux_source"]) == (4_000_000, "ted:1")
        assert honoraires.taux(360_000, r["travaux"]) == pytest.approx(0.09)
        # une base plus ancienne, sans les colonnes : elles sont ajoutées et remplies à l'ouverture
        for col in ("travaux", "travaux_extrait", "travaux_source"):
            cx.execute(f"ALTER TABLE avis DROP COLUMN {col}")
    db.init()
    with db.session() as cx:
        assert cx.execute("SELECT travaux FROM avis WHERE uid='ted:1'").fetchone()[0] == 4_000_000
