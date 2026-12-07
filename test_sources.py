"""Tests des connecteurs sur des échantillons au format des sources (sans réseau)."""

import json
from datetime import date

import httpx
import pytest

from vigie.matching import dans_perimetre
from vigie.models import APPEL, ATTRIBUTION
from vigie.sources import atexo, boamp, decp, ted

PERIMETRE = {"cpv_prefixes": ["712", "714"],
             "mots_cles": ["maitrise d'oeuvre", "moe", "architecte", "architecture"],
             "exclusions": ["informatique", "logiciel"]}


# ----------------------------------------------------------------------------- BOAMP
REC_BOAMP = {
    "idweb": "26-123456", "objet": "Maîtrise d'œuvre pour la rénovation du groupe scolaire Jean Jaurès",
    "nomacheteur": "Commune de Rezé", "dateparution": "2026-12-01",
    "datelimitereponse": "2027-01-15T12:00:00+01:00", "code_departement": ["44"],
    "descripteur_libelle": ["Maîtrise d'oeuvre", "Bâtiment"], "nature": "APPEL_OFFRE",
    "nature_libelle": "Avis de marché", "procedure_libelle": "Procédure adaptée",
    "url_avis": "https://www.boamp.fr/pages/avis/?q=idweb:26-123456",
    "donnees": json.dumps({"EFORMS": {"ContractNotice": {"cac:ProcurementProject": {
        "cac:MainCommodityClassification": {"cbc:ItemClassificationCode": {"#text": "71221000"}}}}}}),
}
REC_BOAMP_ATTRIB = {
    "idweb": "26-999", "objet": "MOE extension crèche", "nomacheteur": "Ville de Lille",
    "dateparution": "2026-11-30", "code_departement": "59", "nature": "ATTRIBUTION",
    "nature_libelle": "Résultat de marché", "titulaire": ["Atelier A", "BET B"],
}


def test_boamp_normaliser_appel():
    a = boamp.normaliser(REC_BOAMP)
    assert a.uid == "boamp:26-123456" and a.type == APPEL
    assert a.departements == ["44"] and a.cpv == ["71221000"]
    assert a.date_publication == date(2026, 12, 1)
    assert a.date_limite.isoformat().startswith("2027-01-15T12:00")
    assert "Maîtrise d'oeuvre" in a.categorie
    assert dans_perimetre(a, PERIMETRE)[0]


def test_boamp_normaliser_attribution():
    a = boamp.normaliser(REC_BOAMP_ATTRIB)
    assert a.type == ATTRIBUTION and a.titulaires == ["Atelier A", "BET B"]
    assert a.departements == ["59"]


def test_boamp_pagination():
    appels = []

    def repondre(req: httpx.Request):
        appels.append(dict(req.url.params))
        off = int(req.url.params["offset"])
        res = [REC_BOAMP | {"idweb": f"26-{off + i}"} for i in range(100 if off == 0 else 20)]
        return httpx.Response(200, json={"total_count": 120, "results": res})

    src = boamp.Boamp({"pause_secondes": 0}, httpx.Client(transport=httpx.MockTransport(repondre)))
    avis = list(src.collecter(date.today()))
    assert len(avis) == 120 and len(appels) == 2
    assert "dateparution = date'" in appels[0]["where"]


# ----------------------------------------------------------------------------- TED
NOTICE_TED = {
    "publication-number": "712345-2026", "publication-date": "2026-12-02+01:00",
    "notice-title": {"fra": "France – Services d'architecture – Construction d'un collège à Nantes",
                     "eng": "France – Architectural services"},
    "notice-type": "cn-standard", "buyer-name": {"fra": ["Département de Loire-Atlantique"]},
    "buyer-city": {"fra": ["Nantes"]}, "place-of-performance": ["FRG01", "FRA"],
    "classification-cpv": ["71200000", "71221000"],
    "deadline-receipt-tender-date-lot": ["2027-01-20T12:00:00+01:00", "2027-01-22T12:00:00+01:00"],
    "links": {"html": {"FRA": "https://ted.europa.eu/fr/notice/-/detail/712345-2026"}},
}


