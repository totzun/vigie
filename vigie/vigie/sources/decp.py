"""DECP — données essentielles de la commande publique (attributions).

Fichier Parquet consolidé chaque jour sur data.gouv.fr (jeu « Données essentielles
de la commande publique consolidées (format tabulaire) »). Une ligne par marché et
par titulaire (et par modification) : on regroupe par `uid` et on ne garde que les
données actuelles. Le fichier n'est retéléchargé que si data.gouv.fr annonce une
version plus récente.
"""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

from .. import settings
from ..models import ATTRIBUTION, Avis
from ..referentiel import normalise_dept
from .base import ErreurSource, Source
from .outils import lire_date

DATAGOUV = "https://www.data.gouv.fr/api/1/datasets/{id}/"


class Decp(Source):
    nom = "decp"
    version = 2  # v2 : périmètre CPV élargi (MOE classée en ingénierie)
    libelle = "DECP (attributions)"

    def __init__(self, conf=None, client=None):
        super().__init__(conf, client)
        self.dossier = settings.DATA_DIR / "decp"
        self.dossier.mkdir(parents=True, exist_ok=True)
        self.fichier = self.dossier / "decp.parquet"
        self.meta = self.dossier / "decp.meta.json"

    # -- téléchargement ------------------------------------------------------
    def ressource(self) -> dict:
        ds = self.conf.get("dataset_id", "608c055b35eb4e6ee20eb325")
        data = self.requete("GET", DATAGOUV.format(id=ds)).json()
        parquets = [r for r in data.get("resources", [])
                    if (r.get("format") or "").lower() == "parquet"]
        if not parquets:
            raise ErreurSource("aucune ressource Parquet dans le jeu DECP")
        # La ressource principale est la plus lourde (les autres sont de la documentation)
        return max(parquets, key=lambda r: r.get("filesize") or 0)

    def telecharger(self) -> Path:
        res = self.ressource()
        version = res.get("last_modified") or res.get("checksum", {}).get("value")
        ancien = json.loads(self.meta.read_text()) if self.meta.exists() else {}
        if self.fichier.exists() and ancien.get("version") == version:
            return self.fichier
        tmp = self.fichier.with_suffix(".part")
        with self.client.stream("GET", res["url"], timeout=600) as rep:
            if rep.status_code >= 400:
                raise ErreurSource(f"téléchargement DECP : HTTP {rep.status_code}")
            with open(tmp, "wb") as f:
                for morceau in rep.iter_bytes(1 << 20):
                    f.write(morceau)
        tmp.replace(self.fichier)
        self.meta.write_text(json.dumps({"version": version, "url": res["url"]}))
        return self.fichier

    # -- lecture -------------------------------------------------------------
    def lire(self, fichier: Path, depuis: date) -> Iterator[dict]:
        import duckdb

        perimetre = settings.config().get("perimetre", {})
        # Large : tout le 71 (architecture + ingénierie) et les objets qui parlent de MOE ;
        # le périmètre (CPV 712/714 ou mots-clés) fait ensuite le tri fin.
        prefixes = ["71"] + [str(p) for p in perimetre.get("cpv_prefixes", ["712"])]
        cx = duckdb.connect()
        src = f"read_parquet('{fichier.as_posix()}')"
        colonnes = {r[0] for r in cx.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()}

        def col(*noms, defaut="NULL"):
            for n in noms:
                if n in colonnes:
                    return f'"{n}"'
            return defaut

        titulaire = col("titulaire_nom", "titulaire_denominationSociale")
        filtre_cpv = " OR ".join(f"CAST({col('codeCPV')} AS VARCHAR) LIKE '{p}%'" for p in prefixes)
        objet = f"lower(CAST({col('objet')} AS VARCHAR))"
        filtre_cpv += (f" OR {objet} LIKE '%oeuvre%' OR {objet} LIKE '%œuvre%'"
                       f" OR {objet} LIKE '%architect%' OR {objet} LIKE '%moe %'")
        actuelles = f"AND {col('donneesActuelles')}" if "donneesActuelles" in colonnes else ""
        requete = f"""
            SELECT {col('uid')} AS uid,
                   any_value({col('objet')}) AS objet,
                   any_value({col('acheteur_nom')}) AS acheteur,
                   any_value({col('acheteur_departement_code')}) AS dept_acheteur,
                   any_value({col('lieuExecution_code')}) AS lieu,
                   any_value({col('acheteur_commune_nom')}) AS ville,
                   any_value(CAST({col('codeCPV')} AS VARCHAR)) AS cpv,
                   max({col('montant')}) AS montant,
                   any_value({col('procedure')}) AS procedure,
                   max({col('offresRecues')}) AS offres,
                   max({col('dateNotification')}) AS date_notification,
                   string_agg(DISTINCT {titulaire}, ' ; ') AS titulaires
            FROM {src}
            WHERE ({filtre_cpv})
              AND {col('dateNotification')} >= ?
              {actuelles}
            GROUP BY 1
        """
        cur = cx.execute(requete, [depuis])
        noms = [d[0] for d in cur.description]
        while True:
            lignes = cur.fetchmany(5000)
            if not lignes:
                break
            for ligne in lignes:
                yield dict(zip(noms, ligne))

    def collecter(self, depuis: date) -> Iterator[Avis]:
        fichier = self.telecharger()
        for r in self.lire(fichier, depuis):
            depts = [d for d in (normalise_dept(r.get("lieu")), normalise_dept(r.get("dept_acheteur")))
                     if d]
            yield Avis(
                source="decp",
                source_id=str(r["uid"]),
                type=ATTRIBUTION,
                titre=(r.get("objet") or "(sans objet)").strip(),
                acheteur=r.get("acheteur"),
                ville=r.get("ville"),
                departements=list(dict.fromkeys(depts)),
                cpv=[r["cpv"]] if r.get("cpv") else [],
                procedure=r.get("procedure"),
                categorie="Données essentielles (DECP)",
                date_publication=lire_date(str(r.get("date_notification") or "")),
                montant=float(r["montant"]) if r.get("montant") is not None else None,
                offres=int(r["offres"]) if r.get("offres") is not None else None,
                titulaires=[t.strip() for t in (r.get("titulaires") or "").split(" ; ") if t.strip()],
                url=None,
                brut={k: (str(v) if v is not None else None) for k, v in r.items()},
            )

    def diagnostic(self) -> str:
        res = self.ressource()
        taille = (res.get("filesize") or 0) / 1e6
        return f"OK — fichier « {res.get('title')} », {taille:.0f} Mo, mis à jour le {res.get('last_modified')}"
