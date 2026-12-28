package com.ub200.app

import android.os.Bundle
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.SportsSoccer
import androidx.compose.material.icons.filled.Analytics
import androidx.compose.material.icons.filled.CompareArrows
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Settings
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { UB200App() }
    }
}

data class Fixture(
    val id: String,
    val home: String,
    val away: String,
    val competition: String,
    val kickoff: String,
    val status: String,
    val homeScore: Int? = null,
    val awayScore: Int? = null
)

private enum class Screen(val title: String) {
    HOME("Accueil"), MATCHES("Matchs"), ANALYSIS("Analyse"),
    MARKETS("Marchés"), HISTORY("Performances"), SETTINGS("Paramètres")
}

private suspend fun apiGet(base: String, token: String, path: String): JSONObject =
    withContext(Dispatchers.IO) {
        val root = base.trim().trimEnd('/')
        require(root.startsWith("https://") || root.startsWith("http://10.0.2.2") ||
            root.startsWith("http://localhost")) {
            "Adresse API invalide. Une connexion HTTPS est obligatoire en production."
        }
        val connection = URL(root + path).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = "GET"
            connection.connectTimeout = 12_000
            connection.readTimeout = 18_000
            connection.setRequestProperty("Accept", "application/json")
            if (token.isNotBlank()) connection.setRequestProperty("Authorization", "Bearer $token")
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() } ?: "{}"
            if (code !in 200..299) {
                val detail = try { JSONObject(body).optString("detail", body) } catch (_: Exception) { body }
                error("Erreur API $code : $detail")
            }
            JSONObject(body)
        } finally {
            connection.disconnect()
        }
    }

private fun parseFixtures(array: JSONArray): List<Fixture> =
    (0 until array.length()).mapNotNull { index ->
        val item = array.optJSONObject(index) ?: return@mapNotNull null
        val id = item.optString("id")
        if (id.isBlank()) return@mapNotNull null
        Fixture(
            id = id,
            home = item.optString("home_team", item.optString("home_team_id")),
            away = item.optString("away_team", item.optString("away_team_id")),
            competition = item.optString("competition"),
            kickoff = item.optString("kickoff"),
            status = item.optString("status"),
            homeScore = if (item.isNull("home_score")) null else item.optInt("home_score"),
            awayScore = if (item.isNull("away_score")) null else item.optInt("away_score")
        )
    }

private val FOOTBALL_DATA_FREE_CODES = setOf(
    "PL", "ELC", "BL1", "SA", "PD", "FL1",
    "DED", "PPL", "BSA", "CL", "WC", "EC"
)

private fun upcomingFootballDataFixtures(fixtures: List<Fixture>): List<Fixture> {
    val now = Instant.now()
    return fixtures.filter { fixture ->
        fixture.id.startsWith("fd:") &&
            fixture.competition in FOOTBALL_DATA_FREE_CODES &&
            fixture.status.lowercase() in setOf("scheduled", "not_started", "timed") &&
            runCatching { Instant.parse(fixture.kickoff).isAfter(now) }.getOrDefault(false)
    }.sortedBy { it.kickoff }
}

private fun finishedFootballDataFixtures(fixtures: List<Fixture>): List<Fixture> =
    fixtures.filter { fixture ->
        fixture.id.startsWith("fd:") &&
            fixture.competition in FOOTBALL_DATA_FREE_CODES &&
            fixture.status.equals("finished", ignoreCase = true) &&
            fixture.homeScore != null && fixture.awayScore != null
    }.sortedByDescending { it.kickoff }

