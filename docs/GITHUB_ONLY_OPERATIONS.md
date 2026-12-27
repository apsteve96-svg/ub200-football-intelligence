# Exploitation UB200 depuis un dépôt GitHub public

## Ce que GitHub exécute réellement

Le dépôt utilise GitHub Actions pour :
- exécuter les tests et contrôles statiques à chaque changement couvert par la CI ;
- lancer les cycles de collecte et de calcul définis dans les workflows du dépôt ;
- exécuter le cycle des analystes spécialisés toutes les deux heures lorsque le workflow est présent sur la branche par défaut ;
- vérifier l'intégrité SQLite et publier un instantané téléchargeable des résultats de chaque cycle spécialisé ;
- conserver des journaux et artefacts d'exécution auditables.

Le cycle spécialisé produit des prévisions individuelles, règle les prévisions après les résultats finaux et évalue le consensus dans l'ordre chronologique. Les poids ne sont utilisables que si le volume de validation hors échantillon requis est atteint. Même dans ce cas, le consensus reste en mode surveillance jusqu'à comparaison walk-forward avec le modèle UB200 de référence.

## Limites de l'environnement GitHub

Un dépôt public n'est pas un serveur d'applications :
- GitHub Actions n'héberge pas un processus FastAPI en continu ;
- les artefacts GitHub expirent (maximum configuré ici : 90 jours) ;
- le cache Actions est une optimisation glissante, pas une base de données durable ni une sauvegarde ;
- les exécutions planifiées ne démarrent que depuis la branche par défaut ;
- les secrets Actions sont accessibles au runner uniquement s'ils ont été configurés dans les paramètres du dépôt.

En conséquence, les résultats des workflows sont réellement exécutables et vérifiables dans GitHub, mais les endpoints `/api/v1/*` ne deviennent pas publiquement accessibles tant qu'une plateforme d'hébergement n'est pas raccordée. Il ne faut pas présenter l'API comme « en ligne » ni les artefacts temporaires comme une base de production permanente.

## Démarrage depuis GitHub

1. Ouvrir l'onglet **Actions** du dépôt.
2. Choisir le workflow souhaité.
3. Utiliser **Run workflow** pour une exécution immédiate, si le workflow propose le déclenchement manuel.
4. Ouvrir l'exécution et contrôler les étapes, le résumé et les artefacts.
5. Télécharger l'artefact `ub200-specialists-<run_id>` pour obtenir la base SQLite et les rapports JSON du cycle.

Les cycles planifiés sont actifs seulement après intégration du workflow dans la branche par défaut. Un workflow présent uniquement sur une branche de fonctionnalité ne reçoit pas les événements `schedule`.

## Sécurité du dépôt public

- Ne jamais versionner `.env`, tokens, clés API, cookies, dumps de secrets ou bases contenant des données personnelles.
- Stocker les clés fournisseurs dans **Settings → Secrets and variables → Actions**.
- N'exposer aucune valeur de secret dans les logs, rapports ou artefacts.
- Garder les permissions des workflows au minimum nécessaire.
- Ne pas activer de publication Telegram ou de placement de pari comme effet secondaire d'un test.
- Les données et licences des fournisseurs doivent autoriser l'usage envisagé ; les quotas gratuits et la couverture par compétition doivent être respectés.

## Critères avant de qualifier un cycle de production

Un cycle n'est considéré opérationnel que si l'exécution GitHub correspondante a réussi, si les données requises sont présentes et fraîches, si les contrôles d'intégrité passent et si le rapport indique explicitement les abstentions. Une exécution réussie avec zéro fixture ou zéro donnée fournisseur n'est pas une preuve de couverture sportive.

Une API hébergée, une base durable avec sauvegardes, des alertes d'exploitation et un déploiement de release restent des étapes distinctes à réaliser lorsque l'infrastructure sera choisie.
