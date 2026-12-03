"""Parcours de l'interface sur les données de démonstration."""

import os
import tempfile

os.environ.setdefault("VIGIE_DATA_DIR", tempfile.mkdtemp())
os.environ["VIGIE_SCHEDULE_HOURS"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from vigie import db, demo  # noqa: E402
from vigie.web.app import app  # noqa: E402


def client():
    db.init()
    demo.charger()
    return TestClient(app)


def test_pages_principales():
    c = client()
    for url in ["/", "/appels", "/appels?statut=tous", "/attributions", "/favoris", "/veille", "/sources",
                "/appels?q=salle&region=Nouvelle-Aquitaine", "/attributions?tri=montant&dept=69"]:
        r = c.get(url)
        assert r.status_code == 200, url
    assert "Talence" in c.get("/appels").text
    assert "Lamartine" in c.get("/attributions?q=lamartine").text
    assert "Lamartine" not in c.get("/attributions?q=talence").text


def test_veille_correspondance_et_favori():
    c = client()
    r = c.post("/veille", data={"regions": ["Nouvelle-Aquitaine"], "mots_cles": "salle\npolyvalente",
                                "procedures": ["concours"], "emails": "moi@agence.fr", "alertes": "on"},
               follow_redirects=True)
    assert r.status_code == 200 and "Critères enregistrés" in r.text
    assert "Correspond" in c.get("/appels?corresp=forte").text
    uid = "demo:talence-salle-450"
    fiche = c.get(f"/avis/{uid}").text
    assert "Correspond à vos critères" in fiche and "6,2 M€" in fiche
    c.post(f"/avis/{uid}/favori", data={})
    assert "Talence" in c.get("/favoris").text
    c.post(f"/avis/{uid}/favori", data={"action": "note", "note": "Go : voir avec BET structure"})
    assert "BET structure" in c.get("/favoris").text


def test_export_csv():
    c = client()
    r = c.get("/export.csv?type=attribution")
    assert r.status_code == 200 and "Lamartine" in r.text and r.text.startswith("﻿titre;")


def test_mot_de_passe(monkeypatch):
    from vigie import settings
    monkeypatch.setattr(settings, "PASSWORD", "secret")
    c = client()
    assert c.get("/").status_code == 401
    assert c.get("/", auth=("vigie", "secret")).status_code == 200
