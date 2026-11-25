package com.lotm.farmbot

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.accessibility.AccessibilityEvent
import kotlin.math.abs

class LotmAccessibilityService : AccessibilityService() {

    companion object {
        @Volatile
        var instance: LotmAccessibilityService? = null
            private set

        val isReady: Boolean
            get() = instance != null

        private const val WATCHDOG_MS = 1200L
    }

    private val lock = Any()
    private val mainHandler = Handler(Looper.getMainLooper())

    private var holding = false
    private var activeStroke: GestureDescription.StrokeDescription? = null
    private var strokeRunning = false
    private var anchorX = 0f
    private var anchorY = 0f
    private var targetX = 0f
    private var targetY = 0f
    private var lastEndX = 0f
    private var lastEndY = 0f
    private var segDurationMs = 160L
    private var lastCmdMs = 0L
    private var pendingTap: Pair<Float, Float>? = null

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        BotLogBus.log("Accessibility gesture service connected")
    }

    override fun onUnbind(intent: android.content.Intent?): Boolean {
        releaseJoystick()
        instance = null
        BotLogBus.log("Accessibility gesture service disconnected")
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        releaseJoystick()
        instance = null
        super.onDestroy()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Not needed; gestures are dispatched on demand.
    }

    override fun onInterrupt() {
        releaseJoystick()
    }

    fun dispatchTap(x: Float, y: Float): Boolean {
        val sx = x.coerceAtLeast(1f)
        val sy = y.coerceAtLeast(1f)
        synchronized(lock) {
            if (strokeRunning && activeStroke != null) {
                holding = false
                pendingTap = sx to sy
                return true
            }
            holding = false
            activeStroke = null
            strokeRunning = false
            pendingTap = null
        }
        return sendTapGesture(sx, sy)
    }

    fun holdJoystick(ax: Float, ay: Float, tx: Float, ty: Float, durationMs: Long = 280L): Boolean {
        val startNew: Boolean
        val curLastX: Float
        val curLastY: Float
        synchronized(lock) {
            anchorX = ax.coerceAtLeast(1f)
            anchorY = ay.coerceAtLeast(1f)
            targetX = tx.coerceAtLeast(1f)
            targetY = ty.coerceAtLeast(1f)
            pendingTap = null
            segDurationMs = durationMs.coerceIn(110L, 260L)
            lastCmdMs = SystemClock.uptimeMillis()
            holding = true
            if (strokeRunning) {
                return true
            }
            startNew = (activeStroke == null)
            curLastX = lastEndX
            curLastY = lastEndY
            strokeRunning = true
        }
        return if (startNew) {
            dispatchInitialStroke(anchorX, anchorY, targetX, targetY, segDurationMs)
        } else {
            dispatchContinueStroke(curLastX, curLastY, targetX, targetY, segDurationMs, willContinue = true)
        }
    }

    fun releaseJoystick() {
        val strokeToRelease: GestureDescription.StrokeDescription?
        val x: Float
        val y: Float
        val running: Boolean
        synchronized(lock) {
            holding = false
            strokeToRelease = activeStroke
            x = lastEndX
            y = lastEndY
            running = strokeRunning
        }
        if (!running && strokeToRelease != null) {
            dispatchContinueStroke(x, y, x, y, 40L, willContinue = false)
        }
    }

    private fun buildPath(x0: Float, y0: Float, x1: Float, y1: Float): Path {
        val path = Path()
        path.moveTo(x0, y0)
        // Android ignores empty paths or tiny degenerate lines on some devices; nudge 0.5px if identical.
        if (abs(x1 - x0) < 0.25f && abs(y1 - y0) < 0.25f) {
            path.lineTo(x0 + 0.5f, y0)
        } else {
            path.lineTo(x1, y1)
        }
        return path
    }

    private fun dispatchInitialStroke(
        ax: Float,
        ay: Float,
        tx: Float,
        ty: Float,
        dur: Long,
    ): Boolean {
        val path = buildPath(ax, ay, tx, ty)
        val stroke = try {
            GestureDescription.StrokeDescription(path, 0L, dur, true)
        } catch (_: Throwable) {
            synchronized(lock) { strokeRunning = false; activeStroke = null }
            return false
        }
        synchronized(lock) {
            activeStroke = stroke
            lastEndX = tx
            lastEndY = ty
        }
        val desc = GestureDescription.Builder().addStroke(stroke).build()
        val ok = dispatchGesture(desc, strokeCallback, mainHandler)
        if (!ok) {
            synchronized(lock) { strokeRunning = false; activeStroke = null }
        }
        return ok
    }

    private fun dispatchContinueStroke(
        fromX: Float,
        fromY: Float,
        toX: Float,
        toY: Float,
        dur: Long,
        willContinue: Boolean,
    ): Boolean {
        val prev = synchronized(lock) { activeStroke } ?: run {
            synchronized(lock) { strokeRunning = false }
            return false
        }
        val next = try {
            prev.continueStroke(buildPath(fromX, fromY, toX, toY), 0L, dur, willContinue)
        } catch (_: Throwable) {
            synchronized(lock) {
                activeStroke = null
                strokeRunning = false
            }
            return if (willContinue) {
                dispatchInitialStroke(anchorX, anchorY, toX, toY, dur)
            } else {
                false
            }
        }
        synchronized(lock) {
            activeStroke = if (willContinue) next else null
            strokeRunning = true
            lastEndX = toX
            lastEndY = toY
        }
        val desc = GestureDescription.Builder().addStroke(next).build()
        val ok = dispatchGesture(desc, strokeCallback, mainHandler)
        if (!ok) {
            synchronized(lock) {
                activeStroke = null
                strokeRunning = false
            }
        }
        return ok
    }

    private fun sendTapGesture(x: Float, y: Float): Boolean {
        val path = Path().apply {
            moveTo(x, y)
            lineTo(x + 0.5f, y + 0.5f)
        }
        val stroke = GestureDescription.StrokeDescription(path, 0L, 55L)
        val desc = GestureDescription.Builder().addStroke(stroke).build()
        return dispatchGesture(desc, null, mainHandler)
    }

    private val strokeCallback = object : GestureResultCallback() {
        override fun onCompleted(gestureDescription: GestureDescription?) {
            val tapNow: Pair<Float, Float>?
            val keepHolding: Boolean
            val prevX: Float
            val prevY: Float
            val nextX: Float
            val nextY: Float
            val dur: Long
            val hasActive: Boolean
            synchronized(lock) {
                strokeRunning = false
                hasActive = (activeStroke != null)
                val expired = (SystemClock.uptimeMillis() - lastCmdMs) > WATCHDOG_MS
                if (expired) holding = false
                keepHolding = holding && hasActive
                prevX = lastEndX
                prevY = lastEndY
                nextX = targetX
                nextY = targetY
                dur = segDurationMs
                tapNow = if (!keepHolding && !hasActive) pendingTap.also { pendingTap = null } else null
            }

            if (tapNow != null) {
                sendTapGesture(tapNow.first, tapNow.second)
                return
            }

            if (keepHolding) {
                dispatchContinueStroke(prevX, prevY, nextX, nextY, dur, willContinue = true)
            } else if (hasActive) {
                // Release the held virtual finger cleanly; pendingTap (if any) fires right after this finishes.
                dispatchContinueStroke(prevX, prevY, prevX, prevY, 35L, willContinue = false)
            }
        }

        override fun onCancelled(gestureDescription: GestureDescription?) {
            val tapNow: Pair<Float, Float>?
            synchronized(lock) {
                strokeRunning = false
                activeStroke = null
                holding = false
                tapNow = pendingTap
                pendingTap = null
            }
            if (tapNow != null) {
                sendTapGesture(tapNow.first, tapNow.second)
            }
        }
    }
}
