# UB200 Nation — état de production vérifiable

Dernière révision : 24 novembre 2026.

## Secrets GitHub attendus

- `FOOTBALL_DATA_API_KEY` — football-data.org.
- `API_FOOTBALL_KEY` — API-Football v3 / API-Sports.
- `FOOTBALLDATA_IO_API` — FootballData.io.
- `SPORTMONKS_API_KEY` — Sportmonks.
- `THE_ODDS_API_KEY` — The Odds API.
- `GEMINI_API_KEY` — Gemini.
- `OPENAI_API_KEY` — secours payant, aucun appel automatique de test.
- `TELEGRAM_BOT_TOKEN` — token Bot API principal.
- `BOT_TOKEN` — ancien token, testé seulement si le nouveau échoue.
- `TELEGRAM_API_ID` et `TELEGRAM_API_HASH` — MTProto, pas nécessaires au Bot API.

Aucune valeur de secret ne doit être imprimée, commitée ou incluse dans les artefacts. L'intégration GitHub ne permet pas de relire les secrets.

## Workflows et cadence

- `UB200 scheduled football intelligence cycle` : collecte et analyse toutes les six heures, ou lancement manuel. Les déclencheurs à chaque push ont été supprimés pour ne pas épuiser les quotas pendant les modifications du code.
- `UB200 production verification` : vérification de connectivité toutes les six heures, ou lancement manuel.
- Les tests Python et Ruff s'exécutent sur les modifications du dépôt.

## Vérifications réelles des fournisseurs

- football-data.org : authentification précédemment validée ; un cycle récent a toutefois rencontré HTTP 429. Le moteur suspend les nouvelles analyses et le règlement si la collecte principale des cinq championnats n'est pas complète.
- API-Football : le secret est bien transmis et l'endpoint `/status` a accepté la clé. Le premier essai des endpoints de données (fixtures, blessures, classements) a renvoyé des erreurs de validation du fournisseur. Le connecteur expose maintenant les noms de champs en erreur sans exposer de secret ; les données structurées ne doivent pas être déclarées opérationnelles tant qu'un nouvel essai n'a pas confirmé ces endpoints.
- FootballData.io : fixtures du jour validées.
- Sportmonks : endpoint fixtures validé sur la couverture du compte.
- The Odds API : catalogue des sports accessible ; cela ne prouve pas l'accès aux cotes football.
- Gemini : génération de texte validée.
- Telegram : un contrôle précédent du nouveau token a retourné HTTP 401 Unauthorized. Le workflow teste maintenant séparément `TELEGRAM_BOT_TOKEN` puis `BOT_TOKEN` (ancien), et vérifie aussi l'accès au canal et les droits administrateur.
- OpenAI : non appelé lors des contrôles afin d'éviter une dépense.

## Veille RSS et données football

Le collecteur RSS récupère onze flux : BBC Sport, Sky Sports, The Guardian, ESPN FC, The Athletic, une recherche Google News générale et cinq recherches Google News propres à la Premier League, La Liga, Serie A, Bundesliga et Ligue 1. Le dernier cycle observé a collecté et archivé 601 articles, avec 45 éléments explicitement associés à des équipes. La base contenait alors 692 articles.

Les articles, résumés, liens, dates et sources sont conservés dans `news_articles`. Les mentions RSS sont classées comme informations rapportées, jamais comme confirmation officielle. Le RSS sert à la veille éditoriale et à la corroboration ; il ne remplace pas les statistiques structurées ni les listes officielles d'indisponibilité.

L'adaptateur API-Football v3 est implémenté pour :
- fixtures et rapprochement des identifiants de matchs ;
- blessures, suspensions et indisponibilités par fixture ;
- classements ;
- statistiques saisonnières des équipes (buts, corners, cartons et champs disponibles).

Le cache de ces réponses est limité à 20 heures. Les statistiques d'équipe sont demandées pour les équipes des quatre premières rencontres à venir de chaque compétition (jusqu'à huit équipes par championnat et par journée). Quand elles sont réellement reçues, les moyennes de buts domicile/extérieur API-Football sont utilisées comme prior secondaire pondéré à 25 % dans le calcul des buts attendus. L'historique terminé reste la source principale.

