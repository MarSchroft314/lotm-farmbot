package com.lotm.farmbot

import android.Manifest
import android.accessibilityservice.AccessibilityServiceInfo
import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.LayoutInflater
import android.view.View
import android.view.accessibility.AccessibilityManager
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.widget.SwitchCompat
import androidx.core.content.ContextCompat
import com.lotm.farmbot.quiz.QuizStore
import java.io.File

class MainActivity : AppCompatActivity() {

    private lateinit var settings: BotSettings
    private lateinit var quizStore: QuizStore

    private lateinit var txtHeaderStatus: TextView
    private lateinit var txtDbBadge: TextView

    private lateinit var lblTabControl: TextView
    private lateinit var lblTabMistakes: TextView
    private lateinit var lblTabLogs: TextView
    private lateinit var indControl: View
    private lateinit var indMistakes: View
    private lateinit var indLogs: View

    private lateinit var panelControl: View
    private lateinit var panelMistakes: View
    private lateinit var panelLogs: View

    private lateinit var badgeAcc: TextView
    private lateinit var badgeOverlay: TextView
    private lateinit var badgeCapture: TextView
    private lateinit var rowNotifPermission: View

    private lateinit var spStyle: Spinner
    private lateinit var spLoot: Spinner
    private lateinit var spBooster: Spinner
    private lateinit var spOnlineMode: Spinner
    private lateinit var swSkill: SwitchCompat
    private lateinit var etSkillWave: EditText
    private lateinit var swTapNextWave: SwitchCompat
    private lateinit var swQuizEnabled: SwitchCompat
    private lateinit var swQuizOnline: SwitchCompat
    private lateinit var etApiKey: EditText

    private lateinit var txtMistakesSummary: TextView
    private lateinit var txtMistakesEmpty: TextView
    private lateinit var mistakesContainer: LinearLayout

    private lateinit var cbAutoScroll: CheckBox
    private lateinit var scrollLogs: ScrollView
    private lateinit var txtLogs: TextView

    private var bindingControls = false
    private var pendingModeAfterCapture: BotRunMode = BotRunMode.IDLE

    private val styleOptions = listOf("Aggresive", "greedy", "balanced", "safe")
    private val lootOptions = listOf("loot_first", "balanced")
    private val boosterOptions = listOf("damage", "health", "crit", "critdmg")
    private val onlineModeOptions = listOf("auto", "always")