private fun formatKickoff(value: String): String = try {
    DateTimeFormatter.ofPattern("dd/MM HH:mm")
        .withZone(ZoneId.systemDefault()).format(Instant.parse(value))
} catch (_: Exception) { value }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun UB200App() {
    val context = androidx.compose.ui.platform.LocalContext.current
    val prefs = remember { context.getSharedPreferences("ub200", 0) }
    var apiBase by remember { mutableStateOf(prefs.getString("base", "https://ub200-api.vercel.app") ?: "") }
    var apiToken by remember { mutableStateOf(ApiSecretStore.load(context)) }
    var screen by remember { mutableStateOf(Screen.HOME) }
    var summary by remember { mutableStateOf<JSONObject?>(null) }
    var competitions by remember { mutableStateOf(listOf<String>()) }
    var fixtures by remember { mutableStateOf(AndroidSync.cachedFixtures(prefs)) }
    var selected by remember { mutableStateOf<Fixture?>(null) }
    var analysis by remember { mutableStateOf<JSONObject?>(null) }
    var decision by remember { mutableStateOf<JSONObject?>(null) }
    var history by remember { mutableStateOf<JSONObject?>(null) }
    var search by remember { mutableStateOf("") }
    var competitionFilter by remember { mutableStateOf("Tous") }
    var showFinishedResults by remember { mutableStateOf(false) }
    var finishedFixtures by remember { mutableStateOf(listOf<Fixture>()) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var connectionStatus by remember { mutableStateOf("Non vérifiée") }
    var syncStatus by remember { mutableStateOf("Cache local prêt") }
    var refreshedAt by remember { mutableStateOf("") }
    var notificationsEnabled by remember { mutableStateOf(prefs.getBoolean("notifications_enabled", false)) }
    val scope = rememberCoroutineScope()

    fun markRefresh() {
        refreshedAt = DateTimeFormatter.ofPattern("dd/MM/yyyy HH:mm")
            .withZone(ZoneId.systemDefault()).format(Instant.now())
    }

    fun loadCore() {
        scope.launch {
            loading = true
            error = ""
            try {
                val s = apiGet(apiBase, apiToken, "/api/v1/summary")
                val m = apiGet(apiBase, apiToken, "/api/v1/matches?upcoming_only=true&limit=200")
                summary = s
                fixtures = upcomingFootballDataFixtures(parseFixtures(m.optJSONArray("items") ?: JSONArray()))
                competitions = FOOTBALL_DATA_FREE_CODES.sorted()
                prefs.edit().putString("base", apiBase).apply()
                connectionStatus = "Connectée"
                markRefresh()
            } catch (e: Exception) {
                error = e.message ?: "Connexion impossible"
                connectionStatus = "Échec de connexion"
            } finally { loading = false }
        }
    }

    fun loadFinishedResults() {
        scope.launch {
            loading = true
            error = ""
            try {
                val response = apiGet(apiBase, apiToken, "/api/v1/matches?include_finished=true&limit=200")
                finishedFixtures = finishedFootballDataFixtures(parseFixtures(response.optJSONArray("items") ?: JSONArray()))
                showFinishedResults = true
                markRefresh()
            } catch (e: Exception) {
                error = e.message ?: "Résultats indisponibles"
            } finally { loading = false }
        }
    }

    fun loadHistory() {
        scope.launch {
            loading = true
            error = ""
            try {
                history = apiGet(apiBase, apiToken, "/api/v1/history/performance?limit=100")
                markRefresh()
            } catch (e: Exception) {
                error = e.message ?: "Historique indisponible"
            } finally { loading = false }
        }
    }

    fun loadAnalysis(fixture: Fixture, target: Screen) {
        selected = fixture
        screen = target
        scope.launch {
            loading = true
            error = ""
            analysis = null
            decision = null
            try {
                when (target) {
                    Screen.MARKETS -> {
                        try {
                            decision = apiGet(
                                apiBase, apiToken, "/api/v1/matches/${fixture.id}/decision"
                            )
                        } catch (decisionError: Exception) {
                            // Only a genuine 404 may fall back to an informational estimate.
                            // Authentication, server, timeout and network failures stay visible.
                            val message = decisionError.message.orEmpty()
                            val missingPrematch = message.contains("Erreur API 404") ||
                                (message.contains("Erreur API 409") &&
                                    message.contains("prematch_prediction_not_found"))
                            if (!missingPrematch) throw decisionError
                            val estimate = apiGet(
                                apiBase, apiToken, "/api/v1/matches/${fixture.id}/analysis"
                            )
                            decision = JSONObject().apply {
                                put("status", "no_persisted_decision")
                                put("explanations", JSONArray().put(
                                    "Aucune décision pré-match persistée pour cette rencontre. Les estimations ci-dessous sont informatives et ne constituent pas des marchés validés."
                                ))
                                put("analysis_estimate", estimate)
                            }
                        }
                    }
                    else -> analysis = apiGet(
                        apiBase, apiToken, "/api/v1/matches/${fixture.id}/analysis"
                    )
                }
            } catch (e: Exception) {
                error = e.message ?: "Données indisponibles"
            } finally { loading = false }
        }
    }

    LaunchedEffect(Unit) { loadCore() }

    val forest = Color(0xFF073B2E)
    val forestLight = Color(0xFF145C47)
    val gold = Color(0xFFE7B34C)
    val canvas = Color(0xFFF3F6F4)
    val ink = Color(0xFF17231F)
    val muted = Color(0xFF64736C)
    val scheme = lightColorScheme(
        primary = forestLight, onPrimary = Color.White,
        primaryContainer = Color(0xFFDCEFE5), onPrimaryContainer = forest,
        secondary = gold, onSecondary = Color(0xFF30220A),
        background = canvas, onBackground = ink,
        surface = Color.White, onSurface = ink,
        surfaceVariant = Color(0xFFE8EFEB), onSurfaceVariant = muted,
        error = Color(0xFFB3261E), errorContainer = Color(0xFFFCE8E6),
        onErrorContainer = Color(0xFF601410)
    )
    MaterialTheme(colorScheme = scheme) {
        Scaffold(
            containerColor = canvas,
            topBar = {
                TopAppBar(
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = forest,
                        titleContentColor = Color.White,
                        actionIconContentColor = Color.White
                    ),
                    title = {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(11.dp)) {
                            Box(Modifier.size(42.dp), contentAlignment = Alignment.Center) {
                                Surface(Modifier.fillMaxSize(), shape = RoundedCornerShape(13.dp), color = gold) {}
                                Text("UB", color = forest, fontWeight = FontWeight.Black, style = MaterialTheme.typography.titleMedium)
                            }
                            Column {
                                Text("UB200", fontWeight = FontWeight.ExtraBold, style = MaterialTheme.typography.titleLarge)
                                Text(screen.title.uppercase(), color = Color(0xFFB8D5C9), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold)
                            }
                        }
                    },
                    actions = {
                        if (loading) CircularProgressIndicator(
                            modifier = Modifier.size(21.dp).padding(end = 4.dp),
                            strokeWidth = 2.dp, color = gold
                        )
                        TextButton(onClick = {
                            when (screen) {
                                Screen.HISTORY -> loadHistory()
                                Screen.MARKETS -> selected?.let { loadAnalysis(it, Screen.MARKETS) } ?: loadCore()
                                Screen.ANALYSIS -> selected?.let { loadAnalysis(it, Screen.ANALYSIS) } ?: loadCore()
                                else -> loadCore()
                            }
                        }) { Text("Actualiser", color = Color.White, fontWeight = FontWeight.SemiBold) }
                    }
                )
            },
            bottomBar = {
                NavigationBar(containerColor = forest, contentColor = Color.White, tonalElevation = 0.dp) {
                    Screen.entries.forEach { item ->
                        val icon = when (item) {
                            Screen.HOME -> Icons.Filled.Home
                            Screen.MATCHES -> Icons.Filled.SportsSoccer
                            Screen.ANALYSIS -> Icons.Filled.Analytics
                            Screen.MARKETS -> Icons.Filled.CompareArrows
                            Screen.HISTORY -> Icons.Filled.History
                            Screen.SETTINGS -> Icons.Filled.Settings
                        }
                        NavigationBarItem(
                            selected = screen == item,
                            onClick = {
                                screen = item
                                error = ""
                                if (item == Screen.HOME || item == Screen.MATCHES) if (summary == null) loadCore()
                                if (item == Screen.HISTORY && history == null) loadHistory()
                            },
                            icon = { Icon(icon, contentDescription = item.title) },
                            label = { Text(item.title, maxLines = 1, style = MaterialTheme.typography.labelSmall) },
                            alwaysShowLabel = true,
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = forest, selectedTextColor = gold, indicatorColor = gold,
                                unselectedIconColor = Color(0xFFC7D8D0), unselectedTextColor = Color(0xFFC7D8D0)
                            )
                        )
                    }
                }
            }
        ) { padding ->
            Column(
                Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                if (error.isNotBlank()) {
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer), shape = RoundedCornerShape(14.dp)) {
                        Text(error, Modifier.padding(12.dp), color = MaterialTheme.colorScheme.onErrorContainer)
                    }
                }
                when (screen) {
                    Screen.HOME -> DashboardScreen(summary, fixtures, connectionStatus, refreshedAt,
                        onOpenMatch = { loadAnalysis(it, Screen.ANALYSIS) },
                        onOpenMatches = { screen = Screen.MATCHES; if (summary == null) loadCore() })
                    Screen.MATCHES -> MatchesScreen(
                        fixtures, finishedFixtures, showFinishedResults, { show ->
                            if (show) loadFinishedResults() else showFinishedResults = false
                        },
                        competitions, search, { search = it },
                        competitionFilter, { competitionFilter = it },
                        onOpen = { loadAnalysis(it, Screen.ANALYSIS) }
                    )
                    Screen.ANALYSIS -> AnalysisScreen(selected, analysis, loading,
                        onOpenMarkets = { selected?.let { loadAnalysis(it, Screen.MARKETS) } },
                        onBackToMatches = { screen = Screen.MATCHES })
                    Screen.MARKETS -> MarketsScreen(selected, decision, loading, onChooseMatch = { screen = Screen.MATCHES })
                    Screen.HISTORY -> HistoryScreen(history, loading)
                    Screen.SETTINGS -> SettingsScreen(
                        apiBase, { apiBase = it }, apiToken, { apiToken = it },
                        connectionStatus, refreshedAt, syncStatus, notificationsEnabled,
                        onNotificationsChange = {
                            notificationsEnabled = it
                            prefs.edit().putBoolean("notifications_enabled", it).apply()
                            if (it) { FixtureNotifications.enable(context); FixtureNotifications.requestPermission(context) }
                            else FixtureNotifications.disable(context)
                        },
                        onTest = { ApiSecretStore.save(context, apiToken); loadCore() },
                        onSync = {
                            scope.launch {
                                loading = true
                                error = ""
                                try {
                                    syncStatus = AndroidSync.run(apiBase, apiToken, prefs)
                                    fixtures = AndroidSync.cachedFixtures(prefs)
                                    markRefresh()
                                } catch (e: Exception) { error = e.message ?: "Synchronisation impossible" }
                                finally { loading = false }
                            }
                        }
                    )
                }
            }
        }
    }
}

