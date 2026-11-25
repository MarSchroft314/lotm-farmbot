package com.lotm.farmbot.quiz

import com.lotm.farmbot.nightfall.ColorMath
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

object QuizVisuals {
    private val ANSWER_WAS_RE = Regex("answer\\s+was\\s+[\"\\u201c\\u201d'`]?(.+?)[\"\\u201c\\u201d'`]?\\.?$", RegexOption.IGNORE_CASE)
    private val QUESTION_OF_RE = Regex("\\bQUESTION\\b.*\\bOF\\b", RegexOption.IGNORE_CASE)

    /** Fast check (< 2ms, zero OCR) for the 4-diamond Random Divination quiz screen. */
    fun isQuizScreen(pixels: IntArray, w: Int, h: Int): Pair<Boolean, List<Float>> {
        if (w < 240 || h < 400 || pixels.size < w * h) return false to emptyList()

        // 1. Check dark backdrop median luminance < 58 on subsampled interior grid
        val gy0 = (0.10f * h).toInt()
        val gy1 = (0.85f * h).toInt()
        val gx0 = (0.05f * w).toInt()
        val gx1 = (0.95f * w).toInt()
        val hist = IntArray(256)
        var total = 0
        val stepY = max(4, (gy1 - gy0) / 48)
        val stepX = max(4, (gx1 - gx0) / 48)
        var y = gy0
        while (y < gy1) {
            val row = y * w
            var x = gx0
            while (x < gx1) {
                val c = pixels[row + x]
                val lum = (77 * ((c ushr 16) and 0xFF) + 150 * ((c ushr 8) and 0xFF) + 29 * (c and 0xFF)) ushr 8
                hist[lum]++
                total++
                x += stepX
            }
            y += stepY
        }
        var cum = 0
        var median = 255
        val half = total / 2
        for (v in 0..255) {
            cum += hist[v]
            if (cum >= half) {
                median = v
                break
            }
        }
        if (median >= 58) return false to emptyList()

        // 2. Scan left strip [0.045*w .. 0.185*w, 0.22*h .. 0.95*h] for 4 option diamonds
        val x0 = (0.045f * w).toInt()
        val x1 = (0.185f * w).toInt()
        val y0 = (0.22f * h).toInt()
        val y1 = (0.95f * h).toInt()
        val rw = max(1, x1 - x0)
        val rh = max(1, y1 - y0)
        val roiGray = IntArray(rw * rh)
        for (ry in 0 until rh) {
            val srcRow = (y0 + ry) * w
            val dstRow = ry * rw
            for (rx in 0 until rw) {
                val c = pixels[srcRow + x0 + rx]
                roiGray[dstRow + rx] = (77 * ((c ushr 16) and 0xFF) + 150 * ((c ushr 8) and 0xFF) + 29 * (c and 0xFF)) ushr 8
            }
        }
        val edges = ByteArray(rw * rh)
        for (ry in 1 until rh - 1) {
            val rPrev = (ry - 1) * rw
            val rCur = ry * rw
            val rNext = (ry + 1) * rw
            for (rx in 1 until rw - 1) {
                val gx = -roiGray[rPrev + rx - 1] + roiGray[rPrev + rx + 1] -
                    2 * roiGray[rCur + rx - 1] + 2 * roiGray[rCur + rx + 1] -
                    roiGray[rNext + rx - 1] + roiGray[rNext + rx + 1]
                val gy = -roiGray[rPrev + rx - 1] - 2 * roiGray[rPrev + rx] - roiGray[rPrev + rx + 1] +
                    roiGray[rNext + rx - 1] + 2 * roiGray[rNext + rx] + roiGray[rNext + rx + 1]
                if (abs(gx) + abs(gy) >= 75) edges[rCur + rx] = 1
            }
        }
        val dil = ColorMath.dilateRect(edges, rw, rh, 3, 3)
        val blobs = ColorMath.connectedComponents(dil, rw, rh, minArea = 20)

        val cands = ArrayList<Pair<Float, Float>>()
        for (b in blobs) {
            val aspect = b.w.toFloat() / max(1, b.h)
            if (b.w >= 0.055f * w && b.w <= 0.125f * w && b.h >= 0.055f * w && b.h <= 0.125f * w && aspect in 0.72f..1.38f) {
                cands.add((y0 + b.y + b.h / 2f) to (x0 + b.x + b.w / 2f))
            }
        }
        cands.sortBy { it.first }
        val merged = ArrayList<Pair<Float, Float>>()
        for (c in cands) {
            if (merged.isEmpty() || abs(c.first - merged.last().first) >= 0.06f * h) {
                merged.add(c)
            }
        }
        if (merged.size < 3) return false to emptyList()

        var bestRun = emptyList<Pair<Float, Float>>()
        for (i in merged.indices) {
            val run = ArrayList<Pair<Float, Float>>()
            run.add(merged[i])
            for (j in i + 1 until merged.size) {
                val gap = merged[j].first - run.last().first
                if (((gap in (0.085f * h)..(0.145f * h)) || (gap in (0.175f * h)..(0.285f * h))) &&
                    abs(merged[j].second - run[0].second) <= 0.045f * w
                ) {
                    run.add(merged[j])
                }
            }
            if (run.size > bestRun.size) bestRun = run
        }
        if (bestRun.size < 3) return false to emptyList()

        val meanCx = bestRun.map { it.second }.average()
        val stdCx = sqrt(bestRun.map { (it.second - meanCx) * (it.second - meanCx) }.average())
        if (stdCx > 0.025 * w) return false to emptyList()

        val cys = bestRun.map { it.first }
        if (cys.size >= 4) return true to cys.take(4)

        val gaps = listOf(cys[1] - cys[0], cys[2] - cys[1])
        val unitGaps = gaps.map { if (it > 0.16f * h) it / 2f else it }.sorted()
        var step = unitGaps[unitGaps.size / 2]
        if (step !in (0.085f * h)..(0.145f * h)) step = 0.113f * h

        val yStart = cys[0]
        if (gaps[0] > 0.16f * h || gaps[1] > 0.16f * h) {
            val offsets = cys.map { ((it - yStart) / step).roundToInt() }
            if (offsets == listOf(0, 2, 3)) {
                val base = listOf(cys[0], cys[1] - 2 * step, cys[2] - 3 * step).average().toFloat()
                return true to (0..3).map { base + it * step }
            }
            if (offsets == listOf(0, 1, 3)) {
                val base = listOf(cys[0], cys[1] - step, cys[2] - 3 * step).average().toFloat()
                return true to (0..3).map { base + it * step }
            }
        }
        if (cys[2] + step <= 0.94f * h) {
            return true to listOf(cys[0], cys[1], cys[2], cys[2] + step)
        }
        if (cys[0] > 0.62f * h && cys[0] - step >= 0.35f * h) {
            return true to listOf(cys[0] - step, cys[0], cys[1], cys[2])
        }
        return true to listOf(cys[0], cys[1], cys[2], min(0.94f * h, cys[2] + step))
    }