def test_ted_normaliser():
    a = ted.normaliser(NOTICE_TED)
    assert a.type == APPEL and a.uid == "ted:712345-2026"
    assert a.titre.startswith("France – Services d'architecture")
    assert a.acheteur == "Département de Loire-Atlantique"
    assert a.departements == ["44"] and "71221000" in a.cpv
    assert a.date_limite.isoformat().startswith("2027-01-20")


def test_ted_attribution_et_iteration():
    pages = [
        {"notices": [NOTICE_TED | {"notice-type": "can-standard", "winner-name": {"fra": ["Agence X"]},
                                   "tender-value": ["150000"]}], "iterationNextToken": "t1"},
        {"notices": [NOTICE_TED | {"publication-number": "2-2026"}], "iterationNextToken": None},
    ]
    corps = []

    def repondre(req):
        corps.append(json.loads(req.content))
        return httpx.Response(200, json=pages[len(corps) - 1])

    src = ted.Ted({"pause_secondes": 0, "cpv": ["71200000"]},
                  httpx.Client(transport=httpx.MockTransport(repondre)))
    avis = list(src.collecter(date(2026, 12, 1)))
    assert [a.type for a in avis] == [ATTRIBUTION, APPEL]
    assert avis[0].titulaires == ["Agence X"] and avis[0].montant == 150000
    assert "publication-date>=20261201" in corps[0]["query"]
    assert corps[1]["iterationNextToken"] == "t1"


def test_ted_repli_si_champ_refuse():
    appels = []

    def repondre(req):
        corps = json.loads(req.content)
        appels.append(corps["fields"])
        if "winner-name" in corps["fields"]:
            return httpx.Response(400, json={"message": "Unknown field winner-name"})
        return httpx.Response(200, json={"notices": [NOTICE_TED]})

    src = ted.Ted({"pause_secondes": 0}, httpx.Client(transport=httpx.MockTransport(repondre)))
    avis = list(src.collecter(date(2026, 12, 1)))
    assert len(avis) == 1 and src.avertissements


# ----------------------------------------------------------------------------- Atexo
def bloc(ref, intitule, objet, jour="15", mois="Janv.", annee="2027"):
    return f"""
<div class="item_consultation">
  <input type="hidden" name="ctl0$CONTENU_PAGE$resultSearch$tableauResultSearch$ctl1$refCons" value="{ref}">
  <input type="hidden" name="ctl0$CONTENU_PAGE$resultSearch$tableauResultSearch$ctl1$orgCons" value="a1b">
  <div class="cons_ref"><div class="date"><div class="day">02</div><div class="month">Déc.</div><div class="year">2026</div></div></div>
  <div class="cons_procedure"><span>Procédure adaptée</span></div>
  <div class="cons_categorie"><span>Services</span></div>
  <div class="objet-line"><div class="small pull-left">2026-MOE-{ref}</div><div class="truncate">{intitule}</div></div>
  <div id="ctl1_panelBlocObjet"><span class="small">{objet}</span></div>
  <div id="ctl1_panelBlocDenomination"><span class="small">Ville de Rennes (35000 - Rennes)</span></div>
  <div class="lieux-exe">(35) Ille-et-Vilaine</div>
  <div class="cloture-line"><div class="date"><div class="day">{jour}</div><div class="month">{mois}</div><div class="year">{annee}</div></div><div class="time">16:00</div></div>
</div>"""


def page_resultats(blocs, total):
    return f"""<html><body><form>
<input type="hidden" name="PRADO_PAGESTATE" value="etat-{total}">
<input type="text" name="ctl0$CONTENU_PAGE$resultSearch$numPageTop" value="1">
<select name="ctl0$CONTENU_PAGE$resultSearch$listePageSizeTop"><option value="10" selected>10</option><option value="20">20</option></select>
<span id="ctl0_CONTENU_PAGE_resultSearch_nombreElement">{total}</span>
{''.join(blocs)}
</form></body></html>"""


