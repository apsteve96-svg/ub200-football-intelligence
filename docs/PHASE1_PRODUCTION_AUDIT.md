# Phase 1 — audit de mise en production réelle

Dernière vérification : 25 décembre 2026  
Branche auditée : `feat/multifactor-prediction-v2`  
Branche de production actuelle : `main`

## Décision

La phase 1 ne doit pas être déclarée « en production réelle » à ce stade. Le socle de calcul, les dérivations multi-marchés, l'import historique et les garde-fous sont présents, mais le chemin d'exécution production ne transmet pas encore les preuves de calibration par marché au moteur. L'activation générale serait donc dangereuse et, dans l'état observé, les marchés sont refusés par les garde-fous.

Aucune modification de `main`, aucun merge et aucune publication de pronostics n'ont été effectués pendant cet audit.

## État technique vérifié

- La branche de travail est à `f674fc04cf06386539b6719922cfe2d08dbeac1a`.
- La branche `main` reste à `a735f2a5057b1b47fd8e255596f01e7809682137`.
- La CI Python de la branche de travail a réussi au commit de code `f490d691125c2e6495d6f71f54a48b1686523312` : compilation, Ruff et pytest.
- Le workflow de backtest avancé 11footy a réussi : [run 51810389659](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51810389659). L'artefact contient les rapports complets.
- Le challenger multifactoriel (xG + tirs + tirs cadrés + autres facteurs combinés) n'a comparé aucun match : 0 prédiction et 0 fixture appariée. Il est donc **non évalué**, pas battu ni validé.
- xG passe le test rolling-origin (4 648 prédictions couvertes ; amélioration pondérée Brier +0,00286 et Log Loss +0,00387), mais échoue au garde-fou du holdout dernière saison : 383 prédictions couvertes, amélioration pondérée positive (Brier +0,00196 ; Log Loss +0,00275), mais une régression par compétition est présente en Bundesliga. Le statut final est `not_promoted`. xG reste désactivé en production.
- Le backtest historique des cinq ligues (4 918 matchs) montre des améliorations agrégées par rapport aux baselines simples pour 1X2, Over 2.5, BTTS Oui, Home -1.5 et Away -1.5. Ce constat n'autorise pas toutes les lignes ni toutes les compétitions : le holdout récent contient aussi une régression Over 2.5 en Serie A. Les preuves de calibration et les règles d'abstention restent obligatoires par marché et ligne.
- Le dernier contrôle réel de production sur `main` a échoué sur l'authentification API-Football. Dans le même contrôle, football-data.org a été validé ; FootballData.io, Sportmonks, le catalogue soccer de The Odds API et Gemini ont répondu. L'accès au catalogue Odds ne prouve pas la disponibilité des cotes pour chaque ligue, marché ou bookmaker.
- La documentation historique signale des problèmes antérieurs de token Telegram. Un envoi réel ne doit pas être considéré comme validé tant que le smoke test ne confirme pas le bot, le canal et les droits d'administration.

## Blocage prioritaire : calibration en production

`FootballAnalysisEngine.analyze()` construit `market_ready` à partir de `calibration_evidence`. Si ce paramètre est absent, les preuves sont vides et les familles de marchés sont refusées.

Le cycle `scripts/production_cycle.py` appelle actuellement `engine.analyze()` sans `calibration_evidence`. Il ne raccorde donc pas encore au moteur les preuves de calibration marché nécessaires. Le cycle peut calculer la matrice de scores et dériver les marchés, mais la présence de ces calculs n'autorise pas leur publication.

Correction requise avant toute activation :
1. Construire les cohortes historiques par compétition, version de modèle, famille, ligne et sélection.
2. Ne prendre que des prédictions horodatées avant le coup d'envoi et des résultats terminés ensuite.
3. Appliquer une validation chronologique stricte, sans réutiliser le match cible.
4. Calculer effectif, Brier, Log Loss, ECE brut et recalibré, fraîcheur et couverture.
5. Transmettre au moteur les preuves calculées à partir des seules données admissibles.
6. Ajouter des tests d'intégration prouvant qu'un marché sans preuves reste bloqué et qu'un marché validé devient éligible.
7. Refuser une sélection si sa ligne exacte n'est pas couverte par la validation.

## Couverture des marchés

