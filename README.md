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

## Documentation
- [Architecture](docs/ARCHITECTURE.md)
- [Plan de réalisation](docs/ROADMAP.md)
- [Préparation de la production UB200 Nation](docs/PRODUCTION_READINESS.md)
- [Audit de la base historique pronos.db](docs/LEGACY_DATABASE_AUDIT.json)
- [Sécurité](SECURITY.md)

## Avertissement
Les probabilités sont des estimations, pas des garanties. Le projet ne promet aucun gain. Respecter les lois locales, les restrictions d'âge et les principes de jeu responsable.

## Collecte réelle des données

Le premier adaptateur opérationnel utilise football-data.org v4 pour les calendriers, résultats et classements. Il nécessite une clé API compatible avec les compétitions demandées.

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