FICHE = """<html><body><ul>
<li><label>Code CPV :</label><div>71221000 - Services d'architecte pour les bâtiments</div></li>
<li><label>Entité publique :</label><div>Ville de Rennes</div></li>
</ul></body></html>"""

ACCUEIL = """<html><body><form><input type="hidden" name="PRADO_PAGESTATE" value="init">
<input type="text" name="ctl0$CONTENU_PAGE$AdvancedSearch$dateMiseEnLigneStart" value="">
<input type="text" name="ctl0$CONTENU_PAGE$AdvancedSearch$dateMiseEnLigneEnd" value="">
<input type="checkbox" name="caseNonCochee" value="x">
</form></body></html>"""


def test_atexo_lire_resultats():
    c = atexo.lire_resultats(page_resultats([bloc("101", "MOE école", "Maîtrise d'œuvre")], 1))[0]
    assert c["ref"] == "101" and c["org"] == "a1b"
    assert c["organisme"] == "Ville de Rennes" and c["code_postal"] == "35000"
    assert c["lieux"] == ["35"] and c["date_publication"] == date(2026, 12, 2)
    assert c["date_limite"].isoformat() == "2027-01-15T16:00:00+01:00"


def test_atexo_parcours_complet():
    blocs_p1 = [bloc(str(i), f"Maîtrise d'œuvre lot {i}", "Réhabilitation") for i in range(20)]
    blocs_p2 = [bloc("50", "Fourniture de papier", "Ramettes A4"),
                bloc("51", "Architecture informatique du SI", "Logiciel")]
    posts = []

    def repondre(req: httpx.Request):
        if req.method == "GET" and "consultation/" in req.url.path:
            return httpx.Response(200, text=FICHE)
        if req.method == "GET":
            return httpx.Response(200, text=ACCUEIL)
        form = dict(x.split("=", 1) for x in req.content.decode().split("&"))
        posts.append(form)
        cible = httpx.QueryParams(req.content.decode())["PRADO_POSTBACK_TARGET"]
        if cible.endswith("lancerRecherche"):
            return httpx.Response(200, text=page_resultats(blocs_p1[:10], 22))
        if cible.endswith("listePageSizeTop"):
            return httpx.Response(200, text=page_resultats(blocs_p1, 22))
        return httpx.Response(200, text=page_resultats(blocs_p2, 22))

    import vigie.settings as s
    s.config.cache_clear()
    src = atexo.Atexo({"pause_secondes": 0, "plateformes": [{"nom": "Test", "url": "https://exemple.fr"}]},
                      httpx.Client(transport=httpx.MockTransport(repondre)))
    avis = list(src.collecter(date.today()))
    assert len(avis) == 20                               # papier et informatique écartés
    assert avis[0].source == "atexo:exemple.fr" and avis[0].cpv == ["71221000"]
    assert avis[0].url == "https://exemple.fr/entreprise/consultation/0?orgAcronyme=a1b"
    assert len(posts) == 3                               # recherche, 20/page, page 2
    premier = httpx.QueryParams("&".join(f"{k}={v}" for k, v in posts[0].items()))
    assert premier["PRADO_PAGESTATE"] == "init" and "caseNonCochee" not in premier
    assert not src.avertissements


