package com.lotm.farmbot.quiz

import org.json.JSONArray
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.Callable
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.math.max
import kotlin.math.min

object QuizOnline {
    var lotmWikiApi = "https://lordofthemysteries.fandom.com/api.php"
    var wikipediaApi = "https://en.wikipedia.org/w/api.php"

    private val searchCache = ConcurrentHashMap<String, List<String>>()
    private val pageCache = ConcurrentHashMap<String, Pair<String, String>>()
    private val pool = Executors.newFixedThreadPool(4)

    private val SEQ_NUM_RE = Regex("\\b(?:sequence|seq\\.?)\\s*([0-9])\\b", RegexOption.IGNORE_CASE)
    private val SECTION_HDR_RE = Regex("(={2,5})\\s*([^=\\n]{1,90}?)\\s*\\1")

    private val Q_STOPWORDS = setOf(
        "what", "which", "who", "whom", "whose", "where", "when", "why", "how",
        "is", "was", "are", "were", "be", "been", "being", "the", "of", "in",
        "to", "a", "an", "did", "does", "do", "for", "and", "or", "his", "her",
        "their", "from", "with", "into", "onto", "by", "on", "at", "as", "that",
        "this", "these", "those", "following", "not", "never", "except", "incorrect",
        "false", "wrong", "least", "name", "called", "known", "associated", "strongly",
        "ability", "abilities", "owner", "often", "mainly", "belong", "belongs",
        "move", "moved", "after", "before", "use", "used", "could", "would",
        "allow", "allows", "allowed", "him", "she", "he", "it", "its", "them",
        "pathway", "pathways",
    )

    fun clearCaches() {
        searchCache.clear()
        pageCache.clear()
    }

    private fun apiGet(baseUrl: String, params: Map<String, String>, timeoutMs: Int = 6500, retries: Int = 1): JSONObject? {
        val qs = (params + ("format" to "json")).entries.joinToString("&") { (k, v) ->
            "${URLEncoder.encode(k, "UTF-8")}=${URLEncoder.encode(v, "UTF-8")}"
        }
        val fullUrl = "$baseUrl?$qs"
        for (attempt in 0..retries) {
            var conn: HttpURLConnection? = null
            try {
                conn = (URL(fullUrl).openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = timeoutMs
                    readTimeout = timeoutMs
                    setRequestProperty("User-Agent", "LOTMQuizHelper/1.0 (Android)")
                }
                if (conn.responseCode in 200..299) {
                    val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                    return JSONObject(body)
                }
            } catch (_: Exception) {
                if (attempt < retries) {
                    try {
                        Thread.sleep(400)
                    } catch (_: InterruptedException) {
                    }
                }
            } finally {
                conn?.disconnect()
            }
        }
        return null
    }

    private fun cleanWikitext(raw: String): String {
        if (raw.isEmpty()) return ""
        var txt = Regex("<ref[^>]*>.*?</ref>", setOf(RegexOption.DOT_MATCHES_ALL, RegexOption.IGNORE_CASE)).replace(raw, " ")
        txt = Regex("<ref[^/>]*/>", RegexOption.IGNORE_CASE).replace(txt, " ")
        txt = Regex("\\{\\{\\s*Cite[^}]*\\}\\}", RegexOption.IGNORE_CASE).replace(txt, " ")
        txt = Regex("\\[\\[(?:File|Image|Category):[^\\]]+\\]\\]", RegexOption.IGNORE_CASE).replace(txt, " ")
        txt = Regex("\\[\\[(?:[^|\\]]*\\|)?([^\\]]+)\\]\\]").replace(txt) { it.groupValues[1] }
        txt = Regex("<!--.*?-->", RegexOption.DOT_MATCHES_ALL).replace(txt, " ")
        txt = Regex("<[^>]+>").replace(txt, " ")
        txt = Regex("'{2,5}").replace(txt, "")
        txt = SECTION_HDR_RE.replace(txt) { " §HDR:${it.groupValues[2].trim()}§ " }
        txt = txt.replace("{{", " ").replace("}}", " ").replace("|", " ").replace("=", ": ")
        return txt.replace(Regex("\\s+"), " ").trim()
    }

