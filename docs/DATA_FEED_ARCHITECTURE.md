# UB200 — architecture d'alimentation des données

## Objectif

Aucune source unique ne couvre de manière fiable toutes les compétitions et tous les champs. UB200 utilise donc une alimentation multi-fournisseurs, avec persistance, provenance, horodatage, quotas et abstention.

## Sources et rôles

| Source | Rôle | Données | Limites et traitement |
|---|---|---|---|
| football-data.org | Source principale de calendrier/résultats/classements | Matchs, scores, tables selon le plan | Couverture liée au compte ; contrôle compétition par compétition |
| FootballData.io | Source complémentaire de fixtures | Matchs du jour et à venir | API key et limites propres au plan ; rapprochement nécessaire |
| Sportmonks | Enrichissement contextuel | Fixtures, statistiques de match, joueurs indisponibles selon couverture | La couverture gratuite peut être restreinte ; données d'absence conservées comme signalées, pas comme vérité absolue |
| The Odds API | Prix de marché | Cotes par sport, bookmaker, marché et région | Quota consommé ; snapshots horodatés et marchés activés explicitement |
| OpenFootball JSON / World | Archive indépendante sans clé | Fixtures et résultats historiques pour les compétitions disponibles | CC0 ; données séparées puis rapprochement contrôlé ; pas de statistiques détaillées garanties |
| OpenLigaDB | Source indépendante complémentaire | Calendriers et résultats de compétitions couvertes | ODbL avec attribution et partage à l'identique ; source complémentaire, actuellement surtout utile aux ligues allemandes |
| RSS | Actualités et contexte rapporté | Informations d'équipe et nouvelles | Un article ou flux ne devient pas automatiquement une blessure confirmée |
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

## Fréquences

- Cycle principal : toutes les six heures, avec collecte et actualisation des cotes contrôlées par quotas.
- Rafraîchissement des archives CC0 : chaque lundi et à la demande, via le workflow UB200 public football archive refresh.
- Les données de match déjà persistées restent disponibles lors d'une panne temporaire de fournisseur ; elles ne sont pas considérées fraîches par défaut.

## Données non garanties

Aucune source gratuite n'offre systématiquement, pour toutes les ligues, toutes les saisons :
- xG, tirs, tirs cadrés, corners, cartons et fautes ;
- compositions officielles, blessures, suspensions et minutes de retour ;
- statistiques individuelles et événements détaillés ;
- cotes historiques complètes pour calculer un ROI passé.

Ces champs doivent porter un état explicite : disponible, absent, périmé, contradictoire ou non couvert. Les champs absents ne sont jamais remplis par une estimation présentée comme un fait.

## Politique de licence

Seules les sources explicitement autorisées à l'usage prévu sont activées dans la collecte de production. OpenFootball est CC0. OpenLigaDB est ODbL et nécessite attribution/partage à l'identique. Open-Matchday, OpenPlay, StatsBomb Open Data et 11footy sont bloqués du pipeline commercial tant que les droits correspondants ne sont pas confirmés.

## Validation opérationnelle

Le workflow hebdomadaire utilise la base PostgreSQL persistante UB200_DATABASE_URL, applique les migrations, collecte les archives et vérifie la santé de la base. Le succès d'un workflow prouve que la collecte a fonctionné à cet instant, pas que chaque fournisseur couvre chaque match. Les rapports par source et compétition doivent être consultés avant d'autoriser les marchés concernés.
