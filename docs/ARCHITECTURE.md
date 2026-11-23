# Architecture cible

## Flux de données

```text
Providers (fixtures, résultats, classements, blessures, cotes, xG, médias)
        |
        v
Ingestion -> normalisation -> déduplication -> validation -> stockage
        |                                      |
        v                                      v
Evidence ledger                         Feature store temporel
        |                                      |
        +------------------+-------------------+
                           v
                 Analysts / expert ensemble
       statistiques | disponibilité | calendrier | marché
                           |
                           v
                 Decision & abstention
                           |
                 Evaluation chronologique
                           |
             API / CLI / Telegram / autres apps
```

## Modules

- `domain`: objets métier canoniques et contrats indépendants des fournisseurs.
- `providers`: adaptateurs isolés pour chaque API ou flux RSS.
- `ingestion`: collecte, cache, limites de débit et reprise.
- `evidence`: provenance, horodatage, fraîcheur, niveau de confirmation et contradictions.
- `features`: caractéristiques calculées uniquement avec des informations disponibles avant le coup d'envoi.
- `models`: Poisson/Dixon-Coles, modèles alternatifs et calibration.
- `experts`: avis spécialisés indépendants et explicables.
- `decision`: agrégation, mesure du désaccord, seuils et abstention.
- `evaluation`: Brier, log loss, calibration, rendement et CLV lorsque les données horodatées le permettent.
- `distribution`: API, CLI et canaux ; aucune dépendance Telegram dans le noyau.
- `commercial`: CTA distincts des calculs sportifs, activables séparément.

## Contrat de preuve

Toute donnée externe doit porter au minimum : fournisseur, identifiant externe, URL/source si disponible, date de publication, date de collecte, date d'effet, statut de vérification et contenu normalisé.

Une rumeur ou un article ne devient jamais automatiquement une blessure confirmée. Les contradictions sont conservées et signalées, pas écrasées.

## Règles statistiques

1. Une caractéristique d'un match ne peut utiliser que des événements antérieurs à son heure de départ.
2. Les données manquantes ne sont pas remplacées par des valeurs présentées comme observées.
3. La calibration est entraînée sur une période distincte et évaluée chronologiquement.
4. Les cotes incluent bookmaker, marché, sélection, prix et horodatage.
5. Les modèles peuvent refuser de conclure si couverture, fraîcheur ou cohérence sont insuffisantes.

## Réutilisabilité

Le noyau expose des contrats Python et une API versionnée. Les adaptateurs, la publication et les règles commerciales sont des extensions facultatives.
