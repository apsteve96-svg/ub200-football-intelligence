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
Phase initiale : fondations et contrats de données. Les anciens dépôts restent intacts pendant l'intégration.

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
python -m ub200_intelligence migrate \
  --lassiprono-db "$HOME/lassiprono/data/lassiprono.db" \
  --pronos-engine-db "$HOME/pronos-engine/pronos.db" \
  --db data/ub200_intelligence.db
```

La migration est idempotente sur les identifiants canoniques des matchs. Conserver une copie des bases sources : elles ne sont ni modifiées ni supprimées.
