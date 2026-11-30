# Installer l'app Bot Bourse sur ton iPhone

Le bot va tourner **gratuitement sur GitHub**, toutes les 15 minutes du lundi au vendredi
(de 8 h à 23 h, heure de Paris), même quand ton Mac est éteint. Il publie à chaque passage :
- une **web app** que tu installes sur l'écran d'accueil de l'iPhone, comme une vraie app ;
- des **notifications** dans l'app ntfy : opportunité forte, mauvaise nouvelle sur une
  action candidate ou suivie, signal sur une de tes actions suivies.

Compte une dizaine de minutes, tout se fait depuis le navigateur.

---

## 1. Créer le dépôt GitHub

1. Crée un compte gratuit sur https://github.com (si tu n'en as pas).
2. En haut à droite : **+** → **New repository**.
3. Nom : `bot-bourse`. Coche **Public** (voir la remarque en bas), puis **Create repository**.

## 2. Envoyer les fichiers du bot

1. Sur la page du dépôt, clique **uploading an existing file**
   (ou **Add file** → **Upload files**).
2. Dézippe `bot_bourse.zip` sur ton Mac, ouvre le dossier `bot_bourse`, sélectionne **tout son
   contenu** (pas le dossier lui-même) et glisse-le dans la page.
3. En bas : **Commit changes**.

## 3. Ajouter le fichier qui lance le bot automatiquement

Le Finder masque les dossiers commençant par un point : on crée donc ce fichier directement sur GitHub.

1. **Add file** → **Create new file**.
2. Nom du fichier : tape exactement `.github/workflows/bot.yml`
   (les `/` créent les dossiers tout seuls).
3. Ouvre le fichier `workflow_github.yml` du zip avec TextEdit, copie tout et colle-le.
4. **Commit changes**.

## 4. Activer la publication de l'app

1. Dans le dépôt : **Settings** → **Pages** (menu de gauche).
2. Rubrique **Build and deployment**, champ **Source** : choisis **GitHub Actions**.

## 5. Brancher les notifications

1. Sur l'iPhone, installe l'app gratuite **ntfy** (App Store).
2. Ouvre-la → **+** → sujet : ton sujet secret (une suite difficile à deviner, ex. `bot-bourse-` suivi de 12 lettres et chiffres au hasard ; ne l'écris jamais dans un fichier du dépôt) → **Subscribe**.
   Autorise les notifications quand l'iPhone le demande.
3. Sur GitHub : **Settings** → **Secrets and variables** → **Actions** → **New repository secret**.
   - Name : `NTFY_TOPIC`
   - Secret : ton sujet secret (le même que dans ntfy)
4. *(Optionnel)* Même chose avec `FINNHUB_API_KEY` si tu as une clé gratuite finnhub.io.
5. *(Optionnel)* Pour l'analyse IA des articles : secret `ANTHROPIC_API_KEY` avec une clé créée sur console.anthropic.com (facturée à l'usage).

> Le sujet ntfy est comme un mot de passe : quiconque le connaît peut lire tes alertes.
> Ne le mets jamais dans un fichier du dépôt, seulement dans le secret GitHub.

## 6. Premier lancement

**Ouvrir Actions.** Onglet **Actions** du dépôt. Si un bouton vert propose d'activer les
workflows, clique dessus. **Bot Bourse** doit apparaître dans la colonne de gauche ; sinon,
le fichier de l'étape 3 est mal nommé (il faut voir un dossier `.github` sur la page d'accueil du dépôt).

**Lancer.** Clique **Bot Bourse** → bouton gris **Run workflow** à droite → laisse « Branch: main »
→ bouton vert **Run workflow**. Une ligne avec un rond jaune apparaît (rafraîchis si besoin).

**Suivre.** Clique la ligne, puis la case **scan** : les étapes passent du jaune au vert.
Au 1er passage, compte 3 à 6 min, dont 2 à 5 min pour **Scan** (téléchargement de 3 ans de
cours, news, notifications). Clique **Scan** pour voir le bot écrire en direct.

