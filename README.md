# UB200 Football Intelligence

Moteur indépendant de collecte, validation, analyse et évaluation du football.

Le dépôt centralise progressivement les composants éprouvés de `lassiprono` et `pronos-engine`, sans coupler le noyau aux canaux Telegram ni aux opérations commerciales UB200.

## Principes
- Provenance, horodatage et fraîcheur pour chaque donnée externe.
- Séparation entre faits confirmés, informations rapportées et hypothèses.
- Aucune blessure, composition, cote ou statistique inventée.
- Abstention explicite lorsque les données sont insuffisantes ou contradictoires.
- Évaluation chronologique hors échantillon, sans fuite de données.
- Connecteurs optionnels : une panne fournisseur ne doit pas corrompre le noyau.
- Aucune publication automatique activée par défaut.

## État du projet
État actuel : noyau statistique, collecte football-data.org/RSS, persistance des preuves, import contrôlé des bases LassiProno et Pronos Engine (matchs, classements, historiques de cotes, actualités rapportées, statistiques avancées/xG et snapshots de forme). L'import est idempotent et laisse les bases sources intactes. Les tests CI valident les adaptateurs et migrations ; l'exploitation réelle reste conditionnée à l'exécution de la migration locale et à la configuration des fournisseurs.

## Installation développeur
Python 3.11+ recommandé.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

## Configuration
Copier `.env.example` vers `.env`. Les secrets restent locaux et ne doivent jamais être commités.

## Exploitation GitHub-only

