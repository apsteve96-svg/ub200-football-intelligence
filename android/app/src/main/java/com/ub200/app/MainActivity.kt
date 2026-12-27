package com.ub200.app

import android.os.Bundle
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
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
                val m = apiGet(apiBase, apiToken, "/api/v1/matches?limit=200")
                val c = apiGet(apiBase, apiToken, "/api/v1/competitions")
                summary = s
                fixtures = parseFixtures(m.optJSONArray("items") ?: JSONArray())
                val compItems = c.optJSONArray("items") ?: JSONArray()
                competitions = (0 until compItems.length()).mapNotNull {
                    compItems.optJSONObject(it)?.optString("code")
                }.distinct().sorted()
                prefs.edit().putString("base", apiBase).apply()
                connectionStatus = "Connectée"
                markRefresh()
            } catch (e: Exception) {
                error = e.message ?: "Connexion impossible"
                connectionStatus = "Échec de connexion"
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
                    Screen.MARKETS -> decision = apiGet(
                        apiBase, apiToken, "/api/v1/matches/${fixture.id}/decision"
                    )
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

    MaterialTheme(
        colorScheme = lightColorScheme(
            primary = androidx.compose.ui.graphics.Color(0xFF125B45),
            secondary = androidx.compose.ui.graphics.Color(0xFFDBA83B),
            background = androidx.compose.ui.graphics.Color(0xFFF5F7F5),
            surface = androidx.compose.ui.graphics.Color.White
        )
    ) {
        Scaffold(
            topBar = {
                TopAppBar(
                    title = {
                        Column {
                            Text("UB200", style = MaterialTheme.typography.titleLarge)
                            Text(screen.title, style = MaterialTheme.typography.labelSmall)
                        }
                    },
                    actions = {
                        if (loading) CircularProgressIndicator(
                            modifier = Modifier.size(22.dp).padding(end = 4.dp),
                            strokeWidth = 2.dp
                        )
                        TextButton(onClick = { loadCore() }) { Text("Actualiser") }
                    }
                )
            },
            bottomBar = {
                NavigationBar {
                    Screen.entries.forEach { item ->
                        NavigationBarItem(
                            selected = screen == item,
                            onClick = {
                                screen = item
                                error = ""
                                if (item == Screen.HOME || item == Screen.MATCHES) {
                                    if (summary == null) loadCore()
                                }
                                if (item == Screen.HISTORY && history == null) loadHistory()
                            },
                            icon = { Text(
                                when (item) {
                                    Screen.HOME -> "⌂"; Screen.MATCHES -> "⚽"
                                    Screen.ANALYSIS -> "▤"; Screen.MARKETS -> "⇄"
                                    Screen.HISTORY -> "▥"; Screen.SETTINGS -> "⚙"
                                }
                            ) },
                            label = { Text(item.title, maxLines = 1) },
                            alwaysShowLabel = false
                        )
                    }
                }
            }
        ) { padding ->
            Column(
                Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                if (error.isNotBlank()) {
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer)) {
                        Text(error, Modifier.padding(12.dp), color = MaterialTheme.colorScheme.onErrorContainer)
                    }
                }
                when (screen) {
                    Screen.HOME -> DashboardScreen(
                        summary, fixtures, connectionStatus, refreshedAt,
                        onOpenMatch = { loadAnalysis(it, Screen.ANALYSIS) },
                        onOpenMatches = { screen = Screen.MATCHES; if (summary == null) loadCore() }
                    )
                    Screen.MATCHES -> MatchesScreen(
                        fixtures, competitions, search, { search = it },
                        competitionFilter, { competitionFilter = it },
                        onOpen = { loadAnalysis(it, Screen.ANALYSIS) }
                    )
                    Screen.ANALYSIS -> AnalysisScreen(
                        selected, analysis, loading,
                        onOpenMarkets = { selected?.let { loadAnalysis(it, Screen.MARKETS) } },
                        onBackToMatches = { screen = Screen.MATCHES }
                    )
                    Screen.MARKETS -> MarketsScreen(
                        selected, decision, loading,
                        onChooseMatch = { screen = Screen.MATCHES }
                    )
                    Screen.HISTORY -> HistoryScreen(history, loading, onRefresh = { loadHistory() })
                    Screen.SETTINGS -> SettingsScreen(
                        apiBase, { apiBase = it },
                        apiToken, { apiToken = it },
                        connectionStatus, refreshedAt, syncStatus,
                        notificationsEnabled,
                        onNotificationsChange = {
                            notificationsEnabled = it
                            prefs.edit().putBoolean("notifications_enabled", it).apply()
                            if (it) {
                                FixtureNotifications.enable(context)
                                FixtureNotifications.requestPermission(context)
                            } else {
                                FixtureNotifications.disable(context)
                            }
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
                                } catch (e: Exception) {
                                    error = e.message ?: "Synchronisation impossible"
                                } finally { loading = false }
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
            Text("Vue d'ensemble", style = MaterialTheme.typography.headlineSmall)
            Text("Données du moteur UB200 · lecture seule", style = MaterialTheme.typography.bodyMedium)
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricCard("Matchs", summary?.optInt("matches")?.toString() ?: "—", Modifier.weight(1f))
                MetricCard("Terminés", summary?.optInt("finished")?.toString() ?: "—", Modifier.weight(1f))
                MetricCard("À venir", summary?.optInt("upcoming")?.toString() ?: "—", Modifier.weight(1f))
            }
        }
        item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("État du service", style = MaterialTheme.typography.titleMedium)
                    Text("API : $connection")
                    Text(if (refreshedAt.isBlank()) "Actualisation : aucune" else "Dernière actualisation : $refreshedAt")
                    Text("Version du modèle : ${summary?.optString("model_version", "—") ?: "—"}",
                        style = MaterialTheme.typography.bodySmall)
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
    competitions: List<String>,
    search: String,
    onSearch: (String) -> Unit,
    selectedCompetition: String,
    onCompetition: (String) -> Unit,
    onOpen: (Fixture) -> Unit
) {
    val filtered = fixtures.filter {
        (selectedCompetition == "Tous" || it.competition == selectedCompetition) &&
            (search.isBlank() || "${it.home} ${it.away} ${it.competition}".contains(search, true))
    }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Text("Calendrier des rencontres", style = MaterialTheme.typography.headlineSmall)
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
        item { Text("${filtered.size} rencontre(s)", style = MaterialTheme.typography.labelLarge) }
        if (filtered.isEmpty()) item {
            EmptyState("Aucun résultat", "Essayez un autre filtre ou une autre recherche.")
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
                item {
                    Text("Probabilités 1X2", style = MaterialTheme.typography.titleMedium)
                    ProbabilityRow("Domicile", probs?.optDouble("home_win") ?: 0.0)
                    ProbabilityRow("Nul", probs?.optDouble("draw") ?: 0.0)
                    ProbabilityRow("Extérieur", probs?.optDouble("away_win") ?: 0.0)
                }
                item {
                    Text("Buts attendus (xG du modèle)", style = MaterialTheme.typography.titleMedium)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        MetricCard("Domicile", "%.2f".format(goals?.optDouble("home") ?: 0.0), Modifier.weight(1f))
                        MetricCard("Extérieur", "%.2f".format(goals?.optDouble("away") ?: 0.0), Modifier.weight(1f))
                    }
                }
                item {
                    Text("Autres marchés calculés", style = MaterialTheme.typography.titleMedium)
                    ProbabilityRow("Les deux équipes marquent", probs?.optDouble("btts") ?: 0.0)
                    ProbabilityRow("Plus de 2,5 buts", probs?.optDouble("over_25") ?: 0.0)
                    Text(
                        "Ces probabilités ne signifient pas que les marchés ont passé les contrôles de validation.",
                        style = MaterialTheme.typography.bodySmall
                    )
                }
                item {
                    StatusCard(
                        "Contexte avancé à compléter",
                        "La version actuelle ne fournit pas encore une synthèse H2H, les tirs, corners, cartons, ni les absences/blessures vérifiées. Ces informations ne sont pas simulées et ne sont pas utilisées comme facteurs confirmés.",
                        false
                    )
                }
                item {
                    Button(onClick = onOpenMarkets, modifier = Modifier.fillMaxWidth()) {
                        Text("Comparer les marchés et les cotes")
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
        if (decision != null) {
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
                    "Aucune mise n'est exécutée. Le comparateur présente des estimations et peut refuser toute sélection lorsque les données ou la validation sont insuffisantes.",
                    style = MaterialTheme.typography.bodySmall
                )
            }
        } else if (!loading && selected != null) {
            item {
                EmptyState(
                    "Aucune décision enregistrée disponible",
                    "Le moteur ne possède peut-être pas encore de prédiction pré-match et de probabilités persistées pour cette rencontre."
                )
            }
        }
    }
}

