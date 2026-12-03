"""Ligne de commande.

  python -m vigie serve                 lance l'interface (et la collecte planifiée)
  python -m vigie collect               collecte toutes les sources actives
  python -m vigie collect boamp ted     collecte certaines sources
  python -m vigie collect --depuis 2026-11-01
  python -m vigie doctor                teste la connexion à chaque source
  python -m vigie demo [--supprimer]    charge / retire les données de démonstration
  python -m vigie export site           génère le site statique (GitHub Pages)
  python -m vigie purger                allège la base avant sauvegarde
"""

import argparse
import logging
import sys
from datetime import date


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="vigie")
    sous = p.add_subparsers(dest="cmd", required=True)
    s = sous.add_parser("serve")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8000)
    c = sous.add_parser("collect")
    c.add_argument("sources", nargs="*")
    c.add_argument("--depuis", type=date.fromisoformat)
    c.add_argument("--sans-alertes", action="store_true")
    sous.add_parser("doctor")
    e = sous.add_parser("export", help="génère le site statique (version GitHub Pages)")
    e.add_argument("dossier", nargs="?", default="site")
    sous.add_parser("purger", help="allège la base (anciens avis, données brutes)")
    d = sous.add_parser("demo")
    d.add_argument("--supprimer", action="store_true")
    a = p.parse_args(argv)

    from . import db
    db.init()

    if a.cmd == "serve":
        import uvicorn
        uvicorn.run("vigie.web.app:app", host=a.host, port=a.port, proxy_headers=True)
    elif a.cmd == "collect":
        from .collecte import tout_collecter
        for r in tout_collecter(a.sources or None, a.depuis, alertes=not a.sans_alertes):
            print(f"{r['source']:8} {r['statut']:8} lus={r['lus']} retenus={r['retenus']} "
                  f"nouveaux={r['nouveaux']}" + (f"\n         {r['message']}" if r["message"] else ""))
    elif a.cmd == "doctor":
        from . import settings
        from .sources import CONNECTEURS
        code = 0
        for nom, cls in CONNECTEURS.items():
            conf = settings.source_config(nom)
            if not conf.get("actif"):
                print(f"{nom:8} désactivée")
                continue
            try:
                print(f"{nom:8} {cls(conf).diagnostic()}")
            except Exception as e:  # noqa: BLE001
                code = 1
                print(f"{nom:8} ÉCHEC — {e}")
        return code
    elif a.cmd == "export":
        from .export import exporter
        r = exporter(a.dossier)
        print(f"Site généré dans {a.dossier}/ : {r['avis']} avis ({r['taille_ko']} Ko)")
    elif a.cmd == "purger":
        from .export import purger
        print(f"Base allégée : {purger()['supprimes']} anciens avis supprimés")
    elif a.cmd == "demo":
        from . import demo
        if a.supprimer:
            print(f"{demo.supprimer()} avis de démonstration supprimés")
        else:
            print(f"{demo.charger()} avis de démonstration chargés")
    return 0


if __name__ == "__main__":
    sys.exit(main())
