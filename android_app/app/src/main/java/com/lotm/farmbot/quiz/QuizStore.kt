package com.lotm.farmbot.quiz

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class QuizStore(
    private val dbFile: File,
    private val mistakesFile: File,
    private val seedAssetOpener: (() -> InputStream)? = null,
) {
    val db: MutableList<QuizEntry> = ArrayList()
    val mistakes: MutableList<QuizMistake> = ArrayList()

    companion object {
        private val QUESTION_HDR_RE = Regex("^.{0,32}?\\bQUESTION\\b[^?]{0,18}?\\bOF\\s+[A-Za-z0-9]{1,4}\\b[:.\\-\\s]*", RegexOption.IGNORE_CASE)
        private val LEADING_NOISE_RE = Regex("^[\\s0oO°•·.+*—–\\-~\\u25E1\\u25E0◆◇□■|]+(?=[A-Z])")
        private val NEW_BADGE_PREFIX_RE = Regex("^\\s*(?:[+*✦✧]\\s*)?\\bNEW\\b[:.\\-\\s]*", RegexOption.IGNORE_CASE)
        private val CHAPTER_TAG_RE = Regex("\\s*\\bChapter\\s*\\d+\\b\\.?\\s*", RegexOption.IGNORE_CASE)
        private val CHAPTER_NUM_RE = Regex("\\bChapter\\s*(\\d+)\\b", RegexOption.IGNORE_CASE)

        fun extractChapterTag(q: String?): String {
            val m = CHAPTER_NUM_RE.find(q ?: "") ?: return ""
            return "Chapter ${m.groupValues[1]}"
        }

        fun cleanQuestionText(q: String?): String {
            var txt = QUESTION_HDR_RE.replace(q ?: "", "")
            txt = NEW_BADGE_PREFIX_RE.replace(txt, "")
            txt = CHAPTER_TAG_RE.replace(txt, " ")
            txt = LEADING_NOISE_RE.replace(txt, "")
            txt = NEW_BADGE_PREFIX_RE.replace(txt, "")
            return txt.trim().replace(Regex("\\s+"), " ")
        }

        private fun appendUniqueWrong(target: MutableList<String>, wrong: String?, correct: String): Boolean {
            val wc = (wrong ?: "").trim().replace(Regex("\\s+"), " ")
            if (wc.isEmpty()) return false
            if (correct.isNotEmpty() && LotmLore.normText(wc) == LotmLore.normText(correct)) return false
            if (target.any { LotmLore.normText(it) == LotmLore.normText(wc) }) return false
            target.add(wc)
            return true
        }

        private fun nowStamp(): String =
            SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(Date())
    }

    init {
        reload()
    }

    @Synchronized
    fun reload() {
        if (!dbFile.exists() && seedAssetOpener != null) {
            try {
                dbFile.parentFile?.mkdirs()
                seedAssetOpener.invoke().use { inp ->
                    dbFile.outputStream().use { out -> inp.copyTo(out) }
                }
            } catch (_: Exception) {
            }
        }
        db.clear()
        if (dbFile.exists()) {
            try {
                val arr = JSONArray(dbFile.readText(Charsets.UTF_8))
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    val q = o.optString("q").trim()
                    val a = o.optString("a").trim()
                    if (q.isEmpty() || a.isEmpty()) continue
                    val wrongs = ArrayList<String>()
                    o.optJSONArray("wrong_answers")?.let { wa ->
                        for (j in 0 until wa.length()) {
                            val s = wa.optString(j).trim()
                            if (s.isNotEmpty()) wrongs.add(s)
                        }
                    }
                    db.add(
                        QuizEntry(
                            q = q,
                            a = a,
                            verified = o.optBoolean("verified", false),
                            wrongAnswers = wrongs,
                            explanation = o.optString("explanation", "").trim(),
                            chapter = o.optString("chapter", "").trim(),
                            mistakes = o.optInt("mistakes", 0),
                        )
                    )
                }
            } catch (_: Exception) {
            }
        } else {
            for ((q, a) in LotmLore.BOOK1_QA) {
                db.add(QuizEntry(q = q, a = a))
            }
        }

        mistakes.clear()
        if (mistakesFile.exists()) {
            try {
                val arr = JSONArray(mistakesFile.readText(Charsets.UTF_8))
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    val q = o.optString("q").trim()
                    val ans = o.optString("correct_answer").trim()
                    if (q.isEmpty() || ans.isEmpty()) continue
                    val wrongs = ArrayList<String>()
                    o.optJSONArray("wrong_answers")?.let { wa ->
                        for (j in 0 until wa.length()) {
                            val s = wa.optString(j).trim()
                            if (s.isNotEmpty()) wrongs.add(s)
                        }
                    }
                    val opts = ArrayList<String>()
                    o.optJSONArray("options")?.let { oa ->
                        for (j in 0 until oa.length()) {
                            val s = oa.optString(j).trim()
                            if (s.isNotEmpty()) opts.add(s)
                        }
                    }
                    mistakes.add(
                        QuizMistake(
                            q = q,
                            chapter = o.optString("chapter", "").trim(),
                            correctAnswer = ans,
                            wrongAnswers = wrongs,
                            options = opts,
                            explanation = o.optString("explanation", "").trim(),
                            by = o.optString("by", "bot"),
                            failCount = o.optInt("fail_count", 1),
                            mastered = o.optBoolean("mastered", false),
                            lastFailedAt = o.optString("last_failed_at", ""),
                            masteredAt = o.optString("mastered_at", ""),
                        )
                    )
                }
            } catch (_: Exception) {
            }
        }
    }

    private fun atomicWrite(file: File, text: String) {
        file.parentFile?.mkdirs()
        val tmp = File(file.parentFile, "${file.name}.tmp")
        tmp.writeText(text, Charsets.UTF_8)
        if (!tmp.renameTo(file)) {
            file.writeText(text, Charsets.UTF_8)
            tmp.delete()
        }
    }

    private fun saveDb() {
        val arr = JSONArray()
        for (e in db) {
            val o = JSONObject()
            o.put("q", e.q)
            o.put("a", e.a)
            if (e.verified) o.put("verified", true)
            if (e.wrongAnswers.isNotEmpty()) o.put("wrong_answers", JSONArray(e.wrongAnswers))
            if (e.mistakes > 0) o.put("mistakes", e.mistakes)
            if (e.explanation.isNotEmpty()) o.put("explanation", e.explanation)
            if (e.chapter.isNotEmpty()) o.put("chapter", e.chapter)
            arr.put(o)
        }
        atomicWrite(dbFile, arr.toString(2))
    }

    fun exportMistakesJson(): String {
        val arr = JSONArray()
        for (m in mistakes) {
            val o = JSONObject()
            o.put("q", m.q)
            o.put("chapter", m.chapter)
            o.put("correct_answer", m.correctAnswer)
            o.put("wrong_answers", JSONArray(m.wrongAnswers))
            o.put("options", JSONArray(m.options))
            o.put("explanation", m.explanation)
            o.put("by", m.by)
            o.put("fail_count", m.failCount)
            o.put("mastered", m.mastered)
            o.put("last_failed_at", m.lastFailedAt)
            if (m.masteredAt.isNotEmpty()) o.put("mastered_at", m.masteredAt)
            arr.put(o)
        }
        return arr.toString(2)
    }

    private fun saveMistakes() {
        atomicWrite(mistakesFile, exportMistakesJson())
    }

    @Synchronized
    fun upsertQuizDb(
        question: String,
        answer: String,
        verified: Boolean = false,
        wrongAnswer: String = "",
        explanation: String = "",
        chapter: String = "",
        isMistake: Boolean = false,
    ): Boolean {
        val qClean = cleanQuestionText(question)
        val aClean = answer.trim().replace(Regex("\\s+"), " ")
        if (qClean.length < 16 || qClean.split(' ').filter { it.isNotEmpty() }.size < 3 || aClean.isEmpty()) return false
        val qk = LotmLore.normText(qClean)
        if (qk.isEmpty()) return false
        val explClean = explanation.trim().replace(Regex("\\s+"), " ")
        val chClean = chapter.trim().ifEmpty { extractChapterTag(question) }

        for (row in db) {
            if (LotmLore.normText(row.q) == qk) {
                var changed = false
                if (LotmLore.normText(row.a) != LotmLore.normText(aClean)) {
                    row.a = aClean
                    changed = true
                }
                if (verified && !row.verified) {
                    row.verified = true
                    changed = true
                }
                if (appendUniqueWrong(row.wrongAnswers, wrongAnswer, aClean)) changed = true
                if (isMistake) {
                    row.mistakes += 1
                    changed = true
                }
                if (explClean.isNotEmpty() && (row.explanation.isEmpty() || explClean.length > row.explanation.length)) {
                    row.explanation = explClean
                    changed = true
                }
                if (chClean.isNotEmpty() && row.chapter.isEmpty()) {
                    row.chapter = chClean
                    changed = true
                }
                if (changed) saveDb()
                return false
            }
        }

        val entry = QuizEntry(
            q = qClean,
            a = aClean,
            verified = verified,
            explanation = explClean,
            chapter = chClean,
            mistakes = if (isMistake) 1 else 0,
        )
        appendUniqueWrong(entry.wrongAnswers, wrongAnswer, aClean)
        db.add(entry)
        saveDb()
        return true
    }

    @Synchronized
    fun recordQuizMistake(
        question: String,
        wrongAnswer: String,
        correctAnswer: String,
        explanation: String = "",
        chapter: String = "",
        options: List<String> = emptyList(),
        by: String = "bot",
    ): QuizMistake? {
        val qClean = cleanQuestionText(question)
        val aClean = correctAnswer.trim().replace(Regex("\\s+"), " ")
        if (qClean.length < 16 || qClean.split(' ').filter { it.isNotEmpty() }.size < 3 || aClean.isEmpty()) return null
        val qk = LotmLore.normText(qClean)
        if (qk.isEmpty()) return null

        val explClean = explanation.trim().replace(Regex("\\s+"), " ")
        val chClean = chapter.trim().ifEmpty { extractChapterTag(question) }
        val optsClean = options.map { it.trim() }.filter { it.isNotEmpty() }
        val stamp = nowStamp()

        for (rec in mistakes) {
            if (LotmLore.normText(rec.q) == qk) {
                rec.correctAnswer = aClean
                appendUniqueWrong(rec.wrongAnswers, wrongAnswer, aClean)
                if (explClean.isNotEmpty() && (rec.explanation.isEmpty() || explClean.length >= rec.explanation.length)) {
                    rec.explanation = explClean
                }
                if (chClean.isNotEmpty()) rec.chapter = chClean
                if (optsClean.isNotEmpty()) rec.options = optsClean
                rec.by = by
                rec.failCount += 1
                rec.mastered = false
                rec.lastFailedAt = stamp
                saveMistakes()
                return rec
            }
        }

        val rec = QuizMistake(
            q = qClean,
            chapter = chClean,
            correctAnswer = aClean,
            options = optsClean,
            explanation = explClean,
            by = by,
            failCount = 1,
            mastered = false,
            lastFailedAt = stamp,
        )
        appendUniqueWrong(rec.wrongAnswers, wrongAnswer, aClean)
        mistakes.add(rec)
        saveMistakes()
        return rec
    }

    @Synchronized
    fun clearMistakes() {
        mistakes.clear()
        saveMistakes()
    }

    @Synchronized
    fun markMistakeMastered(question: String): Boolean {
        val qk = LotmLore.normText(cleanQuestionText(question))
        if (qk.isEmpty() || mistakes.isEmpty()) return false
        for (rec in mistakes) {
            if (LotmLore.normText(rec.q) == qk) {
                if (rec.mastered) return false
                rec.mastered = true
                rec.masteredAt = nowStamp()
                saveMistakes()
                return true
            }
        }
        return false
    }
}
