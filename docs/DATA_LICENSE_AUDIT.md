# UB200 — audit des licences des données

Dernière vérification documentaire : 28 décembre 2026. Cet inventaire décrit les conditions publiées par les fournisseurs ; il ne remplace pas un avis juridique ni une autorisation contractuelle.

## Décisions d'utilisation

| Source | Licence / conditions publiées | Utilisation UB200 |
|---|---|---|
| openfootball/football.json | CC0-1.0 / domaine public déclaré par le dépôt | Autorisée, y compris commerciale. Conserver la provenance et la date de récupération. |
| openfootball/world | CC0-1.0 selon la politique source du projet | Autorisée sous réserve de conserver la provenance du dépôt et de vérifier les fichiers réellement importés. |
| OpenLigaDB | ODbL-1.0 pour les données ; conditions API distinctes | Utilisation commerciale possible avec attribution. Si une base dérivée est redistribuée, appliquer le partage à l'identique ODbL. Les logos/icônes référencés ne sont pas couverts par cette licence. |
| football-data.org | Accès API régi par ses politiques et son plan (limites de requêtes) | Ne pas assimiler l'accès gratuit à une licence générale de redistribution. Respecter les quotas et conditions du compte ; obtenir une confirmation des droits avant redistribution commerciale des données brutes. |
| open-matchday | Conditions explicites : usage informatif, recherche, éducation, journalisme et non commercial ; conditions des sources amont applicables | Activable pour recherche non commerciale isolée, avec attribution, snapshots et audit des sources amont. Ne pas redistribuer les données brutes comme flux. |
| OpenPlay (lmmaster/openplay) | Dépôt : CC BY 4.0 ; attribution « openplay (Noah Bair) ». Le dépôt indique que les événements proviennent de pages publiques WhoScored affichant un flux Opta/Stats Perform et précise ne pas être affilié ni approuvé par eux. | Attribution obligatoire selon la licence annoncée. En raison de la provenance sous-jacente et des conditions des sources, garder les fichiers hors de la production et ne pas redistribuer les données avant vérification des droits applicables. Les assets Parquet n'ont pas été récupérés ni validés par UB200 ; source non intégrée à ce jour. |
| 11footy-dataset | CC BY-NC-4.0 | Activable pour UB200 non commercial, avec attribution « 11footy », mention des modifications et interdiction de commercialisation/redistribution commerciale. |
| StatsBomb Open Data | Conditions de données StatsBomb et attribution requise ; vérifier chaque compétition et les restrictions de réutilisation | Importateur de recherche présent ; utilisation isolée et manuelle, sous réserve des conditions officielles et de l'attribution ; pas de redistribution des données brutes. |
| Archive historique importée (`pronos.db`, exportée en CSV) | Le manifeste du dépôt ne nomme pas le titulaire des droits ni une licence vérifiable | Droits non établis. Usage interne de validation uniquement jusqu'à documentation de l'origine et des droits ; ne pas redistribuer ni l'utiliser dans une offre commerciale avant clarification. |

## Mode UB200 non commercial

Le propriétaire déclare que le projet UB200 est destiné à un usage non commercial. Les sources non commerciales (11footy, Open-Matchday et les jeux de recherche StatsBomb) peuvent donc être exploitées dans un espace de recherche/backtest séparé, sans les présenter comme des flux opérationnels ni les redistribuer. Cette déclaration ne neutralise pas les conditions des fournisseurs amont, les obligations d'attribution, les restrictions de redistribution ou les conditions d'accès. Toute source dont les droits restent ambigus est conservée en quarantaine expérimentale jusqu'à vérification.

## Contrôles à maintenir

- Stocker pour chaque observation : source, URL, horodatage de publication si disponible, horodatage de récupération, empreinte et état de vérification.
- Ne pas fusionner des compétitions de fournisseurs différents sans réconciliation d'identité et contrôle des doublons.
- Ne pas utiliser les logos, blasons ou images de clubs simplement parce qu'une API fournit une URL.
- Les données ouvertes ne garantissent ni exactitude, ni exhaustivité, ni fraîcheur.
- Un dépôt sans fichier LICENSE ne concède pas automatiquement de droits de réutilisation sur son code.
- Pour toute archive événementielle, vérifier le fichier de licence, les éventuelles conditions des sources sous-jacentes, le checksum publié et l'intégrité du fichier téléchargé avant ingestion.

## Références officielles consultées

- openfootball/football.json : https://github.com/openfootball/football.json (CC0-1.0).
- OpenLigaDB — licence des données : https://www.openligadb.de/en/license (ODbL-1.0).
- OpenLigaDB — conditions API : https://www.openligadb.de/en/terms-of-use.
- football-data.org — politiques API : https://docs.football-data.org/general/v4/policies.html.
- OpenPlay — dépôt, dictionnaire, licence et liens de release : https://github.com/lmmaster/openplay.
- 11footy — licence : https://github.com/fm-devlab/11footy-dataset/blob/main/LICENSE.
- StatsBomb Open Data : https://github.com/statsbomb/open-data.

## État du dépôt UB200

Le dépôt UB200 est public et ne déclare actuellement aucune licence à sa racine. Le code source du projet ne doit donc pas être présenté comme librement réutilisable par des tiers. Le propriétaire doit choisir et ajouter une licence de code explicite avant toute distribution externe.
