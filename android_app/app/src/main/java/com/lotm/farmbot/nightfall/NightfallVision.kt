package com.lotm.farmbot.nightfall

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

data class Pt2(val x: Float, val y: Float) {
    operator fun plus(o: Pt2) = Pt2(x + o.x, y + o.y)
    operator fun minus(o: Pt2) = Pt2(x - o.x, y - o.y)
    operator fun times(k: Float) = Pt2(x * k, y * k)
    fun norm(): Float = hypot(x, y)
    fun dot(o: Pt2): Float = x * o.x + y * o.y
}

data class PurpleZone(val cx: Float, val cy: Float, val rx: Float, val ry: Float)
data class FireCand(val x: Float, val y: Float, val area: Int)

data class Scene(
    val scale: Float,
    val w: Int,
    val h: Int,
    val player: Pt2,
    var enemies: List<Pt2>,
    val boss: Pt2?,
    var bullets: List<Pt2>,
    var bulletDirs: MutableList<Pt2>,
    val bulletCore: List<Boolean>,
    val gems: List<Pt2>,
    val items: List<Pt2>,
    val hearts: List<Pt2>,
    val fire: List<FireCand>,
    val nextBtn: Pt2?,
    val minimapDir: Pt2?,
    val mmDots: List<Pt2>,
    val hpFrac: Float?,
    val hudOk: Boolean,
    val voidMask: ByteArray?,
    val chest: Pt2?,
    val chestSrc: String,
    val zones: List<PurpleZone>,
    val trackGray: FloatArray?,
    val trackW: Int,
    val trackH: Int,
    val skillCharge: Float?,
    val skillReady: Boolean,
    val skillPos: Pt2?,
    var cam: Pt2? = null,
    var gemsMem: List<Pt2>? = null,
    var gemsKinds: List<String> = emptyList(),
    var gemsVis: List<Boolean>? = null,
    var chestMem: List<Pt2>? = null,
    var bounds: QuadBounds? = null,
    var obstacles: List<Pt2> = emptyList(),
    var nFire: Int = 0,
)

data class QuadBounds(val l: Float?, val r: Float?, val t: Float?, val b: Float?)

object NightfallVision {
    const val REF_W = 400

    private var stripL = 0
    private var stripR = 0
    private val histL = ArrayList<Int>()
    private val histR = ArrayList<Int>()
    private var hpMaxW = 70f

    fun resetStrip() {
        stripL = 0
        stripR = 0
        histL.clear()
        histR.clear()
        hpMaxW = 70f
    }

