# UB200 Nation — état de production vérifié

## Configuration non secrète

Le canal et l'affiliation sont configurés dans `config/ub200.json` :
- Canal : `@UB200Nation` / `-1001821052725`
- Fuseau : `Africa/Porto-Novo`
- Lien affilié : lien 1xBet fourni par le propriétaire.

Les clés ne doivent jamais apparaître dans le dépôt, les journaux, les artefacts ou les sorties Actions.

## Secrets GitHub utilisés

- `FOOTBALL_DATA_API_KEY` — football-data.org.
- `FOOTBALLDATA_IO_API` — FootballData.io.
- `SPORTMONKS_API_KEY` — Sportmonks.
- `THE_ODDS_API_KEY` — The Odds API.
- `GEMINI_API_KEY` — Gemini 3.5 Flash-Lite par défaut.
- `OPENAI_API_KEY` — secours payant uniquement.
- `BOT_TOKEN` — Bot API Telegram.
- `TELEGRAM_API_ID` et `TELEGRAM_API_HASH` — MTProto uniquement ; pas nécessaires à la publication Bot API.

GitHub ne permet pas de relire les valeurs des secrets via cette intégration.

## Vérifications réelles du 24 novembre 2026

Les workflows GitHub Actions ont exécuté des requêtes réelles avec les secrets du dépôt :
- football-data.org : authentification PL réussie.
- FootballData.io : fixtures du jour réussies.
- Sportmonks v3 : fixtures réussies sur la couverture réellement autorisée par le compte.
- The Odds API : catalogue des sports accessible sans consommer de quota.
- Gemini 3.5 Flash-Lite : génération de texte réussie.
- Telegram : `getMe` retourne HTTP 401 Unauthorized. Le secret `BOT_TOKEN` est transmis mais sa valeur est rejetée par Telegram ; le propriétaire doit le remplacer par un token valide obtenu auprès de BotFather.
- OpenAI : volontairement non appelé pendant les tests, afin d'éviter toute dépense. Son fallback n'est donc pas certifié par un appel réel.

Important : l'offre gratuite de The Odds API ne doit pas être considérée comme une source de cotes football. Le catalogue est consultable sans quota, mais les marchés disponibles dépendent du forfait. Sportmonks gratuit couvre uniquement les compétitions incluses dans le compte ; les données sont refusées hors couverture.

## Cycle automatique de collecte

