# UB200 — architecture d'alimentation des données

## Objectif

Aucune source unique ne couvre de manière fiable toutes les compétitions et tous les champs. UB200 utilise une alimentation multi-fournisseurs, avec persistance, provenance, horodatage, quotas et abstention.

## Sources et rôles

| Source | Rôle | Données | Limites et traitement |
|---|---|---|---|
| football-data.org | Source principale de calendrier/résultats/classements | Matchs, scores, tables selon le plan | Couverture liée au compte ; contrôle compétition par compétition |
| FootballData.io | Source complémentaire de fixtures | Matchs du jour et à venir | API key et limites propres au plan ; rapprochement nécessaire |
| Sportmonks | Enrichissement contextuel | Fixtures, statistiques de match, joueurs indisponibles selon couverture | La couverture gratuite peut être restreinte ; données d'absence conservées comme signalées, pas comme vérité absolue |
| The Odds API | Prix de marché | Cotes par sport, bookmaker, marché et région | Quota consommé ; snapshots horodatés et marchés activés explicitement |
| OpenFootball JSON / World | Archive indépendante sans clé | Fixtures et résultats historiques pour les compétitions disponibles | CC0 ; données séparées puis rapprochement contrôlé ; pas de statistiques détaillées garanties |
| OpenLigaDB | Source indépendante complémentaire | Calendriers et résultats de compétitions couvertes | ODbL avec attribution et partage à l'identique ; source complémentaire, actuellement surtout utile aux ligues allemandes |
| RSS/Atom (BBC, Sky, Guardian, ESPN, NYT, Google News, médias Afrique et ligues) | Actualités et contexte rapporté | Blessures rapportées, suspensions, compositions annoncées, transferts et nouvelles | Un article ne confirme jamais à lui seul une absence ou une composition |
| Open-Matchday | Recherche historique et contrôle croisé non commercial | Fixtures, scores, statistiques, xG et cotes annoncés par le dépôt | Importateur présent ; disponibilité réelle et intégrité de chaque fichier doivent être vérifiées dans le rapport d'exécution avant usage |
| OpenPlay | Recherche événementielle historique | Événements, tirs, xG, passes, tacles, lineups et statistiques joueurs/équipes | Snapshot annoncé 2014/15–2025/26, CC-BY 4.0 ; les assets Parquet n'ont pas été récupérés/vérifiés par UB200. Ne pas compter cette source comme intégrée tant que téléchargement et SHA-256 ne sont pas validés |
| StatsBomb Open Data | Recherche événementielle historique | Événements, tirs/xG calculé à partir des événements, cartons, corners et compositions disponibles | Importeur et workflow manuel présents ; couverture partielle par compétition/saison ; attribution et conditions StatsBomb respectées ; données isolées |
| 11footy | Recherche historique avancée non commerciale | Matchs, xG, événements, lineups, statistiques équipes/joueurs | CC BY-NC 4.0 ; import/backtest isolé, attribution 11footy, jamais de redistribution commerciale |
| Gemini | Assistance de texte/extraction | Résumés et mise en forme | N'est pas une source de faits sportifs et ne fournit jamais directement les probabilités |

## Pipeline

1. Collecter chaque source indépendamment.
2. Conserver la réponse brute, l'identifiant fournisseur, l'URL de provenance et l'heure de récupération.
3. Normaliser les équipes, compétitions, fuseaux horaires et statuts.
4. Rapprocher les rencontres uniquement si équipes, compétition et coup d'envoi concordent ; mettre les ambiguïtés en quarantaine.
5. Dédupliquer sans écraser l'historique des snapshots.
6. Calculer la fraîcheur et la couverture par compétition et par champ.
7. Autoriser le moteur uniquement si les prérequis de données et de calibration du marché sont satisfaits.
8. Comparer les probabilités aux résultats terminés et recalibrer seulement sur des données chronologiques hors échantillon.

## Espaces d'utilisation

- Production opérationnelle : sources API configurées et archives CC0/ODbL avec leurs conditions. Une source de recherche ne devient pas un facteur de prédiction sans validation chronologique hors échantillon.
- Recherche non commerciale : Open-Matchday, StatsBomb et 11footy dans des imports/snapshots isolés, avec licence et provenance conservées. OpenPlay reste en attente de récupération et vérification des fichiers. Ces données historiques ne sont pas automatiquement injectées dans les prédictions courantes.
- Actualités : RSS/Atom collectés séparément ; classification en signaux rapportés uniquement. Une confirmation d'absence exige une source officielle ou plusieurs preuves indépendantes concordantes.

## Fréquences

- Cycle principal : toutes les six heures, avec collecte et actualisation des cotes contrôlées par quotas.
- Rafraîchissement des archives CC0 : chaque lundi et à la demande, via le workflow UB200 public football archive refresh.
- Open-Matchday : workflow planifié et déclenchable manuellement ; l'exécution réussie doit être vérifiée dans GitHub Actions.
- StatsBomb : workflow manuel uniquement ; nécessite le secret PostgreSQL GitHub Actions et une confirmation explicite des conditions de recherche.
- Les données de match déjà persistées restent disponibles lors d'une panne temporaire de fournisseur ; elles ne sont pas considérées fraîches par défaut.

## Données non garanties

Aucune source gratuite n'offre systématiquement, pour toutes les ligues, toutes les saisons :
- xG, tirs, tirs cadrés, corners, cartons et fautes ;
- compositions officielles, blessures, suspensions et minutes de retour ;
- statistiques individuelles et événements détaillés ;
- cotes historiques complètes pour calculer un ROI passé.

Ces champs doivent porter un état explicite : disponible, absent, périmé, contradictoire ou non couvert. Les champs absents ne sont jamais remplis par une estimation présentée comme un fait.

## Politique de licence

Les sources CC0/ODbL et API sont utilisées dans le périmètre de leurs conditions. Les sources à usage non commercial (Open-Matchday, 11footy et jeux de recherche StatsBomb) restent dans l'espace de recherche non commerciale, avec attribution et séparation des usages. Pour OpenPlay, le dépôt annonce CC-BY 4.0 et demande l'attribution « openplay (Noah Bair) » ; l'origine des événements est décrite comme des pages publiques WhoScored alimentées par Opta/Stats Perform. UB200 ne doit pas traiter l'accès public ou la licence annoncée comme preuve d'une autorisation indépendante de tous droits sous-jacents. Aucune source n'est réputée live si elle ne l'est pas.

## Validation opérationnelle

Un workflow défini n'est pas la preuve qu'il a déjà importé des données en production. Les rapports d'exécution doivent confirmer le nombre de matchs découverts, téléchargés, persistés, les erreurs et la santé de PostgreSQL. Le succès des tests CI valide le code sur des jeux de test ; il ne prouve pas que la base Neon de production a reçu les données. Les rapports par source et compétition doivent être consultés avant d'autoriser les marchés concernés.
