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
- [Architecture d'alimentation multi-sources](docs/DATA_FEED_ARCHITECTURE.md)
- [Audit production transversal](docs/PRODUCTION_AUDIT_2026-12-27.md)
- [Plan de réalisation](docs/ROADMAP.md)
- [Préparation de la production UB200 Nation](docs/PRODUCTION_READINESS.md)
- [Audit de la base historique pronos.db](docs/LEGACY_DATABASE_AUDIT.json)
- [Sécurité](SECURITY.md)

## Avertissement
Les probabilités sont des estimations, pas des garanties. Le projet ne promet aucun gain. Respecter les lois locales, les restrictions d'âge et les principes de jeu responsable.

## Collecte réelle des données

Les connecteurs de collecte sont organisés par fournisseur et activables séparément :
- football-data.org v4 : calendriers, résultats et classements selon les compétitions autorisées par le compte ;
- Footballdata.io : fixtures du jour et à venir via Bearer token ;
- Sportmonks v3 : fixtures ; le forfait gratuit est limité notamment à la Danish Superliga et à la Scottish Premiership ;
- The Odds API v4 : catalogue des sports et cotes selon quota, régions et marchés disponibles ;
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

Les données sont stockées dans `data/ub200_intelligence.db` par défaut. En production, le workflow hebdomadaire « UB200 public football archive refresh » alimente aussi PostgreSQL avec les archives publiques CC0 d'OpenFootball et les résultats OpenLigaDB (ODbL, attribution requise), sans écraser les identifiants des fournisseurs principaux. Les commandes ne publient rien sur Telegram et ne produisent pas de pronostic tant que l'historique, les caractéristiques et les contrôles de qualité ne le permettent pas. Le fournisseur peut limiter les saisons et compétitions selon le forfait de la clé.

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

API-Football n'est plus appelée par le cycle de production et n'est plus une dépendance du pipeline. Les sources actives restent indépendantes : football-data.org pour les matchs et résultats, RSS pour les informations rapportées, Sportmonks lorsqu'une clé et une couverture valides sont disponibles, et The Odds API pour les prix réels dans les limites du quota.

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
- `FOOTBALL_DATA_API_KEY`, `FOOTBALLDATA_IO_API`, `SPORTMONKS_API_KEY`, `THE_ODDS_API_KEY` ;
- `GEMINI_API_KEY` avec `GEMINI_MODEL=gemini-3.1-flash-lite` par défaut ;
- `OPENAI_API_KEY` et `OPENAI_MODEL` uniquement comme secours payant ;
- `BOT_TOKEN` pour le Bot API Telegram. `TELEGRAM_API_ID` et `TELEGRAM_API_HASH` ne sont nécessaires que pour une fonctionnalité MTProto distincte.

Le générateur IA essaie Gemini en premier. OpenAI n'est appelé qu'en cas d'échec Gemini et si la clé OpenAI est configurée. Le contrôle de production ne sonde volontairement pas OpenAI afin d'éviter une dépense de test. Attention : le fallback OpenAI peut être facturé lorsqu'une vraie génération de production l'utilise.

Les contrôles de connectivité `production-smoke` et `provider-smoke` sont en lecture seule. Ils vérifient les fournisseurs configurés mais ne lancent aucune publication Telegram. Pour lancer le contrôle : GitHub → Actions → UB200 production smoke test → Run workflow.