    /** Multi-DPI HUD detector (matching both DPI 320 and DPI 240 phone/emulator layouts). */
    private fun detectHud(w: Int, h: Int, hh: IntArray, ss: IntArray, vv: IntArray, gray: IntArray): Pair<Blob?, Triple<Float, Float, Float>?> {
        // 1. Health bar in top-left ROI [y: 10..62, x: 52..220]
        val redMask = ByteArray(w * h)
        val ry1 = min(h, 62)
        val rx1 = min(w, 220)
        for (y in 10 until ry1) {
            val row = y * w
            for (x in 52 until rx1) {
                val i = row + x
                if ((hh[i] <= 8 || hh[i] >= 170) && ss[i] > 110 && vv[i] > 110) {
                    redMask[i] = 1
                }
            }
        }
        val redClosed = ColorMath.closeRect(redMask, w, h, 9, 3)
        var hp: Blob? = null
        for (b in ColorMath.connectedComponents(redClosed, w, h, minArea = 12)) {
            if (b.w >= 12 && b.h in 5..26 && b.area >= 0.60f * b.w * b.h && (hp == null || b.w > hp.w)) {
                hp = b
            }
        }

        // 2. Minimap circular radar in sub [:260, :140] across radii 20..52
        val sw = min(w, 140)
        val sh = min(h, 260)
        val gxArr = IntArray(sw * sh)
        val gyArr = IntArray(sw * sh)
        val isEdge = ByteArray(sw * sh)
        for (y in 1 until sh - 1) {
            val rp = (y - 1) * w
            val rc = y * w
            val rn = (y + 1) * w
            for (x in 1 until sw - 1) {
                val gx = -gray[rp + x - 1] + gray[rp + x + 1] - 2 * gray[rc + x - 1] + 2 * gray[rc + x + 1] - gray[rn + x - 1] + gray[rn + x + 1]
                val gy = -gray[rp + x - 1] - 2 * gray[rp + x] - gray[rp + x + 1] + gray[rn + x - 1] + 2 * gray[rn + x] + gray[rn + x + 1]
                val idx = y * sw + x
                gxArr[idx] = gx
                gyArr[idx] = gy
                if (abs(gx) + abs(gy) >= 85) isEdge[idx] = 1
            }
        }

        // Vote for circle center & radius using edge gradient direction on coarse 2px grid
        val cw = (sw + 1) / 2
        val ch = (sh + 1) / 2
        val acc = IntArray(cw * ch * 17) // r step 2 from 20..52 (17 bins)
        for (y in 2 until sh - 2 step 2) {
            for (x in 2 until sw - 2 step 2) {
                val idx = y * sw + x
                if (isEdge[idx].toInt() == 0) continue
                val gx = gxArr[idx].toFloat()
                val gy = gyArr[idx].toFloat()
                val mag = hypot(gx, gy)
                if (mag < 1f) continue
                val ux = gx / mag
                val uy = gy / mag
                for (rBin in 0..16) {
                    val r = 20 + rBin * 2
                    for (sgn in intArrayOf(-1, 1)) {
                        val cx = ((x + sgn * ux * r) * 0.5f).roundToInt()
                        val cy = ((y + sgn * uy * r) * 0.5f).roundToInt()
                        if (cx in 5 until min(cw, 52) && cy in 32 until min(ch, 84)) {
                            acc[(cy * cw + cx) * 17 + rBin]++
                        }
                    }
                }
            }
        }

        // Extract top circle candidates (non-max suppression in 14x14 px)
        val rawCands = ArrayList<Pair<Int, Triple<Float, Float, Float>>>()
        for (cyb in 32 until min(ch, 84)) {
            for (cxb in 5 until min(cw, 52)) {
                var bestR = 0
                var bestV = 0
                val base = (cyb * cw + cxb) * 17
                for (rBin in 0..16) {
                    val v = acc[base + rBin]
                    if (v > bestV) {
                        bestV = v
                        bestR = 20 + rBin * 2
                    }
                }
                if (bestV >= 8) {
                    rawCands.add(bestV to Triple(cxb * 2f, cyb * 2f, bestR.toFloat()))
                }
            }
        }
        rawCands.sortByDescending { it.first }
        val topCircles = ArrayList<Triple<Float, Float, Float>>()
        for ((_, c) in rawCands) {
            if (topCircles.none { hypot(it.first - c.first, it.second - c.second) < 22f }) {
                topCircles.add(c)
                if (topCircles.size >= 8) break
            }
        }

        var bestMm: Triple<Float, Float, Float>? = null
        var bestScore = -1e9f
        for ((cx, cy, cr) in topCircles) {
            if (cy !in 65f..165f || cx >= 100f) continue
            val rIn = max(8f, cr - 4f)
            val rIn2 = rIn * rIn
            val x0 = max(0, (cx - cr).toInt())
            val x1 = min(w - 1, (cx + cr).toInt())
            val y0 = max(0, (cy - cr).toInt())
            val y1 = min(h - 1, (cy + cr).toInt())
            val vHist = IntArray(256)
            var area = 0
            var nw = 0
            var wxSum = 0f
            var wySum = 0f
            var nRed = 0
            for (py in y0..y1) {
                val dy = py - cy
                val dy2 = dy * dy
                val row = py * w
                for (px in x0..x1) {
                    val dx = px - cx
                    if (dx * dx + dy2 > rIn2) continue
                    val idx = row + px
                    val hv = hh[idx]
                    val sv = ss[idx]
                    val vvVal = vv[idx]
                    vHist[vvVal]++
                    area++
                    if (vvVal > 205 && sv < 65) {
                        nw++
                        wxSum += px
                        wySum += py
                    }
                    if ((hv <= 12 || hv >= 168) && sv > 130 && vvVal > 130) {
                        nRed++
                    }
                }
            }
            if (area < 50) continue
            var cum = 0
            var medV = 255
            val half = area / 2
            for (v in 0..255) {
                cum += vHist[v]
                if (cum >= half) {
                    medV = v
                    break
                }
            }
            if (medV >= 70) continue
            if (nw in 2..min(35, (0.08f * area).toInt())) {
                val wx = wxSum / nw
                val wy = wySum / nw
                val wDist = hypot(wx - cx, wy - cy)
                if (wDist <= 0.45f * cr) {
                    val sc = 20f * min(nRed, 8) + 15f * max(0f, 1f - wDist / (0.5f * cr)) + 8f * (1f - (cy - 65f) / 100f)
                    if (sc > bestScore) {
                        bestScore = sc
                        bestMm = Triple(cx, cy, cr)
                    }
                }
            }
        }
        return hp to bestMm
    }

