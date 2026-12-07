"""Base SQLite : avis, recherche plein texte, historique des collectes, réglages, favoris."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone

from . import settings
from .models import Avis

SCHEMA = """
CREATE TABLE IF NOT EXISTS avis (
    uid TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    type TEXT NOT NULL,
    titre TEXT NOT NULL,
    acheteur TEXT,
    description TEXT,
    ville TEXT,
    departements TEXT,          -- codes séparés par des virgules
    cpv TEXT,
    procedure TEXT,
    categorie TEXT,
    date_publication TEXT,
    date_limite TEXT,
    montant REAL,
    offres INTEGER,
    titulaires TEXT,            -- séparés par " ; "
    url TEXT,
    brut TEXT,
    raison TEXT,                -- pourquoi l'avis est dans le périmètre
    doublon_de TEXT,            -- uid de l'avis principal s'il s'agit d'un doublon
    premiere_vue TEXT NOT NULL,
    mis_a_jour TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS avis_type_limite ON avis(type, date_limite);
CREATE INDEX IF NOT EXISTS avis_publication ON avis(date_publication);
CREATE INDEX IF NOT EXISTS avis_premiere_vue ON avis(premiere_vue);

CREATE VIRTUAL TABLE IF NOT EXISTS avis_fts USING fts5(
    uid UNINDEXED, titre, description, acheteur, titulaires, ville,
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS collectes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    debut TEXT NOT NULL,
    fin TEXT,
    statut TEXT NOT NULL,       -- en_cours, ok, partiel, erreur
    lus INTEGER DEFAULT 0,
    retenus INTEGER DEFAULT 0,
    nouveaux INTEGER DEFAULT 0,
    message TEXT
);

CREATE TABLE IF NOT EXISTS reglages (cle TEXT PRIMARY KEY, valeur TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS favoris (
    uid TEXT PRIMARY KEY,
    note TEXT,
    ajoute TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dce_essais (     -- tentatives de lecture des dossiers de consultation
    uid TEXT PRIMARY KEY,
    quand TEXT NOT NULL,
    statut TEXT NOT NULL,                     -- travaux, sans_montant, sans_document, erreur
    detail TEXT
);

CREATE TABLE IF NOT EXISTS sondes (         -- pages gardées pour diagnostic (quelques-unes)
    cle TEXT PRIMARY KEY,
    quand TEXT NOT NULL,
    url TEXT,
    statut TEXT,
    contenu TEXT
);
"""


def maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path=None) -> sqlite3.Connection:
    cx = sqlite3.connect(path or settings.DB_PATH, timeout=30)
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA journal_mode=WAL")
    cx.execute("PRAGMA foreign_keys=ON")
    return cx


@contextmanager
def session(path=None):
    cx = connect(path)
    try:
        yield cx
        cx.commit()
    finally:
        cx.close()


COLONNES_AJOUTEES = {  # colonnes apparues après la première version : ajoutées à la volée
    "travaux": "REAL",            # montant des travaux (€), lu dans le texte des avis
    "travaux_extrait": "TEXT",    # phrase d'où vient ce montant
    "travaux_source": "TEXT",     # uid de l'avis qui le donne (lui-même ou un avis lié)
    "url_documents": "TEXT",      # page du dossier de consultation (DCE)
    "procedure_id": "TEXT",       # identifiant de procédure (eForms), commun appel/attribution
    "avis_lies": "TEXT",          # uid des avis antérieurs cités, séparés par des virgules
}


def init(path=None) -> None:
    with session(path) as cx:
        cx.executescript(SCHEMA)
        existantes = {r["name"] for r in cx.execute("PRAGMA table_info(avis)")}
        nouvelles = [c for c in COLONNES_AJOUTEES if c not in existantes]
        for col in nouvelles:
            cx.execute(f"ALTER TABLE avis ADD COLUMN {col} {COLONNES_AJOUTEES[col]}")
        if "travaux" in nouvelles:
            calculer_travaux(cx)
        cx.execute("CREATE INDEX IF NOT EXISTS avis_procedure ON avis(procedure_id)")


def calculer_travaux(cx) -> int:
    """Lit le montant des travaux dans le texte de tous les avis déjà en base."""
    from .honoraires import extraire_travaux
    n = 0
    for r in cx.execute("SELECT uid, titre, description FROM avis").fetchall():
        v, extrait = extraire_travaux(" ".join(filter(None, [r["titre"], r["description"]])))
        if v:
            cx.execute("UPDATE avis SET travaux=?, travaux_extrait=?, travaux_source=uid WHERE uid=?",
                       (v, extrait, r["uid"]))
            n += 1
    return n


def _iso(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)


def upsert(cx: sqlite3.Connection, avis: Avis, raison: str) -> bool:
    """Insère ou met à jour un avis. Renvoie True s'il est nouveau."""
    now = maintenant()
    existe = cx.execute("SELECT 1 FROM avis WHERE uid=?", (avis.uid,)).fetchone()
    valeurs = {
        "uid": avis.uid,
        "source": avis.source,
        "source_id": avis.source_id,
        "type": avis.type,
        "titre": (avis.titre or "(sans titre)").strip(),
        "acheteur": avis.acheteur,
        "description": avis.description,
        "ville": avis.ville,
        "departements": ",".join(dict.fromkeys(d for d in avis.departements if d)),
        "cpv": ",".join(dict.fromkeys(c for c in avis.cpv if c)),
        "procedure": avis.procedure,
        "categorie": avis.categorie,
        "date_publication": _iso(avis.date_publication),
        "date_limite": _iso(avis.date_limite),
        "montant": avis.montant,
        "offres": avis.offres,
        "titulaires": " ; ".join(dict.fromkeys(t for t in avis.titulaires if t)),
        "url": avis.url,
        "brut": json.dumps(avis.brut, ensure_ascii=False, default=str) if avis.brut else None,
        "raison": raison,
        "mis_a_jour": now,
    }
    valeurs.update(url_documents=avis.url_documents, procedure_id=avis.procedure_id,
                   avis_lies=",".join(avis.avis_lies) or None)
    from .honoraires import extraire_travaux
    travaux, extrait = extraire_travaux(" ".join(filter(None, [valeurs["titre"], avis.description])))
    if travaux:
        valeurs.update(travaux=travaux, travaux_extrait=extrait, travaux_source=avis.uid)
    if existe:
        sets = ", ".join(f"{k}=:{k}" for k in valeurs if k != "uid")
        cx.execute(f"UPDATE avis SET {sets} WHERE uid=:uid", valeurs)
        cx.execute("DELETE FROM avis_fts WHERE uid=?", (avis.uid,))
    else:
        valeurs["premiere_vue"] = now
        cols = ", ".join(valeurs)
        cx.execute(f"INSERT INTO avis ({cols}) VALUES ({', '.join(':' + k for k in valeurs)})",
                   valeurs)
    cx.execute(
        "INSERT INTO avis_fts (uid, titre, description, acheteur, titulaires, ville) "
        "VALUES (?,?,?,?,?,?)",
        (avis.uid, valeurs["titre"], avis.description, avis.acheteur,
         valeurs["titulaires"], avis.ville),
    )
    return not existe


# ---------------------------------------------------------------------------
# Réglages (critères de veille, date de la dernière alerte…)
# ---------------------------------------------------------------------------

def lire_reglage(cx, cle: str, defaut=None):
    row = cx.execute("SELECT valeur FROM reglages WHERE cle=?", (cle,)).fetchone()
    return json.loads(row["valeur"]) if row else defaut


def ecrire_reglage(cx, cle: str, valeur) -> None:
    cx.execute(
        "INSERT INTO reglages (cle, valeur) VALUES (?, ?) "
        "ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur",
        (cle, json.dumps(valeur, ensure_ascii=False)),
    )


# ---------------------------------------------------------------------------
# Historique des collectes
# ---------------------------------------------------------------------------

def debut_collecte(cx, source: str) -> int:
    cur = cx.execute("INSERT INTO collectes (source, debut, statut) VALUES (?,?,?)",
                     (source, maintenant(), "en_cours"))
    cx.commit()
    return cur.lastrowid


def fin_collecte(cx, id_: int, statut: str, lus=0, retenus=0, nouveaux=0, message=None):
    cx.execute(
        "UPDATE collectes SET fin=?, statut=?, lus=?, retenus=?, nouveaux=?, message=? WHERE id=?",
        (maintenant(), statut, lus, retenus, nouveaux, message, id_),
    )
    cx.commit()


def derniere_collecte_reussie(cx, source: str) -> datetime | None:
    row = cx.execute(
        "SELECT debut FROM collectes WHERE source=? AND statut IN ('ok','partiel') "
        "ORDER BY id DESC LIMIT 1", (source,)).fetchone()
    return datetime.fromisoformat(row["debut"]) if row else None