**État de prudence :** le dernier cycle a montré `standings=0` et `team_stat_snapshots=0`. L'authentification API-Football est validée, mais les données des endpoints métier ne sont pas encore confirmées. Les statistiques API-Football ne doivent donc pas être présentées comme déjà présentes dans la base.

## Base et cycle récent

Dernier cycle de validation complet : run GitHub Actions `45499711932` (24 novembre 2026).

- 1 826 matchs historiques enregistrés ;
- 110 équipes ;
- 351 articles RSS archivés pendant ce cycle ;
- cinq compétitions demandées ;
- les cinq compétitions ont été collectées via football-data.org ;
- 108 prédictions statistiques ont été calculées et 42 sélections enregistrées pour les prochaines dates ;
- API-Football n'a pas fourni de données de saison courante à cause de la restriction Free ;
- aucune sélection n'était prévue aujourd'hui ou demain, donc aucun message n'a été envoyé.

La base contient également les probabilités et sélections calculées lors de cycles antérieurs. Les 3 672 probabilités, 108 prédictions et 42 sélections visibles dans ce snapshot ne doivent pas être interprétées comme de nouvelles analyses du cycle en échec.

Le dernier artefact de base est `14969862499` (`ub200-database-45499711932`), 719 868 octets, expiration le 22 février 2027. La copie SQLite vérifiée dans l'environnement de travail fait 3 555 328 octets, `PRAGMA integrity_check=ok`, aucune violation de clé étrangère. Les artefacts GitHub sont conservés 90 jours ; le cache GitHub est glissant et ne constitue pas une sauvegarde permanente. L'ancienne archive historique de 7 008 matchs n'a pas encore été importée (`legacy_archive_records=0`).

## Règlement, cotes et rentabilité

Le règlement est idempotent et ne s'applique qu'aux matchs terminés provenant d'une collecte complète. Le taux de réussite peut inclure les sélections modèle seul. Le ROI est calculé uniquement si une véritable cote bookmaker a été capturée avant le match. Une cote juste théorique n'est jamais utilisée comme prix bookmaker.

L'adaptateur The Odds API est intégré mais désactivé par défaut. L'activation exige la variable GitHub Actions `UB200_ENABLE_ODDS_COLLECTION=true`. Il interroge `h2h` et `totals` sur la région `eu`. Le coût théorique maximal documenté pour cinq compétitions, deux marchés, une région et quatre cycles par jour est de 40 unités/jour. Vérifier le forfait avant activation.

Les statistiques de corners/cartons ne sont pas converties en pronostics de marché tant qu'un modèle calibré n'a pas été testé chronologiquement. Aucun bénéfice, taux de réussite historique ou avantage bookmaker ne doit être revendiqué sans backtest hors échantillon.

## Publication Telegram automatique

La configuration de publication est activée, avec un plafond configuré de trois posts/jour. Le moteur ne produit actuellement qu'une carte quotidienne maximum. Avant tout envoi, le publisher :
1. teste le nouveau token puis l'ancien token ;
2. vérifie `getMe`, `getChat` et `getChatMember` ;
3. exige que le bot soit administrateur et possède `can_post_messages` ;
4. enregistre un journal idempotent pour éviter les doublons ;
5. ne publie qu'une sélection du jour ou du lendemain si la collecte est complète.

En cas de timeout ambigu après `sendMessage`, l'état est marqué inconnu et le message n'est pas renvoyé automatiquement, afin d'éviter un doublon. La dernière vérification a testé séparément les deux secrets : `TELEGRAM_BOT_TOKEN` et `BOT_TOKEN` (ancien) renvoient tous deux HTTP 401 Unauthorized. Aucune publication réelle n'est confirmée.

## Metricool : portée réelle de la connexion

La connexion Metricool retourne actuellement la marque `Sport-time`, avec Facebook, Instagram et TikTok. Metricool ne propose pas Telegram comme réseau de publication dans le scheduler. Il ne peut donc pas remplacer directement le canal `@UB200Nation`.

Metricool peut servir à diffuser des résumés UB200 sur des réseaux sociaux si la marque UB200 correspondante est connectée et si l'accès API Metricool (token, userId, blogId) est configuré dans GitHub Actions. La connexion Metricool de ChatGPT n'est pas automatiquement disponible dans le runner GitHub. La marque `Sport-time` ne sera pas utilisée automatiquement pour publier du contenu UB200 sans confirmation qu'il s'agit bien de la bonne marque.