@Composable
private fun DashboardScreen(
    summary: JSONObject?,
    fixtures: List<Fixture>,
    connection: String,
    refreshedAt: String,
    onOpenMatch: (Fixture) -> Unit,
    onOpenMatches: () -> Unit
) {
    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(22.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF073B2E))
            ) {
                Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                    Text("UB200 FOOTBALL INTELLIGENCE", color = Color(0xFFE7B34C),
                        style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
                    Text("Le match, analysé.", color = Color.White,
                        style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.ExtraBold)
                    Text("Données, probabilités et décisions contrôlées.", color = Color(0xFFD4E5DC),
                        style = MaterialTheme.typography.bodyMedium)
                    Text("12 COMPÉTITIONS · MATCHS À VENIR EN PRIORITÉ",
                        color = Color(0xFFB8D5C9), style = MaterialTheme.typography.labelSmall)
                }
            }
        }
        item {
            Text("Vue d'ensemble", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Text("Rencontres futures disponibles dans le flux football-data.org", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricCard("À venir", fixtures.size.toString(), Modifier.weight(1f))
                MetricCard("Compétitions", "12", Modifier.weight(1f))
                MetricCard("Source", "football-data.org", Modifier.weight(1f))
            }
        }
        item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Surface(shape = RoundedCornerShape(50), color = if (connection == "Connectée") Color(0xFFDCEFE5) else Color(0xFFFCE8E6)) {
                            Text(if (connection == "Connectée") "● EN LIGNE" else "● HORS LIGNE",
                                Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                                color = if (connection == "Connectée") Color(0xFF145C47) else Color(0xFFB3261E),
                                style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                        }
                        Text("État du service", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    }
                    Text(if (refreshedAt.isBlank()) "Actualisation : aucune" else "Dernière actualisation : $refreshedAt",
                        style = MaterialTheme.typography.bodyMedium)
                    Text("Modèle : ${summary?.optString("model_version", "—") ?: "—"}",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        item {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("Matchs à consulter", style = MaterialTheme.typography.titleLarge)
                TextButton(onClick = onOpenMatches) { Text("Tout voir") }
            }
        }
        if (fixtures.isEmpty()) item {
            EmptyState("Aucun match synchronisé", "Actualisez les données ou vérifiez la connexion API.")
        }
        items(fixtures.take(6), key = { it.id }) { fixture ->
            FixtureCard(fixture, onClick = { onOpenMatch(fixture) })
        }
        item { PromotionPanel() }
        item {
            Text(
                "Les probabilités sont des estimations statistiques. Aucun résultat n'est garanti.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

@Composable
private fun MatchesScreen(
    fixtures: List<Fixture>,
    finishedFixtures: List<Fixture>,
    showFinishedResults: Boolean,
    onShowFinishedResults: (Boolean) -> Unit,
    competitions: List<String>,
    search: String,
    onSearch: (String) -> Unit,
    selectedCompetition: String,
    onCompetition: (String) -> Unit,
    onOpen: (Fixture) -> Unit
) {
    val visibleFixtures = if (showFinishedResults) finishedFixtures else fixtures
    val filtered = visibleFixtures.filter {
        (selectedCompetition == "Tous" || it.competition == selectedCompetition) &&
            (search.isBlank() || "${it.home} ${it.away} ${it.competition}".contains(search, true))
    }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Text(if (showFinishedResults) "Résultats des matchs" else "Matchs à venir",
                style = MaterialTheme.typography.headlineSmall)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(selected = !showFinishedResults, onClick = { onShowFinishedResults(false) }, label = { Text("À venir") })
                FilterChip(selected = showFinishedResults, onClick = { onShowFinishedResults(true) }, label = { Text("Afficher les résultats") })
            }
            OutlinedTextField(
                value = search, onValueChange = onSearch,
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Rechercher une équipe ou un championnat") },
                singleLine = true
            )
        }
        item {
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                FilterChip(selectedCompetition == "Tous", { onCompetition("Tous") }, label = { Text("Tous") })
                competitions.forEach { code ->
                    FilterChip(selectedCompetition == code, { onCompetition(code) }, label = { Text(code) })
                }
            }
        }
        item { Text("${filtered.size} rencontre(s) · football-data.org", style = MaterialTheme.typography.labelLarge) }
        if (filtered.isEmpty()) item {
            EmptyState(
                if (showFinishedResults) "Aucun résultat disponible" else "Aucun match à venir",
                if (showFinishedResults) "Aucun score terminé n'est disponible dans les compétitions suivies."
                else "Aucun match non commencé n'est actuellement disponible. Actualisez plus tard."
            )
        }
        items(filtered, key = { it.id }) { fixture ->
            FixtureCard(fixture, onClick = { onOpen(fixture) })
        }
    }
}