    private fun splitSections(cleanedTxt: String): List<Pair<String, String>> {
        if (cleanedTxt.isEmpty()) return emptyList()
        val out = ArrayList<Pair<String, String>>()
        val hdrRe = Regex("§HDR:([^§]+)§")
        val matches = hdrRe.findAll(cleanedTxt).toList()
        if (matches.isEmpty()) return listOf("" to cleanedTxt)
        val lead = cleanedTxt.substring(0, matches[0].range.first).trim()
        if (lead.isNotEmpty()) out.add("" to lead)
        for (i in matches.indices) {
            val hdr = matches[i].groupValues[1].trim().lowercase()
            val start = matches[i].range.last + 1
            val end = if (i + 1 < matches.size) matches[i + 1].range.first else cleanedTxt.length
            val body = cleanedTxt.substring(start, end).trim()
            if (body.isNotEmpty()) out.add(hdr to body)
        }
        return out
    }

    fun wikiSearch(baseUrl: String, srsearch: String, limit: Int = 4, timeoutMs: Int = 6500): List<String> {
        val key = "$baseUrl|${srsearch.lowercase()}"
        searchCache[key]?.let { return it }
        val j = apiGet(baseUrl, mapOf("action" to "query", "list" to "search", "srsearch" to srsearch, "srlimit" to limit.toString()), timeoutMs)
            ?: return emptyList()
        val arr = j.optJSONObject("query")?.optJSONArray("search") ?: JSONArray()
        val titles = ArrayList<String>(arr.length())
        for (i in 0 until arr.length()) {
            val t = arr.optJSONObject(i)?.optString("title", "")?.trim().orEmpty()
            if (t.isNotEmpty()) titles.add(t)
        }
        searchCache[key] = titles
        return titles
    }

