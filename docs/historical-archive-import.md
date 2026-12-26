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

## Rapprochement OpenFootball

Le collecteur OpenFootball JSON traite les saisons disponibles séparément et conserve les enregistrements source dans une zone namespacée. La réconciliation vers les compétitions UB200 applique cet ordre strict :

1. identité d'équipe `fd:` si le nom normalisé correspond à un seul identifiant officiel;
2. à défaut seulement, identité `public-team:` déjà enregistrée par les collecteurs publics, si le nom normalisé est unique;
3. blocage si l'identité `fd:` est ambiguë ou si aucune identité exacte n'existe.

Aucun rapprochement flou ni rapprochement par simple proximité de noms n'est autorisé. Les fixtures sont ensuite contrôlées par compétition, date UTC, équipes à domicile/extérieur et score. Les doublons, conflits de score et décalages de date sont conservés dans l'audit au lieu d'être fusionnés silencieusement.

## Provenance et intégrité

Export à partir de `pronos.db`, table `matches`, filtré sur `status=FINISHED`, scores non nuls et les cinq championnats ci-dessus. Le CSV est un jeu de données historique de travail, pas une source officielle indépendante. Vérifier les droits et conditions de redistribution avant de le publier dans un dépôt public.


## Couverture historique des cinq grands championnats et actualisation

Les compétitions suivies en priorité sont :

- `PL` — Premier League (Angleterre)
- `PD` — LaLiga (Espagne)
- `SA` — Serie A (Italie)
- `BL1` — Bundesliga (Allemagne)
- `FL1` — Ligue 1 (France)

L'archive CSV fournie contient 5 753 résultats terminés sur ces cinq compétitions, entre août 2023 et novembre 2026. Elle est maintenant validée puis réimportée de manière idempotente dans la base SQLite à chaque cycle de production. Elle ne contient pas de statistiques avancées historiques (xG, tirs, corners, cartons).

En complément, le collecteur OpenFootball JSON est configuré pour les saisons 2015-16 à 2026-27, avec réconciliation stricte des noms/équipes et conservation des conflits dans l'audit. Les enregistrements non rapprochés ne sont pas forcés dans les identifiants canoniques.

### Seuils de couverture suivis

`scripts/audit_top_five_history.py` mesure, championnat par championnat, le nombre de résultats terminés, les saisons présentes (calendrier juillet-juin) et le nombre de clubs distincts. Le seuil opérationnel de couverture historique est fixé à **au moins cinq saisons et 1 500 résultats terminés par championnat**. Le rapport est généré à chaque cycle. Il indique explicitement les championnats qui restent sous le seuil; il ne bloque pas la collecte des autres ligues et ne prétend pas que la couverture est atteinte avant mesure sur la base restaurée.

### Fréquence de collecte

- Cycle de production : toutes les six heures, avec un passage quotidien explicite à 02:17 UTC. Il restaure l'archive CSV, collecte l'historique public mis en cache, les résultats, classements, actualités et enrichissements autorisés, puis produit le rapport de couverture.
- Pré-match : workflow séparé toutes les deux heures. Il actualise les rencontres des cinq championnats sur les trois prochains jours, avec un cache de 1 h 45 pour éviter les appels redondants.
- Enrichissement API-Football : facultatif; si `API_FOOTBALL_KEY` est configurée, les cotes et indisponibilités de la journée cible sont actualisées avec un cache de 1 h 45. Sans cette clé, le rafraîchissement des fixtures football-data.org continue, mais les blessures et cotes de cette source ne sont pas disponibles.
- Les deux workflows partagent le même groupe de concurrence et le cache SQLite pour éviter les écritures simultanées sur la base.

Les horaires GitHub Actions sont exprimés en UTC. Les collectes restent soumises aux droits, quotas, limites et disponibilités des fournisseurs; une exécution planifiée n'est pas une garantie qu'une API externe a répondu.
