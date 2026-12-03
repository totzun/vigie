# Mettre Vigie en ligne gratuitement avec GitHub

Une fois ces étapes faites, Vigie collecte seule les avis deux fois par jour sur les
serveurs de GitHub, et publie le site à une adresse du type
`https://votre-pseudo.github.io/vigie/`. Votre ordinateur peut rester éteint.

Compter 15 minutes, plus 20 à 40 minutes d'attente pour la première collecte.

## 1. Créer un compte GitHub

Sur https://github.com/signup. C'est gratuit, aucune carte bancaire n'est demandée.
Votre pseudo apparaîtra dans l'adresse du site.

## 2. Créer le dépôt

1. En haut à droite : **+** › **New repository**.
2. Nom : `vigie` (ou un nom moins évident si vous voulez que l'adresse soit difficile à deviner).
3. Cochez **Public**. Un dépôt privé ne peut pas publier de site avec l'offre gratuite.
4. Ne cochez rien d'autre, puis **Create repository**.

## 3. Envoyer les fichiers

1. Décompressez `vigie.zip` sur votre ordinateur.
2. Sur la page du dépôt, cliquez sur le lien **uploading an existing file**.
3. Ouvrez le dossier `vigie` décompressé, sélectionnez **tout son contenu** (pas le
   dossier lui-même) et glissez-le dans la page.
   - **Sur Mac**, le dossier `.github` est caché : dans le Finder, appuyez sur
     **Cmd + Maj + .** pour l'afficher avant de tout sélectionner.
4. En bas, **Commit changes**.
5. Vérifiez que la liste des fichiers du dépôt contient bien un dossier `.github`.
   S'il manque : **Add file** › **Create new file**, tapez le nom
   `.github/workflows/vigie.yml`, collez le contenu du fichier `workflow-vigie.yml`
   (fourni à la racine du projet), puis **Commit changes**.

> L'envoi déclenche tout de suite une première collecte. Son étape de publication
> échouera : c'est normal, le site n'est pas encore activé (étape 4).

## 4. Activer le site

**Settings** (onglet du dépôt) › **Pages** (menu de gauche) › **Source** : choisissez
**GitHub Actions**. Rien d'autre à régler.

## 5. Lancer la collecte

1. Onglet **Actions** › à gauche **Collecte et publication** › à droite **Run workflow**
   › **Run workflow**.
2. Cliquez sur la ligne qui apparaît pour suivre l'avancement. L'étape « Tester les
   sources » indique quelles sources répondent.
3. Quand tout est vert (20 à 40 minutes la première fois), l'adresse du site s'affiche
   en haut du résumé, et aussi dans **Settings › Pages**.

Ensuite, la collecte tourne seule à 7 h et 14 h (heure de Paris, une heure plus tard
l'été).

## 6. Régler votre veille et les alertes

1. Sur le site, page **Ma veille** : cochez vos régions, vos programmes, vos procédures,
   puis **Enregistrer**. Ces réglages restent dans votre navigateur.
2. Pour recevoir des alertes, en bas de la même page : **Copier le texte** puis
   **Ouvrir config/alertes.yaml sur GitHub**. Cliquez sur le crayon (Edit), remplacez
   tout le contenu par le texte copié, puis **Commit changes**.
3. Dès qu'un nouvel appel remplit **tous** vos critères, Vigie crée un ticket (onglet
   **Issues**) qui vous mentionne. GitHub vous l'envoie par e-mail, à l'adresse de
   votre compte. Fermez le ticket une fois lu.

Pas d'alerte à la première collecte : Vigie ne vous signale que les avis apparus ensuite.

## À savoir

- **Le site est public** : toute personne qui a l'adresse peut le voir. Il ne contient
  que des avis publics. Vos critères, favoris et notes restent dans votre navigateur,
  et vous pouvez les sauvegarder dans un fichier depuis la page Favoris.
- **Changer le périmètre ou les sources** : modifiez `config/vigie.yaml` sur GitHub
  (crayon › Commit changes). Une collecte se relance toute seule.
- **La base** est sauvegardée dans la branche `donnees` du dépôt. N'y touchez pas.
- **Si une source échoue** : page **Sources** du site, ou onglet **Actions** › dernière
  exécution › étape « Tester les sources ». Les plateformes d'acheteurs peuvent bloquer
  les serveurs de GitHub (situés hors de France). Les autres sources continuent alors
  de fonctionner.
- **Si GitHub refuse de créer les tickets** : **Settings › Actions › General** ›
  **Workflow permissions** › **Read and write permissions** › **Save**.
