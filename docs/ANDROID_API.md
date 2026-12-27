# UB200 Android + API

## Architecture
- Android natif Kotlin + Jetpack Compose, Android 8+ (API 26 minimum).
- API FastAPI en lecture seule, routes versionnées /api/v1.
- Moteur existant Dixon-Coles goals-only; les abstentions sont conservées.
- Stockage SQLite existant; l'API ne collecte pas de données et ne publie rien.

## Routes
- GET /health (liveness publique)
- GET /api/v1/summary
- GET /api/v1/competitions
- GET /api/v1/matches?competition=PL&status=scheduled&limit=50
- GET /api/v1/matches/{match_id}
- GET /api/v1/matches/{match_id}/analysis

Les routes /api/v1 exigent Bearer UB200_API_TOKEN lorsqu'il est configuré. En mode production, l'absence de jeton bloque les routes protégées. CORS est fermé par défaut.

## API locale
```bash
python -m pip install -e .
pip install -r requirements-api.txt
UB200_DB_PATH=data/ub200_intelligence.db UB200_ENV=development uvicorn ub200_intelligence.api.main:app --host 0.0.0.0 --port 8000
```

## Android
Ouvrir android/ dans Android Studio ou compiler avec JDK 17 et Gradle 8.9+ : cd android && gradle assembleDebug. L'app permet de saisir l'URL API et le jeton, conserve ces paramètres localement, charge les matchs et demande l'analyse au backend. L'émulateur utilise http://10.0.2.2:8000. Sur un téléphone physique, entrer une URL HTTPS publique.

## Conditions avant production
Il faut un hébergeur avec volume persistant, jeton API en secret, base alimentée, domaine HTTPS, clé de signature Android et test d'acceptation sur téléphone réel. L'APK debug CI n'est pas une release signée. Aucun secret ni service payant n'est supposé.