@Composable
private fun AnalysisScreen(
    selected: Fixture?,
    analysis: JSONObject?,
    loading: Boolean,
    onOpenMarkets: () -> Unit,
    onBackToMatches: () -> Unit
) {
    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Text("Analyse détaillée", style = MaterialTheme.typography.headlineSmall)
            if (selected == null) {
                EmptyState("Aucun match sélectionné", "Choisissez une rencontre dans l'onglet Matchs.")
                Button(onClick = onBackToMatches) { Text("Voir les matchs") }
            } else {
                Text("${selected.home} — ${selected.away}", style = MaterialTheme.typography.titleLarge)
                Text("${selected.competition} · ${formatKickoff(selected.kickoff)}")
            }
        }
        if (loading) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
        if (analysis != null) {
            item {
                val ready = analysis.optBoolean("ready", false)
                StatusCard(
                    if (ready) "Analyse calculée" else "Abstention du modèle",
                    if (ready) "Les données disponibles permettent un calcul statistique." else
                        (analysis.optJSONArray("reasons")?.joinStrings() ?: "Historique insuffisant"),
                    ready
                )
            }
            if (analysis.optBoolean("ready")) {
                val probs = analysis.optJSONObject("probabilities")
                val goals = analysis.optJSONObject("expected_goals")
                val readiness = analysis.optJSONObject("market_readiness")
                val reasons = analysis.optJSONObject("market_reasons")
                val oneXTwoReady = readiness?.optBoolean("1X2", false) ?: false
                val bttsReady = readiness?.optBoolean("BTTS", false) ?: false
                val totalsReady = readiness?.optBoolean("total_goals", false) ?: false

                item {
                    Text("Validation des marchés", style = MaterialTheme.typography.titleMedium)
                    StatusCard(
                        if (oneXTwoReady) "1X2 : validé" else "1X2 : non validé",
                        if (oneXTwoReady) "Les contrôles propres au marché 1X2 sont satisfaits."
                        else reasons?.optJSONArray("1X2")?.joinStrings()
                            ?: "Calibration hors échantillon ou données de validation insuffisantes.",
                        oneXTwoReady
                    )
                    StatusCard(
                        if (bttsReady) "BTTS : validé" else "BTTS : non validé",
                        if (bttsReady) "Les contrôles propres au marché BTTS sont satisfaits."
                        else reasons?.optJSONArray("BTTS")?.joinStrings()
                            ?: "Calibration hors échantillon ou données de validation insuffisantes.",
                        bttsReady
                    )
                    StatusCard(
                        if (totalsReady) "Plus de 2,5 buts : validé" else "Plus de 2,5 buts : non validé",
                        if (totalsReady) "Les contrôles propres au marché des buts sont satisfaits."
                        else reasons?.optJSONArray("total_goals")?.joinStrings()
                            ?: "Calibration hors échantillon ou données de validation insuffisantes.",
                        totalsReady
                    )
                }
                if (oneXTwoReady) item {
                    Text("Probabilités 1X2 validées", style = MaterialTheme.typography.titleMedium)
                    ProbabilityRow("Domicile", probs?.optDouble("home_win") ?: 0.0)
                    ProbabilityRow("Nul", probs?.optDouble("draw") ?: 0.0)
                    ProbabilityRow("Extérieur", probs?.optDouble("away_win") ?: 0.0)
                }
                if (bttsReady) item {
                    Text("Les deux équipes marquent — marché validé", style = MaterialTheme.typography.titleMedium)
                    ProbabilityRow("BTTS", probs?.optDouble("btts") ?: 0.0)
                }
                if (totalsReady) item {
                    Text("Total de buts — marché validé", style = MaterialTheme.typography.titleMedium)
                    ProbabilityRow("Plus de 2,5 buts", probs?.optDouble("over_25") ?: 0.0)
                }
                if (!oneXTwoReady && !bttsReady && !totalsReady) item {
                    StatusCard(
                        "Aucun marché autorisé",
                        "Le modèle peut calculer une distribution statistique, mais aucun marché ne satisfait actuellement les contrôles de validation. Aucune probabilité exploitable n'est affichée.",
                        false
                    )
                }
                item {
                    Text("Buts attendus — estimation descriptive", style = MaterialTheme.typography.titleMedium)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        MetricCard("Domicile", "%.2f".format(goals?.optDouble("home") ?: 0.0), Modifier.weight(1f))
                        MetricCard("Extérieur", "%.2f".format(goals?.optDouble("away") ?: 0.0), Modifier.weight(1f))
                    }
                    Text(
                        "Valeurs indicatives du modèle, non validées comme marché et non utilisables seules pour une décision.",
                        style = MaterialTheme.typography.bodySmall
                    )
                }
                item {
                    StatusCard(
                        "Contexte avancé : couverture incomplète",
                        "H2H détaillé, tirs, corners, cartons et absences/blessures vérifiées ne sont affichés que lorsqu'une source réelle, récente et attribuable les fournit. Ces données ne sont pas inventées ni assimilées à des faits confirmés.",
                        false
                    )
                }
                item {
                    Button(onClick = onOpenMarkets, modifier = Modifier.fillMaxWidth()) {
                        Text("Ouvrir le comparateur — marchés validés uniquement")
                    }
                }
                item {
                    Text("Historique utilisé : domicile ${analysis.optJSONObject("history")?.optInt("home") ?: 0} · extérieur ${analysis.optJSONObject("history")?.optInt("away") ?: 0}",
                        style = MaterialTheme.typography.bodySmall)
                }
            }
        } else if (!loading && selected != null) {
            item { EmptyState("Analyse non chargée", "Appuyez sur Actualiser ou vérifiez l'API.") }
        }
    }
}