## Limites restantes

- Les endpoints API-Football doivent encore être validés après le succès de `/status`.
- La collecte principale football-data.org doit sortir de la fenêtre de rate-limit ; les données périmées ne sont pas utilisées pour de nouvelles sélections.
- Le token Telegram doit passer les contrôles réels avec les droits du canal.
- Metricool ne publie pas sur Telegram ; une diffusion sociale secondaire nécessite la bonne marque et des identifiants API pour le runner.
- L'archive historique de 7 008 matchs doit être retrouvée et importée avant de revendiquer sa conservation.
- Les cotes bookmaker, le backtest chronologique, la calibration, les statistiques avancées de marché et le reporting ROI restent à compléter/valider.


## Vérification alternative Sportmonks

Le contrôle réel du compte a confirmé la couverture de Premier League (league_id 8) et Bundesliga (league_id 82), mais pas La Liga, Serie A ni Ligue 1. Le collecteur interroge une fenêtre de 7 jours passés à 14 jours futurs, récupère les `sidelined` et statistiques de fixtures, puis demande les détails de jusqu'à dix prochaines rencontres pour obtenir joueur, type, catégorie et état de l'indisponibilité. Les réponses sont mises en cache six heures. Les signalements blessures/suspensions sont réellement utilisés pour suspendre les sélections des équipes concernées. Les statistiques de match sont conservées dans `advanced_stats`; elles ne sont pas encore utilisées pour produire des marchés corners/cartons ou modifier les probabilités de buts.


## Politique obligatoire de refus des pronostics

Le moteur doit distinguer « analyse statistique calculable » et « sélection de marché publiable ». Un résultat ready=true autorise le calcul de la matrice de scores, mais ne signifie pas qu'un pari ou un pronostic éditorial est autorisé. Chaque famille de marchés est contrôlée séparément par market_ready et market_reasons. En l'absence de preuve de calibration hors échantillon, toutes les familles restent refusées par défaut.

### Refus global du match

Ne pas calculer / publier de probabilités si l'une de ces conditions est vraie :

- le statut du match n'est pas pré-match (scheduled, not_started ou timed) ;
- un score est déjà renseigné ;
- une moyenne de buts du championnat manque, n'est pas finie ou sort de l'intervalle 0,2–4,0 but par équipe et par match ;
- un doublon exact est présent dans l'historique fourni ;
- une équipe n'a pas au moins 10 matchs historiques globaux ou 5 matchs au lieu concerné ;
- le dernier match historique connu d'une des équipes date de plus de 365 jours ;
- le modèle produit une matrice ou des probabilités invalides, une valeur non finie, une intensité de buts hors de son domaine ou une instabilité numérique.

Les matchs futurs ou au même coup d'envoi ne peuvent jamais alimenter l'historique. Les absences de données ne sont jamais remplacées silencieusement par zéro. Une anomalie d'identité, de score, de date ou de source doit être corrigée avant réexécution.

### Refus indépendant par marché

Seuils initiaux conservateurs, à revalider après les premiers rapports par championnat et saison :

- au moins 200 prédictions réellement hors échantillon pour la famille concernée ;
- ECE recalibré inférieur ou égal à 0,08 ;
- ECE recalibré ne dépassant pas l'ECE brut de plus de 0,01 ;
- Brier et Log Loss recalibrés ne dépassant pas leurs valeurs brutes de plus de 0,01 ;
- toutes les métriques finies, non négatives et issues d'un rapport valide.

Les preuves doivent être spécifiques au marché : 1X2, BTTS, total_goals et asian_handicap. Pour BTTS, couvrir Oui et Non ; pour les totaux, couvrir Over et Under de la ligne annoncée ; pour handicap, couvrir chaque côté et chaque ligne annoncée. Le rapport agrégé fourni au moteur doit utiliser le pire ECE des sélections correspondantes, et un effectif hors échantillon réel (pas la somme artificielle de marchés complémentaires portant sur les mêmes matchs). Un rapport d'un autre championnat ou d'une autre saison ne vaut pas automatiquement pour la compétition cible.

