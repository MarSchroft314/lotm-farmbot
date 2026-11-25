package com.lotm.farmbot

import com.lotm.farmbot.nightfall.NightfallPlanner
import com.lotm.farmbot.nightfall.Pt2
import com.lotm.farmbot.nightfall.Scene
import com.lotm.farmbot.quiz.LotmLore
import com.lotm.farmbot.quiz.QuizSession
import com.lotm.farmbot.quiz.QuizState
import com.lotm.farmbot.quiz.QuizStore
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class QuizEngineTest {

    private fun resolveSeedDbFile(): File {
        val candidates = listOf(
            File("src/main/assets/quiz_db.json"),
            File("app/src/main/assets/quiz_db.json"),
            File("../quiz_db.json"),
        )
        return candidates.firstOrNull { it.exists() }
            ?: error("Could not locate quiz_db.json from CWD=${File(".").absolutePath}")
    }

    @Test
    fun cleanQuestionAndChapterTag() {
        val raw = "QUESTION 3 OF 5 NEW Chapter 18 Which Beyonder pathway did Klein Moretti initially choose?"
        assertEquals("Chapter 18", QuizStore.extractChapterTag(raw))
        assertEquals(
            "Which Beyonder pathway did Klein Moretti initially choose?",
            QuizStore.cleanQuestionText(raw),
        )
    }

    @Test
    fun lotmLoreCanonAndNegatedQuestion() {
        val store = QuizStore(
            dbFile = Files.createTempFile("lotm_lore_db", ".json").toFile().apply { delete() },
            mistakesFile = Files.createTempFile("lotm_lore_err", ".json").toFile().apply { delete() },
            seedAssetOpener = { resolveSeedDbFile().inputStream() },
        )
        assertTrue("Expected bundled quiz_db >= 900 entries, got ${store.db.size}", store.db.size >= 900)

        val seq0 = QuizSession.pickBestOptionDetailed(
            question = "What is the Sequence 0 name of the Seer pathway?",
            options = listOf("Red Priest", "The Fool", "Error", "Visionary"),
            db = store.db,
            online = false,
        )
        assertEquals(1, seq0.bestIdx)

        val negated = QuizSession.pickBestOptionDetailed(
            question = "Which of the following abilities does NOT belong to a Sequence 7 Magician?",
            options = listOf("Air Bullet", "Paper Figurine Substitutes", "Flaming Jump", "Psychological Invisibility"),
            db = store.db,
            online = false,
        )
        assertEquals(3, negated.bestIdx)
    }

    @Test
    fun watchModeRecordsMistakesPersistsRecallsAndMasters() {
        val tmpDir = Files.createTempDirectory("lotm_quiz_test").toFile()
        try {
            val dbFile = File(tmpDir, "quiz_db.json")
            val errFile = File(tmpDir, "quiz_mistakes.json")
            val store = QuizStore(
                dbFile = dbFile,
                mistakesFile = errFile,
                seedAssetOpener = { resolveSeedDbFile().inputStream() },
            )
            val session = QuizSession(store = store, online = false)

            val q = "Who founded the Tarot Club above the gray fog?"
            val opts = listOf("Klein Moretti", "Alger Wilson", "Audrey Hall", "Derrick Berg")

            // 1. Watch mode observes unrevealed question
            val unrevealed = QuizState(
                question = q,
                options = opts,
                cys = listOf(400f, 500f, 600f, 700f),
                chapter = "Chapter 7",
                isRevealed = false,
            )
            assertEquals("watching", session.processParsedState(unrevealed, w = 720, nowSec = 10.0, watchOnly = true) { _, _ -> })

            // 2. Player picks wrong option #1 ("Alger Wilson"), reveal shows green #0 ("Klein Moretti")
            val revealedWrong = QuizState(
                question = q,
                options = opts,
                cys = listOf(400f, 500f, 600f, 700f),
                greenIdx = 0,
                redIdx = 1,
                revealAnswer = "Klein Moretti",
                chapter = "Chapter 7",
                revealExplanation = "Klein Moretti accidentally pulled Alger and Audrey above the gray fog via the luck enhancement ritual.",
                isRevealed = true,
            )
            assertEquals(
                "watched_reveal",
                session.processParsedState(
                    revealedWrong,
                    w = 720,
                    nowSec = 12.0,
                    watchOnly = true,
                    explainProvider = { _, _ -> "" },
                ) { _, _ -> },
            )

            assertEquals(1, store.mistakes.size)
            val rec = store.mistakes.first()
            assertEquals("Klein Moretti", rec.correctAnswer)
            assertTrue(rec.wrongAnswers.contains("Alger Wilson"))
            assertFalse(rec.mastered)
            assertEquals("user", rec.by)
            assertTrue(rec.explanation.contains("luck enhancement ritual"))

            // 3. Verify persistence across fresh QuizStore instance
            val reloaded = QuizStore(dbFile = dbFile, mistakesFile = errFile)
            assertEquals(1, reloaded.mistakes.size)
            assertEquals("Klein Moretti", reloaded.mistakes.first().correctAnswer)

            // 4. Subsequent Auto Quiz hits db_mistake_recall immediately (0ms, no online needed)
            val recall = QuizSession.pickBestOptionDetailed(
                question = q,
                options = listOf("Alger Wilson", "Derrick Berg", "Klein Moretti", "Audrey Hall"),
                db = reloaded.db,
                online = false,
            )
            assertEquals(2, recall.bestIdx)
            assertEquals("db_mistake_recall", recall.source)

            // 5. Wrong-answer blacklist blocks previously failed wrong pick even if unverified fallback occurs
            val blocked = QuizSession.pickBestOptionDetailed(
                question = q,
                options = listOf("Alger Wilson", "Unknown Option A", "Unknown Option B", "Unknown Option C"),
                db = reloaded.db,
                online = false,
            )
            assertTrue("Expected wrong answer index 0 to be blacklisted", blocked.bestIdx != 0)

            // 6. Getting it right later marks the mistake as mastered=true
            val s2 = QuizSession(store = reloaded, online = false)
            s2.processParsedState(
                QuizState(
                    question = q,
                    options = opts,
                    cys = listOf(400f, 500f, 600f, 700f),
                    greenIdx = 0,
                    redIdx = null,
                    revealAnswer = "Klein Moretti",
                    isRevealed = true,
                ),
                w = 720,
                nowSec = 20.0,
                watchOnly = false,
            ) { _, _ -> }
            assertTrue(reloaded.mistakes.first().mastered)
        } finally {
            tmpDir.deleteRecursively()
        }
    }

    @Test
    fun antiCrossContaminationOptionsMatch() {
        assertFalse(
            QuizSession.optionsMatch(
                listOf("Seer", "Marauder", "Apprentice", "Sleepless"),
                listOf("Lawyer", "Arbiter", "Assassin", "Hunter"),
            )
        )
        assertTrue(
            QuizSession.optionsMatch(
                listOf("The Fool", "The Hanged Man", "Justice", "The Sun"),
                listOf("The Fool", "The Hanged Man", "The Justice", "The Sun"),
            )
        )
    }

    @Test
    fun nightfallPlannerSanity() {
        val planner = NightfallPlanner(NightfallPlanner.makeCfg("greedy", "loot_first"))
        val scene = Scene(
            scale = 1.8f,
            w = 400,
            h = 711,
            player = Pt2(200f, 400f),
            enemies = listOf(Pt2(200f, 340f)),
            boss = null,
            bullets = emptyList(),
            bulletDirs = mutableListOf(),
            bulletCore = emptyList(),
            gems = listOf(Pt2(265f, 400f)),
            items = emptyList(),
            hearts = emptyList(),
            fire = emptyList(),
            nextBtn = null,
            minimapDir = null,
            mmDots = emptyList(),
            hpFrac = 0.95f,
            hudOk = true,
            voidMask = null,
            chest = null,
            chestSrc = "",
            zones = emptyList(),
            trackGray = null,
            trackW = 0,
            trackH = 0,
            skillCharge = null,
            skillReady = false,
            skillPos = null,
        )
        val (dir, mode) = planner.plan(scene, now = 1.0, goFar = false)
        assertNotNull("Expected valid movement vector", dir)
        assertTrue("Expected non-empty planner mode string", mode.isNotEmpty())
        assertTrue("Expected direction to lean toward right-side XP gem", dir!!.x > 0f)
    }

    @Test
    fun aggressiveStyleAndHpAwareSpacing() {
        val cfg = NightfallPlanner.makeCfg("Aggresive", "loot_first")
        assertEquals(96f, cfg.rHorde, 0.01f)
        assertEquals(0.55f, cfg.hpBoldMin, 0.01f)

        val enemies = listOf(Pt2(200f, 270f), Pt2(205f, 272f), Pt2(195f, 268f)) // focal ~130px north of player(200, 400)
        fun mkScene(hp: Float) = Scene(
            scale = 1.8f, w = 400, h = 711, player = Pt2(200f, 400f),
            enemies = enemies, boss = null, bullets = emptyList(), bulletDirs = mutableListOf(),
            bulletCore = emptyList(), gems = emptyList(), items = emptyList(), hearts = emptyList(),
            fire = emptyList(), nextBtn = null, minimapDir = null, mmDots = emptyList(),
            hpFrac = hp, hudOk = true, voidMask = null, chest = null, chestSrc = "",
            zones = emptyList(), trackGray = null, trackW = 0, trackH = 0,
            skillCharge = null, skillReady = false, skillPos = null,
        )

        val healthyPl = NightfallPlanner(NightfallPlanner.makeCfg("Aggresive", "loot_first"))
        val (dHealthy, _) = healthyPl.plan(mkScene(0.90f), now = 1.0, goFar = false)
        assertNotNull(dHealthy)
        assertTrue("Healthy Aggresive closes in toward enemy at 130px (y=${dHealthy!!.y})", dHealthy.y < 0f)

        // At 110px dist with low HP (0.40 < 0.55), R expands 96->131 so player backs off south (y > 0)
        val hurtPl = NightfallPlanner(NightfallPlanner.makeCfg("Aggresive", "loot_first"))
        val hurtScene = mkScene(0.40f).copy(enemies = listOf(Pt2(200f, 290f), Pt2(205f, 292f), Pt2(195f, 288f)))
        val (dHurt, _) = hurtPl.plan(hurtScene, now = 1.0, goFar = false)
        assertNotNull(dHurt)
        assertTrue("Low-HP Aggresive backs away at 110px (y=${dHurt!!.y})", dHurt.y > 0f)
    }
}
