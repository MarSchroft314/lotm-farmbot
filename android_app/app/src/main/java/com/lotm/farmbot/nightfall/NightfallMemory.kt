package com.lotm.farmbot.nightfall

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/** Track camera displacement across consecutive frames using central-template SAD matching. */
class CamTracker {
    private var prev: FloatArray? = null
    private var prevW = 0
    private var prevH = 0
    var c = Pt2(0f, 0f)
        private set
    var shift = Pt2(0f, 0f)
        private set
    var ok = false
        private set

    fun reset() {
        prev = null
        c = Pt2(0f, 0f)
        shift = Pt2(0f, 0f)
        ok = false
    }

    fun update(gray: FloatArray?, w: Int, h: Int): Pt2 {
        ok = false
        shift = Pt2(0f, 0f)
        if (gray == null || w < 60 || h < 60) {
            prev = null
            return shift
        }
        val p = prev
        if (p != null && prevW == w && prevH == h) {
            // 2-stage coarse-then-fine template shift over central grid (stride 4) -> fast < 2ms
            val maxShift = 42 // *2 = 84 ref px/frame
            val margin = maxShift + 4
            val x0 = margin
            val x1 = w - margin
            val y0 = margin
            val y1 = h - margin
            if (x1 > x0 + 20 && y1 > y0 + 20) {
                var zeroErr = 0.0
                var bestDx = 0
                var bestDy = 0
                var bestErr = Double.MAX_VALUE
                // Coarse search step 4
                for (dy in -maxShift..maxShift step 4) {
                    for (dx in -maxShift..maxShift step 4) {
                        var err = 0.0
                        var cnt = 0
                        var yy = y0
                        while (yy < y1) {
                            val r1 = yy * w
                            val r2 = (yy + dy) * w
                            var xx = x0
                            while (xx < x1) {
                                err += abs(p[r1 + xx] - gray[r2 + xx + dx])
                                cnt++
                                xx += 6
                            }
                            yy += 6
                        }
                        val avg = err / max(1, cnt)
                        if (dx == 0 && dy == 0) zeroErr = avg
                        if (avg < bestErr) {
                            bestErr = avg
                            bestDx = dx
                            bestDy = dy
                        }
                    }
                }
                // Refine +-3 around best
                val cdx = bestDx
                val cdy = bestDy
                bestErr = Double.MAX_VALUE
                for (dy in max(-maxShift, cdy - 3)..min(maxShift, cdy + 3)) {
                    for (dx in max(-maxShift, cdx - 3)..min(maxShift, cdx + 3)) {
                        var err = 0.0
                        var cnt = 0
                        var yy = y0
                        while (yy < y1) {
                            val r1 = yy * w
                            val r2 = (yy + dy) * w
                            var xx = x0
                            while (xx < x1) {
                                err += abs(p[r1 + xx] - gray[r2 + xx + dx])
                                cnt++
                                xx += 4
                            }
                            yy += 4
                        }
                        val avg = err / max(1, cnt)
                        if (avg < bestErr) {
                            bestErr = avg
                            bestDx = dx
                            bestDy = dy
                        }
                    }
                }
                if (bestErr < zeroErr + 1.5 && abs(bestDx * 2f) < 140f && abs(bestDy * 2f) < 140f) {
                    shift = Pt2(bestDx * 2f, bestDy * 2f)
                    ok = true
                    c -= shift
                }
            }
        }
        prev = gray
        prevW = w
        prevH = h
        return shift
    }
}