@Composable
private fun MarketsScreen(
    selected: Fixture?,
    decision: JSONObject?,
    loading: Boolean,
    onChooseMatch: () -> Unit
) {
    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Text("Comparateur de marchés", style = MaterialTheme.typography.headlineSmall)
            if (selected == null) {
                EmptyState("Sélectionnez un match", "Ouvrez une rencontre depuis Matchs, puis choisissez Comparer les marchés.")
                Button(onClick = onChooseMatch) { Text("Choisir un match") }
            } else {
                Text("${selected.home} — ${selected.away}", style = MaterialTheme.typography.titleLarge)
            }
        }
        if (loading) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
        if (decision != null && decision.optString("status") == "no_persisted_decision") {
            val estimate = decision.optJSONObject("analysis_estimate")
            item {
                StatusCard(
                    "Aucune décision pré-match enregistrée",
                    decision.optJSONArray("explanations")?.joinStrings()
                        ?: "Les données ne permettent pas de confirmer une décision.",
                    false
                )
            }
            if (estimate?.optBoolean("ready") == true) {
                val probs = estimate.optJSONObject("probabilities")
                val readiness = estimate.optJSONObject("market_readiness")
                val reasons = estimate.optJSONObject("market_reasons")
                val oneXTwoReady = readiness?.optBoolean("1X2", false) ?: false
                val bttsReady = readiness?.optBoolean("BTTS", false) ?: false
                val totalsReady = readiness?.optBoolean("total_goals", false) ?: false
                item {
                    Text("Estimations affichées uniquement après validation du marché", style = MaterialTheme.typography.titleMedium)
                    if (oneXTwoReady) {
                        ProbabilityRow("1X2 — domicile", probs?.optDouble("home_win") ?: 0.0)
                        ProbabilityRow("1X2 — nul", probs?.optDouble("draw") ?: 0.0)
                        ProbabilityRow("1X2 — extérieur", probs?.optDouble("away_win") ?: 0.0)
                    }
                    if (bttsReady) ProbabilityRow("BTTS", probs?.optDouble("btts") ?: 0.0)
                    if (totalsReady) ProbabilityRow("Plus de 2,5 buts", probs?.optDouble("over_25") ?: 0.0)
                    if (!oneXTwoReady && !bttsReady && !totalsReady) {
                        Text(
                            "Aucun marché n'a passé les contrôles. Les probabilités brutes sont masquées et aucune décision ne peut être déduite.",
                            style = MaterialTheme.typography.bodySmall
                        )
                    }
                }
                item {
                    Text("Contrôles par marché", style = MaterialTheme.typography.titleMedium)
                    listOf("1X2", "BTTS", "total_goals").forEach { market ->
                        val ready = readiness?.optBoolean(market, false) ?: false
                        val why = reasons?.optJSONArray(market)?.joinStrings()
                            ?: "calibration_hors_echantillon_absente"
                        StatusCard(
                            "$market : ${if (ready) "validé" else "non validé"}",
                            if (ready) "Les contrôles spécifiques à ce marché sont satisfaits."
                            else why.replace("_", " "),
                            ready
                        )
                    }
                }
            } else if (estimate != null) {
                item {
                    EmptyState(
                        "Analyse statistique indisponible",
                        estimate.optJSONArray("reasons")?.joinStrings()
                            ?: "Historique ou données nécessaires insuffisants. Le système s'abstient."
                    )
                }
            }
        } else if (decision != null) {
            val status = decision.optString("status", "indisponible")
            val modal = decision.optJSONObject("most_likely_result")
            val best = decision.optJSONObject("best_value")
            val confidence = decision.optJSONObject("confidence")
            item {
                StatusCard(
                    "État : $status",
                    (decision.optJSONArray("explanations")?.joinStrings()
                        ?: "Le moteur a appliqué ses contrôles de calibration, fraîcheur et valeur."),
                    status == "value_candidate"
                )
            }
            if (modal != null) item {
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        Text("Résultat le plus probable", style = MaterialTheme.typography.titleMedium)
                        Text("${modal.optString("selection")} · ${(modal.optDouble("probability") * 100).toInt()} %",
                            style = MaterialTheme.typography.headlineSmall)
                        Text("Cote théorique : ${modal.optString("fair_odds", "—")}")
                        Text("Attention : issue la plus probable ne signifie pas automatiquement valeur positive.",
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            item {
                Text("Valeur potentielle", style = MaterialTheme.typography.titleMedium)
                if (best == null) {
                    EmptyState(
                        "Aucune valeur validée",
                        "Le modèle ne trouve pas de sélection qui passe tous les seuils de calibration, de fraîcheur, de cote et d'avantage marché."
                    )
                } else {
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                            Text("${best.optString("market")} · ${best.optString("selection")}",
                                style = MaterialTheme.typography.titleLarge)
                            Text("Probabilité modèle : ${(best.optDouble("probability") * 100).toInt()} %")
                            Text("Cote observée : ${best.optString("offered_odds")} · cote théorique : ${best.optString("fair_odds")}")
                            Text("Valeur attendue : ${(best.optDouble("expected_value") * 100).toInt()} %")
                            Text("Écart au marché : ${(best.optDouble("market_edge") * 100).toInt()} %")
                            Text("Bookmaker : ${best.optString("bookmaker")}")
                        }
                    }
                }
            }
            item {
                Text("Confiance et fraîcheur", style = MaterialTheme.typography.titleMedium)
                Text("Score de confiance : ${(confidence?.optDouble("score")?.times(100.0)?.toInt() ?: 0)} / 100")
                Text("Historique : ${confidence?.optInt("sample_size") ?: 0} matchs · calibration : ${confidence?.optInt("calibration_matches") ?: 0}")
                Text("Cotes observées : ${decision.optInt("quote_count", 0)}")
                Text("Prédiction enregistrée : ${decision.optString("prediction_generated_at", "indisponible")}")
                Text("Dernière donnée source : ${decision.optString("source_data_latest_at", "indisponible")}")
                Text("Validation marché : ${decision.optJSONObject("market_validation")?.toString(2) ?: "non disponible"}")
            }
            item {
                Text(
                    "Aucune mise n'est exécutée. Les probabilités sont des estimations, jamais des garanties. Service informatif réservé aux majeurs : ne misez jamais de l'argent nécessaire à vos besoins, fixez une limite et arrêtez-vous en cas de perte de contrôle.",
                    style = MaterialTheme.typography.bodySmall
                )
            }
        } else if (!loading && selected != null) {
            item {
                EmptyState(
                    "Décision indisponible",
                    "Aucune décision exploitable n'a été retournée. Vérifiez la connexion puis actualisez."
                )
            }
        }
    }
}

