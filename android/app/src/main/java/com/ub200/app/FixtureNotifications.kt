package com.ub200.app

import android.Manifest
import android.app.Activity
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.ActivityCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.time.Duration
import java.time.Instant
import java.util.concurrent.TimeUnit

class FixtureAlertWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        try {
            val prefs = applicationContext.getSharedPreferences("ub200", Context.MODE_PRIVATE)
            if (!prefs.getBoolean("notifications_enabled", false)) return@withContext Result.success()
            val base = (prefs.getString("base", "https://ub200-api.vercel.app") ?: "").trim().trimEnd('/')
            val token = ApiSecretStore.load(applicationContext)
            if (token.isBlank()) return@withContext Result.retry()

            val connection = URL("$base/api/v1/matches?upcoming_only=true&limit=100")
                .openConnection() as HttpURLConnection
            val body = try {
                connection.connectTimeout = 12_000
                connection.readTimeout = 18_000
                connection.setRequestProperty("Accept", "application/json")
                connection.setRequestProperty("Authorization", "Bearer $token")
                val code = connection.responseCode
                val stream = if (code in 200..299) connection.inputStream else connection.errorStream
                val text = stream?.bufferedReader()?.use { it.readText() } ?: "{}"
                if (code !in 200..299) return@withContext if (code == 401 || code == 403) Result.failure() else Result.retry()
                JSONObject(text).optJSONArray("items")
            } finally {
                connection.disconnect()
            } ?: return@withContext Result.success()

            val now = Instant.now()
            for (index in 0 until body.length()) {
                val match = body.optJSONObject(index) ?: continue
                val kickoffText = match.optString("kickoff")
                val kickoff = try { Instant.parse(kickoffText) } catch (_: Exception) { continue }
                val minutes = Duration.between(now, kickoff).toMinutes()
                if (minutes !in 0..60) continue

                val matchId = match.optString("id")
                if (matchId.isBlank()) continue
                val key = "notified_fixture_$matchId"
                if (prefs.getString(key, null) == kickoffText) continue

                val home = match.optString("home_team", "Équipe domicile")
                val away = match.optString("away_team", "Équipe extérieure")
                val intent = Intent(applicationContext, MainActivity::class.java)
                val pending = PendingIntent.getActivity(
                    applicationContext, matchId.hashCode(), intent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                )
                val notification = NotificationCompat.Builder(applicationContext, FixtureNotifications.CHANNEL_ID)
                    .setSmallIcon(android.R.drawable.ic_dialog_info)
                    .setContentTitle("UB200 · Match bientôt")
                    .setContentText("$home — $away · coup d'envoi dans environ $minutes min")
                    .setStyle(NotificationCompat.BigTextStyle().bigText("$home — $away\nChampionnat : ${match.optString("competition")}\nCoup d'envoi dans environ $minutes minutes."))
                    .setContentIntent(pending)
                    .setAutoCancel(true)
                    .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                    .build()

                try {
                    NotificationManagerCompat.from(applicationContext)
                        .notify(matchId.hashCode(), notification)
                    prefs.edit().putString(key, kickoffText).apply()
                } catch (_: SecurityException) {
                    return@withContext Result.success()
                }
            }
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }
}

object FixtureNotifications {
    const val CHANNEL_ID = "ub200_match_alerts"
    private const val WORK_NAME = "ub200_fixture_alerts"

    fun enable(context: Context) {
        createChannel(context)
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val request = PeriodicWorkRequestBuilder<FixtureAlertWorker>(15, TimeUnit.MINUTES)
            .setConstraints(constraints)
            .build()
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(
            WORK_NAME, ExistingPeriodicWorkPolicy.UPDATE, request
        )
    }

    fun disable(context: Context) {
        WorkManager.getInstance(context).cancelUniqueWork(WORK_NAME)
    }

    fun requestPermission(context: Context) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED
        ) {
            context.findActivity()?.let {
                ActivityCompat.requestPermissions(
                    it, arrayOf(Manifest.permission.POST_NOTIFICATIONS), 2001
                )
            }
        }
    }

    private fun createChannel(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID, "Alertes de matchs UB200", NotificationManager.IMPORTANCE_DEFAULT
            ).apply { description = "Rappels avant le coup d'envoi des rencontres suivies par UB200." }
            context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    private fun Context.findActivity(): Activity? = when (this) {
        is Activity -> this
        is ContextWrapper -> baseContext.findActivity()
        else -> null
    }
}
