package com.lotm.farmbot.nightfall

import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

data class ScreenState(
    val revive: Pair<Float, Float>? = null,
    val giveup: Pair<Float, Float>? = null,
    val gold: Pair<Float, Float>? = null,
    val pick: Pair<Float, Float>? = null,
    val pickName: String = "",
    val nCards: Int = 0,
    val scale: Float = 1f,
) {
    val any: Boolean
        get() = revive != null || giveup != null || gold != null || pick != null || nCards >= 3
}

object ScreenClassifier {
    private val CARD_KINDS = listOf("health", "damage", "crit", "critdmg")

    private data class Pill(val cx: Float, val cy: Float, val w: Int, val h: Int)

    private fun pills(
        ref: IntArray,
        w: Int,
        h: Int,
        bLo: Int,
        gLo: Int,
        rLo: Int,
        bHi: Int,
        gHi: Int,
        rHi: Int,
        minWFrac: Float = 0.55f,
        hMinFrac: Float = 0.025f,
        hMaxFrac: Float = 0.10f,
    ): List<Pill> {
        val raw = ByteArray(w * h)
        for (i in ref.indices) {
            val c = ref[i]
            val r = (c ushr 16) and 0xFF
            val g = (c ushr 8) and 0xFF
            val b = c and 0xFF
            if (b in bLo..bHi && g in gLo..gHi && r in rLo..rHi) raw[i] = 1
        }
        val closed = ColorMath.closeRect(raw, w, h, 31, 17)
        val out = ArrayList<Pill>()
        for (b in ColorMath.connectedComponents(closed, w, h, minArea = 200)) {
            if (b.w >= minWFrac * w && b.h >= hMinFrac * h && b.h <= hMaxFrac * h && b.area >= 0.6f * b.w * b.h) {
                var rawCnt = 0
                for (yy in b.y until b.y + b.h) {
                    val row = yy * w
                    for (xx in b.x until b.x + b.w) {
                        if (raw[row + xx].toInt() != 0) rawCnt++
                    }
                }
                val rawFill = rawCnt.toFloat() / max(1, b.w * b.h)
                if (rawFill >= 0.45f) {
                    out.add(Pill(b.x + b.w / 2f, b.y + b.h / 2f, b.w, b.h))
                }
            }
        }
        return out.sortedBy { it.cy }
    }

    private fun cardKind(hue: Int): String = when {
        hue >= 155 || hue <= 4 -> "health"
        hue in 5..15 -> "damage"
        hue in 16..32 -> "crit"
        hue in 105..152 -> "critdmg"
        else -> "?"
    }

    private fun findBooster(
        w: Int,
        h: Int,
        hh: IntArray,
        ss: IntArray,
        vv: IntArray,
        prefer: List<String>,
    ): Triple<Pair<Float, Float>?, String, Int> {
        val mask = ByteArray(w * h) { i -> if (ss[i] > 90 && vv[i] in 56..214) 1 else 0 }
        val closed = ColorMath.closeRect(mask, w, h, 9, 9)
        val cards = ArrayList<Triple<Float, Float, String>>()
        for (b in ColorMath.connectedComponents(closed, w, h, minArea = (0.02f * w * h).toInt())) {
            if (b.w in (0.30f * w).toInt()..(0.52f * w).toInt() &&
                b.h in (0.12f * h).toInt()..(0.30f * h).toInt() &&
                b.area >= 0.55f * b.w * b.h
            ) {
                val hues = ArrayList<Int>()
                var redHits = 0
                val x0 = b.x + b.w / 6
                val x1 = b.x + (5 * b.w) / 6
                val y0 = b.y + b.h / 5
                val y1 = b.y + (4 * b.h) / 5
                for (yy in y0 until y1 step 2) {
                    val row = yy * w
                    for (xx in x0 until x1 step 2) {
                        val idx = row + xx
                        if (ss[idx] > 90) {
                            val hVal = hh[idx]
                            hues.add(hVal)
                            if (hVal >= 155 || hVal <= 4) redHits++
                        }
                    }
                }
                if (hues.isEmpty()) continue
                val kind = if (redHits.toFloat() / hues.size > 0.5f) {
                    "health"
                } else {
                    val unwrapped = hues.map { if (it > 150) it - 180 else it }.sorted()
                    val med = (unwrapped[unwrapped.size / 2] + 180) % 180
                    cardKind(med)
                }
                cards.add(Triple(b.x + b.w / 2f, b.y + b.h / 2f, kind))
            }
        }
        if (cards.size < 3) return Triple(null, "", cards.size)
        val order = prefer + CARD_KINDS.filter { it !in prefer }
        for (k in order) {
            for (c in cards) {
                if (c.third == k) return Triple(c.first to c.second, k, cards.size)
            }
        }
        val first = cards.sortedWith(compareBy({ it.second }, { it.first })).first()
        return Triple(first.first to first.second, "first card", cards.size)
    }

    fun classify(pixels: IntArray, w0: Int, h0: Int, prefer: List<String> = listOf("health")): ScreenState {
        if (w0 <= 0 || h0 <= 0) return ScreenState()
        val scale = w0.toFloat() / NightfallVision.REF_W
        val rw = NightfallVision.REF_W
        val rh = max(1, (h0 / scale).roundToInt())
        val ref = ColorMath.resizePixels(pixels, w0, h0, rw, rh)
        val hh = IntArray(rw * rh)
        val ss = IntArray(rw * rh)
        val vv = IntArray(rw * rh)
        ColorMath.rgbToHsvPlanes(ref, hh, ss, vv)

        val rev = pills(ref, rw, rh, 106, 131, 117, 166, 191, 177)
        val brown = pills(ref, rw, rh, 15, 30, 38, 42, 52, 64)
        val gold = pills(ref, rw, rh, 80, 140, 170, 140, 200, 228, hMinFrac = 0.025f, hMaxFrac = 0.135f)
            .filter { it.cy > 0.5f * rh }

        val revive = rev.firstOrNull()?.let { it.cx to it.cy }
        var giveup: Pair<Float, Float>? = null
        if (brown.isNotEmpty()) {
            giveup = if (revive != null) {
                val above = brown.filter { (revive.second - it.cy) in (0.04f * rh)..(0.12f * rh) }
                above.lastOrNull()?.let { it.cx to it.cy }
            } else {
                brown.last().let { it.cx to it.cy }
            }
        }
        if (revive != null && giveup == null) {
            giveup = revive.first to (revive.second - 0.075f * rh)
        }

        val (pick, pname, ncards) = findBooster(rw, rh, hh, ss, vv, prefer)
        if (pick != null) {
            return ScreenState(pick = pick, pickName = pname, nCards = ncards, scale = scale)
        }
        return ScreenState(
            revive = revive,
            giveup = giveup,
            gold = gold.lastOrNull()?.let { it.cx to it.cy },
            scale = scale,
            nCards = ncards,
        )
    }
}
