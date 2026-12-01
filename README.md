# Bot Bourse : scanner d'opportunités multi-stratégies

Scanne les actions de Paris (CAC 40 + SBF 120) et des US (S&P 500 + Nasdaq-100),
repère celles qui ont subi un repli excessif dans une tendance haussière, puis vérifie
pour chacune **les news du moment, les fondamentaux, l'avis des analystes, le calendrier
des résultats et la tendance du marché**. Le tableau de bord classe les actions par score
avec un verdict (Opportunité forte / Opportunité / À surveiller / Attendre / Éviter),
un stop et un objectif suggérés.

## App iPhone

Le bot peut tourner en ligne (GitHub, gratuit, toutes les 15 min) et publier une web app
à installer sur l'écran d'accueil de l'iPhone, avec notifications push via l'app ntfy.
Guide pas à pas : **INSTALLATION_IPHONE.md**.

En local, `python scanner.py --site site` génère aussi l'app dans le dossier `site/`.
Pour les notifications en local : `export NTFY_TOPIC=ton-sujet` avant de lancer le bot.

**Actions suivies** : liste-les dans `suivi.txt` (une par ligne). Elles sont analysées à
chaque passage même sans signal, et déclenchent une notification en cas de signal ou de
mauvaise nouvelle.

## Installation (une seule fois)

1. Installer Python 3.10 ou plus récent : https://www.python.org/downloads/
   (sous Windows, cocher « Add Python to PATH »).
2. Dans un terminal, depuis ce dossier :
   ```
   pip install -r requirements.txt
   ```

## Utilisation

```
python scanner.py                   # Paris + US (~650 actions, 2 à 4 min)
python scanner.py --marches paris   # Paris seulement (rapide)
python scanner.py --verifier        # teste toutes les sources depuis ta connexion
python scanner.py --live 15         # mode direct : news toutes les 3 min, scan complet toutes les 15 min
python scanner.py --live 15 --news-min 1   # news chaque minute
python scanner.py --sans-news       # plus rapide : sans news ni fondamentaux
python scanner.py --demo            # données simulées, pour tester sans internet
```

En mode direct, laisse le terminal ouvert : la page du tableau de bord se recharge toute
seule à chaque rafraîchissement. Les articles apparus depuis le passage précédent sont
marqués **NOUVEAU**, et un panneau en bas indique, pour chaque source, si elle a répondu et
l'âge de sa news la plus récente. Pendant la séance, Yahoo fournit des cours avec ~15 min de retard.

**Lance `--verifier` au premier usage** : il teste les cours, les fondamentaux et chaque
source de news, et affiche l'âge de la news la plus récente de chacune.

### Optimisations
- **Cache des cours** (dossier `cache/`) : 3 ans téléchargés une seule fois, puis seulement
  le dernier mois à chaque scan → scan complet beaucoup plus rapide dès le 2ᵉ lancement.
- **Fondamentaux gardés 12 h** : ils ne changent pas en séance, seules les news sont rechargées.
- **News en parallèle** (8 actions à la fois) et flux directs téléchargés une seule fois par passage.
- **Mode direct en deux vitesses** : news toutes les 3 min (réglable), cours et technique toutes les 15 min.

### Sources de news
| Source | Couverture | Clé |
|---|---|---|
| Google News (requête 48 h + requête 7 jours) | toutes les grandes rédactions FR et US | non |
| Yahoo Finance (API + flux RSS par action) | dépêches par action | non |
| Flux directs : Les Echos, Boursorama, Zonebourse, Capital, Investing.com, CNBC, MarketWatch, Yahoo | brèves de marché, rapprochées des actions par leur nom | non |
| Finnhub (optionnel) | dépêches US très réactives | clé gratuite sur finnhub.io → variable `FINNHUB_API_KEY` |

Les adresses des flux directs sont dans `FLUX_DIRECTS` en haut de `news.py` : un flux qui
ne répond pas est ignoré, `--verifier` te dit lesquels marchent chez toi.

Ou double-clic sur `lancer_windows.bat` / `lancer_mac.command`.

