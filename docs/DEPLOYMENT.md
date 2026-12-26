# Déploiement UB200 API + collecteur

Le stack Docker Compose contient deux services qui partagent le même volume SQLite : une API FastAPI en lecture seule pour Android et un cycle de collecte quotidien dont la publication Telegram est explicitement désactivée.

## Prérequis

Un hôte Linux avec Docker Engine et Docker Compose, un volume persistant et un nom de domaine HTTPS (reverse proxy TLS) sont nécessaires. Le port 8000 est lié à localhost uniquement ; ne l'exposez pas directement sur Internet. L'hébergement doit conserver le volume lors des redéploiements.

## Configuration

Copier .env.example en .env, définir UB200_API_TOKEN avec une valeur longue et aléatoire, puis renseigner la clé football-data.org et les autres fournisseurs disponibles. Ne jamais committer .env. Les clés API ne sont jamais incluses dans l'APK.

## Démarrage

    docker compose up -d --build
    docker compose ps
    docker compose logs --tail=100 api collector

L'API initialise le schéma SQLite si nécessaire. Le collecteur partage le volume et exécute un cycle par jour avec UB200_DISABLE_PUBLICATION=true. Un démarrage réussi ne signifie pas que des données sont déjà disponibles : vérifier le résumé API et les logs du collecteur. Sans clé valide ou couverture fournisseur, la base peut rester vide et le moteur doit s'abstenir.

## Reverse proxy et application

Configurer un reverse proxy HTTPS vers 127.0.0.1:8000, limiter les accès et conserver les journaux. Dans UB200 Android, saisir l'URL HTTPS publique et le jeton Bearer.

## Limites de livraison

Ce dépôt fournit le code et le stack conteneurisé, mais ne crée pas un compte d'hébergement, un serveur persistant, un DNS, un certificat TLS ou les secrets nécessaires. Ne pas déclarer le backend public tant que ces ressources ne sont pas provisionnées et testées. La clé de signature Android doit également être créée et conservée hors GitHub avant une release signée.
