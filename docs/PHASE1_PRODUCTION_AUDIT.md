# Phase 1 — audit de mise en production réelle

Dernière vérification : 25 décembre 2026 — revue complémentaire après dry-run candidat  
Branche auditée : `feat/multifactor-prediction-v2`  
Branche de production actuelle : `main`

## Décision

La phase 1 n'est pas encore déclarable « en production réelle complète ». Le raccordement de calibration par sélection est maintenant implémenté sur la branche de travail : le cycle construit des preuves chronologiques à partir des prédictions sauvegardées avant match et des résultats terminés, puis les transmet au moteur. Les tests et le nouveau backtest multi-facteurs doivent encore terminer sur le dernier commit. Tant qu'une sélection ne dispose pas d'au moins 200 prédictions de validation hors échantillon après 100 observations de calibration, elle reste refusée.

Aucune modification de `main`, aucun merge et aucune publication de pronostics n'ont été effectués pendant cet audit.

## État technique vérifié

- Branche candidate : `feat/multifactor-prediction-v2`. La branche `main` reste à `a735f2a5057b1b47fd8e255596f01e7809682137`.
- La branche `main` reste à `a735f2a5057b1b47fd8e255596f01e7809682137`.
- La CI Python a réussi sur le dernier commit candidat : [run 51813471081](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51813471081) — compilation, Ruff et pytest.
- Le workflow de backtest avancé 11footy a réussi : [run 51810389659](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51810389659). L'artefact contient les rapports complets.
- Le challenger combiné précédent n'a comparé aucun match parce qu'il exigeait la couverture complète de tous les facteurs simultanément. Le code a été étendu à des ablations isolées (xG, tirs, tirs cadrés, grosses occasions, corners, fautes, cartons et attaques dangereuses), avec diagnostics d'appariement et calcul optimisé des profils chronologiques. Le nouveau run [51813463230](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51813463230) est encore en cours ; aucune performance de facteur n'est présumée.
- xG passe le test rolling-origin (4 648 prédictions couvertes ; amélioration pondérée Brier +0,00286 et Log Loss +0,00387), mais échoue au garde-fou du holdout dernière saison : 383 prédictions couvertes, amélioration pondérée positive (Brier +0,00196 ; Log Loss +0,00275), mais une régression par compétition est présente en Bundesliga. Le statut final est `not_promoted`. xG reste désactivé en production.
- Le backtest historique des cinq ligues (4 918 matchs) montre des améliorations agrégées par rapport aux baselines simples pour 1X2, Over 2.5, BTTS Oui, Home -1.5 et Away -1.5. Ce constat n'autorise pas toutes les lignes ni toutes les compétitions : le holdout récent contient aussi une régression Over 2.5 en Serie A. Les preuves de calibration et les règles d'abstention restent obligatoires par marché et ligne.
- Le dernier contrôle réel de production sur `main` a échoué sur l'authentification API-Football. Dans le même contrôle, football-data.org a été validé ; FootballData.io, Sportmonks, le catalogue soccer de The Odds API et Gemini ont répondu. L'accès au catalogue Odds ne prouve pas la disponibilité des cotes pour chaque ligue, marché ou bookmaker.
- La documentation historique signale des problèmes antérieurs de token Telegram. Un envoi réel ne doit pas être considéré comme validé tant que le smoke test ne confirme pas le bot, le canal et les droits d'administration.

## Calibration de production : raccordement implémenté, seuils encore bloquants

`SQLiteStore.load_market_calibration_evidence()` reconstruit les probabilités des marchés à partir des taux de buts et des probabilités enregistrées. Il exclut toute prédiction générée après le coup d'envoi, tout match cible/futur et toute donnée dont le résultat n'était pas disponible avant la rencontre cible.