Le scan produit :
- `dashboard.html` : le tableau de bord (s'ouvre tout seul dans le navigateur) ;
- `opportunites.csv` : la même liste, pour Excel.

**Quand le lancer ?** Les données sont journalières : lance-le après la clôture
(Paris 17 h 35, New York 22 h heure de Paris) ou le matin avant l'ouverture.

## Laboratoire de recherche

`recherche.py` (workflow GitHub **Recherche**, lancement manuel) teste les stratégies sur
~15 ans de cours : réglage jugé sur 2011-2018, verdict sur 2019 → aujourd'hui, frais déduits,
comparaison avec l'achat de tout le marché. Il teste aussi le momentum mensuel et la rotation
entre indices. Les résultats sont écrits dans `recherche_resultats.json`, que le bot utilise pour
recommander (ou écarter) chaque stratégie par marché.

## ETF et cryptos

Deux onglets séparés dans l'app : une sélection d'ETF (cotés à Paris en euros, dont des ETF
éligibles au PEA, et des ETF américains en suivi seulement) et 10 cryptos cotées en euros
(Bitcoin, Ethereum, Solana…). Performances sur 1 jour à 1 an, tendance, RSI, volatilité,
graphique et news, carte de chaleur, filtres par catégorie, tendance et signal. Listes modifiables
dans `univers.py` (`ETF`, `CRYPTO`). Les cryptos sont mises à jour aussi le week-end (toutes les 3 h).

Laboratoire dédié (`recherche_actifs.py`, workflow Recherche avec « actifs ») : filtres de tendance
(MM50/100/200, croisement), cassure 20/10 jours et rotation, réglés avant 2019 (ETF) ou 2021 (crypto)
et jugés après. Résultat : pour les ETF, garder a fait mieux que toutes les règles (elles réduisent les
chutes mais coûtent du rendement) ; pour les cryptos, la cassure 20/10 a fait mieux que garder pour
Ethereum, XRP, Cardano et Dogecoin, et le filtre MM50 pour BNB. Notification à chaque changement de
signal d'une crypto à règle validée.

## Radar de la semaine

Onglet Marchés → Hausses / Baisses : les plus forts mouvements des 5 dernières séances, avec pour
chaque action les articles qui expliquent le mieux le mouvement (ou l'explication de l'IA si la clé
est configurée), et le repérage des « gaps » sur fort volume.

## Santé financière (note A à E)

Pour chaque action repérée : rentabilité, solidité du bilan, croissance, flux de trésorerie et
valorisation, d'après les derniers chiffres publiés (Yahoo Finance). Elle compte pour moitié dans
la partie « Fondamentaux » du score. Elle n'a pas pu être testée sur le passé (pas d'historique gratuit).

## Analyse IA des articles (optionnelle)