class PickupMemory(
    private val maxAge: Double = 15.0,
    private val merge: Float = 14f,
    private val missMax: Int = 2,
) {
    private data class Item(
        var wx: Float,
        var wy: Float,
        var miss: Int,
        var lastSeen: Double,
        var kind: String,
        var lastSx: Float,
        var lastSy: Float,
    )

    private val items = ArrayList<Item>()
    private val black = ArrayList<Triple<Float, Float, Double>>()
    var collected = 0
        private set

    private val kindPrio = mapOf("xp" to 0, "gold" to 1, "heart" to 2)

    private fun segDist(ax: Float, ay: Float, bx: Float, by: Float, px: Float, py: Float): Float {
        val abx = bx - ax
        val aby = by - ay
        val l2 = abx * abx + aby * aby
        if (l2 <= 1e-6f) return hypot(px - ax, py - ay)
        val t = (((px - ax) * abx + (py - ay) * aby) / l2).coerceIn(0f, 1f)
        return hypot(px - (ax + t * abx), py - (ay + t * aby))
    }

    fun reset() {
        items.clear()
        black.clear()
        collected = 0
    }

    fun blacklistNear(screenPos: Pt2, cam: Pt2, now: Double, secs: Double = 20.0) {
        val wp = screenPos + cam
        black.add(Triple(wp.x, wp.y, now + secs))
        items.removeAll { hypot(it.wx - wp.x, it.wy - wp.y) < 26f }
    }

    fun update(vis: List<Pt2>, kinds: List<String>, cam: Pt2, player: Pt2, w: Int, h: Int, now: Double) {
        black.removeAll { it.third <= now }
        val used = HashSet<Int>()
        for (idx in vis.indices) {
            val p = vis[idx]
            val wp = p + cam
            if (black.any { hypot(wp.x - it.first, wp.y - it.second) < 26f }) continue
            val k = kinds.getOrElse(idx) { "xp" }
            var bestIdx = -1
            var bd = merge
            for (i in items.indices) {
                val d = hypot(items[i].wx - wp.x, items[i].wy - wp.y)
                if (d < bd) {
                    bd = d
                    bestIdx = i
                }
            }
            if (bestIdx < 0) {
                items.add(Item(wp.x, wp.y, 0, now, k, p.x, p.y))
                used.add(items.size - 1)
            } else {
                val cur = items[bestIdx]
                val mergedK = if ((kindPrio[k] ?: 0) >= (kindPrio[cur.kind] ?: 0)) k else cur.kind
                cur.wx = wp.x; cur.wy = wp.y; cur.miss = 0; cur.lastSeen = now
                cur.kind = mergedK; cur.lastSx = p.x; cur.lastSy = p.y
                used.add(bestIdx)
            }
        }
        val keep = ArrayList<Item>()
        for (i in items.indices) {
            val it = items[i]
            val sx = it.wx - cam.x
            val sy = it.wy - cam.y
            val dNow = hypot(sx - player.x, sy - player.y)
            if (i in used) {
                if (dNow < 8f) {
                    collected++
                    continue
                }
                it.lastSx = sx; it.lastSy = sy
            } else {
                if (dNow < 28f || segDist(it.lastSx, it.lastSy, sx, sy, player.x, player.y) < 26f) {
                    collected++
                    continue
                }
                val inView = sx > 10f && sx < w - 10f && sy > 235f && sy < h - 40f
                if (inView) it.miss++
                if (it.miss >= missMax || now - it.lastSeen > maxAge) continue
                it.lastSx = sx; it.lastSy = sy
            }
            keep.add(it)
        }
        items.clear()
        items.addAll(keep)
    }

    fun screenItems(cam: Pt2): Pair<List<Pt2>, List<String>> =
        items.map { Pt2(it.wx - cam.x, it.wy - cam.y) } to items.map { it.kind }

    fun seenMask(now: Double): List<Boolean> = items.map { abs(it.lastSeen - now) < 1e-6 }
}