Le dépôt peut exécuter les cycles planifiés via GitHub Actions, tester le moteur et publier des artefacts de contrôle téléchargeables. Les snapshots de base joints aux exécutions sont conservés au maximum 90 jours ; le cache Actions sert uniquement de continuité glissante et n'est pas une sauvegarde durable. Une API FastAPI n'est pas accessible en permanence depuis un dépôt GitHub seul : elle nécessite ultérieurement un hébergement et une base persistante. Voir [l'exploitation GitHub-only](docs/GITHUB_ONLY_OPERATIONS.md).

## Documentation
- [Architecture](docs/ARCHITECTURE.md)
- [Plan de réalisation](docs/ROADMAP.md)
- [Préparation de la production UB200 Nation](docs/PRODUCTION_READINESS.md)
- [Audit de la base historique pronos.db](docs/LEGACY_DATABASE_AUDIT.json)
- [Sécurité](SECURITY.md)

## Avertissement
Les probabilités sont des estimations, pas des garanties. Le projet ne promet aucun gain. Respecter les lois locales, les restrictions d'âge et les principes de jeu responsable.

## Collecte réelle des données

Les connecteurs de collecte sont organisés par fournisseur et activables séparément :
- football-data.org v4 : calendriers, résultats et classements selon les compétitions autorisées par le compte, dont l'UEFA Champions League (`CL`) lorsque le catalogue du compte l'expose ;
- Footballdata.io : fixtures du jour et à venir via Bearer token ;
- Sportmonks v3 : fixtures ; le forfait gratuit est limité notamment à la Danish Superliga et à la Scottish Premiership ;
- The Odds API v4 : catalogue des sports et cotes selon quota, régions et marchés disponibles, avec le mapping dédié de l'UEFA Champions League (`soccer_uefa_champs_league`) ;
- RSS : actualités rapportées, jamais converties automatiquement en faits confirmés.

Les offres gratuites ne donnent pas une couverture illimitée : chaque fournisseur peut limiter les ligues, les saisons, les appels et les données. Le système doit conserver la provenance et s'abstenir lorsqu'une source ne couvre pas un match. Il ne doit jamais remplacer une donnée absente par une supposition.

```bash
cp .env.example .env
# Renseigner FOOTBALL_DATA_API_KEY dans .env, sans la publier
python -m pip install -e ".[dev]"
python -m ub200_intelligence collect --competition PL --from 2026-08-01 --to 2026-11-30
python -m ub200_intelligence standings --competition PL
python -m ub200_intelligence news
python -m ub200_intelligence analyze --competition PL
```

Les données sont stockées dans `data/ub200_intelligence.db` par défaut. Les commandes ne publient rien sur Telegram et ne produisent pas de pronostic tant que l'historique, les caractéristiques et les contrôles de qualité ne le permettent pas. Le fournisseur peut limiter les saisons et compétitions selon le forfait de la clé.

## Modèles et backtests chronologiques

Le moteur de scores Dixon-Coles produit des probabilités 1X2 et des marchés dérivés de la distribution des scores. Les nouvelles versions doivent être comparées sur un backtest à origine glissante : chaque match est prédit uniquement à partir des rencontres terminées avant son coup d'envoi.

Après chaque cycle de production réussi, le workflow lance automatiquement `scripts/backtest.py`. Le rapport mesure :
- précision 1X2 ;
- score de Brier et log-loss 1X2 ;
- score de Brier et log-loss Over 2.5 ;
- nombre de matchs évalués et abstentions.

Commande locale :

```bash
python scripts/backtest.py
```

Le ROI reste volontairement non calculé tant que des cotes bookmaker historiques horodatées ne sont pas disponibles. Une cote actuelle ne peut pas servir à simuler une décision prise dans le passé.

Le cycle de production peut également collecter des snapshots de contexte pré-match via API-Football lorsque `API_FOOTBALL_KEY` est configurée et que `UB200_ENABLE_CONTEXT_DATA` est activée. Les contextes calendrier/repos et les éléments de disponibilité sont conservés avec leur provenance ; ils ne modifient pas automatiquement les probabilités tant que leur intégration et leur validation hors échantillon ne sont pas démontrées. Les statistiques joueurs API-Football restent limitées aux cinq ligues domestiques dont le mapping est validé. Pour l'UEFA Champions League (`CL`), les calendriers/résultats sont collectés via football-data.org, les cotes via The Odds API et les snapshots locaux de calendrier/repos sont activés. Les données UCL sont auditées séparément des cinq championnats domestiques.

## Import des bases historiques

Le nouvel outil peut reprendre les matchs/résultats de LassiProno et Pronos Engine sans importer leurs utilisateurs Telegram, jetons, caches API, journaux ou anciennes prédictions.

Exemple Termux (adapter les chemins si les dossiers locaux portent d'autres noms) :

```bash
bash scripts/migrate_legacy.sh
```

Le script détecte les bases par défaut, sauvegarde la base cible avant modification et affiche le bilan de chaque jeu de données. Les chemins peuvent être remplacés avec les variables `LASSIPRONO_DB`, `PRONOS_ENGINE_DB` et `UB200_DB`. La migration est idempotente sur les identifiants canoniques. Les bases sources ne sont ni modifiées ni supprimées.

## Migration réelle depuis les anciens moteurs

La commande `migrate` importe les données sportives présentes dans les schémas réels des deux projets :
- LassiProno : matchs, résultats, noms d'équipes et classements.
- Pronos Engine : matchs, snapshots de cotes horodatés, actualités d'équipe au statut `reported`, statistiques avancées (dont xG quand disponibles) et snapshots historiques de forme.

Les identifiants Telegram, utilisateurs, clés, caches HTTP, journaux d'appels et anciennes prédictions ne sont pas importés. Les actualités héritées ne deviennent jamais des blessures confirmées. Les sources ne sont jamais modifiées.

Le dépôt contient également la configuration non secrète du canal UB200 Nation. Le contrôle de connectivité réel se lance depuis GitHub Actions avec le workflow manuel « UB200 production smoke test ». Il ne publie aucun message. La préparation de production et les prérequis sont détaillés dans [PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md).


## Priorité aux API gratuites et IA à coût contrôlé

Les variables d'environnement exactes sont documentées dans `.env.example` :
- `FOOTBALL_DATA_API_KEY`, `FOOTBALLDATA_IO_API`, `SPORTMONKS_API_KEY`, `API_FOOTBALL_KEY`, `THE_ODDS_API_KEY` ;
- `GEMINI_API_KEY`, `FREEAI_API` (route gratuite `auto`), `OPEN_ROUTER_API` (modèles explicitement `:free`), `NVIDIA_API` et `GROK_API` avec activation contrôlée ;
- aucun appel OpenAI n'est nécessaire dans le chemin de génération configuré pour UB200 ;
- `BOT_TOKEN` pour le Bot API Telegram. `TELEGRAM_API_ID` et `TELEGRAM_API_HASH` ne sont nécessaires que pour une fonctionnalité MTProto distincte.

Le routeur IA essaie les fournisseurs configurés dans l'ordre de priorité défini dans le code et passe au suivant en cas d'échec. Free.ai est limité à la route `auto` et OpenRouter aux identifiants `:free`. NVIDIA et Grok peuvent être désactivés par variables. Les réponses IA sont des outils de rédaction/extraction : elles ne constituent pas une source factuelle indépendante et ne changent pas directement les probabilités numériques.

Les contrôles de connectivité `production-smoke` et `provider-smoke` sont en lecture seule. Ils vérifient les fournisseurs configurés mais ne lancent aucune publication Telegram. Pour lancer le contrôle : GitHub → Actions → UB200 production smoke test → Run workflow.