Ajoute le secret GitHub `ANTHROPIC_API_KEY` (clé créée sur console.anthropic.com, facturée à
l'usage) : le bot fait lire les titres récents des actions importantes par Claude, qui renvoie
tonalité, mauvaise nouvelle grave, résumé, catalyseurs, risques et explication du mouvement.
Analyse refaite seulement quand de nouveaux articles paraissent, 25 actions maximum par passage.

## Marchés

Paris (CAC 40 + SBF 120), US (S&P 500 + valeurs moyennes S&P 400), Allemagne (DAX 40), Europe (grandes valeurs zone euro :
Pays-Bas, Italie, Espagne, Belgique, Finlande), Japon (grandes valeurs de Tokyo).

## Les stratégies

| Stratégie | Style | Achat quand… | Stop / objectif | Durée max |
|---|---|---|---|---|
| **Gap sur résultats** | dérive post-annonce | bond ≥ 5 % à l'ouverture et à la clôture, volume ≥ 3× la moyenne, clôture dans la moitié haute de la séance ; achat le lendemain | stop sous le plus bas du jour du bond / sortie après 20 séances | 20 séances |
| **Repli court (RSI 2)** | retour à la moyenne très court | marché > MM200, action > MM200 et en hausse sur 12 mois, RSI 2 < 5 | stop −3 ATR / sortie dès que le cours repasse la MM5 | 10 séances |
| **Rebond sur survente** | retour à la moyenne | cours > MM200, RSI 14 < 35 (ou RSI 2 < 10) et sous la bande de Bollinger basse, puis bougie de retournement | −1,5 ATR / MM20 (≥ +1 ATR) | 10 séances |
| **Cassure de plus haut** | momentum | clôture au-dessus du plus haut de 55 séances, volume ≥ 1,3× la moyenne, MM50 > MM200 | −2 ATR / +3 ATR | 20 séances |
| **Pull-back en tendance** | suivi de tendance | MM20 > MM50 > MM200 en hausse, repli jusqu'à la MM20 avec RSI 35-55, puis reprise | sous le plus bas 5 j / plus haut 20 j | 15 séances |

Toutes sont **backtestées sur 3 ans pour chaque marché, frais de 0,3 % déduits par trade**.
Est recommandée, par marché, celle qui rapporte le plus **par jour d'immobilisation** parmi
celles qui ont au moins 30 trades et un gain moyen positif (`classement()` dans `strategie.py`).

**Suivi réel** (`journal.py`) : chaque signal confirmé est enregistré le jour même puis suivi
avec les mêmes règles. C'est la mesure la plus honnête, car elle ne peut pas être optimisée après coup.

Dans l'app, l'onglet **Stratégies** affiche ces résultats et permet d'activer ou de masquer
chaque stratégie ; l'onglet **Positions** suit tes achats (enregistrés sur ton téléphone).

## Les dimensions de la recommandation

**Score /100** en six familles (poids modifiables dans `score.py`, dictionnaire `POIDS`) :

| Famille | Points | Ce qui est mesuré |
|---|---|---|
| Technique | 40 | critères propres à chaque stratégie (ex. rebond : profondeur de la survente, tendance, retournement, capitulation ; cassure : force de la cassure, volume, tendance, extension) |
| Gain/risque | 10 | distance à l'objectif / distance au stop |
| Historique | 10 | réussite des signaux passés sur cette action (3 ans) |
| Marché | 10 | tendance de l'indice (CAC 40 ou S&P 500) + force relative de l'action sur 6 mois |
| Fondamentaux | 15 | consensus des analystes, potentiel jusqu'à leur objectif moyen, marge nette, endettement, croissance du CA |
| News | 15 | tonalité des articles des 7 derniers jours, pondérée par récence et fiabilité de la source ; pénalité si résultats dans les 5 jours |

**News en direct** (`news.py`) : Google News (qui agrège Boursorama, Les Echos, Zonebourse,
BFM Bourse, Investir, Reuters, CNBC, MarketWatch…) + Yahoo Finance, en français pour Paris et
en anglais pour les US. Chaque titre est noté par un lexique financier FR/EN. Les **mauvaises
nouvelles graves** (avertissement sur résultats, abaissement des prévisions, enquête, fraude,
augmentation de capital…) font passer l'action en **« Éviter »** quel que soit son score :
pour une stratégie de rebond, une baisse expliquée par une vraie mauvaise nouvelle rebondit
beaucoup moins souvent. Les listes de mots-clés et de sources fiables sont modifiables en haut de `news.py`.

**Alertes automatiques** : résultats imminents, dividende détaché récemment, marché baissier,
ventes à découvert élevées (US), cours déjà au-dessus de l'objectif des analystes, chute brutale.

**Backtest intégré** : pour chaque action, le bot rejoue tous les signaux des
3 dernières années (achat à l'ouverture suivante, sortie au stop, à l'objectif ou après
10 séances). Les bandeaux du haut donnent le résultat global ; chaque fiche donne celui de l'action.

## Régler la stratégie

Tous les paramètres sont en haut de `strategie.py` (classe `Parametres`) :
seuils RSI, taille du stop, durée maximale, filtre de tendance, liquidité minimale…
Après chaque modification, relance le scan et regarde si le backtest global s'améliore.
Attention au sur-ajustement : un réglage qui marche parfaitement sur le passé marche rarement aussi bien ensuite.

Pour ajouter/retirer des actions : `univers.py`.

## Lancer automatiquement chaque soir

- **Windows** : Planificateur de tâches → Créer une tâche de base → quotidienne à 22 h 30
  → programme `lancer_windows.bat`.
- **Mac / Linux** : `crontab -e` puis
  `30 22 * * 1-5 cd /chemin/vers/bot_bourse && python3 scanner.py`

## Limites à connaître

- Données Yahoo Finance gratuites : fiables pour du journalier, mais pas officielles,
  et parfois un ticker manque ou un cours est corrigé le lendemain.
- L'analyse des news se fait par mots-clés : elle peut se tromper sur un titre ambigu ou ironique,
  et rater une news absente de Google News / Yahoo. Lis toujours les articles avant d'agir.
- Aucune source gratuite ne garantit 100 % des news en temps réel : Google News a quelques
  minutes de décalage, les articles payants n'apparaissent que par leur titre, et une news
  absente de toutes ces sources passera inaperçue.
- Les news et fondamentaux ne sont récupérés que pour les candidats techniques (20 à 60 actions),
  et ne sont pas inclus dans le backtest (pas d'historique gratuit).
- Le backtest ne compte ni frais de courtage, ni glissement, ni impôts.
- C'est un outil de détection, pas un conseil en investissement.

## Pistes d'évolution

- Alerte Telegram ou email quand un signal confirmé apparaît
- Analyse des news par une IA (plus fine que les mots-clés)
- Ajout d'autres stratégies (cassure, pull-back) avec leur propre onglet
- Suivi des positions ouvertes (journal de trading)
