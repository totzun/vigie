# Vigie — veille interne des marchés publics de maîtrise d'œuvre

*(nom provisoire)*

Vigie va chercher chaque jour les appels d'offres et les attributions de maîtrise d'œuvre
directement à la source. Elle garde ceux qui entrent dans votre périmètre (architecture,
MOE, urbanisme, paysage), repère les doublons d'une source à l'autre et note chaque avis
selon vos critères. Elle vous envoie aussi une alerte e-mail quand un nouvel appel vous
concerne.

## Les sources

| Source | Ce qu'elle apporte | Méthode |
|---|---|---|
| **BOAMP** | Appels d'offres et résultats publiés au Bulletin officiel | API officielle de la DILA (Opendatasoft), sans clé |
| **TED / JOUE** | Marchés français au-dessus des seuils européens | API de recherche TED v3, sans clé |
| **DECP** | Attributions : lauréats, montants, nombre d'offres | Fichier consolidé publié chaque jour sur data.gouv.fr (≈ 250 Mo, retéléchargé seulement s'il a changé) |
| **Profils acheteurs Atexo** | Consultations publiées sur PLACE, Maximilien, Mégalis Bretagne, etc., y compris les petits MAPA absents du BOAMP | Lecture de la recherche avancée du site, une requête par seconde |

Tout se règle dans `config/vigie.yaml` : périmètre (codes CPV, mots-clés, exclusions),
sources actives, profondeur d'historique et liste des plateformes Atexo.

## Deux façons de l'héberger

- **Gratuit, avec GitHub** : la collecte tourne sur GitHub Actions et le site est publié
  sur GitHub Pages (`https://votre-pseudo.github.io/vigie/`). Le site est statique et
  public. Vos critères, favoris et notes restent dans votre navigateur. Les alertes
  arrivent par e-mail via des tickets GitHub. **Suivez `GUIDE-GITHUB.md`.**
- **Sur un serveur** (≈ 5 €/mois) : application complète avec mot de passe, critères
  partagés et alertes par e-mail. Voir plus bas.

## Essayer sur votre ordinateur

Il faut Python 3.11 ou plus récent.

```bash
pip install -r requirements.txt
python -m vigie demo          # quelques avis de démonstration
python -m vigie serve         # puis ouvrir http://localhost:8000
```

Ensuite :

```bash
python -m vigie doctor        # teste la connexion à chaque source
python -m vigie collect       # première collecte (BOAMP et TED : 30 jours ; DECP : 12 mois)
python -m vigie demo --supprimer
```

La première collecte prend quelques minutes, surtout pour DECP (téléchargement) et les
plateformes Atexo (PLACE compte plusieurs milliers de consultations, lues à une requête
par seconde). Les collectes suivantes ne reprennent que les derniers jours.

## Mettre en ligne (recommandé : un petit serveur à 5 €/mois)

Un serveur virtuel (VPS) chez un hébergeur français suffit largement : OVHcloud VPS,
Scaleway, ou Hetzner. Prenez 2 Go de mémoire au minimum (DuckDB lit le fichier DECP).

1. Créez le serveur (Ubuntu ou Debian) et installez Docker :
   `curl -fsSL https://get.docker.com | sh`
2. Faites pointer un sous-domaine (ex. `veille.monagence.fr`) vers l'adresse IP du serveur.
3. Copiez ce dossier sur le serveur, puis :
   ```bash
   cp .env.example .env        # mot de passe, adresse, SMTP
   nano Caddyfile              # votre sous-domaine
   docker compose up -d --build
   docker compose exec vigie python -m vigie doctor
   docker compose exec vigie python -m vigie collect
   ```
4. Ouvrez `https://veille.monagence.fr`. Le certificat HTTPS est automatique.

La collecte tourne ensuite seule aux heures de `VIGIE_SCHEDULE_HOURS` (7 h et 14 h par
défaut, le BOAMP publiant deux fois par jour). La base est le fichier
`data/vigie.sqlite3` : sauvegardez le dossier `data/`.

## Utilisation

- **Tableau de bord** : chiffres clés, appels qui correspondent à votre veille, clôtures
  dans les 10 jours, dernières attributions, état des sources.
- **Appels d'offres / Attributions** : recherche plein texte, filtres (région,
  département, source, statut, correspondance), tri, export CSV pour Excel.
- **Fiche** : toutes les infos, lien vers l'avis d'origine, autres sources où le même
  appel a été publié, favori, note interne (go / no go, partenaires…).
- **Ma veille** : régions, départements, programmes (mots-clés), procédures, montant
  minimum, destinataires des alertes. La correspondance mesure l'adéquation avec vos
  critères, pas vos chances de gagner.
- **Sources** : état et historique des collectes, avec les messages d'erreur, et un
  bouton pour lancer une collecte tout de suite.

## Ajouter une source

- **Une autre plateforme Atexo** : ajoutez son adresse sous `atexo.plateformes` dans
  `config/vigie.yaml`. Une plateforme Atexo se reconnaît à ses adresses en
  `?page=Entreprise.EntrepriseAdvancedSearch`.
- **Une autre technologie** (AWS / marches-publics.info, achatpublic.com, Klekoon…) :
  écrivez une classe dans `vigie/sources/` qui hérite de `Source` et renvoie des `Avis`
  (voir `boamp.py`, le plus simple), puis ajoutez-la à `vigie/sources/__init__.py` et à
  la config.

## Limites à connaître

- Le développement a été fait sans accès réseau aux sources : les connecteurs suivent
  les formats documentés et sont testés sur des échantillons au même format. **Lancez
  `python -m vigie doctor` puis une première collecte et regardez la page Sources** :
  si une source a changé de format, l'erreur y est affichée en clair.
- Sur les plateformes Atexo, la liste des consultations n'indique pas le code CPV : le
  tri se fait d'abord sur le titre et l'objet (mots-clés du périmètre), puis la fiche
  est lue pour récupérer le CPV. Une consultation au titre trop vague peut donc
  échapper au filtre : enrichissez la liste de mots-clés si besoin.
- La lecture des profils acheteurs reste une lecture automatisée de sites web. Elle est
  volontairement lente (une requête par seconde) et s'identifie dans son en-tête
  `User-Agent`. Vérifiez les conditions d'utilisation des plateformes que vous ajoutez.
- Le BOAMP limite une requête à 10 000 avis : Vigie interroge jour par jour, ce qui
  reste largement en dessous.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Organisation du code

```
config/vigie.yaml        périmètre et sources
vigie/sources/           un connecteur par source (boamp, ted, decp, atexo)
vigie/collecte.py        orchestration, doublons, déclenchement des alertes
vigie/matching.py        périmètre et correspondance avec « Ma veille »
vigie/db.py              base SQLite (+ recherche plein texte FTS5)
vigie/alertes.py         e-mails récapitulatifs
vigie/web/               interface serveur (FastAPI + gabarits Jinja2)
vigie/statique/          interface de la version GitHub Pages (HTML + JavaScript)
vigie/export.py          export du site statique et purge de la base
.github/workflows/       collecte planifiée et publication (version GitHub)
```

Les connecteurs DECP et Atexo s'appuient sur le travail de documentation du projet libre
[decp-processing](https://github.com/ColinMaudry/decp-processing) de Colin Maudry
(protocole des plateformes Atexo, correspondance NUTS3 → départements).