@Composable
private fun HistoryScreen(data: JSONObject?, loading: Boolean) {
    val summary = data?.optJSONObject("summary")
    val byMarket = data?.optJSONArray("by_market") ?: JSONArray()
    val recentItems = data?.optJSONArray("items") ?: JSONArray()
    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Text("Historique et performances", style = MaterialTheme.typography.headlineSmall)
        }
        if (loading) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
        if (summary == null) item {
            EmptyState("Historique non chargé", "Connectez l'API avec votre jeton puis actualisez cet écran.")
        } else {
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("Pronostics réglés", summary.optInt("settled").toString(), Modifier.weight(1f))
                    MetricCard("Gagnés", summary.optInt("wins").toString(), Modifier.weight(1f))
                    MetricCard("Perdus", summary.optInt("losses").toString(), Modifier.weight(1f))
                }
            }
            item {
                val hitRate = if (summary.isNull("hit_rate")) "—"
                    else "%.1f%%".format(summary.optDouble("hit_rate") * 100.0)
                val roi = if (summary.isNull("roi_percent")) "Non calculable"
                    else "%.1f%%".format(summary.optDouble("roi_percent"))
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        Text("Mesures observées", style = MaterialTheme.typography.titleMedium)
                        Text("Taux de réussite : $hitRate")
                        Text("Sélections avec cote réelle : ${summary.optInt("priced")}")
                        Text("ROI : $roi")
                        Text("Profit : ${if (summary.isNull("profit_units")) "Non calculable" else "%.2f unités".format(summary.optDouble("profit_units"))}")
                        Text("Le ROI n'est calculé que sur les sélections avec une cote réelle enregistrée.",
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            item { Text("Performances par marché", style = MaterialTheme.typography.titleLarge) }
            if (byMarket.length() == 0) item {
                EmptyState("Aucun résultat par marché", "Les premiers pronostics doivent être réglés avant de produire des statistiques.")
            }
            items(byMarket.length()) { index ->
                val row = byMarket.optJSONObject(index) ?: JSONObject()
                val hit = if (row.isNull("hit_rate")) "—" else "%.1f%%".format(row.optDouble("hit_rate") * 100.0)
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(row.optString("market"), style = MaterialTheme.typography.titleMedium)
                        Text("${row.optInt("wins")} gagnés / ${row.optInt("settled")} réglés · réussite $hit")
                        Text("Cotes enregistrées : ${row.optInt("priced")}")
                        ProbabilityRow("Taux de réussite", row.optDouble("hit_rate"))
                    }
                }
            }
            item { Text("Derniers pronostics réglés", style = MaterialTheme.typography.titleLarge) }
            if (recentItems.length() == 0) item {
                EmptyState("Aucun pronostic réglé", "Les résultats apparaîtront ici après le règlement des sélections.")
            }
            items(recentItems.length()) { index ->
                val row = recentItems.optJSONObject(index) ?: JSONObject()
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text("${row.optString("home_team")} — ${row.optString("away_team")}",
                            style = MaterialTheme.typography.titleMedium)
                        Text("${row.optString("competition")} · ${row.optString("market")} · ${row.optString("selection")}")
                        Text("Score ${row.optString("score")} · ${row.optString("outcome").uppercase()}",
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}

@Composable
private fun SettingsScreen(
    apiBase: String,
    onApiBase: (String) -> Unit,
    apiToken: String,
    onApiToken: (String) -> Unit,
    connectionStatus: String,
    refreshedAt: String,
    syncStatus: String,
    notificationsEnabled: Boolean,
    onNotificationsChange: (Boolean) -> Unit,
    onTest: () -> Unit,
    onSync: () -> Unit
) {
    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Text("Paramètres et diagnostic", style = MaterialTheme.typography.headlineSmall)
            OutlinedTextField(
                apiBase, onApiBase, modifier = Modifier.fillMaxWidth(),
                label = { Text("URL de l'API") }, singleLine = true
            )
            OutlinedTextField(
                apiToken, onApiToken, modifier = Modifier.fillMaxWidth(),
                label = { Text("Jeton API (non affiché)") },
                visualTransformation = PasswordVisualTransformation(), singleLine = true
            )
            Text("Le jeton est chiffré avec Android Keystore et séparé du cache des matchs.",
                style = MaterialTheme.typography.bodySmall)
            Button(onClick = onTest, modifier = Modifier.fillMaxWidth()) {
                Text("Tester la connexion et charger les données")
            }
            OutlinedButton(onClick = onSync, modifier = Modifier.fillMaxWidth()) {
                Text("Synchroniser le cache hors ligne")
            }
        }
        item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Diagnostic", style = MaterialTheme.typography.titleMedium)
                    Text("API : $connectionStatus")
                    Text("Dernière actualisation : ${refreshedAt.ifBlank { "aucune" }}")
                    Text("Synchronisation : $syncStatus")
                    Text("Application : UB200 Android · 1.3.0")
                }
            }
        }
        item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp)) {
                    Text("Notifications", style = MaterialTheme.typography.titleMedium)
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("Activer les alertes de match")
                        Switch(checked = notificationsEnabled, onCheckedChange = onNotificationsChange)
                    }
                    Text(
                        "Rappels planifiés toutes les 15 minutes pour les matchs dans l'heure à venir. Android peut demander l'autorisation de notification.",
                        style = MaterialTheme.typography.bodySmall
                    )
                }
            }
        }
    }
}

