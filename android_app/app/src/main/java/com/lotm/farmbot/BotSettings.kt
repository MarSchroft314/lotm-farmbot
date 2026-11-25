package com.lotm.farmbot

import android.content.Context
import android.content.SharedPreferences

data class BotConfig(
    val style: String = "Aggresive",
    val lootPriority: String = "loot_first",
    val booster: String = "damage",
    val skillEnabled: Boolean = true,
    val skillMinWave: Int = 1,
    val tapNextWave: Boolean = false,
    val quizEnabled: Boolean = true,
    val quizOnline: Boolean = true,
    val quizOnlineMode: String = "auto",
    val quizApiKey: String = "",
    val tickMs: Long = 250L,
)

class BotSettings(context: Context) {
    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun load(): BotConfig = BotConfig(
        style = prefs.getString(KEY_STYLE, "Aggresive") ?: "Aggresive",
        lootPriority = prefs.getString(KEY_LOOT_PRIORITY, "loot_first") ?: "loot_first",
        booster = prefs.getString(KEY_BOOSTER, "damage") ?: "damage",
        skillEnabled = prefs.getBoolean(KEY_SKILL_ENABLED, true),
        skillMinWave = prefs.getInt(KEY_SKILL_MIN_WAVE, 1).coerceAtLeast(1),
        tapNextWave = prefs.getBoolean(KEY_TAP_NEXT_WAVE, false),
        quizEnabled = prefs.getBoolean(KEY_QUIZ_ENABLED, true),
        quizOnline = prefs.getBoolean(KEY_QUIZ_ONLINE, true),
        quizOnlineMode = prefs.getString(KEY_QUIZ_ONLINE_MODE, "auto") ?: "auto",
        quizApiKey = prefs.getString(KEY_QUIZ_API_KEY, "") ?: "",
        tickMs = prefs.getLong(KEY_TICK_MS, 250L).coerceIn(120L, 1000L),
    )

    fun save(config: BotConfig) {
        prefs.edit()
            .putString(KEY_STYLE, config.style)
            .putString(KEY_LOOT_PRIORITY, config.lootPriority)
            .putString(KEY_BOOSTER, config.booster)
            .putBoolean(KEY_SKILL_ENABLED, config.skillEnabled)
            .putInt(KEY_SKILL_MIN_WAVE, config.skillMinWave.coerceAtLeast(1))
            .putBoolean(KEY_TAP_NEXT_WAVE, config.tapNextWave)
            .putBoolean(KEY_QUIZ_ENABLED, config.quizEnabled)
            .putBoolean(KEY_QUIZ_ONLINE, config.quizOnline)
            .putString(KEY_QUIZ_ONLINE_MODE, config.quizOnlineMode)
            .putString(KEY_QUIZ_API_KEY, config.quizApiKey.trim())
            .putLong(KEY_TICK_MS, config.tickMs.coerceIn(120L, 1000L))
            .apply()
    }

    fun update(transform: (BotConfig) -> BotConfig): BotConfig {
        val next = transform(load())
        save(next)
        return next
    }

    companion object {
        private const val PREFS_NAME = "lotm_bot_prefs"
        private const val KEY_STYLE = "style"
        private const val KEY_LOOT_PRIORITY = "loot_priority"
        private const val KEY_BOOSTER = "booster"
        private const val KEY_SKILL_ENABLED = "skill_enabled"
        private const val KEY_SKILL_MIN_WAVE = "skill_min_wave"
        private const val KEY_TAP_NEXT_WAVE = "tap_next_wave"
        private const val KEY_QUIZ_ENABLED = "quiz_enabled"
        private const val KEY_QUIZ_ONLINE = "quiz_online"
        private const val KEY_QUIZ_ONLINE_MODE = "quiz_online_mode"
        private const val KEY_QUIZ_API_KEY = "quiz_api_key"
        private const val KEY_TICK_MS = "tick_ms"
    }
}