class ChestMemory(
    private val maxAge: Double = 120.0,
    private val merge: Float = 20f,
    private val confirmHits: Int = 3,
    private val missMax: Int = 5,
    private val reach: Float = 18f,
) {
    private data class ChestItem(
        var x: Float,
        var y: Float,
        var hits: Int,
        var miss: Int,
        var src: String,
        var last: Double,
        var ok: Boolean,
    )

    private val items = ArrayList<ChestItem>()
    private val black = ArrayList<Triple<Float, Float, Double>>()

    fun reset() = items.clear()

    fun blacklistNear(screenPos: Pt2, cam: Pt2, now: Double, secs: Double = 25.0) {
        val wp = screenPos + cam
        black.add(Triple(wp.x, wp.y, now + secs))
        items.removeAll { hypot(it.x - wp.x, it.y - wp.y) <= 30f }
    }

    fun update(chest: Pt2?, src: String, cam: Pt2, player: Pt2, w: Int, h: Int, now: Double) {
        black.removeAll { it.third <= now }
        val seen = HashSet<Int>()
        if (chest != null) {
            val wp = chest + cam
            if (black.none { hypot(wp.x - it.first, wp.y - it.second) < 40f }) {
                var bestIdx = -1
                var bd = merge
                for (i in items.indices) {
                    val d = hypot(items[i].x - wp.x, items[i].y - wp.y)
                    if (d < bd) {
                        bd = d
                        bestIdx = i
                    }
                }
                if (bestIdx < 0) {
                    items.add(ChestItem(wp.x, wp.y, 1, 0, src, now, src == "tpl"))
                    seen.add(items.size - 1)
                } else {
                    val it = items[bestIdx]
                    it.x = wp.x; it.y = wp.y; it.hits++; it.miss = 0; it.last = now
                    if (src == "tpl") it.src = "tpl"
                    if (it.src == "tpl" || it.hits >= confirmHits) it.ok = true
                    seen.add(bestIdx)
                }
            }
        }
        val keep = ArrayList<ChestItem>()
        for (i in items.indices) {
            val it = items[i]
            val sx = it.x - cam.x
            val sy = it.y - cam.y
            if (hypot(sx - player.x, sy - player.y) < reach && it.ok) continue
            val inView = sx > 15f && sx < w - 15f && sy > 235f && sy < h - 150f
            if (i !in seen && inView) it.miss++
            if (it.miss >= (if (it.ok) missMax else 2) || now - it.last > maxAge) continue
            keep.add(it)
        }
        items.clear()
        items.addAll(keep)
    }

    fun screenPositions(cam: Pt2): List<Pt2> =
        items.filter { it.ok }.map { Pt2(it.x - cam.x, it.y - cam.y) }
}

class MapBounds {
    var l: Float? = null
    var r: Float? = null
    var t: Float? = null
    var b: Float? = null

    fun reset() {
        l = null; r = null; t = null; b = null
    }

    fun update(voidMask: ByteArray?, cam: Pt2, w: Int, h: Int) {
        if (voidMask == null) return
        val y0 = 235
        val y1 = h - 150
        if (y1 - y0 < 60) return
        var hits = 0
        val colSum = IntArray(w)
        val rowSum = IntArray(y1 - y0)
        for (y in y0 until y1) {
            val row = y * w
            var rs = 0
            for (x in 0 until w) {
                if (voidMask[row + x].toInt() != 0) {
                    hits++
                    colSum[x]++
                    rs++
                }
            }
            rowSum[y - y0] = rs
        }
        val rowsN = y1 - y0
        val mean = hits.toFloat() / max(1, w * rowsN)
        if (mean > 0.85f || mean < 0.02f) return
        fun blend(old: Float?, nw: Float): Float = if (old == null) nw else 0.5f * old + 0.5f * nw
        if ((0 until min(10, w)).map { colSum[it].toFloat() / rowsN }.average() > 0.6) {
            var x = 0
            while (x < w && colSum[x].toFloat() / rowsN > 0.5f) x++
            if (x < w - 40) l = blend(l, x + cam.x)
        }
        if ((max(0, w - 10) until w).map { colSum[it].toFloat() / rowsN }.average() > 0.6) {
            var x = w - 1
            while (x >= 0 && colSum[x].toFloat() / rowsN > 0.5f) x--
            if (x > 40) r = blend(r, x + cam.x)
        }
        if ((0 until min(10, rowsN)).map { rowSum[it].toFloat() / w }.average() > 0.6) {
            var y = 0
            while (y < rowsN && rowSum[y].toFloat() / w > 0.5f) y++
            if (y < rowsN - 40) t = blend(t, y0 + y + cam.y)
        }
        if ((max(0, rowsN - 10) until rowsN).map { rowSum[it].toFloat() / w }.average() > 0.6) {
            var y = rowsN - 1
            while (y >= 0 && rowSum[y].toFloat() / w > 0.5f) y--
            if (y > 40) b = blend(b, y0 + y + cam.y)
        }
    }

    fun screen(cam: Pt2): QuadBounds = QuadBounds(
        l = l?.minus(cam.x),
        r = r?.minus(cam.x),
        t = t?.minus(cam.y),
        b = b?.minus(cam.y),
    )
}