| Marché | Calcul dérivé du score | Validation hors échantillon requise | Décision actuelle |
|---|---:|---:|---|
| 1X2 | Oui | Oui, calibration 1X2 | Bloqué tant que les preuves ne sont pas raccordées |
| Double chance | Oui | Validation cohérente avec le 1X2 calibré | Bloqué avec le 1X2 |
| BTTS Oui/Non | Oui | Oui, les deux côtés | Bloqué |
| Over/Under 0.5 à 4.5 | Oui | Oui, par ligne et côté | Bloqué |
| Buts équipe domicile/extérieur | Oui | Oui, par équipe, ligne et côté | Non autorisé par le gate actuel |
| Handicaps asiatiques demi-buts ±0.5/1.5/2.5 | Oui | Oui, par ligne et côté | Bloqué |
| Handicaps entiers/quarts | Non | Règlement avec push/demi-gain/demi-perte requis | Non pris en charge |
| Combinaisons | Oui, quatre combinaisons définies | Validation propre de chaque combinaison | Non autorisées par le gate actuel |
| Corners/cartons | Pas de modèle de marché de production | Données pré-match et backtest propres requis | Désactivés |
| Joueurs, mi-temps, tirs et autres props | Pas de modèle complet de production | Données et règlement dédiés requis | Désactivés |

La présence d'une probabilité dérivée n'est pas une preuve de calibration. Les marchés non évalués doivent rester absents des sélections publiables.

## Facteurs statistiques

- Production actuelle : historique des buts, forme pondérée et avantage du terrain.
- xG/xGA : rolling-origin positif mais holdout récent avec régression Bundesliga ; non promu.
- Tirs, tirs cadrés, grosses occasions, corners, fautes et cartons : importés pour analyse, mais non autorisés à modifier les probabilités sans ablation indépendante. Le challenger combiné n'a apparié aucun match.
- Les données 11footy sont sous licence CC BY-NC 4.0 : ne pas les intégrer à une exploitation commerciale sans autorisation/licence appropriée.

## Fournisseurs et exploitation

- football-data.org : authentification validée lors du dernier smoke test, mais les quotas/rate limits peuvent suspendre la collecte.
- FootballData.io : fixtures du jour validées lors du dernier probe.
- Sportmonks : endpoint fixtures validé ; la couverture de ligues dépend du forfait réel.
- The Odds API : catalogue des sports accessible ; la collecte de prix consomme un quota et doit être vérifiée marché par marché.
- API-Football : dernier smoke test en échec (clé refusée ou compte non autorisé). Ne pas en faire une dépendance de production tant que le test réel n'est pas vert.
- Gemini : génération testée avec succès ; aucune dépendance à OpenAI ne doit être introduite sans autorisation de dépense.
- Telegram : vérifier token, canal et droits avant publication. Un résultat réseau ambigu ne doit jamais être renvoyé automatiquement.

## Déploiement

Les workflows `production-cycle.yml` et `production-smoke.yml` sont déclenchés sur `main` (ou manuellement). Ils ne déploient pas automatiquement la branche de fonctionnalité. Les secrets GitHub ne peuvent pas être lus par l'audit ; leur présence et leur validité doivent être établies par des smoke tests sans afficher leurs valeurs.

La mise en production exige donc :
1. corriger le zéro appariement du challenger et refaire ses ablations ;
2. raccorder la calibration live et les preuves par marché ;
3. valider le cycle complet en mode sans publication ;
4. valider les fournisseurs et la collecte de cotes réelles ;
5. vérifier le règlement idempotent de chaque marché ;
6. vérifier Telegram en lecture seule puis autoriser un test de publication contrôlé ;
7. obtenir une validation explicite avant merge vers `main`.

## Critères de sortie

La phase 1 sera considérée prête pour la production seulement lorsque :
- CI complète verte sur le commit candidat ;
- aucun marché publié sans preuve hors échantillon spécifique ;
- couverture, fraîcheur, identité et intégrité des données vérifiées ;
- tests de règlement couvrant chaque sélection activée ;
- cycle réel réussi sur les compétitions effectivement accessibles ;
- publication désactivée pendant les essais et activée uniquement après validation explicite ;
- rapport de production et de performance consultable, avec abstentions et erreurs visibles.

Les refus de pronostic sont un comportement normal et nécessaire lorsque les données ou les preuves sont insuffisantes.