    private fun joinWordsOrdered(words: List<OcrWord>, rowTol: Float): String {
        if (words.isEmpty()) return ""
        val sortedW = words.sortedWith(compareBy({ (it.y0 + it.y1) * 0.5f }, { it.x0 }))
        val rows = ArrayList<MutableList<OcrWord>>()
        for (wd in sortedW) {
            val wy = (wd.y0 + wd.y1) * 0.5f
            if (rows.isEmpty()) {
                rows.add(mutableListOf(wd))
            } else {
                val prevY = rows.last().map { (it.y0 + it.y1) * 0.5f }.average().toFloat()
                if (abs(wy - prevY) <= rowTol) rows.last().add(wd) else rows.add(mutableListOf(wd))
            }
        }
        return rows.joinToString(" ") { row ->
            row.sortBy { it.x0 }
            row.map { it.text.trim() }.filter { it.isNotEmpty() }.joinToString(" ")
        }.trim()
    }

    private fun detectBottomGoldBtn(pixels: IntArray, w: Int, h: Int): Pair<Float, Float>? {
        val y0 = (0.88f * h).toInt()
        val rh = h - y0
        if (rh <= 0) return null
        val mask = ByteArray(w * rh)
        for (ry in 0 until rh) {
            val srcRow = (y0 + ry) * w
            val dstRow = ry * w
            for (x in 0 until w) {
                val c = pixels[srcRow + x]
                val r = (c ushr 16) and 0xFF
                val g = (c ushr 8) and 0xFF
                val b = c and 0xFF
                if (b in 70..155 && g in 135..220 && r in 165..245) {
                    mask[dstRow + x] = 1
                }
            }
        }
        val closed = ColorMath.closeRect(mask, w, rh, 25, 13)
        var best: Pair<Float, Float>? = null
        var bestArea = 0
        for (b in ColorMath.connectedComponents(closed, w, rh, minArea = 200)) {
            if (b.w >= 0.55f * w && b.h >= 0.035f * h && b.area >= 0.45f * b.w * b.h && b.area > bestArea) {
                bestArea = b.area
                best = b.cx to (y0 + b.cy)
            }
        }
        return best
    }

