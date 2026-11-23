# Plan de réalisation

## Phase 0 — Fondations (en cours)
- [x] Dépôt central créé et sécurisé par défaut.
- [x] Contrats initiaux de domaine et règles d'abstention à formaliser.
- [x] Tests unitaires et CI (Ruff + pytest sur GitHub Actions).
- [x] Inventaire initial des modules réutilisables des deux dépôts sources.

## Phase 1 — Audit et intégration contrôlée
- [x] Audit statique initial et décisions d'intégration documentés.
- [ ] Comparer les schémas SQLite et les identifiants de compétitions/équipes.
- [ ] Auditer Poisson/Dixon-Coles, features, calibration et backtests de LassiProno.
- [ ] Auditer collecte, cotes, news, enrichissement et workflow de Pronos Engine.
- [ ] Vérifier les risques de fuite de données, de doublons et de dépendance aux fournisseurs.
- [ ] Réintégrer les modules par petits lots, avec tests et attribution de provenance.

## Phase 2 — Données fiables
- [x] Premier connecteur fixtures/résultats/classements football-data.org v4.
- [x] Collecteur RSS multi-sources ; les articles restent au statut rapporté.
- [x] Persistance SQLite des matchs, équipes, classements et preuves.
- [ ] Calendriers, résultats et classements.
- [ ] Statistiques avancées et xG.
- [ ] Blessures, suspensions et compositions avec niveau de confirmation.
- [ ] Cotes multi-bookmakers et snapshots horodatés.
- [ ] Actualités multilingues, déduplication et extraction de faits vérifiables.

## Phase 3 — Comité d'analyse
- [ ] Analyste statistique.
- [ ] Analyste forme et calendrier.
- [ ] Analyste disponibilité des joueurs.
- [ ] Analyste marché/cotes.
- [ ] Agrégateur avec désaccord, explications et abstention.

## Phase 4 — Validation et exploitation
- [ ] Backtests walk-forward et jeux de validation temporels.
- [ ] Calibration et métriques probabilistes.
- [ ] Suivi des prédictions et bilans.
- [ ] API/CLI réutilisables.
- [ ] Connecteur Telegram indépendant, publication manuelle par défaut.

## Phase 5 — UB200 Nation
- [ ] Éditorial des pronostics et analyses.
- [ ] Alertes importantes et résultats.
- [ ] CTA commerciaux séparés, contextualisés et mesurés.
- [ ] Contrôles de fréquence, conformité et jeu responsable.
