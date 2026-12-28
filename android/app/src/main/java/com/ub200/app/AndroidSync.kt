package com.ub200.app

import android.content.SharedPreferences
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant
import java.util.UUID

/**
 * Durable Android-side incremental sync.
 *
 * A page is applied to SharedPreferences and committed before its cursor is
 * acknowledged to the server. If the process stops between those operations,
 * replay is idempotent because entity keys and event cursors are stable.
 */
object AndroidSync {

    /** Rebuild the visible fixture list from the last committed offline cache. */
    fun cachedFixtures(prefs: SharedPreferences): List<Fixture> {
        val entities = try {
            JSONObject(prefs.getString("sync_entities", "{}") ?: "{}")
        } catch (_: Exception) {
            JSONObject()
        }
        val teamNames = mutableMapOf<String, String>()
        val keys = entities.keys()
        while (keys.hasNext()) {
            val key = keys.next()
            if (!key.startsWith("team:")) continue
            val row = entities.optJSONObject(key) ?: continue
            val id = row.optString("team_id")
            val name = row.optString("team_name")
            if (id.isNotBlank() && name.isNotBlank()) teamNames[id] = name
        }
        val result = mutableListOf<Fixture>()
        val matchKeys = entities.keys()
        while (matchKeys.hasNext()) {
            val key = matchKeys.next()
            if (!key.startsWith("match:")) continue
            val row = entities.optJSONObject(key) ?: continue
            val id = row.optString("match_id")
            val homeId = row.optString("home_team_id")
            val awayId = row.optString("away_team_id")
            val kickoff = row.optString("kickoff")
            if (id.isBlank() || kickoff.isBlank()) continue
            result.add(
                Fixture(
                    id = id,
                    home = teamNames[homeId] ?: homeId,
                    away = teamNames[awayId] ?: awayId,
                    competition = row.optString("competition_id"),
                    kickoff = kickoff,
                    status = row.optString("status")
                )
            )
        }
        val allowedCompetitions = setOf(
            "PL", "ELC", "BL1", "SA", "PD", "FL1",
            "DED", "PPL", "BSA", "CL", "WC", "EC"
        )
        return result.filter { fixture ->
            fixture.id.startsWith("fd:") &&
                fixture.competition in allowedCompetitions &&
                fixture.status.lowercase() in setOf("scheduled", "not_started", "timed") &&
                runCatching { Instant.parse(fixture.kickoff).isAfter(Instant.now()) }.getOrDefault(false)
        }.sortedBy { it.kickoff }
    }
    suspend fun run(base: String, token: String, prefs: SharedPreferences): String =
        withContext(Dispatchers.IO) {
            val root = base.trim().trimEnd('/')
            require(root.startsWith("https://") ||
                root.startsWith("http://10.0.2.2") ||
                root.startsWith("http://localhost")) {
                "URL API invalide : HTTPS requis en production."
            }
            require(token.isNotBlank()) { "Jeton API requis pour la synchronisation." }

            val deviceId = prefs.getString("sync_device_id", null)
                ?: UUID.randomUUID().toString().also {
                    check(prefs.edit().putString("sync_device_id", it).commit()) {
                        "Impossible d'enregistrer l'identifiant de l'appareil."
                    }
                }
            val entities = try {
                JSONObject(prefs.getString("sync_entities", "{}") ?: "{}")
            } catch (_: Exception) {
                JSONObject()
            }
            var cursor = prefs.getLong("sync_cursor", 0L)
            var applied = 0
            var pages = 0
            var hasMore = true

            while (hasMore) {
                check(++pages <= 100) { "Synchronisation interrompue : trop de pages, relancez-la." }
                val page = request(
                    root + "/api/v1/sync/changes?cursor=" + cursor + "&limit=200",
                    token,
                    "GET"
                )
                val items = page.optJSONArray("items")
                val nextCursor = page.optLong("cursor", cursor)
                if (items != null) {
                    for (i in 0 until items.length()) {
                        val event = items.getJSONObject(i)
                        val id = event.optLong("id", -1L)
                        require(id > cursor) { "Curseur de synchronisation incohérent." }
                        val entityKey = event.optString("entity_type") + ":" +
                            event.optString("entity_id")
                        if (event.optString("operation").equals("DELETE", ignoreCase = true)) {
                            entities.remove(entityKey)
                        } else {
                            entities.put(entityKey, event.opt("payload") ?: JSONObject.NULL)
                        }
                        cursor = id
                        applied++
                    }
                }
                require(nextCursor >= cursor) { "Le serveur a renvoyé un curseur invalide." }
                cursor = nextCursor
                hasMore = page.optBoolean("has_more", false)

                // Commit the cache and cursor before acknowledging this page.
                check(
                    prefs.edit()
                        .putString("sync_entities", entities.toString())
                        .putLong("sync_cursor", cursor)
                        .commit()
                ) { "Échec d'enregistrement local : aucun accusé envoyé au serveur." }

                val ack = JSONObject()
                    .put("device_id", deviceId)
                    .put("cursor", cursor)
                    .put("app_version", "1.2.0")
                request(root + "/api/v1/sync/ack", token, "POST", ack)
            }
            "Synchronisation terminée : $applied changement(s), curseur $cursor. Cache disponible hors ligne."
        }

    private fun request(
        url: String,
        token: String,
        method: String,
        body: JSONObject? = null
    ): JSONObject {
        val connection = URL(url).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = method
            connection.connectTimeout = 12_000
            connection.readTimeout = 20_000
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("Authorization", "Bearer $token")
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json")
                connection.outputStream.use {
                    it.write(body.toString().toByteArray(Charsets.UTF_8))
                }
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val response = stream?.bufferedReader()?.use { it.readText() } ?: "{}"
            if (code !in 200..299) error("Synchronisation API $code : $response")
            return JSONObject(response)
        } finally {
            connection.disconnect()
        }
    }
}
