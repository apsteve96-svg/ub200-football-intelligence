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