    private fun detectSkillInfo(w: Int, h: Int, hh: IntArray, ss: IntArray, vv: IntArray): Triple<Float, Boolean, Pt2> {
        val cands = listOf(
            Triple(0.142f, 0.159f, 0.092f),
            Triple(0.137f, 0.168f, 0.086f),
            Triple(0.082f, 0.101f, 0.056f),
        )
        var bestCharge = -1f
        var bestPos = Pt2(w - 0.142f * w, h - 0.159f * w)
        for ((bx, by, br) in cands) {
            val cx = w - bx * w
            val cy = h - by * w
            val r = br * w
            var lit = 0
            for (k in 0 until 36) {
                val ang = k * (2.0 * Math.PI / 36.0)
                val px = (cx + r * cos(ang)).roundToInt()
                val py = (cy + r * sin(ang)).roundToInt()
                if (px in 0 until w && py in 0 until h) {
                    var hit = false
                    for (yy in max(0, py - 1)..min(h - 1, py + 1)) {
                        val row = yy * w
                        for (xx in max(0, px - 1)..min(w - 1, px + 1)) {
                            val idx = row + xx
                            if (hh[idx] in 110..155 && ss[idx] >= 45 && vv[idx] >= 140) {
                                hit = true
                                break
                            }
                        }
                        if (hit) break
                    }
                    if (hit) lit++
                }
            }
            val chg = lit / 36f
            if (chg > bestCharge) {
                bestCharge = chg
                bestPos = Pt2(cx, cy)
            }
        }
        bestCharge = max(0f, bestCharge)
        return Triple(bestCharge, bestCharge >= 0.86f, bestPos)
    }

    private fun minimapEnemies(
        w: Int,
        h: Int,
        hh: IntArray,
        ss: IntArray,
        vv: IntArray,
        mm: Triple<Float, Float, Float>?,
        player: Pt2,
    ): Triple<List<Pt2>, Float?, List<Pt2>> {
        if (mm == null) return Triple(emptyList(), null, emptyList())
        val (mx, my, mr) = mm
        val r1 = (mr - 5f) * (mr - 5f)
        val r2 = (mr - 9f) * (mr - 9f)
        val redMask = ByteArray(w * h)
        val lineMask = ByteArray(w * h)
        var wxSum = 0f
        var wySum = 0f
        var wn = 0
        val y0 = max(0, (my - mr).toInt())
        val y1 = min(h - 1, (my + mr).toInt())
        val x0 = max(0, (mx - mr).toInt())
        val x1 = min(w - 1, (mx + mr).toInt())

        for (y in y0..y1) {
            val dy = y - my
            val dy2 = dy * dy
            val row = y * w
            for (x in x0..x1) {
                val d2 = (x - mx) * (x - mx) + dy2
                if (d2 > r1) continue
                val i = row + x
                val hv = hh[i]
                val sv = ss[i]
                val vvVal = vv[i]
                val isRed = (hv <= 10 || hv >= 170) && sv > 120 && vvVal > 140
                val isWhite = vvVal > 215 && sv < 60
                if (isRed) redMask[i] = 1
                if (isWhite) {
                    wxSum += x
                    wySum += y
                    wn++
                }
                if (d2 <= r2 && !isRed && !isWhite && vvVal in 46..149 && sv < 90) {
                    lineMask[i] = 1
                }
            }
        }
        if (wn < 2) return Triple(emptyList(), null, emptyList())
        val pw = Pt2(wxSum / wn, wySum / wn)

        var kFactor: Float? = null
        var bestArea = 0
        for (b in ColorMath.connectedComponents(lineMask, w, h, minArea = 18)) {
            val asp = b.w.toFloat() / max(1, b.h)
            if (b.h in 14..64 && b.w in 7..40 && asp in 0.35f..0.70f && b.w * b.h > bestArea) {
                bestArea = b.w * b.h
                kFactor = 0.5f * (w.toFloat() / b.w + h.toFloat() / b.h)
            }
        }
        val kEff = kFactor ?: 17.5f

        val pts = ArrayList<Pt2>()
        for (y in y0..y1) {
            val row = y * w
            for (x in x0..x1) {
                if (redMask[row + x].toInt() != 0) {
                    pts.add(player + (Pt2(x.toFloat(), y.toFloat()) - pw) * kEff)
                }
            }
        }
        val dots = ColorMath.connectedComponents(redMask, w, h, minArea = 2)
            .map { b -> player + (Pt2(b.cx, b.cy) - pw) * kEff }
        return Triple(pts, kFactor, dots)
    }