Le workflow `UB200 scheduled football intelligence cycle` est installé :
- exécution à chaque push pertinent, manuellement ou toutes les six heures ;
- collecte réelle de PL, PD, SA, BL1 et FL1 via football-data.org ;
- collecte RSS et association prudente des titres aux équipes ;
- stockage SQLite persistant entre exécutions via cache GitHub ;
- export d'un instantané de base en artefact GitHub (90 jours) ;
- analyse statistique de toutes les rencontres à venir présentes dans la fenêtre collectée (jusqu'à 100 par compétition et par cycle), lorsque l'historique minimum est disponible ;
- règlement idempotent des sélections dès que le score final officiel est disponible ;
- bilan de réussite par marché ; ROI calculé uniquement sur les sélections disposant d'une cote bookmaker réellement capturée avant le match ;
- aucune publication Telegram automatique.

Première exécution réelle réussie le 24 novembre 2026 :
- 1 826 matchs enregistrés sur cinq compétitions ;
- 157 articles RSS collectés ;
- 5 analyses statistiques prêtes ;
- 0 message envoyé au canal ;
- base SQLite exportée en artefact.

Ces probabilités sont des sorties du modèle courant, pas une preuve de rentabilité. Elles ne doivent pas être présentées comme des garanties ou des conseils financiers. La calibration et le backtest chronologique sur l'historique consolidé restent des critères de validation avant diffusion publique.

## Conditions de mise en publication

La publication reste désactivée dans `config/ub200.json`. Le workflow de vérification attend un secret GitHub nommé `BOT_TOKEN` (injecté dans le processus sous `TELEGRAM_BOT_TOKEN`). Ne pas activer la publication tant que :
1. `BOT_TOKEN` n'est pas valide et que le bot n'est pas administrateur du canal avec le droit de publier ;
2. la base historique locale de Pronos Engine/LassiProno n'a pas été migrée et contrôlée ;
3. les performances hors échantillon et la calibration du modèle n'ont pas été évaluées ;
4. les cotes bookmaker ne sont pas réellement disponibles et horodatées si une communication de valeur/ROI est envisagée ;
5. l'anti-doublon, les limites quotidiennes, la reprise après incident et les mentions de jeu responsable n'ont pas été testés.

La réussite de la CI ne signifie pas que Telegram fonctionne. L'ingestion football fonctionne ; la publication reste bloquée par le token Telegram invalide et les critères de validation du modèle.

## Vérification du nouveau token Telegram

Le propriétaire indique avoir remplacé le secret GitHub Actions `BOT_TOKEN`. Cette nouvelle valeur n'est pas lisible par l'intégration GitHub ; elle doit être vérifiée par le prochain workflow `UB200 production verification` via `getMe`, puis par `getChat` et `getChatMember`. Tant que ce workflow n'a pas confirmé le bot et ses droits d'administration, la publication reste désactivée.

## Import de l'historique local

La base historique LassiProno/Pronos Engine doit être transmise comme fichier SQLite à part, jamais commitée dans Git. Sur Android/Termux, retrouver d'abord le fichier avec `find ~ -type f -name 'pronos.db' -o -name 'football.db'`. Pour l'envoyer dans ChatGPT, sélectionner le fichier depuis le bouton + de la conversation. Si la taille empêche l'envoi, créer une copie compressée avec `gzip -k /chemin/vers/pronos.db` et joindre le fichier `.gz`. Conserver l'original intact. Après réception, contrôler l'intégrité SQLite et le schéma avant toute migration.


## Règlement et métriques des sélections

Le module `ub200_intelligence.settlement` compare les sélections enregistrées aux scores finaux issus de la collecte officielle. Le règlement est idempotent : une sélection déjà réglée n'est pas comptée une seconde fois. Les marchés actuellement pris en charge sont 1X2, double chance, BTTS, totaux de buts, buts par équipe et combinaisons codées dans le moteur. Un marché inconnu reste non réglé au lieu d'être interprété arbitrairement.

Le taux de réussite peut inclure les sélections « modèle seul » sans cote. Le profit et le ROI sont strictement calculés sur les seules sélections dont `offered_odds` contient une cote bookmaker décimale réelle capturée avant le coup d'envoi. Si aucune cote n'est présente, le ROI est non calculable ; les cotes justes théoriques du modèle ne sont jamais utilisées comme prix de pari.

## Limites persistantes connues

- Le cache GitHub Actions est une persistance glissante, pas une sauvegarde durable garantie ; les artefacts expirent après 90 jours.
- L'intégration réelle des cotes bookmaker n'est pas activée dans le cycle de production. Le catalogue The Odds API ne prouve pas que les marchés football sont disponibles dans le forfait du compte.
- Les statistiques avancées (corners, cartons, tirs, xG fournisseur) ne sont pas créées artificiellement ; elles restent absentes tant qu'un fournisseur autorisé ne les retourne pas.
- L'ancien archive SQLite de 7 008 matchs n'est pas présente dans la base de production observée (compteur `legacy_archive_records=0`). Elle doit être importée à partir du fichier original avant de revendiquer la conservation de cet historique.
- Le Bot API Telegram n'est pas opérationnel tant que le secret GitHub `BOT_TOKEN` n'a pas passé `getMe` et les contrôles de droits du canal.


## Activation contrôlée des cotes bookmaker

L'adaptateur The Odds API est intégré mais désactivé par défaut. Pour l'activer, le propriétaire doit créer une variable de dépôt GitHub Actions `UB200_ENABLE_ODDS_COLLECTION=true` (Settings → Secrets and variables → Actions → Variables). La clé reste dans le secret `THE_ODDS_API_KEY`. Aucune requête de cotes n'est effectuée tant que cette variable n'est pas explicitement activée.

L'intégration interroge les marchés vedettes `h2h` et `totals` sur la région `eu`. Elle ne demande pas `btts` sur l'endpoint global : les marchés supplémentaires doivent être interrogés via l'endpoint événement dédié et leur couverture dépend des bookmakers. La documentation fournisseur indique un coût d'une unité par marché et par région. Avec deux marchés, une région et cinq compétitions, le coût théorique maximal est donc de 10 unités par cycle si chaque réponse contient ces deux marchés ; à quatre cycles par jour, jusqu'à 40 unités/jour. Les réponses sans événement/cote peuvent avoir un coût nul. Vérifier le quota et le forfait avant activation.

Quand de vraies cotes sont capturées, le moteur compare les probabilités du modèle à la meilleure cote reçue et ne retient que les candidats dépassant les seuils configurés (probabilité minimale 55 %, EV minimale 3 %). Si des cotes existent pour le match mais qu'aucune sélection ne franchit ces seuils, le moteur s'abstient pour ce match au lieu de proposer une sélection sans valeur. Sans cote disponible, les éventuelles sélections restent clairement étiquetées « modèle seul » et ne contribuent jamais au ROI.


## Protection contre les données périmées

Si une seule des cinq collectes de championnat échoue ou atteint une limite API, le cycle conserve la base et son artefact, mais suspend le règlement, les nouvelles analyses et la génération de sélections pour ce cycle. Cela évite de traiter un calendrier ou un résultat en cache comme une information fraîche. Le cycle suivant réessaie automatiquement selon le calendrier GitHub Actions.


## Sources d'actualité et données structurées (API-Football + RSS)

Le secret GitHub `API_FOOTBALL_KEY` est désormais injecté dans les deux workflows. Il correspond à l'API-Football v3 d'API-Sports (en-tête `x-apisports-key`, hôte `v3.football.api-sports.io`). Le contrôle de production interroge `/status` sans afficher la clé. Le compte et le quota sont validés séparément de football-data.org.

Pour les cinq compétitions suivies (PL, PD, SA, BL1, FL1), l'enrichissement API-Football récupère :
- les identifiants et calendriers de fixtures pour faire le rapprochement des matchs ;
- les indisponibilités joueurs/blessures/suspensions, filtrées sur les fixtures à venir ;
- les classements officiels fournis par l'API ;
- les statistiques saisonnières des équipes (buts marqués/encaissés, corners, cartons et autres champs disponibles).

Les moyennes de buts domicile/extérieur de l'API sont réellement injectées comme prior secondaire, pondéré à 25 %, dans le calcul des buts attendus du moteur. L'historique de matchs terminé reste la base principale. Les autres statistiques d'équipe sont conservées avec leur source et leur date pour l'analyse et les extensions de marchés ; elles ne sont pas converties en probabilités de corners/cartons tant qu'un modèle calibré n'a pas été validé.

Le cache structuré a une durée de fraîcheur maximale de 20 heures et évite les appels répétés lors des cycles de six heures. Les statistiques d'équipe sont demandées pour les équipes des quatre premières rencontres à venir de chaque compétition (huit équipes maximum par championnat et par journée), afin de garder le quota maîtrisé. Les données sont horodatées à la date réelle de récupération, jamais à la date d'une simple réutilisation du cache.

Le collecteur RSS récupère maintenant BBC Sport, Sky Sports, The Guardian, ESPN FC, The Athletic et une recherche Google News ciblée football/blessures. Il archive les titres, résumés, liens, dates de publication et provenance dans `news_articles`, puis associe les articles aux équipes quand le nom de l'équipe est explicite. Le RSS est une source de veille éditoriale et de corroboration : une rumeur ou un titre RSS reste `reported`, jamais une blessure confirmée. Les blessures et statistiques structurées proviennent de l'API-Football, pas d'une extraction approximative de titres.

## Telegram et solution Metricool

Le contrôle Telegram teste désormais séparément le nouveau secret `TELEGRAM_BOT_TOKEN` puis l'ancien `BOT_TOKEN` si celui-ci existe. Aucun token n'est affiché. Un test `getMe` réussi ne suffit pas : le contrôle vérifie également le canal configuré et le droit administrateur `can_post_messages`.

Metricool est connecté au compte, mais la marque retournée par la connexion actuelle est `Sport-time` avec Facebook, Instagram et TikTok. Le réseau Telegram n'est pas pris en charge par le scheduler Metricool. Metricool peut donc servir de canal de diffusion social secondaire, pas de remplacement technique direct du canal Telegram UB200. Pour une automatisation Metricool depuis GitHub Actions, il faut le jeton API Metricool, le userId et le blogId dans les secrets/variables du dépôt ; la connexion Metricool de ChatGPT n'est pas automatiquement transmise au runner GitHub.
