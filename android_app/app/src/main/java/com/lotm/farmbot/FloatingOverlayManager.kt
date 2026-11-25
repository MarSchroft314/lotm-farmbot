package com.lotm.farmbot

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.PixelFormat
import android.provider.Settings
import android.view.ContextThemeWrapper
import android.view.Gravity
import android.view.LayoutInflater
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.TextView
import android.widget.Toast
import kotlin.math.abs

class FloatingOverlayManager(
    private val context: Context,
    private val onModeSelected: (BotRunMode) -> Unit,
    private val onCloseRequested: () -> Unit,
) {
    private val windowManager = context.getSystemService(Context.WINDOW_SERVICE) as WindowManager
    private var rootView: View? = null
    private var params: WindowManager.LayoutParams? = null
    private var isExpanded = true

    private var dotView: View? = null
    private var statusPill: TextView? = null
    private var toggleBtn: TextView? = null
    private var bodyView: View? = null
    private var detailText: TextView? = null

    private val busListener = { refreshUi() }

    val isShowing: Boolean
        get() = rootView != null

    @SuppressLint("ClickableViewAccessibility", "InflateParams")
    fun show(): Boolean {
        if (!Settings.canDrawOverlays(context)) {
            BotLogBus.log("Overlay permission not granted yet")
            return false
        }
        if (rootView != null) {
            refreshUi()
            return true
        }
        val themed = ContextThemeWrapper(context, R.style.Theme_LotmFarmBot)
        val view = LayoutInflater.from(themed).inflate(R.layout.overlay_controls, null)
        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = 24
            y = 140
        }

        dotView = view.findViewById(R.id.overlayDot)
        statusPill = view.findViewById(R.id.overlayStatusPill)
        toggleBtn = view.findViewById(R.id.btnOverlayToggle)
        bodyView = view.findViewById(R.id.overlayBody)
        detailText = view.findViewById(R.id.overlayDetail)

        val header = view.findViewById<View>(R.id.overlayHeader)
        var startX = 0
        var startY = 0
        var touchStartX = 0f
        var touchStartY = 0f
        var moved = false

        header.setOnTouchListener { _, ev ->
            val p = params ?: return@setOnTouchListener false
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    startX = p.x
                    startY = p.y
                    touchStartX = ev.rawX
                    touchStartY = ev.rawY
                    moved = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (ev.rawX - touchStartX).toInt()
                    val dy = (ev.rawY - touchStartY).toInt()
                    if (abs(dx) > 10 || abs(dy) > 10) moved = true
                    p.x = (startX + dx).coerceAtLeast(0)
                    p.y = (startY + dy).coerceAtLeast(0)
                    try {
                        windowManager.updateViewLayout(view, p)
                    } catch (_: Throwable) {
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (!moved) toggleExpand()
                    true
                }
                else -> false
            }
        }

        toggleBtn?.setOnClickListener { toggleExpand() }
        view.findViewById<View>(R.id.btnOverlayFarm).setOnClickListener {
            if (!LotmAccessibilityService.isReady) {
                Toast.makeText(context, "Enable Accessibility permission in LOTM Farm Bot first", Toast.LENGTH_SHORT).show()
                openMainApp()
                return@setOnClickListener
            }
            onModeSelected(BotRunMode.FARM)
        }
        view.findViewById<View>(R.id.btnOverlayQuiz).setOnClickListener {
            if (!LotmAccessibilityService.isReady) {
                Toast.makeText(context, "Enable Accessibility permission in LOTM Farm Bot first", Toast.LENGTH_SHORT).show()
                openMainApp()
                return@setOnClickListener
            }
            onModeSelected(BotRunMode.QUIZ_AUTO)
        }
        view.findViewById<View>(R.id.btnOverlayWatch).setOnClickListener {
            onModeSelected(BotRunMode.QUIZ_WATCH)
        }
        view.findViewById<View>(R.id.btnOverlayStop).setOnClickListener {
            onModeSelected(BotRunMode.IDLE)
        }
        view.findViewById<View>(R.id.btnOverlayClose).setOnClickListener {
            onCloseRequested()
        }

        return try {
            windowManager.addView(view, lp)
            rootView = view
            params = lp
            BotLogBus.addListener(busListener)
            BotLogBus.updateStatus { it.copy(overlayVisible = true) }
            refreshUi()
            true
        } catch (t: Throwable) {
            BotLogBus.log("Failed to show overlay: ${t.message}")
            false
        }
    }

    fun hide() {
        BotLogBus.removeListener(busListener)
        val view = rootView
        rootView = null
        params = null
        if (view != null) {
            try {
                windowManager.removeView(view)
            } catch (_: Throwable) {
            }
        }
        BotLogBus.updateStatus { it.copy(overlayVisible = false) }
    }

    private fun toggleExpand() {
        isExpanded = !isExpanded
        bodyView?.visibility = if (isExpanded) View.VISIBLE else View.GONE
        toggleBtn?.text = if (isExpanded) "▾" else "▸"
    }

    private fun openMainApp() {
        val i = Intent(context, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        }
        context.startActivity(i)
    }

    private fun refreshUi() {
        val st = BotLogBus.status
        val dotRes = when (st.runningMode) {
            BotRunMode.FARM -> R.drawable.dot_farm
            BotRunMode.QUIZ_AUTO, BotRunMode.QUIZ_WATCH -> R.drawable.dot_quiz
            BotRunMode.IDLE -> R.drawable.dot_idle
        }
        dotView?.setBackgroundResource(dotRes)
        statusPill?.text = when (st.runningMode) {
            BotRunMode.IDLE -> "Idle"
            BotRunMode.FARM -> if (st.wave > 0) "Farm W${st.wave}" else "Farm"
            BotRunMode.QUIZ_AUTO -> "Quiz ${st.answered}Q"
            BotRunMode.QUIZ_WATCH -> "Watch"
        }
        detailText?.text = when {
            !st.hasProjection -> "Capture inactive — tap Launch in app"
            st.lastAction.isNotEmpty() -> st.lastAction
            st.runningMode == BotRunMode.IDLE -> "Ready · Mistakes: ${st.mistakes}"
            else -> "${st.modeLabel} · ${"%.1f".format(st.fps)} fps"
        }
    }
}