@Composable
private fun HistoryScreen(data: JSONObject?, loading: Boolean, onRefresh: () -> Unit) {
    val summary = data?.optJSONObject("summary")
    val byMarket = data?.optJSONArray("by_market") ?: JSONArray()
    val recentItems = data?.optJSONArray("items") ?: JSONArray()
    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("Historique et performances", style = MaterialTheme.typography.headlineSmall)
                TextButton(onClick = onRefresh) { Text("Actualiser") }
            }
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
                    Text("Application : UB200 Android · ${BuildConfig.VERSION_NAME}")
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
        item {
            val context = androidx.compose.ui.platform.LocalContext.current
            val clipboard = context.getSystemService(ClipboardManager::class.java)
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Communauté UB200", style = MaterialTheme.typography.titleMedium)
                    Text("Rejoignez le canal officiel pour suivre les actualités et analyses.")
                    Button(
                        onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://t.me/UB200Nation"))) },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Rejoindre le canal Telegram") }
                }
            }
        }
        item {
            val context = androidx.compose.ui.platform.LocalContext.current
            val clipboard = context.getSystemService(ClipboardManager::class.java)
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Offre partenaire 1xBet", style = MaterialTheme.typography.titleMedium)
                    Text("Code promo : UB200", style = MaterialTheme.typography.titleLarge)
                    OutlinedButton(
                        onClick = {
                            clipboard.setPrimaryClip(ClipData.newPlainText("Code promo UB200", "UB200"))
                            Toast.makeText(context, "Code UB200 copié", Toast.LENGTH_SHORT).show()
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Copier le code promo") }
                    Button(
                        onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://reffpa.com/L?tag=d_436289m_97c_&site=436289&ad=97"))) },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Ouvrir le lien d'inscription 1xBet") }
                    Text(
                        "Bonus de bienvenue annoncé : jusqu'à 200 %, selon les conditions, l'éligibilité et les règles de 1xBet. Vérifiez les conditions officielles avant toute inscription.",
                        style = MaterialTheme.typography.bodySmall
                    )
                    Text(
                        "18+ uniquement. Les paris comportent un risque de perte financière. Jouez de manière responsable ; aucun pronostic UB200 ne garantit un gain.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error
                    )
                }
            }
        }
    }
}

@Composable
private fun FixtureCard(fixture: Fixture, onClick: () -> Unit) {
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(fixture.competition, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                Text(formatKickoff(fixture.kickoff), style = MaterialTheme.typography.labelMedium)
            }
            Text("${fixture.home}  —  ${fixture.away}", style = MaterialTheme.typography.titleMedium)
            Text(
                if (fixture.homeScore != null && fixture.awayScore != null)
                    "Score : ${fixture.homeScore} - ${fixture.awayScore} · ${fixture.status}"
                else fixture.status,
                style = MaterialTheme.typography.bodySmall
            )
        }
    }
}

@Composable
private fun MetricCard(label: String, value: String, modifier: Modifier = Modifier) {
    Card(modifier = modifier) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(value, style = MaterialTheme.typography.headlineSmall)
            Text(label, style = MaterialTheme.typography.labelSmall)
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
        LinearProgressIndicator(progress = safe.toFloat(), modifier = Modifier.fillMaxWidth())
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
