package com.lotm.farmbot

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.lotm.farmbot.nightfall.BulletFilter
import com.lotm.farmbot.nightfall.CamTracker
import com.lotm.farmbot.nightfall.ChestMemory
import com.lotm.farmbot.nightfall.ColorMath
import com.lotm.farmbot.nightfall.MapBounds
import com.lotm.farmbot.nightfall.NightfallPlanner
import com.lotm.farmbot.nightfall.NightfallVision
import com.lotm.farmbot.nightfall.ObstacleMemory
import com.lotm.farmbot.nightfall.PickupMemory
import com.lotm.farmbot.nightfall.Pt2
import com.lotm.farmbot.nightfall.ScreenClassifier
import com.lotm.farmbot.nightfall.TouchController
import com.lotm.farmbot.quiz.QuizOcr
import com.lotm.farmbot.quiz.QuizSession
import com.lotm.farmbot.quiz.QuizStore
import com.lotm.farmbot.quiz.QuizVisuals
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.io.File
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

class BotForegroundService : Service() {

    companion object {
        const val ACTION_START_PROJECTION = "com.lotm.farmbot.ACTION_START_PROJECTION"
        const val ACTION_SHOW_OVERLAY = "com.lotm.farmbot.ACTION_SHOW_OVERLAY"
        const val ACTION_HIDE_OVERLAY = "com.lotm.farmbot.ACTION_HIDE_OVERLAY"
        const val ACTION_SET_MODE = "com.lotm.farmbot.ACTION_SET_MODE"
        const val ACTION_RELOAD_SETTINGS = "com.lotm.farmbot.ACTION_RELOAD_SETTINGS"
        const val ACTION_STOP_SERVICE = "com.lotm.farmbot.ACTION_STOP_SERVICE"

        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_RESULT_DATA = "result_data"
        const val EXTRA_SHOW_OVERLAY = "show_overlay"
        const val EXTRA_INITIAL_MODE = "initial_mode"
        const val EXTRA_MODE = "mode"

        private const val CHANNEL_ID = "lotm_farmbot_channel"
        private const val NOTIF_ID = 1001

        fun startWithProjection(
            context: Context,
            resultCode: Int,
            data: Intent,
            showOverlay: Boolean = true,
            initialMode: BotRunMode = BotRunMode.IDLE,
        ) {
            val intent = Intent(context, BotForegroundService::class.java).apply {
                action = ACTION_START_PROJECTION
                putExtra(EXTRA_RESULT_CODE, resultCode)
                putExtra(EXTRA_RESULT_DATA, data)
                putExtra(EXTRA_SHOW_OVERLAY, showOverlay)
                putExtra(EXTRA_INITIAL_MODE, initialMode.name)
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun sendMode(context: Context, mode: BotRunMode) {
            val intent = Intent(context, BotForegroundService::class.java).apply {
                action = ACTION_SET_MODE
                putExtra(EXTRA_MODE, mode.name)
            }
            context.startService(intent)
        }

        fun showOverlay(context: Context) {
            val intent = Intent(context, BotForegroundService::class.java).apply {
                action = ACTION_SHOW_OVERLAY
            }
            context.startService(intent)
        }

        fun reloadSettings(context: Context) {
            val intent = Intent(context, BotForegroundService::class.java).apply {
                action = ACTION_RELOAD_SETTINGS
            }
            try {
                context.startService(intent)
            } catch (_: Throwable) {
            }
        }

        fun stopService(context: Context) {
            val intent = Intent(context, BotForegroundService::class.java).apply {
                action = ACTION_STOP_SERVICE
            }
            try {
                context.startService(intent)
            } catch (_: Throwable) {
                context.stopService(Intent(context, BotForegroundService::class.java))
            }
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private lateinit var settings: BotSettings
    private lateinit var captureManager: ScreenCaptureManager
    private lateinit var overlayManager: FloatingOverlayManager
    private lateinit var quizStore: QuizStore
    private lateinit var quizOcr: QuizOcr
    private lateinit var quizSession: QuizSession
    private val touch = TouchController()

    private var workerJob: Job? = null
    @Volatile
    private var currentMode: BotRunMode = BotRunMode.IDLE
    private var isForegroundStarted = false

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        settings = BotSettings(this)
        captureManager = ScreenCaptureManager(this)
        overlayManager = FloatingOverlayManager(
            context = this,
            onModeSelected = { mode -> setRunMode(mode) },
            onCloseRequested = {
                setRunMode(BotRunMode.IDLE)
                overlayManager.hide()
                updateNotification("Idle (overlay closed)")
            },
        )
        val cfg = settings.load()
        quizStore = QuizStore(
            dbFile = File(filesDir, "quiz_db.json"),
            mistakesFile = File(filesDir, "quiz_mistakes.json"),
            seedAssetOpener = { assets.open("quiz_db.json") },
        )
        quizOcr = QuizOcr(scale = 1.5f)
        quizSession = QuizSession(
            store = quizStore,
            online = cfg.quizOnline,
            onlineMode = cfg.quizOnlineMode,
            apiKey = cfg.quizApiKey,
            logger = { msg -> BotLogBus.log(msg) },
        )
        BotLogBus.updateStatus {
            it.copy(
                mistakes = quizStore.mistakes.count { m -> !m.mastered },
                mastered = quizStore.mistakes.count { m -> m.mastered },
            )
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val action = intent?.action
        if (action == ACTION_STOP_SERVICE) {
            shutdownAll()
            stopSelf()
            return START_NOT_STICKY
        }
        when (action) {
            ACTION_START_PROJECTION -> {
                val resCode = intent.getIntExtra(EXTRA_RESULT_CODE, Int.MIN_VALUE)
                val resData: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(EXTRA_RESULT_DATA)
                }
                val showOv = intent.getBooleanExtra(EXTRA_SHOW_OVERLAY, true)
                val initModeName = intent.getStringExtra(EXTRA_INITIAL_MODE) ?: BotRunMode.IDLE.name
                val initMode = runCatching { BotRunMode.valueOf(initModeName) }.getOrDefault(BotRunMode.IDLE)
                if (resCode != Int.MIN_VALUE && resData != null) {
                    ensureForeground("Starting capture...")
                    val ok = captureManager.start(resCode, resData)
                    if (ok && showOv) {
                        overlayManager.show()
                    }
                    updateNotification(if (ok) "Overlay ready" else "Capture init failed")
                    if (ok && initMode != BotRunMode.IDLE) {
                        setRunMode(initMode)
                    }
                } else if (!isForegroundStarted) {
                    stopSelf()
                }
            }
            ACTION_SHOW_OVERLAY -> {
                if (isForegroundStarted) ensureForeground("Ready")
                overlayManager.show()
            }
            ACTION_HIDE_OVERLAY -> {
                setRunMode(BotRunMode.IDLE)
                overlayManager.hide()
            }
            ACTION_SET_MODE -> {
                val name = intent.getStringExtra(EXTRA_MODE) ?: BotRunMode.IDLE.name
                val target = runCatching { BotRunMode.valueOf(name) }.getOrDefault(BotRunMode.IDLE)
                setRunMode(target)
            }
            ACTION_RELOAD_SETTINGS -> {
                val cfg = settings.load()
                quizStore.reload()
                quizSession.online = cfg.quizOnline
                quizSession.onlineMode = cfg.quizOnlineMode
                quizSession.apiKey = cfg.quizApiKey
                syncQuizStats(BotLogBus.status.lastAction, BotLogBus.status.fps)
            }
            else -> {
                if (!isForegroundStarted) stopSelf()
            }
        }
        return START_NOT_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        shutdownAll()
        super.onDestroy()
    }

    private fun shutdownAll() {
        workerJob?.cancel()
        workerJob = null
        currentMode = BotRunMode.IDLE
        isForegroundStarted = false
        touch.release()
        overlayManager.hide()
        captureManager.release()
        quizOcr.close()
        scope.cancel()
        BotLogBus.updateStatus {
            it.copy(
                runningMode = BotRunMode.IDLE,
                modeLabel = "Stopped",
                hasProjection = false,
                overlayVisible = false,
                fps = 0f,
                lastAction = "Service stopped",
            )
        }
        BotLogBus.log("Bot service stopped cleanly")
    }

    private fun setRunMode(mode: BotRunMode) {
        if (currentMode == mode && workerJob?.isActive == true) return
        workerJob?.cancel()
        workerJob = null
        touch.release()
        currentMode = mode

        if (mode == BotRunMode.IDLE) {
            BotLogBus.updateStatus {
                it.copy(runningMode = BotRunMode.IDLE, modeLabel = "Idle", fps = 0f, lastAction = "Idle")
            }
            updateNotification("Idle")
            BotLogBus.log("Mode -> Idle")
            return
        }

        if (!captureManager.isReady) {
            BotLogBus.log("Screen capture not active — grant Screen Capture in app first")
            BotLogBus.updateStatus {
                it.copy(runningMode = BotRunMode.IDLE, modeLabel = "No capture", lastAction = "Need screen capture")
            }
            currentMode = BotRunMode.IDLE
            return
        }

        BotLogBus.updateStatus {
            it.copy(runningMode = mode, modeLabel = mode.label, lastAction = "Starting ${mode.label}")
        }
        updateNotification("Running: ${mode.label}")
        BotLogBus.log("Mode -> ${mode.label}")

        workerJob = scope.launch {
            when (mode) {
                BotRunMode.FARM -> runNightfallLoop()
                BotRunMode.QUIZ_AUTO -> runQuizLoop(watchOnly = false)
                BotRunMode.QUIZ_WATCH -> runQuizLoop(watchOnly = true)
                BotRunMode.IDLE -> Unit
            }
        }
    }

    private suspend fun runQuizLoop(watchOnly: Boolean) {
        var frames = 0
        var fpsWindowStart = SystemClock.uptimeMillis()
        var fps = 0f
        var seenQuiz = false
        var nonQuizStreak = 0
        val cfg0 = settings.load()
        quizSession.online = cfg0.quizOnline
        quizSession.onlineMode = cfg0.quizOnlineMode
        quizSession.apiKey = cfg0.quizApiKey

        if (watchOnly) {
            BotLogBus.log("[QUIZ WATCH] Passive recorder active (mistakes=${quizStore.mistakes.size}, db=${quizStore.db.size})")
        } else {
            BotLogBus.log("[QUIZ AUTO] Solver active (db=${quizStore.db.size}, online=${cfg0.quizOnline})")
        }

        while (scope.isActive && currentMode != BotRunMode.IDLE) {
            val t0Ms = SystemClock.uptimeMillis()
            val bmp = captureManager.captureBitmap()
            if (bmp == null) {
                delay(200L)
                continue
            }
            try {
                val cfg = settings.load()
                quizSession.online = cfg.quizOnline
                quizSession.onlineMode = cfg.quizOnlineMode
                quizSession.apiKey = cfg.quizApiKey

                val w0 = bmp.width
                val h0 = bmp.height
                val pixels = ColorMath.bitmapToPixels(bmp)
                val nowSec = SystemClock.uptimeMillis() / 1000.0
                val (okQ, cys) = QuizVisuals.isQuizScreen(pixels, w0, h0)

                if (okQ) {
                    seenQuiz = true
                    nonQuizStreak = 0
                    val ocrScan = quizOcr.scan(bmp)
                    val res = quizSession.step(
                        pixels = pixels,
                        w = w0,
                        h = h0,
                        ocrScan = ocrScan,
                        nowSec = nowSec,
                        watchOnly = watchOnly,
                        cysOpt = cys,
                    ) { cx, cy ->
                        if (!watchOnly) {
                            touch.tap(captureManager.toDisplayX(cx), captureManager.toDisplayY(cy))
                        }
                    }
                    syncQuizStats("Quiz: $res", fps)
                } else if (seenQuiz) {
                    nonQuizStreak++
                    if (nonQuizStreak >= 8) {
                        BotLogBus.log("[QUIZ] Quiz pack completed (answered=${quizSession.answered}, mistakes=${quizSession.mistakesRecorded})")
                        seenQuiz = false
                        nonQuizStreak = 0
                        if (!watchOnly) {
                            syncQuizStats("Quiz complete", fps)
                        } else {
                            BotLogBus.log("[QUIZ WATCH] Waiting for next quiz pack...")
                        }
                    }
                }

                frames++
                val dtFps = SystemClock.uptimeMillis() - fpsWindowStart
                if (dtFps >= 1000L) {
                    fps = frames * 1000f / max(1L, dtFps)
                    frames = 0
                    fpsWindowStart = SystemClock.uptimeMillis()
                    syncQuizStats(if (okQ) "Divination active" else if (watchOnly) "Watching..." else "Scanning for quiz...", fps)
                }
            } catch (t: Throwable) {
                BotLogBus.log("Quiz tick error: ${t.message}")
            } finally {
                if (!bmp.isRecycled) bmp.recycle()
            }
            val elapsed = SystemClock.uptimeMillis() - t0Ms
            delay(max(80L, 350L - elapsed))
        }
    }

    private suspend fun runNightfallLoop() {
        NightfallVision.resetStrip()
        var cfg = settings.load()
        var pl = NightfallPlanner(NightfallPlanner.makeCfg(cfg.style, cfg.lootPriority))
        val cam = CamTracker()
        val mem = PickupMemory()
        val cmem = ChestMemory()
        val mb = MapBounds()
        val bf = BulletFilter()
        val om = ObstacleMemory()

        var runs = 0
        var waveAdvances = 0
        var nextArmed = false
        var nextSeenN = 0
        var nextGoneN = 0
        var lastWaveAdv = nowSec()
        var lastPickWaveTs = -99.0
        var lastGiveup = -99.0
        var lastDialog = 0.0
        var lastNext = 0.0
        var farSince: Double? = null
        var nextSeenSince: Double? = null
        var lastSkill = -999.0
        var skillsUsed = 0
        var badCam = 0
        val mh = ArrayDeque<Pair<Double, Float>>()
        var lastStuck = 0.0
        var escV: Pt2? = null
        var escUntil = 0.0
        var lastV: Pt2? = null
        var lastLog = 0.0
        var lastGuardLog = -99.0
        var runT0 = nowSec()

        var frames = 0
        var fpsStartMs = SystemClock.uptimeMillis()
        var fps = 0f
        var noHudStreak = 0

        BotLogBus.log("Nightfall Farm started | style=${cfg.style} | loot=${cfg.lootPriority} | booster=${cfg.booster}")

        while (scope.isActive && currentMode == BotRunMode.FARM) {
            val tickStartMs = SystemClock.uptimeMillis()
            val bmp: Bitmap? = captureManager.captureBitmap()
            if (bmp == null) {
                delay(150L)
                continue
            }

            try {
                val newCfg = settings.load()
                if (newCfg.style != cfg.style || newCfg.lootPriority != cfg.lootPriority) {
                    pl = NightfallPlanner(NightfallPlanner.makeCfg(newCfg.style, newCfg.lootPriority))
                    BotLogBus.log("Updated planner style=${newCfg.style}, loot=${newCfg.lootPriority}")
                }
                cfg = newCfg
                val isAggr = isAggresiveStyle(cfg.style)
                quizSession.online = cfg.quizOnline
                quizSession.onlineMode = cfg.quizOnlineMode
                quizSession.apiKey = cfg.quizApiKey
                val prefer = if (cfg.booster == "damage") {
                    listOf("damage", "critdmg", "crit", "health")
                } else {
                    listOf(cfg.booster)
                }

                val w0 = bmp.width
                val h0 = bmp.height
                val dispW = captureManager.displayWidth.toFloat()
                val dispH = captureManager.displayHeight.toFloat()
                val pixels = ColorMath.bitmapToPixels(bmp)
                val now = nowSec()

                // 1. Random Divination Quiz check (takes priority before screen dialogs so NEXT QUESTION gold pill isn't misclicked)
                if (cfg.quizEnabled) {
                    val (okQ, cys) = QuizVisuals.isQuizScreen(pixels, w0, h0)
                    if (okQ) {
                        noHudStreak = 0
                        touch.release()
                        cam.reset(); mem.reset(); cmem.reset(); mb.reset(); om.reset(); pl.resetRun()
                        val ocrScan = quizOcr.scan(bmp)
                        val qRes = quizSession.step(
                            pixels = pixels,
                            w = w0,
                            h = h0,
                            ocrScan = ocrScan,
                            nowSec = now,
                            watchOnly = false,
                            cysOpt = cys,
                        ) { cx, cy ->
                            touch.tap(captureManager.toDisplayX(cx), captureManager.toDisplayY(cy))
                        }
                        syncQuizStats("Divination ($qRes)", fps)
                        delay(350L)
                        continue
                    }
                }

                // 2. Dialog / Menu classifier
                val scr = ScreenClassifier.classify(pixels, w0, h0, prefer = prefer)
                if (scr.gold != null && now - quizSession.lastSeenQuizTs < 25.0) {
                    val ocrScan = quizOcr.scan(bmp)
                    if (!QuizVisuals.isSafePostQuizGold(ocrScan, h0)) {
                        noHudStreak = 0
                        touch.release()
                        quizSession.lastSeenQuizTs = now
                        if (now - lastGuardLog > 5.0) {
                            BotLogBus.log("[QUIZ] Post-divination summary guard (protecting coins)")
                            lastGuardLog = now
                        }
                        BotLogBus.updateStatus { it.copy(modeLabel = "Quiz Coin Guard", lastAction = "Waiting post-quiz") }
                        delay(1400L)
                        continue
                    }
                }

                if (scr.any) {
                    noHudStreak = 0
                    touch.release()
                    cam.reset(); mem.reset(); cmem.reset(); mb.reset(); om.reset(); pl.resetRun()
                    if (now - lastDialog >= 1.6) {
                        val k = scr.scale
                        fun tapScr(p: Pair<Float, Float>, label: String) {
                            touch.tap(captureManager.toDisplayX(p.first * k), captureManager.toDisplayY(p.second * k))
                            lastDialog = nowSec()
                            BotLogBus.log("tap $label")
                            BotLogBus.updateStatus { it.copy(lastAction = "Tap $label") }
                        }
                        when {
                            scr.pick != null -> {
                                tapScr(scr.pick, "card ${scr.pickName.uppercase()} (${scr.nCards} cards)")
                                if (now - lastPickWaveTs > 20.0) {
                                    waveAdvances += 1
                                    nextArmed = false; nextSeenN = 0; nextGoneN = 0
                                    lastWaveAdv = now
                                    lastPickWaveTs = now
                                }
                            }
                            scr.revive != null -> {
                                scr.giveup?.let { gu ->
                                    tapScr(gu, "GIVE UP")
                                    lastGiveup = now
                                    runs += 1
                                    BotLogBus.log("Run #$runs ended after ${(now - runT0).toInt()}s, waves cleared=$waveAdvances")
                                    waveAdvances = 0; nextArmed = false; nextSeenN = 0; nextGoneN = 0
                                    lastWaveAdv = now
                                    lastSkill = -999.0
                                }
                            }
                            scr.gold != null -> {
                                tapScr(scr.gold, "BEGIN / Continue")
                                runT0 = now
                                waveAdvances = 0; nextArmed = false; nextSeenN = 0; nextGoneN = 0
                                lastWaveAdv = now
                                lastSkill = -999.0
                            }
                            scr.giveup != null && now - lastGiveup < 40.0 -> {
                                tapScr(scr.giveup, "LEAVE / Post-giveup")
                            }
                        }
                    }
                    BotLogBus.updateStatus {
                        it.copy(modeLabel = "Menu / Dialog", runs = runs, wave = 1 + waveAdvances, fps = fps)
                    }
                    delay(400L)
                    continue
                }

                // 3. Nightfall Arena Vision
                val sc = NightfallVision.analyze(pixels, w0, h0)
                if (!sc.hudOk) {
                    noHudStreak++
                    if (noHudStreak < 3) {
                        delay(180L)
                        continue
                    }
                    touch.release()
                    cam.reset(); mem.reset(); cmem.reset(); mb.reset(); om.reset(); pl.resetRun()
                    BotLogBus.updateStatus {
                        it.copy(modeLabel = "No HUD", runs = runs, wave = 1 + waveAdvances, fps = fps, lastAction = "Waiting for Nightfall HUD")
                    }
                    delay(650L)
                    continue
                }
                noHudStreak = 0

                // 4. Tracking & Memory Update
                cam.update(sc.trackGray, sc.trackW, sc.trackH)
                val isMoving = touch.isHolding
                if (isMoving && !cam.ok) {
                    badCam++
                    if (badCam >= 8) {
                        mem.reset(); cmem.reset(); mb.reset(); om.reset(); pl.resetRun()
                        badCam = 0
                    }
                } else if (cam.ok) {
                    badCam = 0
                }

                val vis = sc.gems + sc.items + sc.hearts
                val kinds = List(sc.gems.size) { "xp" } + List(sc.items.size) { "gold" } + List(sc.hearts.size) { "heart" }
                mem.update(vis, kinds, cam.c, sc.player, sc.w, sc.h, now)
                sc.cam = cam.c
                val (gMem, gKinds) = mem.screenItems(cam.c)
                sc.gemsMem = gMem
                sc.gemsKinds = gKinds
                sc.gemsVis = mem.seenMask(now)
                cmem.update(sc.chest, sc.chestSrc, cam.c, sc.player, sc.w, sc.h, now)
                sc.chestMem = cmem.screenPositions(cam.c)
                if (cam.ok || !isMoving) {
                    mb.update(sc.voidMask, cam.c, sc.w, sc.h)
                }
                sc.bounds = mb.screen(cam.c)
                bf.filter(sc, cam.c, cam.ok, now)
                sc.obstacles = om.screenPositions(cam.c, now)

                // 5. Wave Progression & Next Wave Button
                var goFar = false
                val effTapNext = cfg.tapNextWave || isAggr
                if (effTapNext) {
                    if (sc.nextBtn != null && now - lastNext > 4.0) {
                        nextSeenSince = nextSeenSince ?: now
                        var sweepNearby = false
                        val isLf = pl.cfg.lootPriority == "loot_first"
                        val grace = if (isAggr) 3.5 else if (isLf) 12.0 else 8.0
                        val sweepR = if (isLf) 380f else 260f
                        val maxGd = if (isLf) 0.9f else 0.8f
                        if (now - nextSeenSince!! < grace && (sc.hpFrac == null || sc.hpFrac >= pl.cfg.hpBoldMin) && vis.isNotEmpty()) {
                            val nearV = vis.filter { (it - sc.player).norm() < sweepR }
                            if (nearV.isNotEmpty()) {
                                val minGd = pl.dangerAt(sc, nearV, sc.enemies).min()
                                val minEd = if (sc.enemies.isNotEmpty()) sc.enemies.minOf { (it - sc.player).norm() } else 1e9f
                                if ((sc.enemies.size < 10 || minEd > 110f) && minGd < maxGd) {
                                    sweepNearby = true
                                }
                            }
                        }
                        if (sweepNearby) {
                            farSince = null
                        } else {
                            farSince = farSince ?: now
                            val cl = if (sc.enemies.size >= 3) NightfallPlanner.clusterFocal(sc.enemies, sc.player) else null
                            val farEnough = cl == null || (cl - sc.player).norm() >= pl.cfg.rFar * 0.9f
                            val farLim = if (isAggr) 3.0 else 5.0
                            if (farEnough || now - farSince!! > farLim) {
                                touch.tap(captureManager.toDisplayX(sc.nextBtn.x * sc.scale), captureManager.toDisplayY(sc.nextBtn.y * sc.scale))
                                waveAdvances += 1
                                BotLogBus.log("tap Next Wave (#$waveAdvances)")
                                lastNext = now
                                farSince = null
                                nextSeenSince = null
                                continue
                            }
                            goFar = true
                        }
                    } else {
                        farSince = null
                        nextSeenSince = null
                    }
                } else {
                    farSince = null
                    nextSeenSince = null
                    if (sc.nextBtn != null) {
                        nextSeenN++
                        nextGoneN = 0
                        if (nextSeenN >= 3) nextArmed = true
                    } else {
                        nextSeenN = 0
                        if (nextArmed) {
                            nextGoneN++
                            if (nextGoneN >= 3 && now - lastWaveAdv > 8.0) {
                                waveAdvances += 1
                                nextArmed = false
                                nextGoneN = 0
                                lastWaveAdv = now
                                BotLogBus.log("wave -> ${1 + waveAdvances} (auto-continued)")
                            }
                        }
                    }
                }
                val wave = 1 + waveAdvances

                // 6. Stuck detection & lateral slide
                if (isMoving && cam.ok && lastV != null) {
                    mh.addLast(now to cam.shift.norm())
                } else {
                    mh.clear()
                }
                while (mh.isNotEmpty() && now - mh.first().first > 1.2) mh.removeFirst()
                if (mh.size >= 4 && (mh.last().first - mh.first().first) >= 0.85 && mh.sumOf { it.second.toDouble() } < 5.0 && now - lastStuck > 1.5) {
                    lastStuck = now
                    mh.clear()
                    touch.release()
                    val lv = lastV!!
                    om.add(sc.player + lv * 30f, cam.c, now)
                    sc.obstacles = om.screenPositions(cam.c, now)
                    val side = Pt2(-lv.y, lv.x)
                    val dg = pl.dangerAt(sc, listOf(sc.player + side * 55f, sc.player - side * 55f), sc.enemies)
                    escV = if (dg[0] <= dg[1]) side else Pt2(-side.x, -side.y)
                    escUntil = now + 0.9
                    pl.prevDirIdx = null
                    pl.flip(now)
                    BotLogBus.log("STUCK -> remembering obstacle, sliding sideways")
                }

                // 7. Bottom-right Skill (Gale Volley / Rewrite Fate)
                val skCd = if (isAggr) 2.5 else 4.0
                val skMinE = if (isAggr) 2 else 3
                if (cfg.skillEnabled && now - lastSkill >= skCd && wave >= cfg.skillMinWave) {
                    val near = sc.mmDots.count { (it - sc.player).norm() <= 260f }
                    val lowHpTrig = sc.hpFrac != null && sc.hpFrac < (if (isAggr) 0.75f else 0.65f) && near >= (if (isAggr) 1 else 2)
                    if (sc.skillReady && (near >= skMinE || sc.boss != null || lowHpTrig)) {
                        val sp = sc.skillPos
                        if (sp != null) {
                            touch.tap(captureManager.toDisplayX(sp.x * sc.scale), captureManager.toDisplayY(sp.y * sc.scale))
                        } else {
                            touch.tap(dispW - 0.142f * dispW, dispH - 0.159f * dispW)
                        }
                        lastSkill = now
                        skillsUsed++
                        val chg = ((sc.skillCharge ?: 0f) * 100).toInt()
                        BotLogBus.log("tap SKILL (#$skillsUsed) wave~$wave near=$near chg=$chg%")
                        delay(120L)
                        continue
                    }
                }

                // 8. Planner + Joystick Control
                pl.bold = wave < (if (isAggr) 20 else 16)
                var (v, modeStr) = pl.plan(sc, now, goFar = goFar)
                pl.lootGiveupPos?.let { mem.blacklistNear(it, cam.c, now) }
                pl.chestGiveupPos?.let {
                    cmem.blacklistNear(it, cam.c, now)
                    BotLogBus.log("Giving up chest after ${pl.cfg.chestGiveup.toInt()}s")
                }
                if (v != null && now < escUntil && !pl.urgent) {
                    v = escV
                    modeStr += "!slide"
                }
                lastV = v

                if (v == null) {
                    touch.release()
                } else {
                    val ax = 0.30f * dispW
                    val ay = 0.80f * dispH
                    val rad = 0.10f * dispW
                    val ld = pl.lootDist
                    val closeLoot = ld != null && ld < 32f && !pl.panic && !pl.urgent && sc.enemies.size < 15
                    val fineLoot = ld != null && ld < 48f && !pl.panic
                    val radEff = if (closeLoot) rad * max(0.45f, ld!! / 32f) else rad
                    touch.holdJoystick(ax, ay, ax + v.x * radEff, ay + v.y * radEff, urgent = pl.urgent || fineLoot)
                }

                frames++
                val dtFps = SystemClock.uptimeMillis() - fpsStartMs
                if (dtFps >= 1000L) {
                    fps = frames * 1000f / max(1L, dtFps)
                    frames = 0
                    fpsStartMs = SystemClock.uptimeMillis()
                }
                BotLogBus.updateStatus {
                    it.copy(
                        runningMode = BotRunMode.FARM,
                        modeLabel = modeStr,
                        wave = wave,
                        runs = runs,
                        fps = fps,
                        lastAction = "W$wave $modeStr (${sc.enemies.size}E)",
                    )
                }

                if (now - lastLog > 6.0) {
                    val skStr = when {
                        sc.skillReady -> "RDY"
                        sc.skillCharge != null -> "${(sc.skillCharge * 100).toInt()}%"
                        else -> "-"
                    }
                    BotLogBus.log("W$wave $modeStr | E=${sc.enemies.size} B=${sc.bullets.size} items=${vis.size}/${pl.gemN} sk=$skStr fps=${"%.1f".format(fps)}")
                    lastLog = now
                }
            } catch (t: Throwable) {
                BotLogBus.log("Farm tick error: ${t.message}")
            } finally {
                if (!bmp.isRecycled) bmp.recycle()
            }

            val elapsed = SystemClock.uptimeMillis() - tickStartMs
            val waitTarget = if (pl.urgent) cfg.tickMs / 2 else cfg.tickMs
            val sleepMs = waitTarget - elapsed
            if (sleepMs > 0) delay(sleepMs)
        }
        touch.release()
    }

    private fun syncQuizStats(action: String, fps: Float) {
        val unmastered = quizStore.mistakes.count { !it.mastered }
        val mastered = quizStore.mistakes.count { it.mastered }
        BotLogBus.updateStatus {
            it.copy(
                answered = quizSession.answered,
                correct = quizSession.correct,
                learned = quizSession.learnedCount,
                mistakes = unmastered,
                mastered = mastered,
                fps = fps,
                lastAction = action,
            )
        }
    }

    private fun isAggresiveStyle(style: String): Boolean =
        style.equals("Aggresive", ignoreCase = true) || style.equals("aggressive", ignoreCase = true)

    private fun nowSec(): Double = SystemClock.uptimeMillis() / 1000.0

    private fun ensureForeground(text: String) {
        val notif = buildNotification(text)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ServiceCompat.startForeground(
                this,
                NOTIF_ID,
                notif,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION,
            )
        } else {
            startForeground(NOTIF_ID, notif)
        }
        isForegroundStarted = true
    }

    private fun updateNotification(text: String) {
        val nm = getSystemService(NotificationManager::class.java) ?: return
        nm.notify(NOTIF_ID, buildNotification(text))
    }

    private fun buildNotification(statusText: String): Notification {
        val openIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val stopIntent = PendingIntent.getService(
            this,
            1,
            Intent(this, BotForegroundService::class.java).apply { action = ACTION_STOP_SERVICE },
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher_fg)
            .setContentTitle("LOTM Farm Bot")
            .setContentText(statusText)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(openIntent)
            .addAction(0, "Stop", stopIntent)
            .build()
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(
                CHANNEL_ID,
                "LOTM Farm Bot Service",
                NotificationManager.IMPORTANCE_LOW,
            ).apply {
                description = "Runs Nightfall Farm and Divination Quiz assistant over games."
            }
            getSystemService(NotificationManager::class.java)?.createNotificationChannel(ch)
        }
    }
}
