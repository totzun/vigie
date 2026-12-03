"""Socle commun des connecteurs : client HTTP poli, avec reprises."""

import logging
import time
from collections.abc import Iterator
from datetime import date

import httpx

from .. import settings
from ..models import Avis

log = logging.getLogger("vigie")


class ErreurSource(RuntimeError):
    pass


class Source:
    """Un connecteur. `collecter` renvoie des avis normalisés publiés depuis `depuis`."""

    nom = "source"
    libelle = "Source"

    def __init__(self, conf: dict | None = None, client: httpx.Client | None = None):
        self.conf = conf or {}
        self.client = client or httpx.Client(
            headers={"User-Agent": settings.USER_AGENT},
            follow_redirects=True,
            timeout=httpx.Timeout(60, connect=20),
        )
        self.pause = float(self.conf.get("pause_secondes", 0.3))
        self._derniere = 0.0
        self.avertissements: list[str] = []

    # -- à implémenter -----------------------------------------------------
    def collecter(self, depuis: date) -> Iterator[Avis]:
        raise NotImplementedError

    def diagnostic(self) -> str:
        """Test rapide de connexion, renvoie un message lisible (lève en cas d'échec)."""
        raise NotImplementedError

    # -- outils --------------------------------------------------------------
    def requete(self, methode: str, url: str, essais: int = 5, **kw) -> httpx.Response:
        attente = 3.0
        for essai in range(1, essais + 1):
            ecart = time.monotonic() - self._derniere
            if ecart < self.pause:
                time.sleep(self.pause - ecart)
            self._derniere = time.monotonic()
            try:
                rep = self.client.request(methode, url, **kw)
            except httpx.TransportError as e:
                if essai == essais:
                    raise ErreurSource(f"{url} injoignable : {e}") from e
            else:
                if rep.status_code == 429 or rep.status_code >= 500:
                    if essai == essais:
                        raise ErreurSource(f"{url} : HTTP {rep.status_code}")
                else:
                    if rep.status_code >= 400:
                        raise ErreurSource(f"{url} : HTTP {rep.status_code} — {rep.text[:300]}")
                    return rep
            log.warning("%s : nouvel essai dans %.0f s (%s/%s)", self.nom, attente, essai, essais)
            time.sleep(attente)
            attente = min(attente * 2, 60)
        raise ErreurSource(f"{url} : échec")

    def avertir(self, message: str) -> None:
        log.warning("%s : %s", self.nom, message)
        self.avertissements.append(message)