Les seuils 200 / 0,08 / 0,01 sont des garde-fous de départ, pas une preuve mathématique universelle de fiabilité. Les marchés sont refusés si les intervalles de fiabilité révèlent une forte instabilité, si le rapport est périmé, ou si la distribution du championnat/saison cible diffère fortement de l'échantillon de validation.

### Limites de lignes et cotes

- Le backtest actuel des handicaps couvre les lignes binaires ±1,5 but. Il ne valide pas les handicaps asiatiques entiers ou quart de but et leurs remboursements.
- Un marché non évalué, une ligne différente ou une règle de règlement non modélisée doit être refusé.
- Sans cote bookmaker capturée avant le coup d'envoi, le système peut afficher une probabilité de modèle si la famille est autorisée, mais doit refuser toute affirmation de valeur, de rendement ou de rentabilité.
- Une cote manquante, périmée, prise après le coup d'envoi ou associée à un mauvais match/marché ne peut pas être utilisée.

### Motifs de refus et comportement utilisateur

Ne jamais remplacer un refus par une sélection moins fiable pour remplir une grille. Conserver les codes de motifs, les effectifs, le championnat, la saison, l'heure de calcul, la version du modèle et la version du rapport de calibration. Le message utilisateur doit être « Pronostic refusé — données/calibration insuffisantes » suivi du motif compréhensible. Un refus est un résultat valide du système.


## Production factor admission policy

The production engine uses the goals-history model only. Experimental xG blending and external season-stat blending are disabled by default through explicit engine flags; the production cycle does not pass advanced statistics into the live predictor. Shots, shots on target, big chances, corners, fouls, cards, dangerous attacks and goal timing remain outside production probabilities.

No advanced factor is promoted from coverage or a combined model score alone. Each feature family must win a paired, chronological, same-fixture ablation on Brier and Log Loss, with adequate coverage across multiple competitions and no material league regressions, followed by a later untouched chronological holdout. The workflow records promotion eligibility but never switches a production factor on automatically. The current xG candidate has not yet met a verified promotion decision in this change; it remains disabled.


## Addendum — 25 December 2026: per-selection calibration integration

The production candidate branch now builds chronological out-of-sample calibration reports from persisted pre-match model forecasts and later completed results. Reports are competition-scoped and keyed to the exact market selection, not merely to a broad market family. The production cycle passes these reports into the engine and applies the binary temperature to supported non-1X2 selections before readiness filtering.

The readiness gate requires at least 100 prior outcomes for temperature fitting and at least 200 later OOS validation observations, ECE no greater than 0.08, no material degradation in Brier/Log Loss/ECE, a validation timestamp before kickoff, and freshness within 30 days. Therefore the code path is integrated, but a newly versioned model may abstain from most markets until sufficient same-version history has accumulated. This is intentional; old-version forecasts are not reused to inflate evidence.

The branch also adds isolated challenger runs for xG, shots, shots on target, big chances, corners, fouls, cards and dangerous attacks, plus a combined challenger comparison. These runs are research-only. The 11footy source is CC BY-NC 4.0 and must not be used as a production/commercial data feed without a separate licence.

Latest verified CI for the candidate branch: Python checks passed on commit `4cd7198d73d9993610e9a6895c6234392af12d59`; the next run for the data diagnostics commit is in progress. Latest multi-factor backtest is also in progress. This does not establish a successful live production cycle. `main` remains unchanged; no deployment or Telegram publication is claimed.


## Addendum — 25 December 2026: candidate calibration and safe validation

On `feat/multifactor-prediction-v2`, live production code now reconstructs per-selection calibration evidence from stored pre-match forecasts and later finished results. Exact lines are gated separately. The candidate Python checks pass on the current implementation; the isolated factor backtest is still running and no live cycle from this candidate branch has yet been executed.

The production workflow's manual `workflow_dispatch` now has a `dry_run` input that defaults to true. It sets `UB200_DISABLE_PUBLICATION=true`, allowing fixture ingestion, calibration, analysis, settlement and reporting without Telegram or social publication. Set dry_run=false only after a separate production approval. Scheduled and push-triggered production runs retain the normal environment behavior.

Do not merge the candidate branch or claim production deployment until the rolling/holdout backtest is inspected, the dry-run completes with real provider credentials, and provider/channel permissions are confirmed.