# ----------------------------------------------------------------------------- DECP
@pytest.fixture
def parquet_decp(tmp_path):
    import duckdb
    f = tmp_path / "decp.parquet"
    cx = duckdb.connect()
    cx.execute("""CREATE TABLE t AS SELECT * FROM (VALUES
      ('A1','MOE réhabilitation gymnase','Ville de Dijon','21','21231','Dijon','71221000',120000.0,'Procédure adaptée',6,DATE '2026-10-01','Atelier Un',true),
      ('A1','MOE réhabilitation gymnase','Ville de Dijon','21','21231','Dijon','71221000',120000.0,'Procédure adaptée',6,DATE '2026-10-01','BET Deux',true),
      ('B2','Fourniture de sel','Ville de Dijon','21','21231','Dijon','34927100',9000.0,'Procédure adaptée',2,DATE '2026-10-01','Sel SA',true),
      ('C3','MOE ancienne','CHU','69','69123','Lyon','71000000',1.0,'Appel d''offres ouvert',3,DATE '2020-01-01','X',true),
      ('D4','Mission de maîtrise d''œuvre réhabilitation 76 logements','ALLIADE HABITAT','69','42218','Saint-Étienne','71300000',200000.0,'Procédure adaptée',8,DATE '2026-09-01','Atelier Trois',true)
    ) AS v(uid, objet, acheteur_nom, acheteur_departement_code, lieuExecution_code, acheteur_commune_nom,
          codeCPV, montant, procedure, offresRecues, dateNotification, titulaire_nom, donneesActuelles)""")
    cx.execute(f"COPY t TO '{f}' (FORMAT parquet)")
    return f


def test_decp_lecture(parquet_decp, monkeypatch):
    src = decp.Decp({})
    monkeypatch.setattr(src, "telecharger", lambda: parquet_decp)
    avis = {a.source_id: a for a in src.collecter(date(2026, 1, 1))}
    assert set(avis) == {"A1", "D4"}       # D4 : MOE classée en « ingénierie » (71300000)
    assert dans_perimetre(avis["D4"], PERIMETRE)[0]
    a = avis["A1"]
    assert a.type == ATTRIBUTION and a.montant == 120000 and a.offres == 6
    assert sorted(a.titulaires) == ["Atelier Un", "BET Deux"] and a.departements == ["21"]


def test_ted_ancien_format_titre_acheteur():
    n = NOTICE_TED | {"notice-title": {"fra": "France-Lyon: Études techniques"},
                      "notice-type": "can-standard", "classification-cpv": ["71335000"],
                      "title-proc": {"fra": "Mission de maîtrise d'œuvre pour la réhabilitation de 120 logements"},
                      "buyer-name": {"fra": ["ALLIADE HABITAT"]}}
    a = ted.normaliser(n)
    assert a.titre.startswith("Mission de maîtrise d'œuvre") and "Études techniques" in a.description
    assert dans_perimetre(a, PERIMETRE)[0]              # retenu grâce au titre de l'acheteur
    sans = ted.normaliser(n | {"title-proc": None})
    assert not dans_perimetre(sans, PERIMETRE)[0]       # ce qui se passait avant


def test_ted_champs_descriptifs_refuses():
    vus = []

    def repondre(req):
        champs = json.loads(req.content)["fields"]
        vus.append(champs)
        if "title-proc" in champs:
            return httpx.Response(400, json={"message": "Unknown field title-proc"})
        return httpx.Response(200, json={"notices": [NOTICE_TED]})

    src = ted.Ted({"pause_secondes": 0}, httpx.Client(transport=httpx.MockTransport(repondre)))
    assert len(list(src.collecter(date(2026, 12, 1)))) == 1
    assert len(list(src.collecter_attributions(date(2026, 1, 1), date(2026, 2, 1)))) == 0
    assert "winner-name" in vus[1] and "title-proc" not in vus[2]   # pas de nouvel essai inutile


def test_boamp_description_et_travaux():
    rec = REC_BOAMP | {"donnees": json.dumps({"EFORMS": {"ContractNotice": {"cac:ProcurementProject": {
        "cbc:Description": {"#text": "Mission de maîtrise d'œuvre complète. L'enveloppe financière "
                                     "affectée aux travaux est de 2 975 400 euros HT.", "@languageID": "FRA"},
        "cac:MainCommodityClassification": {"cbc:ItemClassificationCode": {"#text": "71221000"}}}}}})}
    a = boamp.normaliser(rec)
    assert "2 975 400" in a.description
    from vigie.honoraires import extraire_travaux
    assert extraire_travaux(a.description)[0] == 2_975_400
