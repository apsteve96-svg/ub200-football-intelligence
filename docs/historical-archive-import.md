# Importer l'archive historique UB200

Le fichier `data/import/pronos_historical_matches.csv` est une copie filtrée de la base historique personnelle fournie pour le backtest.

## Contenu et limites

- 5 753 matchs terminés avec scores, de PL, PD, SA, BL1 et FL1.
- Période observée : août 2023 à novembre 2026.
- Identifiants d'équipes football-data conservés pour permettre les jointures avec les collectes de cette source.
- Les matchs à venir, résultats non terminés, journaux API, caches, clés, actualités, pronostics, paris et cotes ont été exclus.
- La table source `advanced_match_stats` était vide : cette archive ne fournit donc pas de couverture xG/tirs/corners/cartons.

## Installation depuis la copie CSV

Depuis la racine du dépôt :

```bash
python scripts/import_historical_archive.py --csv data/import/pronos_historical_matches.csv --dry-run
python scripts/import_historical_archive.py --csv data/import/pronos_historical_matches.csv
UB200_DB_PATH=data/ub200_intelligence.db python scripts/backtest.py
```

Le script d'import préfixe les identifiants de matchs par `archive:` pour éviter d'écraser les matchs collectés en direct. Les identifiants d'équipes restent inchangés.

## Provenance et intégrité

Export à partir de `pronos.db`, table `matches`, filtré sur `status=FINISHED`, scores non nuls et les cinq championnats ci-dessus. Le CSV est un jeu de données historique de travail, pas une source officielle indépendante. Vérifier les droits et conditions de redistribution avant de le publier dans un dépôt public.