@Composable
private fun PromotionPanel() {
    val context = LocalContext.current
    var adultConfirmed by remember { mutableStateOf(false) }
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFFFFF7E8))
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            Text("COMMUNAUTÉ UB200", color = Color(0xFF80551A),
                style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
            Text("Retrouvez les analyses et actualités sur UB200 Nation.",
                style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold,
                color = Color(0xFF30220A))
            Button(
                onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://t.me/UB200Nation"))) },
                modifier = Modifier.fillMaxWidth()
            ) { Text("Rejoindre le canal Telegram") }
            HorizontalDivider(color = Color(0xFFEADFCB))
            Text("PARTENAIRE · 1xBet", style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.Bold, color = Color(0xFF30220A))
            if (!adultConfirmed) {
                Text("L'offre partenaire est réservée aux personnes âgées de 18 ans ou plus.",
                    style = MaterialTheme.typography.bodyMedium, color = Color(0xFF6D6252))
                OutlinedButton(
                    onClick = { adultConfirmed = true },
                    modifier = Modifier.fillMaxWidth()
                ) { Text("J'ai 18 ans ou plus — afficher l'offre") }
            } else {
                Text("Bonus de bienvenue annoncé : 200 % (selon les conditions de l'opérateur).",
                    style = MaterialTheme.typography.bodyMedium, color = Color(0xFF30220A))
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween) {
                    Column {
                        Text("Code promo à l'inscription", style = MaterialTheme.typography.bodySmall)
                        Text("UB200", style = MaterialTheme.typography.headlineSmall,
                            fontWeight = FontWeight.ExtraBold, color = Color(0xFF073B2E))
                    }
                    OutlinedButton(onClick = {
                        context.getSystemService(ClipboardManager::class.java).setPrimaryClip(
                            ClipData.newPlainText("Code promo UB200", "UB200")
                        )
                    }) { Text("Copier le code") }
                }
                OutlinedButton(
                    onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://reffpa.com/L?tag=d_436289m_97c_&site=436289&ad=97"))) },
                    modifier = Modifier.fillMaxWidth()
                ) { Text("S'inscrire via le lien partenaire") }
                Text("L'inscription via ce lien permet de soutenir UB200 Nation. Bonus soumis aux conditions de l'opérateur. Les paris comportent un risque de perte ; aucun pronostic ni bonus ne garantit un gain. Jouez de façon responsable.",
                    style = MaterialTheme.typography.bodySmall, color = Color(0xFF6D6252))
            }
        }
    }
}