**Réussi ?** Coche verte partout. Sur le résumé du passage, un lien
`https://ton-pseudo.github.io/bot-bourse/` apparaît sous « scan » : c'est l'adresse de l'app.
Ensuite le bot repasse seul toutes les 15 min (lun-ven, 8 h-23 h) ; **Run workflow** reste
disponible pour forcer une mise à jour.

**Croix rouge ?** Clique la ligne → **scan** → l'étape en rouge :

| Message | Solution |
|---|---|
| `deploy` : « Get Pages site failed » / « Not Found » | Settings → Pages → Source : **GitHub Actions**, puis relancer |
| « Branch "main" is not allowed to deploy to github-pages » | Settings → Environments → github-pages → ajouter `main` dans les branches autorisées |
| Scan : « FileNotFoundError … app » | renvoyer le dossier `app` (Add file → Upload files) |
| Scan : « ModuleNotFoundError » / fichier manquant | vérifier que tous les fichiers du zip sont présents |
| Scan : « Too Many Requests » / « rate limit » | Yahoo limite GitHub : attendre le passage suivant |
| Pas de bouton Run workflow | `bot.yml` n'est pas dans `.github/workflows/` |

> Sur un dépôt public, GitHub met les passages automatiques en pause après 60 jours sans
> modification du dépôt (un email te prévient) : Actions → Bot Bourse → **Enable workflow**.

## 7. Installer l'app sur l'iPhone

1. Dans **Safari** sur l'iPhone, ouvre : `https://TON-PSEUDO-GITHUB.github.io/bot-bourse/`
   (l'adresse exacte est aussi dans **Settings** → **Pages**).
2. Touche **Partager** (carré avec une flèche) → **Sur l'écran d'accueil** → **Ajouter**.
3. Lance l'app depuis son icône : elle s'ouvre en plein écran comme une app normale.

---

## Utiliser l'app

- **Signaux** : opportunités, actions à surveiller, actions à éviter, filtrables Paris / US.
  Touche une carte pour la fiche complète : verdict, alertes, stop/objectif, graphique
  (fais glisser le doigt dessus pour lire les valeurs), news, détail du score, fondamentaux.
- **Suivi** : les actions de `suivi.txt` et celles marquées ☆ dans l'app.
- **Actus** : grands titres de la Bourse de Paris et de Wall Street ; badge = nouvelles news.
- **Infos** : statistiques du backtest et état de chaque source de news.
- Toucher une notification ntfy ouvre directement la fiche de l'action.
- L'app se met à jour toute seule à l'ouverture et toutes les 3 min ; hors ligne, elle
  affiche les dernières données connues.

## Modifier les actions suivies

Sur GitHub, ouvre `suivi.txt` → icône crayon → un ticker par ligne (format Yahoo :
`MC.PA` pour LVMH, `AAPL` pour Apple) → **Commit changes**. Pris en compte au passage suivant.

## Bon à savoir

- **Pourquoi public ?** Sur un dépôt public, GitHub Actions est illimité et Pages gratuit.
  Le code et l'app (données de marché uniquement) sont visibles par qui connaît l'adresse ;
  le sujet ntfy et les clés restent secrets. En privé, il faudrait un abonnement GitHub pour
  Pages et réduire la fréquence à 30 min pour rester dans les 2 000 minutes gratuites.
- Les horaires GitHub sont « au mieux » : un passage peut avoir quelques minutes de retard.
- Yahoo limite parfois les requêtes venant de serveurs cloud. Si l'étape **Scan** échoue
  avec « rate limit » ou « Too Many Requests », le passage suivant réessaie automatiquement ;
  si ça se répète, dis-le-moi.
- En été (heure d'été), la plage devient 9 h - minuit : change `7-21` en `6-20` dans
  `.github/workflows/bot.yml` si tu veux garder 8 h - 23 h.