class BulletFilter(
    private val tol: Float = 6f,
    private val minSpeed: Float = 45f,
    private val maxSpeed: Float = 900f,
    private val match: Float = 130f,
) {
    private var prev = emptyList<Pt2>()
    private var prevAll = emptyList<Pt2>()
    private var prevFire = emptyList<Pt2>()
    private var tPrev: Double? = null

    private fun vel(world: List<Pt2>, old: List<Pt2>, dt: Float): List<Triple<Float, Float, Float>> {
        if (old.isEmpty() || dt <= 0f) return List(world.size) { Triple(0f, 0f, 0f) }
        return world.map { w ->
            var bestJ = -1
            var bestD = Float.MAX_VALUE
            for (j in old.indices) {
                val d = hypot(old[j].x - w.x, old[j].y - w.y)
                if (d < bestD) {
                    bestD = d
                    bestJ = j
                }
            }
            if (bestJ >= 0 && bestD < match && bestD / dt >= minSpeed) {
                val dx = w.x - old[bestJ].x
                val dy = w.y - old[bestJ].y
                val n = hypot(dx, dy)
                if (n > 1e-6f && n / dt <= maxSpeed) Triple(dx / n, dy / n, n / dt) else Triple(0f, 0f, 0f)
            } else Triple(0f, 0f, 0f)
        }
    }

    fun filter(sc: Scene, cam: Pt2, camOk: Boolean, now: Double) {
        val dt = (if (tPrev != null) (now - tPrev!!).toFloat() else 0.25f).coerceIn(0.08f, 1.0f)
        tPrev = now
        val b = sc.bullets
        val dirs = sc.bulletDirs
        val core = sc.bulletCore
        val world = b.map { it + cam }

        val keptB = ArrayList<Pt2>()
        val keptDirs = ArrayList<Pt2>()
        val keptWorld = ArrayList<Pt2>()
        for (i in b.indices) {
            if (camOk && prev.isNotEmpty() && !core[i]) {
                val minD = prev.minOf { hypot(it.x - world[i].x, it.y - world[i].y) }
                if (minD < tol) continue
            }
            keptB.add(b[i])
            keptDirs.add(dirs.getOrElse(i) { Pt2(0f, 0f) })
            keptWorld.add(world[i])
        }
        prev = world.filterIndexed { i, _ -> !core[i] }

        val finalB = ArrayList<Pt2>()
        val finalDirs = ArrayList<Pt2>()
        val worldAll = keptWorld.toList()
        if (camOk && keptB.isNotEmpty() && prevAll.isNotEmpty()) {
            val velocities = vel(keptWorld, prevAll, dt)
            for (i in keptB.indices) {
                if (velocities[i].third > 0f) {
                    finalB.add(keptB[i])
                    finalDirs.add(Pt2(velocities[i].first, velocities[i].second))
                } else {
                    val minD = prevAll.minOf { hypot(it.x - keptWorld[i].x, it.y - keptWorld[i].y) }
                    if (minD >= 8f) {
                        finalB.add(keptB[i])
                        finalDirs.add(keptDirs[i])
                    }
                }
            }
        } else {
            finalB.addAll(keptB)
            finalDirs.addAll(keptDirs)
        }
        prevAll = worldAll

        if (sc.fire.isNotEmpty()) {
            val fw = sc.fire.map { Pt2(it.x + cam.x, it.y + cam.y) }
            if (camOk) {
                val fv = vel(fw, prevFire, dt)
                var nMv = 0
                for (i in sc.fire.indices) {
                    if (fv[i].third > 0f) {
                        finalB.add(Pt2(sc.fire[i].x, sc.fire[i].y))
                        finalDirs.add(Pt2(fv[i].first, fv[i].second))
                        nMv++
                    }
                }
                sc.nFire = nMv
            }
            prevFire = fw
        } else {
            prevFire = emptyList()
        }
        sc.bullets = finalB
        sc.bulletDirs = finalDirs
    }
}

class ObstacleMemory(private val ttl: Double = 25.0, private val merge: Float = 22f) {
    private val items = ArrayList<Triple<Float, Float, Double>>()

    fun reset() = items.clear()

    fun add(screenPos: Pt2, cam: Pt2, now: Double) {
        val wx = screenPos.x + cam.x
        val wy = screenPos.y + cam.y
        for (i in items.indices) {
            if (hypot(items[i].first - wx, items[i].second - wy) < merge) {
                items[i] = Triple(items[i].first, items[i].second, now)
                return
            }
        }
        items.add(Triple(wx, wy, now))
    }

    fun screenPositions(cam: Pt2, now: Double): List<Pt2> {
        items.removeAll { now - it.third > ttl }
        return items.map { Pt2(it.first - cam.x, it.second - cam.y) }
    }
}
