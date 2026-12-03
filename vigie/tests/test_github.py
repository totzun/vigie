"""Version GitHub : export statique, purge, alertes par ticket."""

import json
import os
import tempfile

os.environ.setdefault("VIGIE_DATA_DIR", tempfile.mkdtemp())

from vigie import alertes, db, demo, export, settings  # noqa: E402
from vigie.models import APPEL, Avis  # noqa: E402


def test_export_statique(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "e.sqlite3")
    demo.charger()
    r = export.exporter(tmp_path / "site")
    site = tmp_path / "site"
    assert r["avis"] == 7
    for f in ["index.html", "app.js", "style.css", ".nojekyll", "donnees/avis.json", "donnees/etat.json"]:
        assert (site / f).exists(), f
    avis = json.loads((site / "donnees/avis.json").read_text())
    talence = next(a for a in avis if "Talence" in a["titre"])
    assert talence["departements"] == ["33"] and talence["type"] == "appel"
    etat = json.loads((site / "donnees/etat.json").read_text())
    assert "Île-de-France" in etat["regions"] and etat["sources"]
    assert export.purger()["supprimes"] == 0


def test_alerte_par_ticket(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "a.sqlite3")
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    alertes_yaml = tmp_path / "alertes.yaml"
    alertes_yaml.write_text("regions: ['Nouvelle-Aquitaine']\nmots_cles: ['scolaire']\nalertes: true\n")
    monkeypatch.setattr(settings, "CONFIG_PATH", tmp_path / "vigie.yaml")
    for k, v in {"GITHUB_ACTIONS": "true", "GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "moi/vigie",
                 "VIGIE_BASE_URL": "https://moi.github.io/vigie"}.items():
        monkeypatch.setenv(k, v)
    db.init()
    with db.session() as cx:
        db.ecrire_reglage(cx, "derniere_alerte", "2000-01-01T00:00:00+00:00")
        db.upsert(cx, Avis("boamp", "1", APPEL, "MOE groupe scolaire à Mérignac", departements=["33"]), "test")
        db.upsert(cx, Avis("boamp", "2", APPEL, "MOE gymnase à Lille", departements=["59"]), "test")

    envois = []

    class Rep:
        def raise_for_status(self):
            pass

    import httpx
    monkeypatch.setattr(httpx, "post", lambda url, **kw: envois.append((url, kw["json"])) or Rep())
    assert alertes.envoyer_alertes() == 1
    url, corps = envois[0]
    assert url == "https://api.github.com/repos/moi/vigie/issues"
    assert "Mérignac" in corps["body"] and "Lille" not in corps["body"]
    assert "https://moi.github.io/vigie/#/avis/boamp%3A1" in corps["body"]