@Composable
private fun FixtureCard(fixture: Fixture, onClick: () -> Unit) {
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color.White),
        elevation = CardDefaults.cardElevation(defaultElevation = 2.dp)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Surface(shape = RoundedCornerShape(7.dp), color = Color(0xFFDCEFE5)) {
                    Text(fixture.competition.ifBlank { "MATCH" }, Modifier.padding(horizontal = 9.dp, vertical = 5.dp),
                        style = MaterialTheme.typography.labelSmall, color = Color(0xFF145C47), fontWeight = FontWeight.Bold)
                }
                Text(formatKickoff(fixture.kickoff), style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(9.dp)) {
                Surface(shape = RoundedCornerShape(9.dp), color = Color(0xFFF0F4F1), modifier = Modifier.size(34.dp)) {
                    Box(contentAlignment = Alignment.Center) { Text(fixture.home.take(1).uppercase(), fontWeight = FontWeight.Bold, color = Color(0xFF145C47)) }
                }
                Text(fixture.home, modifier = Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                Text("VS", color = Color(0xFF8A9891), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                Text(fixture.away, modifier = Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                Surface(shape = RoundedCornerShape(9.dp), color = Color(0xFFF0F4F1), modifier = Modifier.size(34.dp)) {
                    Box(contentAlignment = Alignment.Center) { Text(fixture.away.take(1).uppercase(), fontWeight = FontWeight.Bold, color = Color(0xFF145C47)) }
                }
            }
            HorizontalDivider(color = Color(0xFFEAF0EC))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(if (fixture.homeScore != null && fixture.awayScore != null) "Score : ${fixture.homeScore} - ${fixture.awayScore}" else fixture.status.replace("_", " ").uppercase(),
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("ANALYSER  ›", color = Color(0xFF145C47), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            }
        }
    }
}

@Composable
private fun MetricCard(label: String, value: String, modifier: Modifier = Modifier) {
    Card(modifier = modifier, shape = RoundedCornerShape(17.dp),
        colors = CardDefaults.cardColors(containerColor = Color.White),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)) {
        Column(Modifier.padding(13.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text(
                value,
                style = if (value.length > 10) MaterialTheme.typography.bodyLarge
                    else MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.ExtraBold,
                color = Color(0xFF073B2E),
                maxLines = 2
            )
            Text(label, style = MaterialTheme.typography.labelSmall, color = Color(0xFF64736C))
        }
    }
}

@Composable
private fun ProbabilityRow(label: String, probability: Double) {
    val safe = probability.coerceIn(0.0, 1.0)
    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(label)
            Text("${(safe * 100).toInt()} %")
        }
        LinearProgressIndicator(progress = safe.toFloat(), modifier = Modifier.fillMaxWidth(),
            color = Color(0xFF16845D), trackColor = Color(0xFFE3ECE7))
    }
}

@Composable
private fun StatusCard(title: String, detail: String, positive: Boolean) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = if (positive) MaterialTheme.colorScheme.primaryContainer
                else MaterialTheme.colorScheme.surfaceVariant
        )
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            Text(detail, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

@Composable
private fun EmptyState(title: String, detail: String) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            Text(detail, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

private fun JSONArray.joinStrings(): String =
    (0 until length()).joinToString(" · ") { optString(it) }.ifBlank { "Historique insuffisant" }