    fun parseQuizState(pixels: IntArray, w: Int, h: Int, cys: List<Float>, ocr: OcrScan): QuizState {
        val rowTol = max(10f, 0.018f * h)

        var qTop = 0.125f * h
        for (ln in ocr.lines) {
            val ym = (ln.y0 + ln.y1) * 0.5f
            if (ym in (0.08f * h)..(cys[0] - 0.10f * h) && QUESTION_OF_RE.containsMatchIn(ln.text)) {
                qTop = max(qTop, ln.y1 + 0.014f * h)
                break
            }
        }

        val qWords = ocr.words.filter { wd ->
            val ym = (wd.y0 + wd.y1) * 0.5f
            val xm = (wd.x0 + wd.x1) * 0.5f
            ym in qTop..(cys[0] - 0.052f * h) &&
                xm in (0.04f * w)..(0.96f * w) &&
                !(xm >= 0.76f * w && ym <= 0.22f * h)
        }
        val rawQ = joinWordsOrdered(qWords, rowTol)
        val chapter = QuizStore.extractChapterTag(rawQ)
        val question = QuizStore.cleanQuestionText(rawQ)

        val options = (0 until 4).map { k ->
            val cy = cys[k]
            val oWords = ocr.words.filter { wd ->
                val xm = (wd.x0 + wd.x1) * 0.5f
                val ym = (wd.y0 + wd.y1) * 0.5f
                xm in (0.17f * w)..(0.84f * w) && abs(ym - cy) <= 0.048f * h
            }
            joinWordsOrdered(oWords, rowTol)
        }

        // Visual reveal checks (green checkmark, gold border, red wrong border)
        val scaleArea = (w * h) / (720f * 1280f)
        val greenThr = 30f * scaleArea
        val borderThr = 900f * scaleArea
        val redQuietThr = 350f * scaleArea

        val greenCounts = IntArray(4)
        val goldCounts = IntArray(4)
        val redCounts = IntArray(4)
        val rxIcon0 = (0.83f * w).toInt().coerceIn(0, w)
        val rxIcon1 = (0.95f * w).toInt().coerceIn(0, w)
        val bx0 = (0.025f * w).toInt().coerceIn(0, w)
        val bx1 = (0.975f * w).toInt().coerceIn(0, w)

        for (k in 0 until 4) {
            val ry0 = (cys[k] - 0.047f * h).toInt().coerceIn(0, h)
            val ry1 = (cys[k] + 0.047f * h).toInt().coerceIn(0, h)
            var grn = 0
            var gld = 0
            var red = 0
            for (y in ry0 until ry1) {
                val row = y * w
                for (x in bx0 until bx1) {
                    val (hh, ss, vv) = ColorMath.rgbToHsvSingle(pixels[row + x])
                    if (x in rxIcon0 until rxIcon1 && hh in 50..95 && ss >= 75 && vv >= 65) grn++
                    if (hh in 16..28 && ss >= 90 && vv >= 140) gld++
                    if ((hh <= 10 || hh >= 170) && ss >= 90 && vv >= 115) red++
                }
            }
            greenCounts[k] = grn
            goldCounts[k] = gld
            redCounts[k] = red
        }

        val bestGrnI = greenCounts.indices.maxByOrNull { greenCounts[it] } ?: 0
        val bestGldI = goldCounts.indices.maxByOrNull { goldCounts[it] } ?: 0
        val greenIdx: Int? = when {
            greenCounts[bestGrnI] >= greenThr -> bestGrnI
            goldCounts[bestGldI] >= borderThr && redCounts[bestGldI] < redQuietThr -> bestGldI
            else -> null
        }
        val bestRedI = redCounts.indices.maxByOrNull { redCounts[it] } ?: 0
        val redIdx: Int? = if (redCounts[bestRedI] >= borderThr) bestRedI else null

        val bottomBtn = detectBottomGoldBtn(pixels, w, h)
        val bottomText = ocr.lines.filter { (it.y0 + it.y1) * 0.5f >= 0.88f * h }.joinToString(" ") { it.text }.trim()

        val midLines = ocr.lines
            .filter { val ym = (it.y0 + it.y1) * 0.5f; ym in (cys[3] + 0.05f * h)..(0.89f * h) }
            .sortedBy { it.y0 }
        var revealAnswer = ""
        for (i in midLines.indices) {
            val txt = midLines[i].text.trim()
            val m = ANSWER_WAS_RE.find(txt)
            if (m != null) {
                var ans = m.groupValues[1].trim().trim('"', '\u201c', '\u201d', '\'', '`', '.')
                if (("\"" in txt || "\u201c" in txt) && txt.count { it == '"' } == 1 && i + 1 < midLines.size) {
                    val nxt = midLines[i + 1].text.trim()
                    if ("\"" in nxt || "\u201d" in nxt) {
                        ans = (ans + " " + nxt.substringBefore('"').substringBefore('\u201d')).trim('"', '\u201c', '\u201d', '\'', '`', '.', ' ')
                    }
                }
                revealAnswer = ans
                break
            }
        }
        val revealExpl = midLines.map { it.text.trim() }.filter { it.isNotEmpty() }.joinToString(" ")
        val isRevealed = bottomBtn != null || greenIdx != null || redIdx != null || revealAnswer.isNotEmpty()

        return QuizState(
            question = question,
            options = options,
            cys = cys,
            greenIdx = greenIdx,
            redIdx = redIdx,
            revealAnswer = revealAnswer,
            bottomBtn = bottomBtn,
            bottomText = bottomText,
            isRevealed = isRevealed,
            chapter = chapter,
            revealExplanation = revealExpl,
        )
    }

    fun isSafePostQuizGold(ocr: OcrScan, h: Int): Boolean {
        val txt = ocr.lines
            .filter { (it.y0 + it.y1) * 0.5f >= 0.70f * h }
            .joinToString(" ") { it.text }
            .uppercase()
        return listOf("COIN", "AGAIN", "DIVIN", "RETRY").none { it in txt }
    }
}
