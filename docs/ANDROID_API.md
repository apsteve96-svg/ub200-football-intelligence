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
- GET /api/v1/matches?competition=PL&limit=50 (upcoming only by default; football-data.org free-tier competitions only)
- GET /api/v1/matches?include_finished=true&limit=50 (finished matches with real scores, only on explicit user request)
- GET /api/v1/competitions (the 12 free-tier competition codes with available stored fixtures)

The public match feed is intentionally narrower than the historical database: it accepts only canonical fixture IDs prefixed by `fd:`, the twelve free-tier competition codes, and upcoming statuses with kickoff at or after the current UTC time. Setting `upcoming_only=false` does not bypass this safety filter. Finished matches require `include_finished=true` and both final scores to be present.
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
Ouvrir android/ dans Android Studio ou compiler avec JDK 17 et Gradle 8.9+ : cd android && gradle assembleDebug. L'app permet de saisir l'URL API et le jeton, conserve ces paramètres localement, affiche par défaut uniquement les matchs futurs football-data.org des 12 compétitions du forfait gratuit, et n'affiche les résultats terminés qu'après action explicite de l'utilisateur. Le tableau de bord comporte les liens Telegram UB200 et le partenaire 1xBet (18+, code UB200, bonus de bienvenue annoncé de 200 % (sous réserve des conditions de l’opérateur)) avec un avertissement de jeu responsable. L'émulateur utilise http://10.0.2.2:8000. Sur un téléphone physique, entrer une URL HTTPS publique.

## Conditions avant production
Il faut un hébergeur avec volume persistant, jeton API en secret, base alimentée, domaine HTTPS, clé de signature Android et test d'acceptation sur téléphone réel. L'APK debug CI n'est pas une release signée. Aucun secret ni service payant n'est supposé.