Pour chaque sélection exacte (ex. `total_goals|Over 2.5`, `BTTS|Oui`, `asian_handicap|1 -0.5`, combinaison ou buts d'équipe), la température binaire est ajustée sur les seules observations antérieures, par blocs chronologiques, puis évaluée sur les blocs suivants. Le 1X2 utilise son calibrage multiclasses propre. Les mesures incluent Brier, Log Loss et ECE avant/après recalibration.

Le cycle `scripts/production_cycle.py` transmet maintenant ces rapports au moteur et applique la température propre à chaque sélection avant le filtre de publication. Les preuves d'une famille ne peuvent pas ouvrir toutes ses lignes : le contrôle porte sur le couple marché/sélection exact. La CI confirme que cette intégration passe les tests, mais aucun cycle réel avec les secrets de production n'a encore été exécuté depuis cette branche.

Seuils conservateurs actuels :
- 100 observations antérieures réservées à l'ajustement de la température ;
- au moins 200 observations OOS pour autoriser la sélection ;
- ECE recalibré au plus égal à 0,08 ;
- pas de dégradation supérieure à 0,01 sur ECE, Brier ou Log Loss ;
- même compétition, données strictement antérieures et preuve de fraîcheur inférieure à 30 jours ;
- la disponibilité de cote bookmaker est séparée de l'autorisation statistique.

Conséquence : le code est raccordé, mais les marchés restent bloqués tant que la base de production n'a pas accumulé assez de prédictions historiques admissibles. Le changement de version du modèle signifie qu'on ne recycle pas les anciennes prédictions d'un modèle différent pour gonfler artificiellement les échantillons.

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

La présence d'une probabilité dérivée n'est pas une preuve de calibration. Les marchés non évalués doivent rester absents des sélections publiables. Les lignes entières/quarts nécessitant push ou demi-règlement ne sont pas générées.

## Facteurs statistiques

- Production actuelle : historique des buts, forme pondérée et avantage du terrain.
- xG/xGA : rolling-origin positif mais holdout récent avec régression Bundesliga ; non promu.
- Tirs, tirs cadrés, grosses occasions, corners, fautes, cartons et attaques dangereuses : les ablations isolées sont maintenant implémentées ; aucun facteur ne sera activé avant résultats rolling + holdout et revue.
- Les archives 11footy restent sous CC BY-NC 4.0 : elles servent à la recherche non commerciale uniquement et ne constituent pas une source autorisée pour un déploiement commercial.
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
1. terminer le backtest rolling/holdout et inspecter les diagnostics d'appariement ;
2. vérifier que les facteurs isolés ont une cohorte suffisante et ne régressent pas ;
3. laisser le cycle accumuler les historiques du modèle courant nécessaires aux seuils de calibration ;
4. exécuter le cycle candidat avec les secrets de production en mode sans publication ;
5. valider les fournisseurs, la couverture réelle des cotes et les quotas ;
6. vérifier le règlement idempotent de chaque marché ;
7. vérifier Telegram en lecture seule puis autoriser un test de publication contrôlé ;
8. obtenir une validation explicite avant merge vers `main`.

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


## Mode de validation sans publication

Le workflow candidat `.github/workflows/production-cycle.yml` dispose maintenant d'un paramètre manuel `dry_run`, activé par défaut. Il permet de lancer collecte, analyse, calibration, règlement et génération des rapports sans envoyer de message Telegram ni de publication sociale. Le garde-fou `UB200_DISABLE_PUBLICATION` est également testé dans la suite Python.

Ce mode permet de valider les secrets et fournisseurs sur la branche candidate sans publier de pronostics. Le mode publication doit rester explicitement désactivé pendant les essais ; le passage à une publication réelle nécessite une décision distincte.


## Prix bookmaker réellement disponibles

L'adaptateur The Odds API sait normaliser les marchés fournisseur `h2h` (1X2), `totals` (totaux), `spreads` (handicaps), `btts` et `team_totals`. Le workflow conserve par défaut `h2h,totals` pour limiter la consommation du quota ; les autres marchés doivent être explicitement activés via `UB200_ODDS_MARKETS` et restent soumis au plan du fournisseur.

Les doubles chances et combinaisons ne disposent pas d'un prix bookmaker direct dans le mapping actuel : elles peuvent rester des probabilités modèle uniquement. Aucun prix synthétique ne doit être présenté comme une cote réelle. Corners, cartons, mi-temps et props joueurs restent hors du catalogue de pronostics activables.


## Résultats provisoires des ablations individuelles — run 51813262464

Le challenger a trouvé un appariement exact important entre archives de scores et statistiques avancées : 1 240/1 240 matchs PL, 998/998 BL1, 1 250/1 250 SA, 1 014/1 259 PD et 939/1 006 FL1. Les écarts de couverture restants sont conservés comme abstentions, sans rapprochement flou.

Sur le cohort rolling commun (4 648 rencontres comparées) :
- xG : amélioration MAE +0,01082, RMSE +0,01765, Poisson NLL +0,01254 ; mais le holdout 2026/27 régresse en Bundesliga sur les trois métriques (55 rencontres), donc pas de promotion.
- tirs : amélioration MAE +0,00400, mais légère régression RMSE et NLL ; le holdout contient aussi des régressions, donc pas de promotion.
- tirs cadrés : amélioration agrégée des trois métriques, mais régressions dans certaines compétitions sur le rolling et le holdout, donc pas de promotion.
- corners, fautes et cartons : régressions agrégées ; pas de promotion.
- grosses occasions et attaques dangereuses : zéro couverture appariée exploitable dans cette archive.
- le modèle combiné conserve zéro prédiction car l'exigence simultanée de tous les facteurs est trop restrictive.

Le validateur de ce premier run a échoué avant de produire le rapport final : le fichier JSON du challenger était vide malgré les métriques visibles dans les logs. La sortie est maintenant écrite directement par le script dans le fichier attendu, et les logs de progression ne sont plus redirigés dans le JSON. Le workflow corrigé est en cours ; ces résultats provisoires ne sont pas une validation finale ni une autorisation de mise en production.


## Amorçage de calibration du modèle courant

Pour éviter d'attendre plusieurs centaines de nouvelles rencontres après le changement de version, le cycle de production reconstruit maintenant les prévisions historiques manquantes avec le moteur goals-only courant. Chaque rencontre cible est prédite avec les seuls résultats strictement antérieurs ; toutes les rencontres ayant le même coup d'envoi sont évaluées avant d'ajouter leurs scores au préfixe d'entraînement. Les prévisions reconstruites portent `prediction_origin=walk_forward_reconstruction` et un horodatage pré-coup d'envoi synthétique clairement documenté.

Ce mécanisme n'importe aucune statistique avancée dans le modèle, n'utilise jamais le score de la rencontre cible pour sa propre prévision et est idempotent : les prévisions déjà valides ne sont pas recalculées. Il permet de construire une cohorte de calibration du modèle courant à partir de l'historique existant. La validation finale doit encore confirmer les métriques et la fraîcheur.


## Validation finale du premier challenger indépendant — run 51814399830

Le rapport JSON a été correctement persisté et le validateur a terminé avec succès : [workflow 51814399830](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51814399830), artefact `17859602710`.

Le verdict automatique est sans ambiguïté : **aucun facteur n'est promu**.
- xG : les trois métriques agrégées s'améliorent en rolling et sur le holdout, mais le contrôle « aucune régression par compétition » échoue (Bundesliga sur le holdout et une petite régression MAE en Ligue 1 sur le rolling).
- Tirs et tirs cadrés : les moyennes agrégées sont parfois positives, mais plusieurs ligues régressent sur au moins une métrique dans le rolling ou le holdout.
- Corners : régression agrégée en rolling et sur le holdout pour RMSE/Poisson NLL.
- Fautes et cartons : régressions agrégées sur les trois métriques.
- Grosses occasions et attaques dangereuses : pas de cohorte exploitable.
- Challenger combiné : zéro prédiction, faute de couverture simultanée de tous les facteurs.

Le résultat est conservateur par conception : aucun gain moyen ne compense une régression matérielle dans une compétition suffisamment couverte. Tous les facteurs avancés restent désactivés dans le moteur de production.


## Tests du backfill et du mode dry-run

La suite Python a également validé le backfill walk-forward, y compris un test de non-fuite entre deux rencontres ayant exactement le même coup d'envoi, ainsi que l'idempotence de la reconstruction : [Python checks run 51815952635](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51815952635), incluant l'exclusion des résultats non encore disponibles au coup d'envoi de référence. Le garde-fou de publication est testé séparément. Le cycle candidat peut donc être lancé manuellement avec `dry_run=true` pour contrôler les fournisseurs et les secrets sans publication externe.


La chronologie a été durcie : une rencontre précédente n'entre dans l'entraînement historique qu'après une fenêtre conservatrice de trois heures suivant son coup d'envoi. Les rencontres au même horaire, ou espacées de moins de trois heures, ne peuvent donc pas se transmettre leurs scores mutuellement. Les résultats doivent aussi être enregistrés dans la base avant la date de référence du rapport de calibration.


## Correctifs d'exploitation — 25 décembre 2026

Une revue supplémentaire du workflow a identifié deux défauts opérationnels qui pouvaient empêcher une exécution fiable après fusion :

- Le filtre `push.paths` ne surveillait pas plusieurs dépendances directes du moteur de production : `backfill.py`, `calibration.py`, `markets.py`, `identity.py`, `advanced_features.py` et `domain.py`. Ces chemins sont maintenant suivis ; une modification de ces modules sur `main` déclenchera le cycle de production.
- La limite du job était de 15 minutes alors que le cycle exécute collecte multi-compétitions, backfill chronologique, calibration par marché et backtest. Elle est portée à 30 minutes pour éviter une interruption prématurée. Cela ne garantit pas que chaque exécution terminera : le temps réel reste mesuré dans Actions.

Le correctif est sur `feat/multifactor-prediction-v2`, commit `15f078d3600ff48fee0f990eb9f8bbf0a5e48171`. Le workflow Python checks a été déclenché par la mise à jour et est en attente au moment de cette note : [run 51855188268](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51855188268).

### Décision statistique inchangée

Le dernier backtest factoriel validé n'a autorisé aucun facteur avancé. xG, tirs, tirs cadrés, corners, fautes et cartons restent hors production ; grosses occasions et attaques dangereuses n'ont pas une couverture exploitable. Le modèle de production reste limité à l'historique des buts, à la forme pondérée et à l'avantage du terrain. Il serait incorrect d'activer un facteur uniquement pour afficher davantage de marchés.

### Ce qui reste à vérifier avant production réelle

- Le run Python checks du commit ci-dessus doit terminer avec succès.
- Un lancement manuel du workflow candidat avec `dry_run=true` doit encore vérifier les secrets, les fournisseurs, le backfill, les rapports de calibration et l'absence totale de publication.
- La disponibilité réelle des marchés/cotes dépend du compte fournisseur et du quota ; les marchés sans preuves suffisantes doivent continuer à être refusés.
- Aucun merge vers `main`, aucun envoi Telegram et aucune publication sociale ne sont autorisés par ce correctif.

**État :** correction du déclenchement et du délai du workflow effectuée ; validation CI en cours ; production réelle toujours non déclarée.


## Revue complémentaire calibration et dry-run — 25 décembre 2026

Le cycle candidat [51856063482](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51856063482) a terminé avec succès sur `feat/multifactor-prediction-v2` : collecte/analyse, backtest rolling-origin et sauvegarde de la base. L'environnement confirme explicitement `UB200_DISABLE_PUBLICATION=true`. Aucun message Telegram ou social n'a été envoyé. L'artefact SQLite `ub200-database-51856063482` a été sauvegardé pour audit.

Le backtest a évalué 2 093 rencontres et enregistré 1 468 abstentions. Le ROI n'est pas calculé, car le rapport ne dispose pas d'archives de cotes pré-match horodatées suffisamment fiables. Ces chiffres décrivent un dry-run technique, pas une preuve de rentabilité ni une autorisation de publier.

### Interprétation du signal ECE 1X2

Le maximum ECE brut de 0,518 observé dans le détail du rapport appartient à la compétition CL, où seulement 3 rencontres ont été évaluées et 105 ont été refusées. Il ne s'agit pas d'une ECE globale. Un échantillon de trois matchs est trop faible pour tirer une conclusion fiable sur la calibration de cette compétition.

Pour éviter cette confusion, `weighted_backtest_summary()` expose désormais séparément les ECE top-label brut et recalibré, les ECE classwise, les erreurs maximales par classe, pondérés par le nombre de matchs évalués, ainsi que la liste des compétitions avec moins de 100 évaluations. Cette agrégation est descriptive : elle ne remplace pas les seuils stricts de validation par compétition et par sélection.

Les métriques de calibration observées dans le dry-run justifient de maintenir les garde-fous : la recalibration binaire ne réduit pas systématiquement le Brier et le Log Loss, notamment sur Over 2.5 et BTTS Oui. Les sélections doivent continuer à être bloquées lorsque la recalibration détériore les métriques au-delà des tolérances définies.

Le changement de rapport doit passer la CI complète puis un nouveau dry-run avant que les métriques agrégées corrigées puissent être considérées comme vérifiées. Aucun facteur avancé n'est promu ; le modèle de production reste goals-only. `main` n'a pas été modifiée et le PR n'a pas été fusionné.


## Résultat après correction des identités et du compteur de disponibilité — 25 décembre 2026

Le contrôle candidat [run 51858856338](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51858856338) confirme que les collisions précédemment signalées étaient des alias exacts entre deux namespaces de fournisseurs (`fd:` et `public-team:`), et non des doublons au sein d'une même source. La nouvelle règle ne signale plus ces alias comme collisions ; le cycle ne contient plus d'abstention pour identité d'équipe ambiguë.

Un défaut de comptage a également été corrigé dans `scripts/production_cycle.py` : un match n'est désormais compté « prêt » qu'après qu'au moins un marché a passé tous les contrôles de calibration. Le dernier cycle après ce correctif, [run 51859225225](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51859225225), termine avec succès :
- 36 analyses avec au moins un marché autorisé ;
- 93 abstentions parce qu'aucun marché exact n'a passé les contrôles ;
- 0 collision d'identité signalée ;
- publication désactivée explicitement ;
- base SQLite sauvegardée dans l'artefact [ub200-database-51859225225](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51859225225/artifacts/17877456556).

### Disponibilité actuelle de la calibration multi-marchés

Le cycle confirme les preuves OOS disponibles par compétition :
- ELC : 44/44 sélections validées avec au moins 200 observations OOS ;
- PL, BL1, SA, PD, FL1, DED, PPL et BSA : 0/44 chacune ;
- CL : aucune sélection évaluable dans la cohorte actuelle ;
- WC et EC : aucune observation admissible.

Les températures 1X2 disposent d'un historique plus large dans plusieurs compétitions, mais cela ne suffit pas à autoriser les sélections exactes de BTTS, totaux, buts d'équipe, handicaps et combinaisons. Le moteur conserve donc le seuil de 200 observations OOS par sélection, ainsi que les limites ECE/Brier/Log Loss. Aucune baisse de seuil n'a été appliquée.

Le backfill a ajouté zéro nouvelle prévision lors de ce cycle : les matchs admissibles du modèle courant avaient déjà une prévision pré-coup d'envoi ou le moteur ne pouvait pas en reconstruire une avec l'historique disponible. Pour étendre la couverture aux autres compétitions, il faudra obtenir davantage de résultats historiques admissibles pour le modèle courant ou construire une source historique additionnelle dont la licence et la qualité sont vérifiées. Il ne faut pas remplacer ce manque par des données non autorisées ou des prévisions reconstruites avec fuite temporelle.

La CI Python du correctif de comptage et de l'audit identité a réussi : [run 51859225249](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51859225249). Le dernier cycle reste un dry-run, pas une publication réelle ni une preuve de rentabilité. `main` reste inchangée ; PR #1 reste ouvert et non fusionné.
