# Audit des sources gratuites — UB200 Football Intelligence

Date de vérification : 25 décembre 2026
Branche de travail : `feat/multifactor-prediction-v2`

## Règle d'architecture

Ne supprimer aucun fournisseur, collecteur, connecteur ou mécanisme existant. Ajouter des sources indépendantes et les faire fonctionner en parallèle. Une panne, un quota ou une réponse invalide d'une source ne doit pas interrompre les autres. Les données restent traçables par source, URL, date de publication, date de collecte, licence/conditions et niveau de confiance.

Ce document est un inventaire d'audit : une source trouvée sur GitHub ou via RSS n'est pas considérée comme opérationnelle dans UB200 tant qu'un adaptateur, des tests de parsing, une mesure de couverture et une validation des conditions d'utilisation n'ont pas été ajoutés.

## Dépôts de données candidats

| Source | Contenu vérifié | Licence / limites | Décision |
|---|---|---|---|
| [openfootball/football.json](https://github.com/openfootball/football.json) | Fixtures et résultats JSON, nombreuses ligues européennes; saisons récentes mises à jour quotidiennement par un workflow du dépôt miroir. Les sources Football.TXT amont ne sont pas toutes mises à jour quotidiennement. | CC0-1.0 déclaré par le dépôt. Couverture et fraîcheur à contrôler compétition par compétition. | **Priorité haute** pour calendrier/résultats; source complémentaire, jamais source unique. |
| [openfootball/world](https://github.com/openfootball/world) | Football.TXT pour plusieurs zones du monde; Afrique mentionnée : Égypte, Maroc, Algérie, Nigeria et autres. | CC0-1.0 déclaré par le dépôt. Couverture africaine partielle; ne pas supposer Bénin ou toutes les ligues CAF couvertes. | **Priorité haute** pour étendre les compétitions africaines disponibles. |
| [lmmaster/openplay](https://github.com/lmmaster/openplay) | Snapshot d'événements de match, tirs, xG par tir, passes, tacles, interceptions, lineups et statistiques; 26 536 matchs annoncés, saisons 2014/15–2025/26, 41,6 M événements. | CC BY 4.0; attribution « openplay (Noah Bair) ». Snapshot historique, pas un flux live; couverture majoritairement grands championnats européens/compétitions internationales. | **Priorité haute** pour backtests et profils avancés historiques là où couverture présente. Ne pas extrapoler aux ligues absentes. |
| [StatsBomb Open Data](https://github.com/hudl/open-data) | JSON de compétitions/saisons sélectionnées, matchs, événements, lineups et données 360 pour certains matchs. | Conditions StatsBomb : usage pour recherche/intérêt football; attribution StatsBomb et logo requis pour publier les analyses. | **Priorité recherche/backtest**, pas un flux universel ni une couverture exhaustive. |
| [oladeeayo/open-matchday](https://github.com/oladeeayo/open-matchday) | CSV quotidien annoncé pour 75 compétitions : résultats, fixtures, mi-temps, tirs, fautes, cartons, corners et minutes des buts; dictionnaire de données disponible. | Disclaimer explicite : usage informatif non commercial; interdit de vendre ou intégrer comme flux commercial; conditions des fournisseurs amont s'appliquent. | **Ne pas brancher en production ni pour un produit commercial** sans autorisation écrite adaptée. Peut servir à l'évaluation documentaire uniquement. |
| [xgabora/Club-Football-Match-Data](https://github.com/xgabora/Club-Football-Match-Data) | CSV historique annoncé : 238 858 matchs, 38 codes de divisions, résultats/statistiques/odds; Elo historique. | Les données match sont reprises de football-data.co.uk et Elo de ClubElo. Les droits/conditions amont doivent être respectés; football-data.co.uk limite explicitement son jeu gratuit au privé/non-commercial et exclut les usages commerciaux/entraînement IA automatisé. | **Ne pas intégrer** avant clarification écrite des droits de redistribution et d'usage. |
| [probberechts/soccerdata](https://github.com/probberechts/soccerdata) | Bibliothèque de collecteurs/scrapers uniformisés pour ClubElo, ESPN, FBref, Sofascore, Understat, WhoScored, etc.; cache local. | C'est un outil, pas une licence générale sur les données. Chaque site conserve ses conditions, limites, règles robots et protections; scrapers susceptibles de casser. | **Candidat technique facultatif**, activer uniquement source par source après audit juridique/robots et test de stabilité. |

## Flux RSS déjà présents dans UB200

Le fichier `src/ub200_intelligence/providers/rss_news.py` contient déjà BBC Football, BBC Premier League, BBC Champions League, Sky Sports Football, Sky Sports Premier League, Guardian Football, The Athletic, ESPN FC, NYT Soccer, The Hindu Football, SoccerNews, L'Équipe Afrique, ainsi que des recherches Google News par blessures, suspensions, compositions, transferts, championnats européens et football africain/CAF.

Le collecteur actuel :
- exécute les flux en parallèle et déduplique par URL;
- conserve titre, lien, date et résumé;
- attache prudemment les articles à une équipe si son nom apparaît;
- ignore silencieusement les erreurs individuelles.

Améliorations nécessaires sans remplacer ce collecteur :
1. registre de santé par flux : dernier succès, HTTP status, nombre d'articles, date du dernier article, latence, erreur;
2. ETag / If-Modified-Since et cache persistant pour limiter les téléchargements;
3. session HTTP isolée par worker ou requête, plutôt qu'une même session partagée entre threads;
4. statut explicite « flux en panne / vide / inchangé / actualisé »; les erreurs ne doivent plus être invisibles;
5. enrichir les flux officiels de ligues, fédérations et clubs seulement après vérification de leur URL RSS et de leur disponibilité réelle;
6. séparer « information rapportée » de « blessure confirmée », « composition officielle » et « retour confirmé »; exiger corroboration avant impact sur les probabilités.

Les URL RSS sont des candidats à surveiller, pas des garanties de disponibilité. Certains serveurs refusent les outils d'exploration automatisés ou exigent un navigateur; une erreur d'accès depuis un outil de vérification ne prouve pas que le flux est définitivement mort.

## Autres sources et limites d'usage

- RSS officiels/éditeurs : utile pour blessures, suspensions, changements d'entraîneur, annonces de clubs, conférences et compositions; faible valeur pour les statistiques chiffrées de match.
- Pages HTML publiques : collecter seulement si les conditions du site et son fichier robots.txt le permettent; respecter les délais, cache et identifiant du collecteur. Aucun contournement de CAPTCHA, connexion, paywall ou anti-bot.
- Fichiers publics CSV/JSON/Parquet et archives Git : préférer les téléchargements versionnés, checksum, date de snapshot et attribution.
- Open data de fédérations/ligues : rechercher par compétition et saison; ne jamais considérer un site comme source globale.
- Cotes : ne pas fabriquer de prix. Les historiques et flux de cotes ont souvent des restrictions spécifiques; conserver les fournisseurs actuels et ajouter des fichiers librement réutilisables seulement après vérification des droits.

## Architecture d'intégration à appliquer

1. **Inventaire/registre** : source_id, type, URL, compétition, champs fournis, fréquence, licence, conditions, dernière collecte, statut.
2. **Collecteurs isolés** : un adaptateur par source; erreurs capturées individuellement; reprise avec backoff; cache HTTP; pas de dépendance API obligatoire pour les nouveaux collecteurs de fichiers publics.
3. **Zone brute** : archiver réponse, checksum, URL, récupéré_le, publié_le, licence et source; conserver l'historique.
4. **Normalisation** : équipes, alias, compétitions, saisons, fuseaux horaires, identifiants de match et unités; dédoublonnage sans fusion hasardeuse.
5. **Qualité/couverture** : champs manquants = NULL, jamais zéro; contrôler fraîcheur, cohérence score/mi-temps, doublons, match équipe/date et couverture par ligue.
6. **Fusion multi-source** : priorité fondée sur provenance, fraîcheur et qualité; garder les conflits et leur provenance au lieu d'écraser silencieusement.
7. **Utilisation réelle** : alimenter profils forme, Elo, xG calculé depuis les tirs/événements quand disponibles, tirs cadrés, corners, fautes, cartons et timing des buts; les variables absentes ne doivent pas être simulées.
8. **Validation** : tests d'adaptateur, backtests chronologiques par ligue et saison, comparaison Brier/log-loss/calibration avec le modèle de base; activer une famille de variables seulement si elle améliore les résultats hors-échantillon.

## État du code UB200 constaté pendant l'audit

- Le collecteur RSS multi-sources existe déjà, mais ne fournit pas les statistiques structurées de match.
- Le cycle de production conserve FootballDataClient comme fournisseur canonique de fixtures/résultats, TheOddsAPIClient pour les cotes, SportmonksClient pour les statistiques et indisponibilités, et API-Football comme enrichisseur complémentaire (PL, PD, SA, BL1, FL1) si `API_FOOTBALL_KEY` est configurée. API-Football ne remplace pas les fixtures canoniques. Les adaptateurs `FootballDataIOClient` et `FootballDataClient` restent disponibles; football-data.io est raccordé au cycle comme source de rapprochement de fixtures, pas comme source de stats avancées. Metricool a été retiré conformément à la décision antérieure du projet et ne doit pas être réintroduit.
- Le modèle de production utilise encore principalement l'historique des buts; les statistiques avancées stockées ne sont pas encore normalisées et injectées dans les probabilités.
- Le PR #1 reste un brouillon sur `feat/multifactor-prediction-v2`; `main` n'est pas modifiée et aucun merge n'est autorisé par cet audit.

## Ordre d'implémentation recommandé

1. Ajouter OpenFootball JSON + OpenFootball World comme collecteurs de fichiers publics et tester les compétitions africaines réellement présentes.
2. Ajouter Openplay comme source historique événementielle CC BY, avec attribution et couverture par match.
3. Ajouter StatsBomb comme source historique complémentaire avec ses obligations d'attribution.
4. Renforcer le collecteur RSS existant (santé/cache/erreurs/corroboration) et étendre progressivement les flux vérifiés.
5. Ajouter un tableau de bord de couverture par compétition/champ/âge de donnée.
6. Connecter les statistiques normalisées au modèle challenger et mesurer leur apport avant toute promotion en production.


## Implémentation réelle — première tranche (25 décembre 2026)

Code ajouté sur la branche de travail, sans suppression de fournisseur existant :

- `src/ub200_intelligence/providers/public_datasets.py` : téléchargements HTTP de fichiers publics JSON/CSV, reprises prudentes, validation, normalisation et conservation des champs manquants.
- `scripts/ingest_public_datasets.py` : commande autonome pour alimenter SQLite; `--all-leagues` permet de parcourir l'index Open-Matchday complet.
- `scripts/production_cycle.py` : collecte publique additive au début du cycle, activée par défaut et isolée par source; les erreurs d'un collecteur sont journalisées sans bloquer l'autre ni les fournisseurs existants.
- `tests/test_public_datasets.py` : tests de parsing, de nullabilité et de persistance.
- Workflow CI : compilation du nouveau script et tests automatiques.

### Isolation volontaire avant rapprochement

Les lignes sont persistées avec des compétitions `openfootball:<code>` et `openmatchday:<folder>`, et des identifiants d'équipe `public-team:<slug>`. Elles ne sont donc pas encore fusionnées dans les historiques de production `PL`, `BL1`, etc. Cette précaution empêche le double comptage de rencontres présentes chez plusieurs fournisseurs. La prochaine étape est le rapprochement fiable par date, équipes, compétition et score, puis l'injection des statistiques dans les profils du modèle challenger.

### Limites connues de cette tranche

- OpenFootball JSON actuel : 7 codes de compétitions de première division configurés (PL, BL1, PD, FL1, SA, DED, PPL); le dépôt `openfootball/world` contient des fichiers Football.TXT africains qui nécessitent un parseur distinct à ajouter.
- Open-Matchday : 15 compétitions prioritaires par défaut; `--all-leagues` ou `UB200_PUBLIC_ALL_LEAGUES=true` active la découverte de l'index complet. La couverture statistique varie selon la compétition; les cellules vides restent nulles.
- Open-Matchday autorise l'usage personnel/non commercial avec attribution, mais rappelle que les conditions des fournisseurs amont restent applicables. La collecte n'utilise que les CSV publiés du dépôt; elle n'appelle pas les API sportives amont.
- La CI valide le code et les parseurs sur des données synthétiques. Elle ne prouve pas à elle seule que chaque fichier distant est disponible à chaque exécution.
- Les données téléchargées ne sont pas encore utilisées dans les probabilités du modèle de production; elles sont stockées dans la couche source isolée en attente du rapprochement et des backtests.

### Validation CI

Sur le commit `99fc6965ab9b7a015d529e92fbf7db98258d72e5`, le workflow GitHub Actions `Python checks` a réussi : compilation des scripts, Ruff et **116 tests passés**. Cela valide les contrats et tests logiciels, pas encore la performance prédictive ni la disponibilité permanente des fournisseurs.


### Extension Afrique ajoutée après la première tranche

Un parseur Football.TXT a été ajouté pour `openfootball/world`, avec un manifeste de fichiers africains directs couvrant notamment le Bénin, l'Algérie, l'Angola, le Botswana, le Cameroun, la RDC, l'Égypte, le Gabon, le Ghana, la Guinée-Bissau, la Côte d'Ivoire, le Kenya, le Malawi, la Mauritanie, Maurice, le Maroc, le Niger, le Nigeria (deux niveaux), le Rwanda, le Sénégal, l'Afrique du Sud, la Tanzanie, la Tunisie, l'Ouganda, la Zambie et le Zimbabwe. Les dates sans année explicite utilisent l'année de saison et détectent le passage d'une année à l'autre. Les lignes sans score restent des rencontres programmées.

Le cycle de production lance désormais ce parseur en complément du JSON OpenFootball et d'Open-Matchday. Les fichiers africains sont téléchargés depuis les URL raw du dépôt, sans API sportive.

Validation CI après cette extension : run GitHub Actions `51779281570` réussi, Ruff OK, **117 tests passés**. Cette validation couvre le parsing simulé et les contrats; la disponibilité réelle de chaque fichier distant reste contrôlée à chaque cycle par les compteurs/erreurs de collecte.


### Accès aux statistiques avancées normalisées

`SQLiteStore.load_advanced_history(competition_id, before=...)` expose désormais les statistiques CSV persistées sous forme de contrats `AdvancedMatch` compatibles avec `advanced_features.py` : xG, tirs, tirs cadrés, grosses occasions, corners, fautes et cartons. Le filtre temporel exclut strictement les matchs à la date/heure de la rencontre cible ou après celle-ci. Les champs absents restent `None`.

Validation CI du commit `88800d0c8b377ed4a5c9a9c0ee832d5ceb42d241` : **118 tests passés**, Ruff et compilation réussis.

Cette couche rend les données accessibles aux profils avancés du challenger. Le rapprochement des identités inter-fournisseurs et l'injection dans les probabilités de production restent des étapes séparées, à valider par backtests avant toute activation.


## Correspondance d'identités entre fournisseurs

Le stockage des équipes conserve les identifiants d'origine de chaque source. Pour exploiter l'historique public avec les identifiants de football-data.org ou Sportmonks, le lecteur avancé applique une passerelle strictement déterministe :

- normalisation Unicode, casse et ponctuation uniquement;
- correspondance autorisée seulement si le nom normalisé identifie exactement un ID demandé et un seul ID alternatif;
- plusieurs alias, homonymes ou collisions : aucune fusion et aucune statistique réattribuée;
- les identifiants de sortie sont ramenés à l'ID de l'équipe du match cible;
- la date de coup d'envoi reste une limite stricte : aucun match à la même date/heure ou dans le futur n'est utilisé;
- les enregistrements statistiques multiples d'un même match ne multiplient pas son poids : un seul fournisseur est retenu selon la date de collecte la plus récente.

Cette passerelle ne modifie pas les identifiants sources dans la base. Elle ne crée pas de lien persistant ni de fusion globale : elle établit une correspondance temporaire pour la lecture d'un historique, et uniquement lorsque l'unicité est démontrée. Les cas ambigus restent exclus jusqu'à une réconciliation explicite.

Tests dédiés : identité unique entre ID fournisseur et ID Open-Matchday, collision à trois IDs, statistiques Sportmonks typées, doublons de fournisseurs et coupure temporelle stricte.


## Consolidation des collecteurs — politique de production (25 décembre 2026)

Un registre et un orchestrateur communs ont été ajoutés dans
`src/ub200_intelligence/providers/public_collection.py`.

### Activés dans le cycle de production
- **OpenFootball JSON — CC0-1.0** : calendriers et résultats, sans clé.
- **OpenFootball World — CC0-1.0** : fichiers Football.TXT, dont les compétitions africaines présentes dans le manifeste.
- Chaque saison et chaque source sont exécutées indépendamment. Une erreur d'un fournisseur ne bloque pas les autres.
- Un manifeste de collecte conserve licence, usage, URL source, saison, nombre de lignes et identifiants reçus dans `provider_payloads`.
- Les compétitions et identifiants restent dans les espaces de noms du fournisseur : aucune fusion ni double comptage silencieux.

### Bloqués par la politique de licence
- **Open-Matchday** : restriction non commerciale explicitée par le dépôt; il n'est plus appelé en production.
- **11footy** : CC BY-NC 4.0; exclu.
- **StatsBomb Open Data** : conditions de recherche/intérêt football et attribution; exclu du pipeline commercial.
- **OpenPlay** : CC BY 4.0 avec attribution, mais les droits de la provenance amont doivent être clarifiés avant une utilisation commerciale; aucun import activé.
- **soccerdata** : licence du code scraper ne donne pas les droits sur les données des sites collectés; activation uniquement après audit propre à chaque site.

Le rapport indique ces sources comme `blocked_by_license_policy`, sans les télécharger. Un accès gratuit ou un dépôt open source ne signifie pas automatiquement que les données peuvent être réutilisées commercialement.

### Historique multi-saisons
La commande dédiée accepte plusieurs saisons :
`python scripts/ingest_public_datasets.py --seasons 2019-20,2020-21,2021-22`.
Le cycle de production utilise `UB200_PUBLIC_SEASONS` (ou la saison courante par défaut). Les données historiques restent isolées; elles ne sont pas injectées dans le modèle ni dans les calibrations tant que le rapprochement des équipes, compétitions et fixtures n'est pas validé chronologiquement. Aucun seuil OOS n'est abaissé.


## Réconciliation des archives historiques — 25 décembre 2026

Le registre OpenFootball est étendu aux compétitions UB200 pour lesquelles un fichier JSON existe :
PL (`en.1.json`), ELC (`en.2.json`), BL1 (`de.1.json`), SA (`it.1.json`),
PD (`es.1.json`), FL1 (`fr.1.json`), DED (`nl.1.json`), PPL (`pt.1.json`) et
BSA (`br.1.json`). L'absence d'un fichier est rapportée comme indisponible, pas comme une saison vide.

Le collecteur rapporte par saison et compétition le nombre de lignes reçues, résultats terminés,
rencontres non notées et fichiers indisponibles. Les manifestes sont mis en cache sept jours dans
`provider_payloads`, puis les lignes sont rechargées depuis SQLite pour la réconciliation.

### Règles de rapprochement
- Seuls les identifiants canoniques `fd:` déjà connus sont candidats.
- Le nom normalisé doit correspondre exactement et de façon unique; aucun fuzzy matching.
- La compétition cible est déterminée par le mapping explicite ci-dessus.
- La date UTC, le domicile et l'extérieur doivent correspondre. Les scores existants doivent être identiques.
- Un match canonique existant sans score peut être complété; un score contradictoire est rejeté.
- Les archives sans équipe connue, les collisions, les fixtures ambigus et les scores divergents sont consignés dans `legacy_archive_records`.
- Les nouveaux matchs utilisent des IDs `archive:openfootball:` stables, mais les IDs sources sont conservés dans l'audit.

Les archives OpenFootball World restent dans leur espace de noms africain; elles ne sont pas réaffectées à PL/ELC/BL1/etc. sans mapping de compétition vérifié.

### Walk-forward
Le backfill regroupe maintenant tous les matchs d'une même date UTC, même si leurs heures diffèrent.
Les résultats d'une journée ne peuvent donc jamais servir à prédire un autre match de cette journée.
Ils ne deviennent disponibles pour l'entraînement qu'après trois heures suivant le dernier coup d'envoi
de cette journée. Les prédictions reconstruites restent étiquetées `walk_forward_reconstruction`,
pas comme des pronostics réellement publiés à l'époque.

La collecte par défaut couvre les saisons 2015-16 à 2026-27; le paramètre
`UB200_PUBLIC_SEASONS` ou `--seasons` permet de réduire ou étendre la fenêtre.
Les seuils de calibration de 100 observations d'entraînement et 200 observations OOS ne changent pas.


## Consolidation opérationnelle des collecteurs (26 décembre 2026)

Le pipeline gratuit réutilisable est maintenant clairement séparé des API optionnelles et des sources dont les conditions ne permettent pas une utilisation commerciale vérifiée.

### Flux RSS/Atom : santé et cache conditionnel
- `RSSNewsCollector.collect_with_report()` retourne les articles et un état par flux : updated, unchanged, empty ou failed.
- Les flux sont récupérés avec des clients HTTP indépendants par worker lorsque le collecteur crée lui-même les sessions; aucune session requests partagée entre threads.
- ETag et Last-Modified sont envoyés lors des actualisations. Une réponse HTTP 304 réutilise les articles précédemment mis en cache.
- Les articles et métadonnées de cache sont conservés dans `provider_payloads`; la santé du dernier passage est enregistrée par flux.
- Le cycle de production affiche les compteurs de santé et les erreurs individuelles. Un flux en panne ne bloque pas les autres.
- Le collecteur `collect()` reste compatible avec les appels existants.
- Les articles restent des signaux rapportés; ils ne deviennent jamais automatiquement des blessures ou suspensions confirmées.

### Sources et politique
- OpenFootball JSON et OpenFootball World : collecteurs actifs, licence CC0 déclarée par les dépôts, collecte indépendante et cache 7 jours.
- football-data.org : fournisseur existant conservé pour fixtures/résultats/classements selon le quota et le forfait du compte; ce n'est pas une dépendance open-data sans clé.
- RSS/Atom : titres, liens et résumés courts pour veille; pas une source de statistiques de match ni une autorisation de republier les articles.
- Open-Matchday : bloqué en production, le dépôt déclare un usage non commercial.
- 11footy : bloqué en production et commercial; CC BY-NC 4.0.
- StatsBomb Open Data : recherche/backtest seulement sous ses conditions d'attribution et d'utilisation.
- Openplay : le fichier LICENSE du dépôt déclare CC BY 4.0 et autorise la réutilisation avec attribution « openplay (Noah Bair) ». Le dépôt précise aussi que les événements proviennent de pages WhoScored/Opta (Stats Perform). Le statut GitHub est `NOASSERTION`; la provenance sous-jacente et les droits des fournisseurs doivent donc être vérifiés avant ingestion dans un produit commercial. Il reste désactivé tant que cette vérification n'est pas documentée.

### Critères d'activation
Aucune source avancée ne peut alimenter les probabilités de production simplement parce qu'elle a été téléchargée. Les identifiants doivent être rapprochés sans fuzzy match, les champs et leur provenance conservés, les doublons/conflits audités, puis les facteurs évalués en walk-forward hors échantillon par compétition. Les champs absents restent NULL.


## Politique de conservation des fournisseurs existants — 26 décembre 2026

Les collecteurs open source s'ajoutent aux fournisseurs déjà présents; ils ne les remplacent pas.

| Fournisseur/adaptateur existant | Rôle conservé | Comportement dans le cycle |
|---|---|---|
| football-data.org | Référence canonique pour fixtures, résultats, équipes et classements | Collecteur principal; catalogue du compte, quota et cache conservés |
| Sportmonks | Enrichissement structuré : statistiques, détails et indisponibilités | Collecte complémentaire si `SPORTMONKS_API_KEY` existe; échec isolé |
| The Odds API | Cotes bookmaker et snapshots de marchés | Collecte complémentaire activable; cache et quota respectés |
| API-Football | Fixtures de rapprochement, cotes et rapports d'indisponibilité | Activé si `API_FOOTBALL_KEY` existe; cache et quotas respectés; ne remplace pas les fixtures canoniques |
| football-data.io | Adaptateur de fixtures du fournisseur | Adaptateur conservé; pas encore branché au cycle automatique |
| RSS/Atom existants | Veille éditoriale et signaux d'actualité | Conservés et renforcés avec état par flux et cache conditionnel |
| OpenFootball JSON / World | Archives publiques de calendriers et résultats | Collecteurs additifs; rapprochement contrôlé |
| Telegram | Canal de publication, pas fournisseur de données | Inchangé, avec garde-fous anti-doublon |

Les clés manquantes ne provoquent jamais l'arrêt des collecteurs gratuits. Les quotas, erreurs et caches d'un fournisseur complémentaire restent isolés. Les cotes ne sont jamais traitées comme résultats, les nouvelles RSS ne deviennent pas des blessures confirmées, et les données divergentes restent auditables.

**Exclusion maintenue :** Metricool ne fait plus partie de l'architecture UB200 selon la décision antérieure; il ne sera pas restauré. Aucun fournisseur non commercial bloqué par licence n'est activé par cette politique.


## Nouvelle source indépendante intégrée — OpenLigaDB

- API publique sans clé : `https://api.openligadb.de/getmatchdata/{leagueShortcut}/{leagueSeason}`.
- Premier périmètre : Bundesliga 1, 2 et 3 (`bl1`, `bl2`, `bl3`); la couverture dépend des saisons et de la communauté.
- Licence des données : ODbL 1.0; attribution obligatoire et partage à l'identique si une base modifiée est redistribuée. Les logos, blasons et marques ne sont pas inclus.
- Conditions d'accès : cache local, quelques appels par jour hors direct, User-Agent identifiable, backoff sur 429/5xx; ne pas interroger toutes les 30 secondes en tâche de fond.
- Implémentation : `src/ub200_intelligence/providers/openligadb.py`; activée par défaut dans le cycle, cache 24 h, erreurs isolées par ligue.
- Les matchs et compétitions sont stockés dans un espace `openligadb:` distinct pour éviter tout double comptage. Les clubs sont rattachés aux identifiants canoniques uniquement par correspondance de nom normalisé unique; les autres restent dans un espace d'identifiants fournisseur.
- Les scores finaux ne sont enregistrés que si le type de résultat final est identifié. Les données OpenLigaDB sont communautaires et non vérifiées éditorialement : elles servent à la corroboration, pas à écraser une donnée canonique ni à alimenter directement les probabilités sans rapprochement et contrôle qualité.
- Attribution à afficher si les données sont publiées : « Data from OpenLigaDB (www.openligadb.de), licensed under ODbL 1.0 ».

Sources officielles : [licence ODbL](https://www.openligadb.de/en/license), [conditions d'utilisation de l'API](https://www.openligadb.de/en/terms-of-use), [documentation de l'endpoint](https://skmtc.dev/openligadb/apis/openligadb-api/docs/getmatchdata/%3AleagueShortcut/%3AleagueSeason/get).


## Normalisation et identifiants canoniques des clubs — 26 décembre 2026

La couche d'identité commune a été renforcée dans `identity.py` et `SQLiteStore`.

- Les noms sont normalisés de façon déterministe : Unicode/accents, casse, ponctuation, espaces et suffixes structurels en bord de nom.
- Les variantes courantes sont traitées par une table d'alias explicite et révisable (par exemple Manchester Utd/Man United, PSG/Paris SG, Bayern Munich/Bayern München, Atlético de Madrid).
- Aucun rapprochement flou, sous-chaîne, distance de Levenshtein ou déduction par ville n'est autorisé.
- La résolution fournisseur ne compare le nom externe qu'à l'index des équipes canoniques. Une correspondance n'est retournée que si un seul identifiant canonique correspond.
- Un alias déjà enregistré est revalidé contre le nom canonique à chaque résolution. Si le nom change ou ne correspond plus, la résolution échoue fermée.
- L'écriture d'un alias persistant vérifie le club canonique, l'équivalence du nom normalisé, l'absence de remappage d'un ID externe et l'absence de collision de nom dans le même fournisseur.
- Les IDs externes restent intacts et namespacés; seul le lien explicite `provider + external_team_id -> canonical_team_id` permet de les relier.
- Les noms identiques dans des espaces fournisseurs distincts ne sont pas des collisions locales; les doublons dans un même espace fournisseur sont audités et exclus de la résolution automatique.

Les alias historiques déjà enregistrés ne sont pas migrés ni fusionnés automatiquement par cette modification. Ils doivent être contrôlés au prochain passage de réconciliation; les conflits restent isolés.


### Barrière entre identifiants canoniques et IDs fournisseurs

Les index de rapprochement utilisés par API-Football, Sportmonks et OpenLigaDB ne prennent désormais en compte que les IDs canoniques `fd:`. Les IDs `openligadb:`, `openligadb-team:`, `apifootball:`, `sportmonks:`, `public-team:` et `archive:` ne peuvent donc jamais devenir la cible canonique par accident, même si leur nom est identique. Ils restent des identifiants sources jusqu'à validation explicite d'un lien vers un club `fd:`.


## Provenance des données et qualification des blessures — 26 décembre 2026

UB200 conserve désormais un journal append-only `source_observations` : chaque observation contient le type et l'identifiant de l'information, le nom de la source, son URL de référence lorsqu'elle est connue, la date de publication lorsqu'elle existe, l'heure de collecte UTC, le statut de l'information, une empreinte SHA-256 du contenu et des métadonnées. Les observations successives d'une même information restent consultables même lorsque la ligne opérationnelle courante est actualisée.

La journalisation est raccordée aux informations de match, aux payloads fournisseurs, aux classements, aux articles, aux éléments d'indisponibilité, aux cotes, aux statistiques avancées et aux snapshots statistiques d'équipe. Pour les matches existants, le fournisseur est identifié à partir de l'espace de l'ID (par exemple `fd:`, `openligadb:`, `apifootball:`); l'heure enregistrée est l'heure locale d'ingestion si le collecteur ne transmet pas son horodatage HTTP exact. Elle ne doit donc pas être confondue avec l'heure de publication du fournisseur.

### Blessure confirmée ou information rapportée

- Les articles RSS, Google News, API-Football et Sportmonks sont classés `reported`, pas `confirmed`.
- Une fiche d'indisponibilité structurée ou une forte valeur de confiance fournisseur ne constitue pas à elle seule une confirmation officielle.
- Une blessure ne peut être enregistrée comme `confirmed` que si les métadonnées indiquent explicitement `official_source_verified=true` et fournissent une `confirmation_basis` non vide.
- Les blessures confirmées et rapportées restent des statuts distincts dans les consultations de risque; les rumeurs, informations contestées et retraits ne sont pas promus.
- Les dates de publication inconnues restent nulles; elles ne sont jamais remplacées par l'heure de collecte.

Cette barrière est volontairement conservatrice : les sources tierces peuvent signaler une indisponibilité sans confirmer le diagnostic médical. Les confirmations officielles devront provenir d'un flux officiel vérifié ou d'une validation éditoriale traçable.
