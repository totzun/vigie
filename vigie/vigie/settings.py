"""Réglages : variables d'environnement + fichier config/vigie.yaml."""

import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = Path(os.getenv("VIGIE_DATA_DIR", ROOT / "data"))
CONFIG_PATH = Path(os.getenv("VIGIE_CONFIG", ROOT / "config" / "vigie.yaml"))
DB_PATH = Path(os.getenv("VIGIE_DB", DATA_DIR / "vigie.sqlite3"))

# Accès à l'interface (laisser vide = pas de mot de passe, à éviter en ligne)
USERNAME = os.getenv("VIGIE_USER", "vigie")
PASSWORD = os.getenv("VIGIE_PASSWORD", "")

# Collecte automatique : heures (Europe/Paris) séparées par des virgules ; vide = désactivée
SCHEDULE_HOURS = os.getenv("VIGIE_SCHEDULE_HOURS", "7,14")

# Envoi des alertes e-mail
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", SMTP_USER)
SMTP_STARTTLS = os.getenv("SMTP_STARTTLS", "true").lower() == "true"

# Adresse publique de l'outil, pour les liens dans les e-mails
BASE_URL = os.getenv("VIGIE_BASE_URL", "http://localhost:8000")

USER_AGENT = os.getenv(
    "VIGIE_USER_AGENT",
    "Vigie/1.0 (veille interne des marches publics de maitrise d'oeuvre)",
)

DATA_DIR.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def config() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def source_config(nom: str) -> dict:
    return (config().get("sources") or {}).get(nom) or {}
