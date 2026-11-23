# Audit initial des dépôts sources

Audit statique réalisé à partir des arborescences, README et modules principaux accessibles sur la branche `main`. Ce document ne prétend pas remplacer l'exécution des tests ni un audit complet de chaque fonction.

## Décision d'architecture

Le nouveau dépôt est le noyau maître. Les deux dépôts sources restent intacts et servent de références. On réintègre des modules ciblés après adaptation aux contrats canoniques, jamais par copie globale.

## LassiProno

### Composants à étudier pour réutilisation
- `app/model/poisson.py` : matrice de scores et correction Dixon-Coles.
- `app/model/expected_goals.py` et `app/model/features.py` : estimation des buts attendus et caractéristiques historiques.
- `app/model/calibration.py` : calibration des probabilités.
- `app/backtest/` : métriques, calibration hors échantillon, analyse temporelle.
- `app/data/api_football_client.py`, `ingest.py`, `validator.py` : client et validation de données.
- `app/database.py` : schéma et stockage, à comparer avant migration.
- `app/telegram.py` : candidat pour un adaptateur de distribution uniquement.

### Risques observés
- `PoissonModel` est redéfini par une couche Dixon-Coles ajoutée en fin de fichier, et le bloc Dixon-Coles apparaît deux fois. Nettoyer et tester les cas limites avant extraction.
- Le prédicteur expose `INSUFFICIENT`, `LIMITED` et `FULL`, mais son commentaire indique que la prédiction continue même en qualité insuffisante. Le noyau central doit faire appliquer le gate en amont de toute décision de publication.
- Le prédicteur observé ne relie pas directement le marché des cotes à la décision.
- Le dépôt indique que des identifiants ont été exposés dans l'historique Git. Les anciens identifiants concernés doivent être révoqués et remplacés ; ne pas les importer.

## Pronos Engine

### Composants à étudier pour réutilisation
- `collect.py` et `common.py` : collecte et utilitaires HTTP/cache.
- `model.py`, `features.py` : modèle probabiliste et caractéristiques pré-match.
- `odds.py` : cotes The Odds API, retrait de marge et snapshots horodatés.
- `news.py` : RSS, Google News et catégorisation des actualités.
- `enrich_online.py` : statistiques avancées, xG lorsque disponible et actualités.
- `stats.py`, `eval_features.py` et rapports de backtest : à auditer avec les données et les protocoles exacts.
- `daily_picks.py`, `picks.py`, `bulletin.py` : logique éditoriale à découpler du moteur.

### Risques observés
- Plusieurs responsabilités sont concentrées dans des scripts de grande taille ; extraction progressive nécessaire.
- La classification par mots-clés ou par IA ne constitue pas une confirmation médicale ou officielle. Une blessure issue d'un article doit rester « rapportée » jusqu'à vérification.
- Les rapprochements de matchs entre fournisseurs par similarité de noms nécessitent des seuils, une traçabilité et une revue des faux rapprochements.
- Les cotes doivent toujours rester attachées au bookmaker, au marché et à leur horodatage ; une cote ancienne ne doit pas être présentée comme actuelle.
- Le dépôt contient des rapports de production et sorties historiques. Ils ne seront pas copiés dans le noyau logiciel sans vérification de leur provenance et de leur utilité.

## Ordre d'intégration proposé

1. Formaliser les identifiants canoniques des compétitions, équipes et matchs.
2. Extraire les fournisseurs et la validation en adaptateurs isolés.
3. Réintégrer les caractéristiques temporelles et le modèle Poisson/Dixon-Coles.
4. Réintégrer les snapshots de cotes et leur retrait de marge.
5. Construire le registre de preuves et la couche d'actualités avec statuts confirmés/rapportés/rumeurs/contestés.
6. Refaire les tests chronologiques et la calibration sur des données propres.
7. Ajouter ensuite les experts, l'API et la distribution UB200 Nation.

## Sécurité

Les README des deux projets signalent des identifiants exposés dans des commits historiques. Il faut faire une rotation des clés concernées et des jetons Telegram. Le dépôt central ne doit contenir que des variables factices dans `.env.example`. Ne jamais recopier les bases SQLite, fichiers `.env`, caches, sauvegardes ou rapports privés.
