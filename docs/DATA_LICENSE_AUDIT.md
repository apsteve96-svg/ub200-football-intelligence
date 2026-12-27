# UB200 — audit des licences des données

Dernière vérification documentaire : 27 décembre 2026. Cet inventaire décrit les conditions publiées par les fournisseurs ; il ne remplace pas un avis juridique ni une autorisation contractuelle.

## Décisions d'utilisation

| Source | Licence / conditions publiées | Utilisation UB200 |
|---|---|---|
| openfootball/football.json | CC0-1.0 / domaine public déclaré par le dépôt | Autorisée, y compris commerciale. Conserver la provenance et la date de récupération. |
| openfootball/world | CC0-1.0 selon la politique source du projet | Autorisée sous réserve de conserver la provenance du dépôt et de vérifier les fichiers réellement importés. |
| OpenLigaDB | ODbL-1.0 pour les données ; conditions API distinctes | Utilisation commerciale possible avec attribution. Si une base dérivée est redistribuée, appliquer le partage à l'identique ODbL. Les logos/icônes référencés ne sont pas couverts par cette licence. |
| football-data.org | Accès API régi par ses politiques et son plan (limites de requêtes) | Ne pas assimiler l'accès gratuit à une licence générale de redistribution. Respecter les quotas et conditions du compte ; obtenir une confirmation des droits avant redistribution commerciale des données brutes. |
| open-matchday | Avertissement / conditions du dépôt, pas de licence commerciale claire établie | Désactivé en production ; ne pas réactiver sans permission écrite du titulaire des droits. |
| 11footy-dataset | CC BY-NC-4.0 | Non commercial uniquement ; exclu de toute offre commerciale ou monétisée. |
| StatsBomb Open Data | Conditions StatsBomb orientées recherche et intérêt footballistique ; attribution demandée pour les analyses publiées | Recherche seulement sous les conditions du fournisseur ; exclu de la production commerciale sans accord écrit. |
| Archive historique importée (`pronos.db`, exportée en CSV) | Le manifeste du dépôt ne nomme pas le titulaire des droits ni une licence vérifiable | Droits non établis. Usage interne de validation uniquement jusqu'à documentation de l'origine et des droits ; ne pas redistribuer ni l'utiliser dans une offre commerciale avant clarification. |

## Contrôles à maintenir

- Stocker pour chaque observation : source, URL, horodatage de publication si disponible, horodatage de récupération, empreinte et état de vérification.
- Ne pas fusionner des compétitions de fournisseurs différents sans réconciliation d'identité et contrôle des doublons.
- Ne pas utiliser les logos, blasons ou images de clubs simplement parce qu'une API fournit une URL.
- Les données ouvertes ne garantissent ni exactitude, ni exhaustivité, ni fraîcheur.
- Un dépôt sans fichier LICENSE ne concède pas automatiquement de droits de réutilisation sur son code.

## Références officielles consultées

- openfootball/football.json : https://github.com/openfootball/football.json (CC0-1.0).
- OpenLigaDB — licence des données : https://www.openligadb.de/en/license (ODbL-1.0).
- OpenLigaDB — conditions API : https://www.openligadb.de/en/terms-of-use.
- football-data.org — politiques API : https://docs.football-data.org/general/v4/policies.html.
- 11footy — licence : https://github.com/fm-devlab/11footy-dataset/blob/main/LICENSE.
- StatsBomb Open Data : https://github.com/statsbomb/open-data.

## État du dépôt UB200

Le dépôt UB200 est public et ne déclare actuellement aucune licence à sa racine. Le code source du projet ne doit donc pas être présenté comme librement réutilisable par des tiers. Le propriétaire doit choisir et ajouter une licence de code explicite avant toute distribution externe.