    private val projectionLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
            val data = res.data
            if (res.resultCode == Activity.RESULT_OK && data != null) {
                BotForegroundService.startWithProjection(
                    context = this,
                    resultCode = res.resultCode,
                    data = data,
                    showOverlay = true,
                    initialMode = pendingModeAfterCapture,
                )
                pendingModeAfterCapture = BotRunMode.IDLE
                Toast.makeText(this, "Overlay ready — switch to LOTM Companion!", Toast.LENGTH_SHORT).show()
            } else {
                pendingModeAfterCapture = BotRunMode.IDLE
                Toast.makeText(this, "Screen capture permission cancelled", Toast.LENGTH_SHORT).show()
            }
        }

    private val notifLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) {
            refreshPermissionBadges()
        }

    private val busListener = { refreshLiveState() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        settings = BotSettings(this)
        quizStore = QuizStore(
            dbFile = File(filesDir, "quiz_db.json"),
            mistakesFile = File(filesDir, "quiz_mistakes.json"),
            seedAssetOpener = { assets.open("quiz_db.json") },
        )

        bindViews()
        setupTabs()
        setupControlHandlers()
        setupMistakesHandlers()
        setupLogsHandlers()
        loadSettingsIntoUi()
        selectTab(0)
    }

    override fun onResume() {
        super.onResume()
        BotLogBus.addListener(busListener)
        quizStore.reload()
        refreshPermissionBadges()
        refreshLiveState()
        refreshMistakesUi()
    }

    override fun onPause() {
        saveUiSettings(notifyService = true)
        BotLogBus.removeListener(busListener)
        super.onPause()
    }

    private fun bindViews() {
        txtHeaderStatus = findViewById(R.id.txtHeaderStatus)
        txtDbBadge = findViewById(R.id.txtDbBadge)

        lblTabControl = findViewById(R.id.lblTabControl)
        lblTabMistakes = findViewById(R.id.lblTabMistakes)
        lblTabLogs = findViewById(R.id.lblTabLogs)
        indControl = findViewById(R.id.indControl)
        indMistakes = findViewById(R.id.indMistakes)
        indLogs = findViewById(R.id.indLogs)

        panelControl = findViewById(R.id.panelControl)
        panelMistakes = findViewById(R.id.panelMistakes)
        panelLogs = findViewById(R.id.panelLogs)

        badgeAcc = findViewById(R.id.badgeAcc)
        badgeOverlay = findViewById(R.id.badgeOverlay)
        badgeCapture = findViewById(R.id.badgeCapture)
        rowNotifPermission = findViewById(R.id.rowNotifPermission)

        spStyle = findViewById(R.id.spStyle)
        spLoot = findViewById(R.id.spLoot)
        spBooster = findViewById(R.id.spBooster)
        spOnlineMode = findViewById(R.id.spOnlineMode)
        swSkill = findViewById(R.id.swSkill)
        etSkillWave = findViewById(R.id.etSkillWave)
        swTapNextWave = findViewById(R.id.swTapNextWave)
        swQuizEnabled = findViewById(R.id.swQuizEnabled)
        swQuizOnline = findViewById(R.id.swQuizOnline)
        etApiKey = findViewById(R.id.etApiKey)

        txtMistakesSummary = findViewById(R.id.txtMistakesSummary)
        txtMistakesEmpty = findViewById(R.id.txtMistakesEmpty)
        mistakesContainer = findViewById(R.id.mistakesContainer)

        cbAutoScroll = findViewById(R.id.cbAutoScroll)
        scrollLogs = findViewById(R.id.scrollLogs)
        txtLogs = findViewById(R.id.txtLogs)
    }

    private fun setupTabs() {
        findViewById<View>(R.id.btnTabControl).setOnClickListener { selectTab(0) }
        findViewById<View>(R.id.btnTabMistakes).setOnClickListener {
            selectTab(1)
            quizStore.reload()
            refreshMistakesUi()
        }
        findViewById<View>(R.id.btnTabLogs).setOnClickListener {
            selectTab(2)
            refreshLogsUi()
        }
    }

    private fun selectTab(idx: Int) {
        val gold = ContextCompat.getColor(this, R.color.gold)
        val muted = ContextCompat.getColor(this, R.color.muted)
        val transp = android.graphics.Color.TRANSPARENT

        panelControl.visibility = if (idx == 0) View.VISIBLE else View.GONE
        panelMistakes.visibility = if (idx == 1) View.VISIBLE else View.GONE
        panelLogs.visibility = if (idx == 2) View.VISIBLE else View.GONE

        lblTabControl.setTextColor(if (idx == 0) gold else muted)
        lblTabMistakes.setTextColor(if (idx == 1) gold else muted)
        lblTabLogs.setTextColor(if (idx == 2) gold else muted)

        indControl.setBackgroundColor(if (idx == 0) gold else transp)
        indMistakes.setBackgroundColor(if (idx == 1) gold else transp)
        indLogs.setBackgroundColor(if (idx == 2) gold else transp)
    }

    private fun setupControlHandlers() {
        findViewById<View>(R.id.btnGrantAcc).setOnClickListener {
            Toast.makeText(
                this,
                "Find \"LOTM Farm Bot Touch Control\" under Downloaded/Installed services and enable it.",
                Toast.LENGTH_LONG,
            ).show()
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }

        findViewById<View>(R.id.btnGrantOverlay).setOnClickListener {
            val uri = Uri.parse("package:$packageName")
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, uri))
        }

        findViewById<View>(R.id.btnGrantCapture).setOnClickListener {
            requestCapture(BotRunMode.IDLE)
        }

        findViewById<View>(R.id.btnGrantNotif).setOnClickListener {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                notifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }

        findViewById<View>(R.id.btnLaunchOverlay).setOnClickListener {
            saveUiSettings(notifyService = true)
            launchOverlayFlow(BotRunMode.IDLE)
        }

        findViewById<View>(R.id.btnModeFarm).setOnClickListener {
            saveUiSettings(notifyService = true)
            startModeFlow(BotRunMode.FARM, needsTouch = true)
        }

        findViewById<View>(R.id.btnModeQuiz).setOnClickListener {
            saveUiSettings(notifyService = true)
            startModeFlow(BotRunMode.QUIZ_AUTO, needsTouch = true)
        }

        findViewById<View>(R.id.btnModeWatch).setOnClickListener {
            saveUiSettings(notifyService = true)
            startModeFlow(BotRunMode.QUIZ_WATCH, needsTouch = false)
        }

        findViewById<View>(R.id.btnModeStop).setOnClickListener {
            if (BotLogBus.status.hasProjection) {
                BotForegroundService.sendMode(this, BotRunMode.IDLE)
            } else {
                stopService(Intent(this, BotForegroundService::class.java))
            }
        }

        bindSpinner(spStyle, styleOptions)
        bindSpinner(spLoot, lootOptions)
        bindSpinner(spBooster, boosterOptions)
        bindSpinner(spOnlineMode, onlineModeOptions)

        val switchListener = { _: View, _: Boolean ->
            if (!bindingControls) saveUiSettings(notifyService = true)
        }
        swSkill.setOnCheckedChangeListener(switchListener)
        swTapNextWave.setOnCheckedChangeListener(switchListener)
        swQuizEnabled.setOnCheckedChangeListener(switchListener)
        swQuizOnline.setOnCheckedChangeListener(switchListener)

        findViewById<View>(R.id.btnSaveKey).setOnClickListener {
            saveUiSettings(notifyService = true)
            Toast.makeText(this, "Settings saved", Toast.LENGTH_SHORT).show()
        }
    }

    private fun launchOverlayFlow(initialMode: BotRunMode) {
        if (!Settings.canDrawOverlays(this)) {
            Toast.makeText(this, "Please allow Display Over Other Apps first", Toast.LENGTH_SHORT).show()
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            return
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            notifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (BotLogBus.status.hasProjection) {
            BotForegroundService.showOverlay(this)
            if (initialMode != BotRunMode.IDLE) {
                BotForegroundService.sendMode(this, initialMode)
            }
            Toast.makeText(this, "Floating overlay is visible — open LOTM Companion", Toast.LENGTH_SHORT).show()
        } else {
            requestCapture(initialMode)
        }
    }

    private fun startModeFlow(mode: BotRunMode, needsTouch: Boolean) {
        if (needsTouch && !isAccessibilityEnabled()) {
            Toast.makeText(this, "Enable Accessibility permission first for auto touch!", Toast.LENGTH_LONG).show()
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            return
        }
        launchOverlayFlow(mode)
    }

    private fun requestCapture(initialMode: BotRunMode) {
        pendingModeAfterCapture = initialMode
        val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        projectionLauncher.launch(mgr.createScreenCaptureIntent())
    }

    private fun bindSpinner(spinner: Spinner, items: List<String>) {
        val adapter = ArrayAdapter(this, R.layout.spinner_item, items).apply {
            setDropDownViewResource(R.layout.spinner_dropdown_item)
        }
        spinner.adapter = adapter
        spinner.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (!bindingControls) saveUiSettings(notifyService = true)
            }

            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
        }
    }

    private fun loadSettingsIntoUi() {
        bindingControls = true
        val cfg = settings.load()
        spStyle.setSelection(styleOptions.indexOf(cfg.style).coerceAtLeast(0))
        spLoot.setSelection(lootOptions.indexOf(cfg.lootPriority).coerceAtLeast(0))
        spBooster.setSelection(boosterOptions.indexOf(cfg.booster).coerceAtLeast(0))
        spOnlineMode.setSelection(onlineModeOptions.indexOf(cfg.quizOnlineMode).coerceAtLeast(0))
        swSkill.isChecked = cfg.skillEnabled
        etSkillWave.setText(cfg.skillMinWave.toString())
        swTapNextWave.isChecked = cfg.tapNextWave
        swQuizEnabled.isChecked = cfg.quizEnabled
        swQuizOnline.isChecked = cfg.quizOnline
        etApiKey.setText(cfg.quizApiKey)
        bindingControls = false
    }

    private fun saveUiSettings(notifyService: Boolean) {
        val skillWave = etSkillWave.text.toString().trim().toIntOrNull()?.coerceAtLeast(1) ?: 1
        settings.save(
            BotConfig(
                style = styleOptions.getOrElse(spStyle.selectedItemPosition) { "greedy" },
                lootPriority = lootOptions.getOrElse(spLoot.selectedItemPosition) { "loot_first" },
                booster = boosterOptions.getOrElse(spBooster.selectedItemPosition) { "damage" },
                skillEnabled = swSkill.isChecked,
                skillMinWave = skillWave,
                tapNextWave = swTapNextWave.isChecked,
                quizEnabled = swQuizEnabled.isChecked,
                quizOnline = swQuizOnline.isChecked,
                quizOnlineMode = onlineModeOptions.getOrElse(spOnlineMode.selectedItemPosition) { "auto" },
                quizApiKey = etApiKey.text.toString().trim(),
            )
        )
        if (notifyService && BotLogBus.status.hasProjection) {
            BotForegroundService.reloadSettings(this)
        }
    }

    private fun setupMistakesHandlers() {
        findViewById<View>(R.id.btnMistakesRefresh).setOnClickListener {
            quizStore.reload()
            refreshMistakesUi()
            refreshLiveState()
        }
        findViewById<View>(R.id.btnMistakesExport).setOnClickListener {
            val json = quizStore.exportMistakesJson()
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("lotm_quiz_mistakes.json", json))
            Toast.makeText(this, "Copied ${quizStore.mistakes.size} mistake records to clipboard", Toast.LENGTH_SHORT).show()
        }
        findViewById<View>(R.id.btnMistakesClear).setOnClickListener {
            AlertDialog.Builder(this)
                .setTitle("Clear recorded mistakes?")
                .setMessage("This clears the recorded mistake cards list. Verified quiz memory stays intact.")
                .setPositiveButton("Clear") { _, _ ->
                    quizStore.clearMistakes()
                    if (BotLogBus.status.hasProjection) {
                        BotForegroundService.reloadSettings(this)
                    }
                    refreshMistakesUi()
                    refreshLiveState()
                }
                .setNegativeButton("Cancel", null)
                .show()
        }
    }

    private fun refreshMistakesUi() {
        val list = quizStore.mistakes.asReversed()
        val unmastered = list.count { !it.mastered }
        val mastered = list.count { it.mastered }
        txtMistakesSummary.text = "Total: ${list.size}  |  Unmastered: $unmastered  |  Mastered: $mastered"
        txtMistakesEmpty.visibility = if (list.isEmpty()) View.VISIBLE else View.GONE

        mistakesContainer.removeAllViews()
        val inf = LayoutInflater.from(this)
        val red = ContextCompat.getColor(this, R.color.red)
        val green = ContextCompat.getColor(this, R.color.green)
        for (m in list) {
            val card = inf.inflate(R.layout.item_mistake_card, mistakesContainer, false)
            val stTxt = card.findViewById<TextView>(R.id.txtMistakeStatus)
            val metaTxt = card.findViewById<TextView>(R.id.txtMistakeMeta)
            val qTxt = card.findViewById<TextView>(R.id.txtMistakeQuestion)
            val wTxt = card.findViewById<TextView>(R.id.txtMistakeWrong)
            val cTxt = card.findViewById<TextView>(R.id.txtMistakeCorrect)
            val eTxt = card.findViewById<TextView>(R.id.txtMistakeExplain)

            if (m.mastered) {
                stTxt.text = "MASTERED ✓ · Failed ${m.failCount}x"
                stTxt.setTextColor(green)
            } else {
                stTxt.text = "UNMASTERED · Failed ${m.failCount}x"
                stTxt.setTextColor(red)
            }
            val ch = m.chapter.ifEmpty { "General Lore" }
            metaTxt.text = "$ch · ${m.by}"
            qTxt.text = "Q: ${m.q}"
            val wrongStr = if (m.wrongAnswers.isNotEmpty()) m.wrongAnswers.joinToString(", ") else "(missed)"
            wTxt.text = "Wrong (${m.by}): $wrongStr"
            cTxt.text = "Correct: ${m.correctAnswer}"
            if (m.explanation.isNotEmpty()) {
                eTxt.visibility = View.VISIBLE
                eTxt.text = "Behind it: ${m.explanation}"
            } else {
                eTxt.visibility = View.GONE
            }
            mistakesContainer.addView(card)
        }
    }

    private fun setupLogsHandlers() {
        findViewById<View>(R.id.btnCopyLogs).setOnClickListener {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("LOTM Logs", BotLogBus.snapshotLogsText()))
            Toast.makeText(this, "Logs copied", Toast.LENGTH_SHORT).show()
        }
        findViewById<View>(R.id.btnClearLogs).setOnClickListener {
            BotLogBus.clearLogs()
            refreshLogsUi()
        }
    }

    private fun refreshPermissionBadges() {
        val green = ContextCompat.getColor(this, R.color.green)
        val red = ContextCompat.getColor(this, R.color.red)
        val muted = ContextCompat.getColor(this, R.color.muted)

        val accOk = isAccessibilityEnabled()
        badgeAcc.text = if (accOk) "Enabled ✓" else "Required for auto Farm & Auto Quiz taps"
        badgeAcc.setTextColor(if (accOk) green else red)

        val ovOk = Settings.canDrawOverlays(this)
        badgeOverlay.text = if (ovOk) "Allowed ✓" else "Required for floating bar"
        badgeOverlay.setTextColor(if (ovOk) green else red)

        val capOk = BotLogBus.status.hasProjection
        badgeCapture.text = if (capOk) "Active ✓" else "Granted automatically when clicking Launch"
        badgeCapture.setTextColor(if (capOk) green else muted)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED
            rowNotifPermission.visibility = if (granted) View.GONE else View.VISIBLE
        } else {
            rowNotifPermission.visibility = View.GONE
        }
    }

    private fun isAccessibilityEnabled(): Boolean {
        if (LotmAccessibilityService.isReady) return true
        val am = getSystemService(Context.ACCESSIBILITY_SERVICE) as? AccessibilityManager ?: return false
        val enabled = am.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
        return enabled.any { it.resolveInfo?.serviceInfo?.packageName == packageName }
    }

    private fun refreshLiveState() {
        val st = BotLogBus.status
        val green = ContextCompat.getColor(this, R.color.green)
        val blue = ContextCompat.getColor(this, R.color.blue)
        val fg = ContextCompat.getColor(this, R.color.fg)

        when (st.runningMode) {
            BotRunMode.FARM -> {
                txtHeaderStatus.text = "Farm W${maxOf(1, st.wave)} · ${"%.1f".format(st.fps)}fps"
                txtHeaderStatus.setTextColor(green)
            }
            BotRunMode.QUIZ_AUTO -> {
                txtHeaderStatus.text = "Quiz ${st.answered}Q"
                txtHeaderStatus.setTextColor(blue)
            }
            BotRunMode.QUIZ_WATCH -> {
                txtHeaderStatus.text = "Watch"
                txtHeaderStatus.setTextColor(blue)
            }
            BotRunMode.IDLE -> {
                txtHeaderStatus.text = if (st.hasProjection) "Ready" else "Idle"
                txtHeaderStatus.setTextColor(fg)
            }
        }

        val verified = quizStore.db.count { it.verified }
        val totalDb = quizStore.db.size
        val unmastered = quizStore.mistakes.count { !it.mastered }
        txtDbBadge.text = "Quiz DB: $verified verified / $totalDb total · Unmastered mistakes: $unmastered"

        refreshPermissionBadges()
        if (panelLogs.visibility == View.VISIBLE) {
            refreshLogsUi()
        }
    }

    private fun refreshLogsUi() {
        txtLogs.text = BotLogBus.snapshotLogsText()
        if (cbAutoScroll.isChecked) {
            scrollLogs.post { scrollLogs.fullScroll(View.FOCUS_DOWN) }
        }
    }
}
