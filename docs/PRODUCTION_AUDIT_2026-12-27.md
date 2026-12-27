# UB200 — audit transversal du projet

Date de l'audit : 27 décembre 2026  
Dépôt : https://github.com/apsteve96-svg/ub200-football-intelligence

## Périmètre

Audit du dépôt et de l'historique des phases 0 à 8 : fondations, données, modèle, backtests, API/PostgreSQL, workflows de production, sécurité, Android et préparation de la version 1.0.0. Cet audit distingue le code présent, les tests automatisés et les opérations réelles. Un test CI ne prouve pas à lui seul qu'un fournisseur, une base ou un téléphone fonctionne en production.

## État par domaine

| Domaine | État vérifié | Limite / action de validation |
|---|---|---|
| Fondations et dépôt | Présents : paquet Python, tests, CI, documentation et historique des migrations | Contrôler les secrets historiques et les droits du dépôt avant toute distribution externe |
| Données football | Connecteurs football-data.org, FootballData.io, Sportmonks, The Odds API et flux RSS présents | La couverture dépend des plans gratuits, quotas, compétitions et saisons réellement accessibles |
| Compétitions | Les cinq ligues domestiques et la Ligue des champions sont configurées séparément | Le seuil de couverture UCL est distinct ; ne pas assimiler configuration à couverture effective |
| Données avancées | Enrichissements et archives présents dans le code | Les statistiques avancées ne doivent pas modifier les probabilités en production sans ablation chronologique et holdout concluant |
| Modèle | Modèle de buts Dixon-Coles et marchés dérivés ; abstention en cas de données insuffisantes | Les marchés secondaires doivent conserver leur validation/calibration spécifique ; aucune garantie de précision ou de gain |
| Backtests | Backtests chronologiques, Brier, log-loss et calibration implémentés | Pas de ROI fiable sans cotes bookmaker historiques réellement horodatées avant match |
| IA | Routeur de fournisseurs gratuits/fallback et génération de texte | Les réponses IA ne sont pas des faits sportifs vérifiés et ne doivent pas modifier directement les probabilités |
| API et PostgreSQL | FastAPI, adaptateur PostgreSQL, migrations versionnées et endpoints de synchronisation présents | Les tests PostgreSQL jetables ne remplacent pas le soak test de la base de production |
| Exploitation | Cycle planifié, diagnostic fournisseurs, publication désactivée et soak manuel présents | Trois cycles réels consécutifs et vérification de sauvegarde/restauration restent requis |
| Sécurité | Configuration publique assainie, scan Gitleaks de l'historique ajouté | Toute alerte historique doit être analysée ; les secrets éventuellement exposés doivent être révoqués et remplacés |
| Android | Application native, package com.ub200.app, build Release 1.0.0 préparé | Signature, publication GitHub Release et installation sur le téléphone physique restent à confirmer |
| Licences | Inventaire des sources et limites ajouté | L'origine/licence de l'archive historique importée n'est pas établie ; usage interne de validation uniquement jusqu'à clarification |

## Corrections apportées dans cette révision

- Suppression de valeurs opérationnelles (identifiants Telegram et URL affiliée) de l'exemple public d'environnement.
- Suppression des valeurs de remplacement dangereuses pour l'URL de base et le jeton API dans l'exemple public.
- Extension de la fenêtre de collecte pré-match à 30 jours.
- Ajout du scan Gitleaks du dépôt et de l'historique Git.
- Ajout de l'audit des licences et restrictions de redistribution des jeux de données.
- Ajout de l'icône UB200 à l'application Android.
- Conservation de la publication automatique désactivée.

## Tests observés avant les dernières corrections de ce commit

Sur la révision candidate précédente de la PR #7 :
- tests Python, Ruff et suite pytest : succès ;
- tests API : succès ;
- compilation Android Release Candidate : succès ;
- installation/mise à niveau dans émulateur : en cours lors de la dernière lecture ;
- scan Gitleaks de la PR #6 : succès.

Les changements listés ci-dessus doivent repasser les workflows CI sur le nouveau commit avant fusion.

## Conditions minimales d'acceptation production

1. Tous les workflows CI sur le dernier commit doivent être verts.
2. Le scan de secrets doit être vert ; toute clé exposée dans l'historique doit être révoquée.
3. Le workflow de soak doit exécuter trois cycles réels sur PostgreSQL avec publication désactivée.
4. Les audits de couverture doivent confirmer les cinq ligues et la Ligue des champions séparément.
5. Le backtest chronologique et la calibration par compétition/marché doivent être examinés ; les marchés sans preuve suffisante doivent rester refusés.
6. Une sauvegarde PostgreSQL doit être créée, son intégrité vérifiée et une restauration testée.
7. Le déploiement Vercel doit répondre aux endpoints de santé et aux appels API authentifiés après fusion.
8. L'APK doit être signé avec une clé de production durablement sauvegardée, vérifié, publié et installé sur un appareil physique.
9. Aucun secret ne doit être partagé dans une conversation, un commit, un artefact public ou une capture d'écran.

## Conclusion

UB200 dispose d'un socle logiciel avancé, mais l'état « production réelle entièrement validée » n'est pas encore démontré. Les validations restantes sont des preuves opérationnelles, pas des cases à cocher documentaires. Les publications et les sélections non validées doivent rester désactivées/refusées.
