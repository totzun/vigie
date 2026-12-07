"""Orchestration : périmètre, base, doublons entre sources, alertes."""

import os
import tempfile
from datetime import date, datetime, timedelta

os.environ.setdefault("VIGIE_DATA_DIR", tempfile.mkdtemp())

from vigie import alertes, collecte, db, settings  # noqa: E402
from vigie.models import APPEL, Avis  # noqa: E402
from vigie.sources.base import Source  # noqa: E402

LIMITE = datetime.combine(date.today() + timedelta(days=20), datetime.min.time()).replace(hour=12)


def fabrique(nom, avis):
    class Faux(Source):
        def collecter(self, depuis):
            yield from avis
    Faux.nom = nom
    return Faux


def test_collecte_doublons_alertes(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "t.sqlite3")
    db.init()
    boamp = [Avis("boamp", "1", APPEL, "Maîtrise d'oeuvre pour la construction d'un groupe scolaire à Pessac",
                  acheteur="Pessac", departements=["33"], date_limite=LIMITE),
             Avis("boamp", "2", APPEL, "Achat de véhicules", date_limite=LIMITE)]
    ted = [Avis("ted", "9", APPEL, "Maitrise d'œuvre pour la construction d'un groupe scolaire - Pessac",
                cpv=["71221000"], departements=["33"], date_limite=LIMITE)]
    monkeypatch.setattr(collecte, "CONNECTEURS", {"boamp": fabrique("boamp", boamp),
                                                   "ted": fabrique("ted", ted)})
    envois = []
    monkeypatch.setattr(alertes, "envoyer", lambda *a: envois.append(a))
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.exemple.fr")

    with db.session() as cx:  # critères + première alerte déjà passée
        db.ecrire_reglage(cx, "criteres", {"regions": ["Nouvelle-Aquitaine"], "mots_cles": ["scolaire"],
                                           "emails": ["moi@agence.fr"], "alertes": True})
        db.ecrire_reglage(cx, "derniere_alerte", "2000-01-01T00:00:00+00:00")

    res = collecte.tout_collecter(["boamp", "ted"])
    assert [(r["source"], r["retenus"], r["nouveaux"]) for r in res] == [("boamp", 1, 1), ("ted", 1, 1)]
    with db.session() as cx:
        assert cx.execute("SELECT doublon_de FROM avis WHERE uid='ted:9'").fetchone()[0] == "boamp:1"
    assert len(envois) == 1 and "Pessac" in envois[0][2]   # un seul avis malgré le doublon

    # Deuxième collecte : rien de nouveau, pas de nouvel e-mail
    res = collecte.tout_collecter(["boamp", "ted"])
    assert all(r["nouveaux"] == 0 for r in res) and len(envois) == 1


def test_rattrapage_si_config_change(monkeypatch, tmp_path):
    from datetime import date, timedelta
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "r.sqlite3")
    db.init()
    monkeypatch.setattr(collecte, "CONNECTEURS", {"boamp": fabrique("boamp", [])})
    conf = {"historique_jours": 90, "chevauchement_jours": 3}
    with db.session() as cx:
        assert collecte.date_depart(cx, "boamp", conf, None) == date.today() - timedelta(days=90)
    monkeypatch.setattr(settings, "source_config", lambda n: conf)
    collecte.collecter_source("boamp")
    with db.session() as cx:   # même réglage : simple chevauchement
        assert collecte.date_depart(cx, "boamp", conf, None) == date.today() - timedelta(days=3)
        # réglage modifié : on reprend tout l'historique
        assert collecte.date_depart(cx, "boamp", {**conf, "historique_jours": 120}, None) \
            == date.today() - timedelta(days=120)
