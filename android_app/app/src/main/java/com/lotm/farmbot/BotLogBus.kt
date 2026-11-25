package com.lotm.farmbot

import android.os.Handler
import android.os.Looper
import java.text.SimpleDateFormat
import java.util.ArrayDeque
import java.util.Date
import java.util.Locale
import java.util.concurrent.CopyOnWriteArraySet

enum class BotRunMode(val label: String) {
    IDLE("Idle"),
    FARM("Nightfall Farm"),
    QUIZ_AUTO("Auto Quiz"),
    QUIZ_WATCH("Watch Quiz"),
}

data class BotStatusSnapshot(
    val runningMode: BotRunMode = BotRunMode.IDLE,
    val overlayVisible: Boolean = false,
    val hasProjection: Boolean = false,
    val modeLabel: String = "Idle",
    val wave: Int = 0,
    val runs: Int = 0,
    val fps: Float = 0f,
    val answered: Int = 0,
    val correct: Int = 0,
    val learned: Int = 0,
    val mistakes: Int = 0,
    val mastered: Int = 0,
    val lastAction: String = "",
)

object BotLogBus {
    private const val MAX_LINES = 300
    private val lock = Any()
    private val lines = ArrayDeque<String>(MAX_LINES)
    private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)
    private val mainHandler = Handler(Looper.getMainLooper())
    private val listeners = CopyOnWriteArraySet<() -> Unit>()

    @Volatile
    var status: BotStatusSnapshot = BotStatusSnapshot()
        private set

    fun log(msg: String) {
        val clean = msg.trim()
        if (clean.isEmpty()) return
        val stamp = synchronized(timeFmt) { timeFmt.format(Date()) }
        val entry = "[$stamp] $clean"
        synchronized(lock) {
            if (lines.size >= MAX_LINES) {
                lines.removeFirst()
            }
            lines.addLast(entry)
        }
        notifyListeners()
    }

    fun updateStatus(transform: (BotStatusSnapshot) -> BotStatusSnapshot) {
        synchronized(lock) {
            status = transform(status)
        }
        notifyListeners()
    }

    fun snapshotLogs(): List<String> = synchronized(lock) { lines.toList() }

    fun snapshotLogsText(): String = synchronized(lock) { lines.joinToString("\n") }

    fun clearLogs() {
        synchronized(lock) {
            lines.clear()
        }
        notifyListeners()
    }

    fun addListener(listener: () -> Unit) {
        listeners.add(listener)
    }

    fun removeListener(listener: () -> Unit) {
        listeners.remove(listener)
    }

    private fun notifyListeners() {
        if (Looper.myLooper() == Looper.getMainLooper()) {
            listeners.forEach { it() }
        } else {
            mainHandler.post { listeners.forEach { it() } }
        }
    }
}