    fun analyze(pixels: IntArray, w0: Int, h0: Int): Scene {
        val scale = w0.toFloat() / REF_W
        val w = REF_W
        val h = max(1, (h0 / scale).roundToInt())
        val img = ColorMath.resizePixels(pixels, w0, h0, w, h)
        val hh = IntArray(w * h)
        val ss = IntArray(w * h)
        val vv = IntArray(w * h)
        ColorMath.rgbToHsvPlanes(img, hh, ss, vv)
        val gray = ColorMath.grayPlane(img)

        val (hpBox, mmC) = detectHud(w, h, hh, ss, vv, gray)
        val hudBottom = ((mmC?.let { it.second + it.third + 6f } ?: 215f)).coerceIn(150f, 260f)
        val bottomMargin = 20
        val player = Pt2(0.50f * w, 0.465f * h)

        val play = ByteArray(w * h)
        val yPlay0 = hudBottom.toInt().coerceIn(0, h)
        val yPlay1 = (h - bottomMargin).coerceIn(yPlay0, h)
        for (y in yPlay0 until yPlay1) {
            val row = y * w
            for (x in 0 until w) {
                if (y >= h - 300 && x >= 320) continue
                if (y < hudBottom.toInt() + 80 && x >= 335) continue
                play[row + x] = 1
            }
        }

        // Fixed black bezel strip filtering
        var bL = 0
        var bR = 0
        val colPlay = IntArray(w)
        val colBlack = IntArray(w)
        for (y in yPlay0 until yPlay1) {
            val row = y * w
            for (x in 0 until w) {
                if (play[row + x].toInt() != 0) {
                    colPlay[x]++
                    if (vv[row + x] <= 20) colBlack[x]++
                }
            }
        }
        val colR = FloatArray(w) { x -> colBlack[x].toFloat() / max(1, colPlay[x]) }
        while (bR < w / 3 && colR[w - 1 - bR] >= 0.4f) bR++
        while (bL < w / 3 && colR[bL] >= 0.4f) bL++
        histL.add(bL); if (histL.size > 60) histL.removeAt(0)
        histR.add(bR); if (histR.size > 60) histR.removeAt(0)
        stripL = if (histL.size >= 12) histL.sorted()[(0.3f * histL.size).toInt()] else 0
        stripR = if (histR.size >= 12) histR.sorted()[(0.3f * histR.size).toInt()] else 0
        if (stripR >= 8 || stripL >= 8) {
            for (y in yPlay0 until yPlay1) {
                val row = y * w
                if (stripL >= 8) for (x in 0 until min(w, stripL + 6)) play[row + x] = 0
                if (stripR >= 8) for (x in max(0, w - stripR - 6) until w) play[row + x] = 0
            }
        }

        val lootPlay = play.copyOf()
        val heartPlay = play.copyOf()
        for (y in yPlay0 until yPlay1) {
            val row = y * w
            val dyL = (y - player.y) / 18f
            val dyH = (y - (player.y - 16f)) / 46f
            for (x in 0 until w) {
                if (lootPlay[row + x].toInt() == 0) continue
                val dxL = (x - player.x) / 12f
                if (dxL * dxL + dyL * dyL <= 1f) {
                    lootPlay[row + x] = 0
                    heartPlay[row + x] = 0
                } else {
                    val dxH = (x - player.x) / 26f
                    if (dxH * dxH + dyH * dyH <= 1f) heartPlay[row + x] = 0
                }
            }
        }

        // Enemies (orange HP bars + empty dark bars) + Boss (red bar)
        val orangeMask = ByteArray(w * h)
        val redMask = ByteArray(w * h)
        val darkMask = ByteArray(w * h)
        for (i in play.indices) {
            if (play[i].toInt() == 0) continue
            val hv = hh[i]
            val sv = ss[i]
            val vvVal = vv[i]
            if (hv in 8..24 && sv > 150 && vvVal > 170) orangeMask[i] = 1
            if ((hv <= 8 || hv >= 170) && sv > 140 && vvVal > 95) redMask[i] = 1
            if (vvVal < 24 && sv < 200) darkMask[i] = 1
        }
        val orangeClosed = ColorMath.closeRect(orangeMask, w, h, 3, 1)
        val ogOpen = ColorMath.openRect(orangeClosed, w, h, 2, 1)
        val barEnemies = ArrayList<Pt2>()
        var eSkip = 0
        for (y in yPlay0 until yPlay1) {
            val row = y * w
            for (x in 0 until w) {
                if (ogOpen[row + x].toInt() != 0) {
                    if ((eSkip++ and 1) == 0) barEnemies.add(Pt2(x.toFloat(), y + 12f))
                }
            }
        }
        val darkClosed = ColorMath.closeRect(darkMask, w, h, 3, 1)
        for (b in ColorMath.connectedComponents(darkClosed, w, h, minArea = 20)) {
            if (b.h in 2..6 && b.w in 14..40 && b.area >= 0.7f * b.w * b.h && b.w >= 3 * b.h) {
                for (k in 0..2) barEnemies.add(Pt2(b.x + b.w * (0.25f + 0.25f * k), b.y + b.h / 2f + 12f))
            }
        }

        val redClosed = ColorMath.closeRect(redMask, w, h, 3, 1)
        var boss: Pt2? = null
        var bestBossA = 0
        for (b in ColorMath.connectedComponents(redClosed, w, h, minArea = 6)) {
            if (b.h in 5..8 && b.w >= 14 && b.w >= 2 * b.h && b.y > hudBottom) {
                var rCnt = 0
                var vSum = 0
                for (yy in b.y until b.y + b.h) {
                    val row = yy * w
                    for (xx in b.x until min(w, b.x + b.w)) {
                        if (redClosed[row + xx].toInt() != 0) {
                            rCnt++
                            vSum += vv[row + xx]
                        }
                    }
                }
                val bright = if (rCnt > 0) vSum.toFloat() / rCnt else 0f
                val rxEnd = min(w, b.x + 82)
                var dkCnt = 0
                var dkTot = 0
                for (yy in b.y until b.y + b.h) {
                    val row = yy * w
                    for (xx in (b.x + b.w) until rxEnd) {
                        dkTot++
                        if (vv[row + xx] < 130) dkCnt++
                    }
                }
                val darkRatio = if (dkTot > 0) dkCnt.toFloat() / dkTot else 1f
                if (bright >= 130f && (b.w >= 45 || b.h >= 5 || darkRatio > 0.35f) && b.area > bestBossA) {
                    bestBossA = b.area
                    boss = Pt2(b.x + 41f, b.y + 65f)
                }
            }
        }

        val (mmPts, mmK, mmDots) = minimapEnemies(w, h, hh, ss, vv, mmC, player)
        val enemies: List<Pt2> = if (mmK != null) mmPts else barEnemies

        // Bullets
        val pinkMask = ByteArray(w * h) { i ->
            if (play[i].toInt() != 0 && hh[i] in 156..179 && ((ss[i] > 140 && vv[i] > 85) || (ss[i] > 190 && vv[i] > 55))) 1 else 0
        }
        val pinkClosed = ColorMath.closeRect(pinkMask, w, h, 3, 3)
        val bullets = ArrayList<Pt2>()
        val bulletDirs = ArrayList<Pt2>()
        val bulletCore = ArrayList<Boolean>()
        for (b in ColorMath.connectedComponents(pinkClosed, w, h, minArea = 6)) {
            if (b.w > 34 || b.h > 34 || min(b.w, b.h) < 4) continue
            var cCnt = 0
            var cSumX = 0f
            var cSumY = 0f
            for (yy in b.y until b.y + b.h) {
                val row = yy * w
                for (xx in b.x until b.x + b.w) {
                    val idx = row + xx
                    if (pinkClosed[idx].toInt() != 0 && vv[idx] > 175 && (ss[idx] < 190 || vv[idx] > 215)) {
                        cCnt++
                        cSumX += xx
                        cSumY += yy
                    }
                }
            }
            if (cCnt >= 3) {
                val head = Pt2(cSumX / cCnt, cSumY / cCnt)
                val v = head - Pt2(b.cx, b.cy)
                val n = v.norm()
                bullets.add(head)
                bulletDirs.add(if (n > 2f) Pt2(v.x / n, v.y / n) else Pt2(0f, 0f))
                bulletCore.add(true)
            } else {
                bullets.add(Pt2(b.cx, b.cy))
                bulletDirs.add(Pt2(0f, 0f))
                bulletCore.add(false)
            }
        }

        // XP gems (teal-blue)
        val tealMask = ByteArray(w * h) { i ->
            if (lootPlay[i].toInt() != 0 && hh[i] in 66..96 && ss[i] > 110 && vv[i] > 55) 1 else 0
        }
        val gems = ArrayList<Pt2>()
        for (b in ColorMath.connectedComponents(tealMask, w, h, minArea = 8)) {
            val asp = b.w.toFloat() / max(1, b.h)
            if (b.w in 3..16 && b.h in 3..18 && asp in 0.5f..2.0f && b.area >= 0.4f * b.w * b.h) {
                gems.add(Pt2(b.cx, b.cy))
            } else if (b.w <= 52 && b.h <= 52 && (b.w > 16 || b.h > 18) && b.area >= 35 && b.area >= 0.25f * b.w * b.h) {
                var ty = b.y
                while (ty < b.y + b.h) {
                    var tx = b.x
                    while (tx < b.x + b.w) {
                        var sc = 0
                        var sxSum = 0f
                        var sySum = 0f
                        for (yy in ty until min(b.y + b.h, ty + 10)) {
                            val row = yy * w
                            for (xx in tx until min(b.x + b.w, tx + 10)) {
                                if (tealMask[row + xx].toInt() != 0) {
                                    sc++
                                    sxSum += xx
                                    sySum += yy
                                }
                            }
                        }
                        if (sc >= 10) gems.add(Pt2(sxSum / sc, sySum / sc))
                        tx += 10
                    }
                    ty += 10
                }
            }
        }

        // Coins (gold) & Hearts (red pickups)
        val coinMask = ColorMath.openRect(
            ByteArray(w * h) { i ->
                if (lootPlay[i].toInt() != 0 && hh[i] in 16..26 && ss[i] in 101..234 && vv[i] in 61..194) 1 else 0
            },
            w, h, 2, 2
        )
        val items = ArrayList<Pt2>()
        for (b in ColorMath.connectedComponents(coinMask, w, h, minArea = 14)) {
            val asp = b.w.toFloat() / max(1, b.h)
            if (b.w in 3..13 && b.h in 5..13 && asp in 0.35f..1.35f && b.area >= 0.62f * b.w * b.h) {
                val pt = Pt2(b.cx, b.cy)
                if (barEnemies.none { (it - pt).norm() < 22f }) items.add(pt)
            }
        }

        val heartMask = ByteArray(w * h) { i ->
            if (heartPlay[i].toInt() != 0 && (hh[i] <= 6 || hh[i] >= 170) && ss[i] in 141..234 && vv[i] in 71..194) 1 else 0
        }
        val hearts = ArrayList<Pt2>()
        for (b in ColorMath.connectedComponents(heartMask, w, h, minArea = 36)) {
            val asp = b.w.toFloat() / max(1, b.h)
            if (b.w in 8..15 && b.h in 7..15 && asp in 0.75f..1.35f && b.area >= 0.56f * b.w * b.h) {
                val pt = Pt2(b.cx, b.cy)
                if (barEnemies.none { (it - pt).norm() < 24f }) hearts.add(pt)
            }
        }

        // Fireball candidates
        val fireMask = ColorMath.closeRect(
            ByteArray(w * h) { i ->
                if (play[i].toInt() != 0 && hh[i] in 3..28 && ss[i] >= 100 && vv[i] >= 200) 1 else 0
            },
            w, h, 3, 3
        )
        val fire = ArrayList<FireCand>()
        for (b in ColorMath.connectedComponents(fireMask, w, h, minArea = 18)) {
            if (b.w in 4..26 && b.h in 4..26 && b.area <= 240) {
                fire.add(FireCand(b.cx, b.cy, b.area))
            }
        }

        // Next Wave green pill
        val gbtnMask = ByteArray(w * h)
        val ny0 = 55
        val ny1 = min(h, (hudBottom + 90).toInt())
        for (y in ny0 until ny1) {
            val row = y * w
            for (x in 190 until w) {
                val i = row + x
                if (hh[i] in 45..90 && ss[i] > 90 && vv[i] > 110) gbtnMask[i] = 1
            }
        }
        val gbtnClosed = ColorMath.closeRect(gbtnMask, w, h, 5, 5)
        var nextBtn: Pt2? = null
        var bestNextA = 0
        for (b in ColorMath.connectedComponents(gbtnClosed, w, h, minArea = 50)) {
            if (b.w >= 35 && b.h >= 12 && b.area > bestNextA) {
                bestNextA = b.area
                nextBtn = Pt2(b.x + b.w / 2f, b.y + b.h / 2f)
            }
        }

        // Minimap off-screen enemy centroid direction
        var minimapDir: Pt2? = null
        if (mmC != null) {
            val (mx, my, mr) = mmC
            val rDir2 = (mr - 4f) * (mr - 4f)
            var sx = 0f
            var sy = 0f
            var cnt = 0
            for (y in max(0, (my - mr).toInt())..min(h - 1, (my + mr).toInt())) {
                val dy = y - my
                val row = y * w
                for (x in max(0, (mx - mr).toInt())..min(w - 1, (mx + mr).toInt())) {
                    if ((x - mx) * (x - mx) + dy * dy > rDir2) continue
                    val i = row + x
                    if ((hh[i] <= 20 || hh[i] >= 170) && ss[i] > 140 && vv[i] > 140) {
                        sx += x
                        sy += y
                        cnt++
                    }
                }
            }
            if (cnt >= 3) {
                val v = Pt2(sx / cnt - mx, sy / cnt - my)
                val n = v.norm()
                if (n > 3f) minimapDir = Pt2(v.x / n, v.y / n)
            }
        }

        val hudOk = hpBox != null || mmC != null
        var hpFrac: Float? = null
        if (hpBox != null) {
            if (hpBox.w <= 125) hpMaxW = max(hpMaxW, hpBox.w.toFloat())
            hpFrac = min(1f, hpBox.w.toFloat() / hpMaxW)
        }

        // Map boundary void
        val voidRaw = ByteArray(w * h) { i -> if (play[i].toInt() != 0 && vv[i] <= 14) 1 else 0 }
        val voidMask = ColorMath.dilateRect(ColorMath.openRect(voidRaw, w, h, 7, 7), w, h, 7, 7)

        // Chest by wood color
        val chestMask = ColorMath.closeRect(
            ByteArray(w * h) { i ->
                if (play[i].toInt() != 0 && hh[i] in 9..15 && ss[i] in 125..215 && vv[i] in 65..160) 1 else 0
            },
            w, h, 3, 3
        )
        var chest: Pt2? = null
        var chestSrc = ""
        var bestChestD = 1e9f
        for (b in ColorMath.connectedComponents(chestMask, w, h, minArea = 60)) {
            if (b.w in 10..34 && b.h in 7..24 && b.area >= 0.45f * b.w * b.h) {
                val pt = Pt2(b.cx, b.cy)
                val d = (pt - player).norm()
                if (d < bestChestD) {
                    bestChestD = d
                    chest = pt
                    chestSrc = "color"
                }
            }
        }

        // Purple & crimson boss attack warning zones (Planner filters with bossRecent < 5s)
        val zoneMask = ColorMath.dilateRect(
            ByteArray(w * h) { i -> if (play[i].toInt() != 0 && hh[i] in 128..150 && ss[i] > 70 && vv[i] > 110) 1 else 0 },
            w, h, 3, 3
        )
        val zones = ArrayList<PurpleZone>()
        for (b in ColorMath.connectedComponents(zoneMask, w, h, minArea = 300)) {
            val asp = b.w.toFloat() / max(1, b.h)
            val fill = b.area.toFloat() / max(1, b.w * b.h)
            if (b.w in 55..160 && b.h in 38..115 && asp in 1.1f..2.0f && fill in 0.08f..0.55f) {
                zones.add(PurpleZone(b.x + b.w / 2f, b.y + b.h / 2f, b.w / 2f, b.h / 2f))
            }
        }
        val coatCy = player.y - 10f
        val redZoneRaw = ByteArray(w * h)
        for (yy in 0 until h) {
            val dy = (yy - coatCy) / 34f
            val dy2 = dy * dy
            val row = yy * w
            for (xx in 0 until w) {
                val i = row + xx
                if (play[i].toInt() == 0) continue
                val dx = (xx - player.x) / 22f
                if (dx * dx + dy2 <= 1f) continue
                if ((hh[i] <= 8 || hh[i] >= 168) && ss[i] >= 80 && vv[i] in 62..185) {
                    redZoneRaw[i] = 1
                }
            }
        }
        val redZoneMask = ColorMath.dilateRect(redZoneRaw, w, h, 5, 5)
        for (b in ColorMath.connectedComponents(redZoneMask, w, h, minArea = 350)) {
            val asp = b.w.toFloat() / max(1, b.h)
            val fill = b.area.toFloat() / max(1, b.w * b.h)
            if (b.w in 75..165 && b.h in 55..125 && asp in 0.9f..1.8f && fill in 0.08f..0.48f) {
                zones.add(PurpleZone(b.x + b.w / 2f, b.y + b.h / 2f, b.w / 2f, b.h / 2f))
            }
        }

        // Track gray 1/2 ref for camera motion tracking
        val ty0 = hudBottom.toInt() + 8
        val ty1 = h - 150
        var trackGray: FloatArray? = null
        var tw = 0
        var th = 0
        if (ty1 - ty0 > 120) {
            tw = w / 2
            th = (ty1 - ty0) / 2
            val tg = FloatArray(tw * th)
            var sum = 0.0
            for (y in 0 until th) {
                val sy = ty0 + y * 2
                for (x in 0 until tw) {
                    val v = gray[sy * w + x * 2].toFloat()
                    tg[y * tw + x] = v
                    sum += v
                }
            }
            val mean = (sum / max(1, tg.size)).toFloat()
            val pxC = player.x / 2f
            val pyC = (player.y - ty0) / 2f
            for (y in 0 until th) {
                val dy = y - pyC
                for (x in 0 until tw) {
                    val dx = x - pxC
                    if (dx * dx + dy * dy <= 576f) tg[y * tw + x] = mean
                }
            }
            trackGray = tg
        }

        val (skChg, skReady, skPos) = if (hudOk) detectSkillInfo(w, h, hh, ss, vv) else Triple(null, false, null)

        return Scene(
            scale = scale,
            w = w,
            h = h,
            player = player,
            enemies = enemies,
            boss = boss,
            bullets = bullets,
            bulletDirs = bulletDirs,
            bulletCore = bulletCore,
            gems = gems,
            items = items,
            hearts = hearts,
            fire = fire,
            nextBtn = nextBtn,
            minimapDir = minimapDir,
            mmDots = mmDots,
            hpFrac = hpFrac,
            hudOk = hudOk,
            voidMask = voidMask,
            chest = chest,
            chestSrc = chestSrc,
            zones = zones,
            trackGray = trackGray,
            trackW = tw,
            trackH = th,
            skillCharge = skChg,
            skillReady = skReady,
            skillPos = skPos,
        )
    }
}
