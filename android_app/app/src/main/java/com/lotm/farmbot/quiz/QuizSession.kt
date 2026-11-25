package com.lotm.farmbot.quiz

import kotlin.math.max
import kotlin.math.min

class QuizSession(
    val store: QuizStore,
    var online: Boolean = true,
    var onlineMode: String = "auto",
    var apiKey: String = "",
    private val logger: (String) -> Unit = {},
) {
    var answered = 0
    var correct = 0
    var learnedCount = 0
    var mistakesRecorded = 0
    var masteredCount = 0

    var lastSeenQuizTs = -99.0
    var lastNextTs = -99.0
    private var lastTapQ = ""
    private var lastTapTs = -99.0
    private var lastLearnedQ = ""
    private var lastUnrevealedQ = ""
    private var lastUnrevealedOpts: List<String> = emptyList()
    private var lastUnrevealedChapter = ""
    private var lastPickedOpt = ""
    private var lastPickedQ = ""
    private var lastWatchedQ = ""
    private var stableQ = ""
    private var stableQHits = 0

    companion object {
        private val SEQ_RE = Regex("\\b(?:sequence|seq\\.?)\\s*([0-9])\\b", RegexOption.IGNORE_CASE)
        private val CODE_NUM_RE = Regex("\\b\\d+(?:-\\d+)*\\b")
        private val ANSWER_WAS_RE = Regex("answer\\s+was\\s+[\"\\u201c\\u201d'`]?(.+?)[\"\\u201c\\u201d'`]?\\.?$", RegexOption.IGNORE_CASE)

        fun optionsMatch(optsA: List<String>, optsB: List<String>): Boolean {
            val aClean = optsA.filter { LotmLore.normText(it).isNotEmpty() }
            val bClean = optsB.filter { LotmLore.normText(it).isNotEmpty() }
            if (aClean.size < 2 || bClean.size < 2) return false
            return aClean.count { oa -> bClean.any { ob -> LotmLore.matchStr(oa, ob) >= 0.75f } } >= 2
        }

        private fun questionSimilarity(qn: String, qToks: Set<String>, qSeq: String?, eq: String): Float {
            val eqn = LotmLore.normText(eq)
            if (eqn.isEmpty()) return 0f
            val eSeq = SEQ_RE.find(eqn)?.groupValues?.getOrNull(1)
            if (qSeq != null && eSeq != null && qSeq != eSeq) return 0f
            val qNums = CODE_NUM_RE.findAll(qn).mapTo(HashSet()) { it.value }
            val eNums = CODE_NUM_RE.findAll(eqn).mapTo(HashSet()) { it.value }
            if (qNums.isNotEmpty() && eNums.isNotEmpty() && qNums.intersect(eNums).isEmpty()) return 0f
            val qPws = LotmLore.detectPathwayNames(qn)
            val ePws = LotmLore.detectPathwayNames(eqn)
            if (qPws.isNotEmpty() && ePws.isNotEmpty() && qPws.intersect(ePws).isEmpty()) return 0f
            val etoks = eqn.split(' ').filter { it.isNotEmpty() }.toSet()
            val inter = qToks.count { it in etoks }
            val tokSc = 0.5f * (inter.toFloat() / max(1, qToks.size)) + 0.5f * (inter.toFloat() / max(1, etoks.size))
            val subSc = if (inter >= 4 && min(qn.length, eqn.length) >= 20 && (qn in eqn || eqn in qn)) 0.90f else 0f
            val ratio = LotmLore.matchStr(qn, eqn)
            val exactSc = if (qn == eqn) 0.98f else subSc
            return max(0.55f * tokSc + 0.45f * ratio, exactSc)
        }

        fun pickBestOptionDetailed(
            question: String,
            options: List<String>,
            db: List<QuizEntry>,
            online: Boolean = true,
            onlineMode: String = "auto",
            apiKey: String = "",
        ): PickDecision {
            val validIdxs = options.indices.filter { LotmLore.normText(options[it]).isNotEmpty() }
            if (validIdxs.isEmpty()) return PickDecision(0, 0f, "empty_fallback", "")

            val negated = LotmLore.isNegatedQuestion(question)
            val qn = LotmLore.normText(question)
            val qToks = qn.split(' ').filter { it.isNotEmpty() }.toSet()
            val qSeq = SEQ_RE.find(qn)?.groupValues?.getOrNull(1)

            // Wrong-Answer Blacklist
            val blockedWrong = HashSet<Int>()
            for (entry in db) {
                if (entry.wrongAnswers.isEmpty()) continue
                val qSim = questionSimilarity(qn, qToks, qSeq, entry.q)
                if (qSim < 0.72f) continue
                for (i in validIdxs) {
                    if (entry.wrongAnswers.any { w -> LotmLore.matchStr(options[i], w) >= 0.80f }) {
                        blockedWrong.add(i)
                    }
                }
            }
            val allowedIdxs = validIdxs.filter { it !in blockedWrong }.ifEmpty { validIdxs }

            // Layer 0: Verified Fast Path & Past Mistake Recall (0ms, both normal & negated)
            var bestVIdx = -1
            var bestVScore = 0f
            var bestVEntry: QuizEntry? = null
            for (entry in db) {
                if (!entry.verified) continue
                val qSim = questionSimilarity(qn, qToks, qSeq, entry.q)
                if (qSim < 0.78f) continue
                for (i in allowedIdxs) {
                    val oSim = LotmLore.matchStr(options[i], entry.a)
                    if (oSim >= 0.70f) {
                        val comb = 0.45f * qSim + 0.55f * oSim
                        if (comb > bestVScore) {
                            bestVScore = comb
                            bestVIdx = i
                            bestVEntry = entry
                        }
                    }
                }
            }
            if (bestVIdx >= 0 && onlineMode != "always" && bestVEntry != null) {
                val wrongs = bestVEntry.wrongAnswers.filter { it.isNotEmpty() }
                val expl = bestVEntry.explanation.trim()
                val hasMistake = bestVEntry.mistakes > 0 || wrongs.isNotEmpty()
                if (hasMistake) {
                    val avoidS = if (wrongs.isNotEmpty()) " (avoided: ${wrongs.joinToString(", ")})" else ""
                    val clarify = "Learned from past mistake$avoidS -> \"${options[bestVIdx]}\"" +
                        if (expl.isNotEmpty()) " | Behind it: $expl" else ""
                    return PickDecision(bestVIdx, min(1f, bestVScore), "db_mistake_recall", clarify)
                }
                val clarify = if (expl.isNotEmpty()) "Verified memory | Behind it: $expl" else ""
                return PickDecision(bestVIdx, min(1f, bestVScore), "db_verified", clarify)
            }

            // Layers 1 & 2: Local DB + Full-Novel Canon Matrix
            val dbOptScores = FloatArray(options.size)
            for (entry in db) {
                val qSim = questionSimilarity(qn, qToks, qSeq, entry.q)
                if (qSim < 0.68f) continue
                for (i in allowedIdxs) {
                    val oSim = LotmLore.matchStr(options[i], entry.a)
                    if (oSim >= 0.62f) {
                        val comb = 0.45f * qSim + 0.55f * oSim
                        if (comb > dbOptScores[i]) dbOptScores[i] = comb
                    }
                }
            }

            val canonRes = LotmLore.scoreCanonOptions(question, options)
            val canonScores = canonRes.map { it.first }
            val localScores = options.indices.map { max(dbOptScores[it], canonScores[it]) }

            val localIdx: Int
            val localConf: Float
            val rawMargin: Float
            val localSrc: String
            if (negated && validIdxs.count { localScores[it] >= 0.45f } >= 2) {
                localIdx = allowedIdxs.minByOrNull { localScores[it] } ?: allowedIdxs[0]
                val topPos = validIdxs.maxOf { localScores[it] }
                rawMargin = topPos - localScores[localIdx]
                localConf = min(1f, max(0.70f, 0.55f + 0.35f * (rawMargin / max(0.5f, topPos))))
                localSrc = "canon_negated"
            } else {
                localIdx = allowedIdxs.maxByOrNull { localScores[it] } ?: allowedIdxs[0]
                val rawTop1 = localScores[localIdx]
                val sorted = allowedIdxs.map { localScores[it] }.sortedDescending()
                val rawTop2 = sorted.getOrElse(1) { 0f }
                rawMargin = max(0f, rawTop1 - rawTop2)
                localConf = min(1f, max(0f, rawTop1))
                localSrc = when {
                    dbOptScores[localIdx] >= 0.82f && dbOptScores[localIdx] >= canonScores[localIdx] -> "db_exact"
                    canonScores[localIdx] >= dbOptScores[localIdx] && canonScores[localIdx] >= 0.35f -> canonRes[localIdx].second
                    dbOptScores[localIdx] > 0f -> "db_match"
                    canonScores[localIdx] > 0.05f -> canonRes[localIdx].second
                    else -> "fallback_first"
                }
            }

            // Layer 3: Live Online LOTM Wiki / Wikipedia / Optional LLM RAG
            val needOnline = online && (onlineMode == "always" || localConf < 0.86f || rawMargin < 0.25f || negated)
            if (needOnline) {
                val onRes = QuizOnline.seekOnlineAnswer(question, options, apiKey = apiKey)
                val clarify = if (onRes.pageTitle.isNotEmpty() || onRes.snippet.isNotEmpty()) {
                    "Wiki (${onRes.pageTitle}): ${onRes.snippet}"
                } else ""
                var onPick = onRes.bestIdx
                if (onPick in blockedWrong && allowedIdxs.isNotEmpty()) {
                    onPick = when {
                        onRes.source == "wiki_negated" -> allowedIdxs.minByOrNull { onRes.scores[it] } ?: localIdx
                        (allowedIdxs.maxOfOrNull { onRes.scores[it] } ?: 0f) > 0f -> allowedIdxs.maxByOrNull { onRes.scores[it] } ?: localIdx
                        else -> localIdx
                    }
                }
                if (onRes.source == "llm_rag") return PickDecision(onPick, onRes.confidence, "llm_rag", clarify)
                if (onRes.source == "wiki_negated") return PickDecision(onPick, onRes.confidence, "wiki_negated", clarify)
                if (onRes.confidence >= 0.45f || (localConf < 0.35f && onRes.confidence >= 0.25f && onRes.source != "online_none")) {
                    if (onPick == localIdx) {
                        val mergedConf = min(1f, maxOf(onRes.confidence, localConf, 0.55f * onRes.confidence + 0.45f * localConf))
                        val srcTag = if (localConf >= 0.50f) "$localSrc+${onRes.source}" else onRes.source
                        return PickDecision(onPick, mergedConf, srcTag, clarify)
                    }
                    if (localConf < 0.78f || onRes.confidence >= localConf) {
                        return PickDecision(onPick, onRes.confidence, onRes.source, clarify)
                    }
                    return PickDecision(localIdx, localConf, localSrc, clarify)
                }
            }

            return PickDecision(localIdx, localConf, localSrc, "")
        }
    }

    /** Reset state right when leaving reveal to avoid reusing previous question context. */
    fun resetPreRevealForTest(q: String, opts: List<String>, ch: String = "") {
        lastUnrevealedQ = q
        lastUnrevealedOpts = opts
        lastUnrevealedChapter = ch
    }

    fun step(
        pixels: IntArray,
        w: Int,
        h: Int,
        ocrScan: OcrScan,
        nowSec: Double,
        watchOnly: Boolean,
        cysOpt: List<Float>? = null,
        explainProvider: (String, String) -> String = { q, a -> QuizOnline.explainOnlineAnswer(q, a, timeoutMs = 4000) },
        tapFn: (Float, Float) -> Unit,
    ): String {
        lastSeenQuizTs = nowSec
        val cys = cysOpt ?: run {
            val (ok, found) = QuizVisuals.isQuizScreen(pixels, w, h)
            if (!ok) return "not_quiz"
            found
        }
        val state = QuizVisuals.parseQuizState(pixels, w, h, cys, ocrScan)
        return processParsedState(state, w, nowSec, watchOnly, explainProvider, tapFn)
    }

    fun processParsedState(
        state: QuizState,
        w: Int,
        nowSec: Double,
        watchOnly: Boolean,
        explainProvider: (String, String) -> String = { q, a -> QuizOnline.explainOnlineAnswer(q, a, timeoutMs = 4000) },
        tapFn: (Float, Float) -> Unit,
    ): String {
        if (state.isRevealed) {
            var canonicalAns = ""
            if (state.greenIdx != null && state.options.getOrNull(state.greenIdx).orEmpty().isNotEmpty()) {
                canonicalAns = state.options[state.greenIdx]
            }
            if (state.revealAnswer.isNotEmpty()) {
                var bestSc = 0f
                var bestTxt = ""
                for (opt in state.options) {
                    if (opt.isEmpty()) continue
                    val sc = LotmLore.matchStr(opt, state.revealAnswer)
                    if (sc > bestSc) {
                        bestSc = sc
                        bestTxt = opt
                    }
                }
                if (bestSc >= 0.72f && bestTxt.isNotEmpty()) canonicalAns = bestTxt
                else if (canonicalAns.isEmpty()) canonicalAns = state.revealAnswer
            }

            var saveQ = state.question
            var saveCh = state.chapter
            if (lastUnrevealedQ.isNotEmpty() && optionsMatch(lastUnrevealedOpts, state.options)) {
                if (state.question.isEmpty() ||
                    LotmLore.normText(state.question) in LotmLore.normText(lastUnrevealedQ) ||
                    LotmLore.matchStr(lastUnrevealedQ, state.question) >= 0.40f ||
                    lastUnrevealedQ.length > state.question.length
                ) {
                    saveQ = lastUnrevealedQ
                }
                if (saveCh.isEmpty() && lastUnrevealedChapter.isNotEmpty()) saveCh = lastUnrevealedChapter
            }

            var wrongOpt = ""
            if (state.redIdx != null && state.options.getOrNull(state.redIdx).orEmpty().isNotEmpty()) {
                wrongOpt = state.options[state.redIdx]
            } else if (
                lastPickedOpt.isNotEmpty() &&
                saveQ.isNotEmpty() &&
                LotmLore.normText(lastPickedQ) == LotmLore.normText(saveQ) &&
                canonicalAns.isNotEmpty() &&
                LotmLore.matchStr(lastPickedOpt, canonicalAns) < 0.72f
            ) {
                wrongOpt = lastPickedOpt
            }

            val wasWrong = (state.redIdx != null) || wrongOpt.isNotEmpty()
            val qk = LotmLore.normText(saveQ)
            if (qk.isNotEmpty() && canonicalAns.isNotEmpty() && qk != lastLearnedQ) {
                lastLearnedQ = qk
                answered += 1

                val explParts = ArrayList<String>()
                if (saveCh.isNotEmpty()) explParts.add(saveCh)
                var extraUi = ANSWER_WAS_RE.replace(state.revealExplanation, "")
                extraUi = Regex("\\b(?:Correct|Incorrect|Wrong|Right|NEXT\\s+QUESTION)\\b[!.:;\\-\\s]*", RegexOption.IGNORE_CASE)
                    .replace(extraUi, "")
                    .trim()
                if (extraUi.length >= 15) explParts.add(extraUi)
                if (wasWrong && online && extraUi.length < 30) {
                    val wikiExpl = explainProvider(saveQ, canonicalAns)
                    if (wikiExpl.isNotEmpty()) explParts.add(wikiExpl)
                }
                val explanation = explParts.filter { it.isNotEmpty() }.joinToString(" | ")

                val added = store.upsertQuizDb(
                    question = saveQ,
                    answer = canonicalAns,
                    verified = true,
                    wrongAnswer = wrongOpt,
                    explanation = explanation,
                    chapter = saveCh,
                    isMistake = wasWrong,
                )
                if (added) learnedCount += 1

                if (wasWrong) {
                    val byWho = if (watchOnly || LotmLore.normText(lastPickedQ) != qk) "user" else "bot"
                    val rec = store.recordQuizMistake(
                        question = saveQ,
                        wrongAnswer = wrongOpt.ifEmpty { "(missed)" },
                        correctAnswer = canonicalAns,
                        explanation = explanation,
                        chapter = saveCh,
                        options = state.options,
                        by = byWho,
                    )
                    if (rec != null) mistakesRecorded += 1
                    logger("[QUIZ MISTAKE RECORDED] Q: $saveQ")
                    logger("    Wrong ($byWho): \"${wrongOpt.ifEmpty { "(unknown)" }}\" -> Correct: \"$canonicalAns\"")
                    if (explanation.isNotEmpty()) logger("    Behind it: $explanation")
                } else {
                    correct += 1
                    if (store.markMistakeMastered(saveQ)) {
                        masteredCount += 1
                        logger("[QUIZ ✔ MASTERED] Q: $saveQ | A: $canonicalAns")
                    } else {
                        val note = if (added) "saved verified" else "marked verified"
                        logger("[QUIZ ✔] Q: $saveQ | A: $canonicalAns ($note)")
                    }
                }
                lastUnrevealedQ = ""
                lastUnrevealedOpts = emptyList()
                lastUnrevealedChapter = ""
                lastPickedOpt = ""
                lastPickedQ = ""
            }

            if (watchOnly) return "watched_reveal"
            if (state.bottomBtn != null && nowSec - lastNextTs >= 1.3) {
                val up = state.bottomText.uppercase()
                if ("COIN" in up || "AGAIN" in up) return "summary_guard"
                tapFn(state.bottomBtn.first, state.bottomBtn.second)
                lastNextTs = nowSec
                lastUnrevealedQ = ""
                lastUnrevealedOpts = emptyList()
                lastUnrevealedChapter = ""
                stableQ = ""
                stableQHits = 0
                return "next"
            }
            return "revealed_wait"
        }

        if (state.question.length < 12 || state.options.count { LotmLore.normText(it).isNotEmpty() } < 3) {
            return "waiting_ocr"
        }

        lastUnrevealedQ = state.question
        lastUnrevealedOpts = state.options
        lastUnrevealedChapter = state.chapter

        val qk = LotmLore.normText(state.question)
        if (watchOnly) {
            if (qk != lastWatchedQ) {
                lastWatchedQ = qk
                logger("[QUIZ WATCH] Q: ${state.question}")
                val hint = pickBestOptionDetailed(state.question, state.options, store.db, online = false)
                if (hint.source in setOf("db_mistake_recall", "db_verified") && hint.confidence >= 0.78f) {
                    logger("    [QUIZ WATCH HINT] Known: [${hint.bestIdx + 1}] \"${state.options[hint.bestIdx]}\" (${hint.source})")
                    if (hint.clarify.isNotEmpty()) logger("    ${hint.clarify}")
                }
            }
            return "watching"
        }

        if (qk == lastTapQ && nowSec - lastTapTs < 2.8) return "waiting_reveal"
        if (qk != stableQ) {
            stableQ = qk
            stableQHits = 1
            return "waiting_settle"
        }
        stableQHits += 1

        val dec = pickBestOptionDetailed(
            question = state.question,
            options = state.options,
            db = store.db,
            online = online,
            onlineMode = onlineMode,
            apiKey = apiKey,
        )
        if (dec.clarify.isNotEmpty()) logger("[QUIZ CLARIFY] ${dec.clarify}")
        tapFn(0.50f * w, state.cys[dec.bestIdx])
        lastTapQ = qk
        lastTapTs = nowSec
        lastPickedOpt = state.options[dec.bestIdx]
        lastPickedQ = state.question
        stableQHits = 0
        logger("[QUIZ PICK] Q: ${state.question} -> [${dec.bestIdx + 1}] \"${state.options[dec.bestIdx]}\" (conf=${"%.2f".format(dec.confidence)}, ${dec.source})")
        return "picked"
    }
}