    fun fetchWikiPages(baseUrl: String, titles: List<String>, timeoutMs: Int = 6500): Map<String, Pair<String, String>> {
        val out = LinkedHashMap<String, Pair<String, String>>()
        val need = ArrayList<String>()
        for (t in titles) {
            val trimmed = t.trim()
            val tl = trimmed.lowercase()
            if (tl.isEmpty()) continue
            val cached = pageCache["$baseUrl|$tl"]
            if (cached != null) {
                out[tl] = cached
            } else if (trimmed !in need) {
                need.add(trimmed)
            }
        }
        if (need.isEmpty()) return out
        val batch = need.take(8)
        val params = if (baseUrl == lotmWikiApi) {
            mapOf(
                "action" to "query",
                "prop" to "revisions",
                "rvprop" to "content",
                "rvslots" to "main",
                "redirects" to "1",
                "titles" to batch.joinToString("|"),
            )
        } else {
            mapOf(
                "action" to "query",
                "prop" to "extracts",
                "exintro" to "0",
                "explaintext" to "1",
                "exchars" to "4000",
                "redirects" to "1",
                "titles" to batch.joinToString("|"),
            )
        }
        val j = apiGet(baseUrl, params, timeoutMs) ?: return out
        val qObj = j.optJSONObject("query") ?: return out
        val normMap = HashMap<String, String>()
        qObj.optJSONArray("normalized")?.let { arr ->
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val f = o.optString("from")
                val to = o.optString("to")
                if (f.isNotEmpty() && to.isNotEmpty()) normMap[to] = f
            }
        }
        val redirMap = HashMap<String, MutableList<String>>()
        qObj.optJSONArray("redirects")?.let { arr ->
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val f = o.optString("from")
                val to = o.optString("to")
                if (f.isNotEmpty() && to.isNotEmpty()) redirMap.getOrPut(to) { ArrayList() }.add(f)
            }
        }
        val pages = qObj.optJSONObject("pages") ?: return out
        for (pid in pages.keys()) {
            val pidNum = pid.toIntOrNull() ?: -1
            if (pidNum < 0) continue
            val p = pages.optJSONObject(pid) ?: continue
            val rtitle = p.optString("title").trim()
            if (rtitle.isEmpty()) continue
            val clean = if (baseUrl == lotmWikiApi) {
                val raw = p.optJSONArray("revisions")?.optJSONObject(0)
                    ?.optJSONObject("slots")?.optJSONObject("main")?.optString("*").orEmpty()
                cleanWikitext(raw)
            } else {
                p.optString("extract").replace(Regex("\\s+"), " ").trim()
            }
            if (clean.isEmpty()) continue
            val valPair = rtitle to clean
            val aliases = LinkedHashSet<String>()
            aliases.add(rtitle)
            for (src in redirMap[rtitle].orEmpty()) {
                aliases.add(src)
                normMap[src]?.let { aliases.add(it) }
            }
            normMap[rtitle]?.let { aliases.add(it) }
            for (reqT in batch) {
                if (aliases.any { it.equals(reqT, ignoreCase = true) }) aliases.add(reqT)
            }
            for (al in aliases) {
                val alLow = al.lowercase()
                pageCache["$baseUrl|$alLow"] = valPair
                out[alLow] = valPair
            }
        }
        return out
    }

    data class ExtractedQuery(
        val srsearch: String,
        val phrases: List<String>,
        val qWords: List<String>,
        val hintTitles: List<String>,
    )

    fun extractQueries(rawQ: String): ExtractedQuery {
        var q = Regex("^\\s*.{0,32}?\\bQUESTION\\b[^?]{0,18}?\\bOF\\s+[A-Za-z0-9]{1,4}\\b[:.\\-\\s]*", RegexOption.IGNORE_CASE).replace(rawQ, "")
        q = Regex("\\s*\\bChapter\\s*\\d+\\b\\.?\\s*", RegexOption.IGNORE_CASE).replace(q, " ")
        q = q.trim().replace(Regex("\\s+"), " ")

        val phrases = ArrayList<String>()
        for (m in Regex("\"([^\"]{3,60})\"|\\u201c([^\\u201d]{3,60})\\u201d").findAll(q)) {
            val ph = (m.groupValues[1].ifEmpty { m.groupValues[2] }).trim().lowercase()
            if (ph.isNotEmpty() && ph !in phrases) phrases.add(ph)
        }
        for (m in Regex("\\b([A-Z][a-z0-9'-]+(?:\\s+(?:of|the|and|for|in)?\\s*[A-Z0-9][a-z0-9'-]+){1,3})\\b").findAll(q)) {
            val ph = m.groupValues[1].trim().replace(Regex("\\s+"), " ").lowercase()
            if (ph.length >= 5 && ph !in phrases && !ph.startsWith("which ") && !ph.startsWith("what ") && !ph.startsWith("who ") && !ph.startsWith("where ")) {
                phrases.add(ph)
            }
        }

        val qForToks = Regex("['\\u2019]s\\b").replace(q, "")
        val rawToks = Regex("[A-Za-z0-9'-]+").findAll(qForToks).map { it.value }.toList()
        val caps = rawToks.drop(1).filter { it.firstOrNull()?.isUpperCase() == true && it.lowercase() !in Q_STOPWORDS }
        val rest = rawToks.filter { it.lowercase() !in Q_STOPWORDS && it.length >= 2 && it !in caps }
        var sqToks = (caps + rest).take(5)
        if (sqToks.isEmpty()) sqToks = rawToks.filter { it.length >= 2 }.take(4)
        val srsearch = sqToks.joinToString(" ")

        val qn = LotmLore.normText(q)
        val qWords = qn.split(' ').filter { (it.length >= 3 || it.all { c -> c.isDigit() }) && it !in Q_STOPWORDS && it.isNotEmpty() }

        val hintTitles = ArrayList<String>()
        for (pw in LotmLore.PATHWAYS) {
            var matched = (listOf(pw.name) + pw.aliases).any { al ->
                val aln = LotmLore.normText(al)
                aln.length >= 4 && Regex("\\b${Regex.escape(aln)}\\b").containsMatchIn(qn)
            }
            if (!matched) {
                matched = pw.seqs.values.any { pot ->
                    val pn = LotmLore.normText(pot)
                    pn.length >= 5 && Regex("\\b${Regex.escape(pn)}\\b").containsMatchIn(qn)
                }
            }
            if (matched) {
                val tAb = "${pw.name} Pathway/Abilities"
                if (tAb !in hintTitles) hintTitles.add(tAb)
            }
        }
        return ExtractedQuery(srsearch, phrases, qWords, hintTitles.take(2))
    }

    private fun makeExcerpt(text: String, pos: Int, span: Int = 110): String {
        val lo = max(0, pos - span)
        val hi = min(text.length, pos + span)
        var seg = text.substring(lo, hi).replace("§HDR:", "").replace("§", " ").trim()
        if (lo > 0) seg = "...$seg"
        if (hi < text.length) seg = "$seg..."
        return seg.replace(Regex("\\s+"), " ")
    }

    private data class EvidenceResult(
        val scores: FloatArray,
        val bestTitles: Array<String>,
        val bestSnips: Array<String>,
        val excerpts: List<String>,
    )

    private fun scoreEvidencePages(
        question: String,
        options: List<String>,
        phrases: List<String>,
        qWords: List<String>,
        qPages: Map<String, Pair<String, String>>,
        optPages: Map<String, Pair<String, String>>,
    ): EvidenceResult {
        val qSeq = SEQ_NUM_RE.find(question)?.groupValues?.getOrNull(1)
        val qStems = LotmLore.stemToks(question) - Q_STOPWORDS
        val qn = LotmLore.normText(question)
        val targetPots = ArrayList<String>()
        for (pw in LotmLore.PATHWAYS) {
            for (pot in pw.seqs.values) {
                val pn = LotmLore.normText(pot)
                if (pn.length >= 5 && Regex("\\b${Regex.escape(pn)}\\b").containsMatchIn(qn)) {
                    targetPots.add(pn)
                }
            }
        }

        val scores = FloatArray(options.size)
        val bestTitles = Array(options.size) { "" }
        val bestSnips = Array(options.size) { "" }
        val collected = ArrayList<String>()

        val seenQPages = LinkedHashMap<String, String>()
        for ((rtitle, body) in qPages.values) {
            if (rtitle !in seenQPages) seenQPages[rtitle] = body
        }

        fun upd(idx: Int, v: Double, title: String, snip: String) {
            if (v > scores[idx]) {
                scores[idx] = v.toFloat()
                bestTitles[idx] = title
                bestSnips[idx] = snip
            }
            if (snip.isNotEmpty() && collected.size < 5) {
                val tag = "[$title] $snip"
                if (tag !in collected) collected.add(tag)
            }
        }

        for ((rtitle, body) in seenQPages) {
            val sections = splitSections(body)
            for ((hdr, secTxt) in sections) {
                val secLow = secTxt.lowercase()
                val hm = SEQ_NUM_RE.find(hdr)?.groupValues?.getOrNull(1)
                val secBoost = when {
                    qSeq != null && hm != null -> if (hm == qSeq) 2.6 else 0.20
                    targetPots.isNotEmpty() && targetPots.any { it in hdr } -> 2.6
                    hdr.isEmpty() -> 1.15
                    else -> 1.0
                }
                for ((i, opt) in options.withIndex()) {
                    val ol = opt.trim().lowercase()
                    if (ol.isEmpty()) continue
                    val owRaw = LotmLore.normText(ol).split(' ').filter { it.length >= 3 }
                    val ow = owRaw.filter { it !in Q_STOPWORDS }.ifEmpty { owRaw }
                    val pat = if (ol.length <= 5) Regex("\\b${Regex.escape(ol)}\\b") else Regex(Regex.escape(ol))
                    val matches = pat.findAll(secLow).take(8).toList()
                    if (matches.isNotEmpty()) {
                        for (m in matches) {
                            val win = secLow.substring(max(0, m.range.first - 260), min(secLow.length, m.range.last + 261))
                            val phHits = phrases.count { it in win }
                            val winStems = LotmLore.stemToks(win)
                            val wHits = if (qStems.isNotEmpty()) qStems.count { it in winStems } else qWords.count { it in win }
                            val rawSc = (0.35 + 0.85 * phHits + 0.20 * wHits) * secBoost
                            upd(i, rawSc, rtitle, makeExcerpt(secTxt, m.range.first))
                        }
                    } else if (ow.size >= 2) {
                        val probes = ArrayList<String>()
                        for (w in ow.sortedByDescending { it.length }.take(2)) {
                            val st = if (w.length >= 4) LotmLore.stemToks(w).minByOrNull { it.length } ?: w else w
                            if (st !in probes) probes.add(st)
                            if (w !in probes) probes.add(w)
                        }
                        var seenM: List<MatchResult> = emptyList()
                        for (pr in probes) {
                            if (seenM.isEmpty()) seenM = Regex(Regex.escape(pr)).findAll(secLow).take(8).toList()
                        }
                        for (m in seenM) {
                            val win = secLow.substring(max(0, m.range.first - 240), min(secLow.length, m.range.last + 241))
                            val winStems = LotmLore.stemToks(win)
                            val oh = ow.count { w -> w in win || LotmLore.stemToks(w).any { it in winStems } }.toDouble() / ow.size
                            if (oh >= 0.60) {
                                val phHits = phrases.count { it in win }
                                val qCov = if (qStems.isNotEmpty()) qStems.count { it in winStems }.toDouble() / qStems.size else 0.0
                                val rawSc = 0.85 * oh * (0.40 + 0.70 * phHits + qCov) * secBoost
                                upd(i, rawSc, rtitle, makeExcerpt(secTxt, m.range.first))
                            }
                        }
                    }
                }
            }
        }

        for ((i, opt) in options.withIndex()) {
            val key = opt.trim().lowercase()
            val (rtitle, body) = optPages[key] ?: continue
            val bodyClean = body.replace("§HDR:", "").replace("§", " ")
            val bl = bodyClean.lowercase()
            val intro = bl.take(1600)
            val phIntro = phrases.count { it in intro }
            val introStems = LotmLore.stemToks(intro)
            val qIntroCov = if (qStems.isNotEmpty()) qStems.count { it in introStems }.toDouble() / qStems.size else 0.0
            if (phIntro > 0 || qIntroCov >= 0.25) {
                upd(i, (1.10 * phIntro + 1.05 * qIntroCov) * 1.4, rtitle, makeExcerpt(bodyClean, 0, span = 140))
            }
            for (pr in phrases + qWords.take(4)) {
                for (m in Regex(Regex.escape(pr)).findAll(bl).take(6)) {
                    val win = bl.substring(max(0, m.range.first - 260), min(bl.length, m.range.last + 261))
                    val phHits = phrases.count { it in win }
                    val winStems = LotmLore.stemToks(win)
                    val wHits = if (qStems.isNotEmpty()) qStems.count { it in winStems } else qWords.count { it in win }
                    upd(i, 1.10 * phHits + 0.25 * wHits, rtitle, makeExcerpt(bodyClean, m.range.first))
                }
            }
        }
        return EvidenceResult(scores, bestTitles, bestSnips, collected)
    }

    private fun callLlmRag(question: String, options: List<String>, excerpts: List<String>, apiKey: String): Pair<Int, String>? {
        val key = apiKey.trim()
        if (key.isEmpty() || excerpts.isEmpty()) return null
        val ctx = excerpts.joinToString("\n").take(2500)
        val prompt = buildString {
            append("Answer the Lord of the Mysteries multiple-choice question strictly using the Wiki excerpts below. ")
            append("Reply ONLY with compact JSON: {\"choice\": <1-4>, \"reason\": \"<short quote>\"}.\n\n")
            append("Question: $question\n")
            options.forEachIndexed { idx, opt -> append("${idx + 1}: $opt\n") }
            append("\nWiki Excerpts:\n$ctx")
        }
        var conn: HttpURLConnection? = null
        return try {
            val txt: String
            if (key.startsWith("sk-")) {
                val payload = JSONObject().apply {
                    put("model", "gpt-4o-mini")
                    put("messages", JSONArray().put(JSONObject().put("role", "user").put("content", prompt)))
                    put("temperature", 0.0)
                    put("max_tokens", 120)
                }.toString()
                conn = (URL("https://api.openai.com/v1/chat/completions").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    doOutput = true
                    connectTimeout = 6000
                    readTimeout = 6000
                    setRequestProperty("Content-Type", "application/json")
                    setRequestProperty("Authorization", "Bearer $key")
                }
                OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(payload) }
                val raw = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                txt = JSONObject(raw).getJSONArray("choices").getJSONObject(0).getJSONObject("message").getString("content")
            } else {
                val url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${URLEncoder.encode(key, "UTF-8")}"
                val payload = JSONObject().apply {
                    put("contents", JSONArray().put(JSONObject().put("parts", JSONArray().put(JSONObject().put("text", prompt)))))
                    put("generationConfig", JSONObject().put("temperature", 0.0).put("maxOutputTokens", 120))
                }.toString()
                conn = (URL(url).openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    doOutput = true
                    connectTimeout = 6000
                    readTimeout = 6000
                    setRequestProperty("Content-Type", "application/json")
                }
                OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(payload) }
                val raw = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                txt = JSONObject(raw).getJSONArray("candidates").getJSONObject(0)
                    .getJSONObject("content").getJSONArray("parts").getJSONObject(0).getString("text")
            }
            val jsonStr = Regex("\\{.*\\}", RegexOption.DOT_MATCHES_ALL).find(txt)?.value ?: txt
            val parsed = JSONObject(jsonStr)
            val ch = parsed.optInt("choice", 0)
            if (ch in 1..options.size) {
                (ch - 1) to parsed.optString("reason", "").take(120)
            } else null
        } catch (_: Exception) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    fun seekOnlineAnswer(question: String, options: List<String>, timeoutMs: Int = 7000, apiKey: String = ""): OnlineResult {
        val validIdxs = options.indices.filter { LotmLore.normText(options[it]).isNotEmpty() }
        val negated = LotmLore.isNegatedQuestion(question)
        val emptyRes = OnlineResult(
            bestIdx = validIdxs.firstOrNull() ?: 0,
            confidence = 0f,
            scores = List(options.size) { 0f },
            source = "online_none",
            negated = negated,
        )
        if (question.isBlank() || validIdxs.isEmpty()) return emptyRes

        val (srsearch, phrases, qWords, hintTitles) = extractQueries(question)
        val perReqT = timeoutMs.coerceIn(2500, 6500)

        var ev: EvidenceResult
        var sourceTag = "wiki_evidence"
        try {
            val fSrch = pool.submit(Callable { if (srsearch.isNotEmpty()) wikiSearch(lotmWikiApi, srsearch, 4, perReqT) else emptyList() })
            val fOptp = pool.submit(Callable { fetchWikiPages(lotmWikiApi, options, perReqT) })
            val fHint = if (hintTitles.isNotEmpty()) pool.submit(Callable { fetchWikiPages(lotmWikiApi, hintTitles, perReqT) }) else null

            var srchTitles = fSrch.get(timeoutMs.toLong(), TimeUnit.MILLISECONDS)
            val hintPages = fHint?.get(timeoutMs.toLong(), TimeUnit.MILLISECONDS) ?: emptyMap()
            val optPages = fOptp.get(timeoutMs.toLong(), TimeUnit.MILLISECONDS)

            if (srchTitles.isEmpty()) {
                val sqParts = srsearch.split(' ').filter { it.isNotEmpty() }
                if (sqParts.size >= 3) {
                    srchTitles = wikiSearch(lotmWikiApi, "${sqParts[0]} ${sqParts[1]}", 4, perReqT)
                        .ifEmpty { wikiSearch(lotmWikiApi, "${sqParts[0]} ${sqParts.last()}", 4, perReqT) }
                        .ifEmpty { wikiSearch(lotmWikiApi, sqParts[0], 4, perReqT) }
                }
            }

            val already = (hintPages.keys + hintPages.values.map { it.first.lowercase() }).toSet()
            val needSrch = srchTitles.take(3).filter { it.lowercase() !in already }
            val qPages = LinkedHashMap(hintPages)
            if (needSrch.isNotEmpty()) qPages.putAll(fetchWikiPages(lotmWikiApi, needSrch, perReqT))

            ev = scoreEvidencePages(question, options, phrases, qWords, qPages, optPages)

            if ((ev.scores.maxOrNull() ?: 0f) < 0.40f) {
                val wpTitles = if (srsearch.isNotEmpty()) wikiSearch(wikipediaApi, srsearch, 3, perReqT) else emptyList()
                val wpPages = if (wpTitles.isNotEmpty()) fetchWikiPages(wikipediaApi, wpTitles.take(3), perReqT) else emptyMap()
                val wpOptPages = fetchWikiPages(wikipediaApi, options, perReqT)
                val wpEv = scoreEvidencePages(question, options, phrases, qWords, wpPages, wpOptPages)
                if ((wpEv.scores.maxOrNull() ?: 0f) > (ev.scores.maxOrNull() ?: 0f)) {
                    ev = wpEv
                    sourceTag = "wikipedia_evidence"
                }
            }
        } catch (_: Exception) {
            return emptyRes
        }

        callLlmRag(question, options, ev.excerpts, apiKey)?.let { (lIdx, lReason) ->
            return OnlineResult(
                bestIdx = lIdx,
                confidence = 0.95f,
                scores = ev.scores.toList(),
                source = "llm_rag",
                pageTitle = ev.bestTitles[lIdx].ifEmpty { "Wiki+LLM" },
                snippet = lReason.ifEmpty { ev.bestSnips[lIdx] },
                negated = negated,
            )
        }

        if (negated) {
            val posStrong = ev.scores.filter { it >= 0.45f }
            if (posStrong.size >= 2) {
                val bestIdx = validIdxs.minByOrNull { ev.scores[it] } ?: validIdxs[0]
                val topPos = posStrong.maxOrNull() ?: 1f
                val margin = topPos - ev.scores[bestIdx]
                val conf = min(1.0f, max(0.70f, 0.55f + 0.35f * (margin / max(0.5f, topPos))))
                val proofI = validIdxs.maxByOrNull { ev.scores[it] } ?: bestIdx
                return OnlineResult(
                    bestIdx = bestIdx,
                    confidence = conf,
                    scores = ev.scores.toList(),
                    source = "wiki_negated",
                    pageTitle = ev.bestTitles[proofI],
                    snippet = ev.bestSnips[proofI],
                    negated = true,
                )
            }
        }

        val bestIdx = validIdxs.maxByOrNull { ev.scores[it] } ?: validIdxs[0]
        val rawBest = ev.scores[bestIdx]
        if (rawBest <= 0f) return emptyRes
        val sortedS = ev.scores.sortedDescending()
        val second = sortedS.getOrElse(1) { 0f }
        val margin = max(0f, rawBest - second)
        val conf = min(1f, 0.35f * min(1f, rawBest / 1.4f) + 0.45f * min(1f, rawBest / 2.2f) + 0.20f * min(1f, margin / 0.5f))
        return OnlineResult(
            bestIdx = bestIdx,
            confidence = conf,
            scores = ev.scores.toList(),
            source = sourceTag,
            pageTitle = ev.bestTitles[bestIdx],
            snippet = ev.bestSnips[bestIdx],
            negated = negated,
        )
    }

    fun explainOnlineAnswer(question: String, correctAnswer: String, timeoutMs: Int = 4500): String {
        val ans = correctAnswer.trim()
        if (question.isBlank() || ans.isEmpty()) return ""
        return try {
            val (srsearch, phrases, qWords, hintTitles) = extractQueries(question)
            val perReqT = timeoutMs.coerceIn(2000, 5000)
            val fSrch = if (srsearch.isNotEmpty()) pool.submit(Callable { wikiSearch(lotmWikiApi, srsearch, 2, perReqT) }) else null
            val fOptp = pool.submit(Callable { fetchWikiPages(lotmWikiApi, listOf(ans), perReqT) })
            val fHint = if (hintTitles.isNotEmpty()) pool.submit(Callable { fetchWikiPages(lotmWikiApi, hintTitles.take(1), perReqT) }) else null

            val srchTitles = fSrch?.get(timeoutMs.toLong(), TimeUnit.MILLISECONDS) ?: emptyList()
            val hintPages = fHint?.get(timeoutMs.toLong(), TimeUnit.MILLISECONDS) ?: emptyMap()
            val optPages = fOptp.get(timeoutMs.toLong(), TimeUnit.MILLISECONDS)

            val already = (hintPages.keys + hintPages.values.map { it.first.lowercase() }).toSet()
            val needSrch = srchTitles.take(2).filter { it.lowercase() !in already }
            val qPages = LinkedHashMap(hintPages)
            if (needSrch.isNotEmpty()) qPages.putAll(fetchWikiPages(lotmWikiApi, needSrch, perReqT))

            val ev = scoreEvidencePages(question, listOf(ans), phrases, qWords, qPages, optPages)
            var title = ev.bestTitles.firstOrNull().orEmpty()
            var snip = ev.bestSnips.firstOrNull().orEmpty()
            if (snip.isEmpty() && ev.excerpts.isNotEmpty()) {
                val rawEx = ev.excerpts[0]
                if (rawEx.startsWith("[") && "] " in rawEx) {
                    val idx = rawEx.indexOf("] ")
                    title = rawEx.substring(1, idx)
                    snip = rawEx.substring(idx + 2)
                } else {
                    snip = rawEx
                }
            }
            if (snip.isEmpty()) {
                val kws = (qWords + LotmLore.normText(ans).split(' '))
                    .filter { it.length >= 4 && it !in Q_STOPWORDS }
                    .distinct()
                    .sortedByDescending { it.length }
                outer@ for ((rtitle, body) in qPages.values + optPages.values) {
                    val bl = body.lowercase()
                    for (kw in kws.take(5)) {
                        val pos = bl.indexOf(kw)
                        if (pos >= 0) {
                            title = rtitle
                            snip = makeExcerpt(body, pos, span = 115)
                            break@outer
                        }
                    }
                }
            }
            if (snip.isEmpty()) {
                val wpPages = fetchWikiPages(wikipediaApi, listOf(ans), perReqT)
                wpPages[ans.lowercase()]?.let { (wt, wb) ->
                    return "Wikipedia ($wt): ${wb.take(200).trim()}"
                }
                return ""
            }
            var cleanSnip = snip.replace(Regex("[*#;]+"), " ").replace(Regex("\\s+"), " ").trim()
            if (cleanSnip.length > 220) cleanSnip = cleanSnip.take(217).trimEnd() + "..."
            if (title.isNotEmpty()) "Wiki ($title): $cleanSnip" else cleanSnip
        } catch (_: Exception) {
            ""
        }
    }
}
