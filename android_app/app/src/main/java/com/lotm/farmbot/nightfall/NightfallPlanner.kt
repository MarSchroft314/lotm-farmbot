package com.lotm.farmbot.nightfall

import java.util.PriorityQueue
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.random.Random

data class PlanCfg(
    var rHorde: Float = 125f,
    var rBoss: Float = 150f,
    var rFar: Float = 230f,
    var minPts: Int = 3,
    var gemRange: Float = 900f,
    var gemSafe: Float = 80f,
    var gemPull: Float = 2.1f,
    var gemPullFree: Float = 3.0f,
    var gemPathMax: Float = 1.1f,
    var gemStick: Float = 45f,
    var wLine: Float = 2.8f,
    var sigmaLine: Float = 22f,
    var lineReach: Float = 420f,
    var flipMin: Double = 6.0,
    var flipMax: Double = 12.0,
    var look: FloatArray = floatArrayOf(35f, 70f, 105f),
    var lookW: FloatArray = floatArrayOf(1.0f, 0.7f, 0.4f),
    var sigmaEnemy: Float = 42f,
    var enemyNorm: Float = 10f,
    var enemyCap: Float = 3f,
    var sigmaBullet: Float = 26f,
    var sigmaBoss: Float = 75f,
    var wEnemy: Float = 2.4f,
    var wBullet: Float = 3.0f,
    var wBoss: Float = 3.5f,
    var wVoid: Float = 9.0f,
    var chestPull: Float = 3.4f,
    var chestPathMax: Float = 3.6f,
    var chestDangerScale: Float = 0.55f,
    var chestGiveup: Double = 14.0,
    var stick: Float = 0.30f,
    var wZone: Float = 7.0f,
    var zoneMargin: Float = 1.3f,
    var zoneKeep: Double = 2.0,
    var dashSpeed: Float = 60f,
    var wDash: Float = 5.0f,
    var panicDens: Float = 1.6f,
    var gridMinPts: Int = 28,
    var gridCell: Float = 14f,
    var gridRadius: Float = 280f,
    var gridSigmaBig: Float = 95f,
    var wPath: Float = 0.35f,
    var wGoalNear: Float = 3.0f,
    var wGoalBig: Float = 2.5f,
    var wWall: Float = 4.0f,
    var wCorner: Float = 6.0f,
    var wallMargin: Float = 90f,
    var wExtraPath: Float = 1.8f,
    var wDist: Float = 0.12f,
    var wCenter: Float = 1.5f,
    var bonusGem: Float = 1.6f,
    var wContact: Float = 2.2f,
    var sigmaContact: Float = 26f,
    var wObst: Float = 6.0f,
    var sigmaObst: Float = 26f,
    var obstRadius: Float = 26f,
    var unknownReach: Float = 200f,
    var unknownW: Float = 0.45f,
    var urgentDist: Float = 130f,
    var boldEnemyScale: Float = 0.5f,
    var boldGemSafe: Float = 22f,
    var boldGemDanger: Float = 2.6f,
    var boldGemPathMax: Float = 2.8f,
    var boldPull: Float = 3.6f,
    var boldBonusGem: Float = 3.6f,
    var bonusChest: Float = 4.5f,
    var wPrev: Float = 0.55f,
    var lootPriority: String = "loot_first",
    var hpBoldMin: Float = 0.65f,
    var hpLootMin: Float = 0.40f,
    var hpChestCautious: Float = 0.50f,
    var lootClusterR: Float = 60f,
    var lootClusterBonus: Float = 42f,
    var lootGiveup: Double = 6.0,
    var gridMaxLoot: Int = 5,
    var lootWalkthroughDist: Float = 135f,
    var lootOvershoot: Float = 16f,
    var gridLootStop: Float = 0.55f,
)

class NightfallPlanner(val cfg: PlanCfg) {
    companion object {
        private val DIRS = Array(16) { k ->
            val a = k * (2.0 * PI / 16.0)
            Pt2(cos(a).toFloat(), sin(a).toFloat())
        }

        fun makeCfg(style: String, lootPriority: String): PlanCfg {
            val c = PlanCfg()
            when (style.trim().lowercase()) {
                "safe" -> {
                    c.gemSafe = 110f; c.gemPathMax = 0.7f; c.gemPull = 1.4f; c.wEnemy = 1.9f
                }
                "greedy" -> {
                    c.hpBoldMin = 0f; c.hpLootMin = 0f; c.hpChestCautious = 0f
                }
                "aggresive", "aggressive" -> {
                    c.rHorde = 96f; c.rBoss = 135f
                    c.wEnemy = 1.05f; c.wContact = 1.85f; c.panicDens = 2.0f; c.gridMinPts = 38
                    c.flipMin = 9.0; c.flipMax = 20.0; c.stick = 0.42f
                    c.wBullet = 3.2f; c.wLine = 3.0f; c.urgentDist = 140f
                    c.wCenter = 2.2f; c.wallMargin = 105f; c.wWall = 5.0f; c.wCorner = 7.5f
                    c.gemSafe = 48f; c.gemPull = 2.5f; c.gemPullFree = 3.4f; c.gemPathMax = 1.9f
                    c.boldEnemyScale = 0.40f; c.boldGemSafe = 18f; c.boldGemDanger = 2.8f
                    c.boldGemPathMax = 3.0f; c.boldPull = 3.4f
                    c.hpBoldMin = 0.55f; c.hpLootMin = 0.35f; c.hpChestCautious = 0.45f
                    c.chestPull = 2.6f; c.chestGiveup = 10.0
                }
            }
            c.lootPriority = lootPriority
            return c
        }

        fun clusterFocal(E: List<Pt2>, P: Pt2, spread: Float = 130f): Pt2? {
            if (E.isEmpty()) return null
            val dists = E.map { (it - P).norm() }
            val dMin = dists.min()
            var sx = 0f
            var sy = 0f
            var n = 0
            for (i in E.indices) {
                if (dists[i] < dMin + spread) {
                    sx += E[i].x
                    sy += E[i].y
                    n++
                }
            }
            return if (n > 0) Pt2(sx / n, sy / n) else null
        }

        private fun unit(v: Pt2): Pt2 {
            val n = v.norm()
            return if (n > 1e-6f) Pt2(v.x / n, v.y / n) else Pt2(0f, 0f)
        }
    }

    private data class StoredZone(val cx: Float, val cy: Float, val rx: Float, val ry: Float, val tSeen: Double)

    var orbit = if (Random.nextBoolean()) 1 else -1
    var nextFlip = 0.0
    var bossSeenAt = -99.0
    var bossPos: Pt2? = null
    private var effBoss: Pt2? = null
    var prevDirIdx: Int? = null
    var panic = false
    var urgent = false
    var bold = false
    var enemyScale = 1f
    var gemTarget: Pt2? = null
    var gemN = 0
    var gemSince: Double? = null
    var gemBestD = 1e9f
    var lootDist: Float? = null
    var lootGiveupPos: Pt2? = null
    var chestGiveupPos: Pt2? = null
    var chestMode = false
    var chestSince: Double? = null
    var goalW: Pt2? = null
    var combatPos: Pt2? = null
    var sweepSince: Double? = null
    var sweepIdx = 0
    private var prevBoss: Pair<Pt2, Double>? = null
    private var dash: Pair<Pt2, Double>? = null
    private val zones = ArrayList<StoredZone>()
    private val targets = ArrayList<Pair<Pt2, Float>>()
    private var curP: Pt2? = null

    fun resetRun() {
        gemTarget = null; gemSince = null; gemBestD = 1e9f
        goalW = null; lootDist = null; combatPos = null
        sweepSince = null; sweepIdx = 0; prevDirIdx = null
    }

    fun flip(now: Double) {
        orbit *= -1
        nextFlip = now + Random.nextDouble(cfg.flipMin, cfg.flipMax)
    }

    private fun gaussSum(pts: List<Pt2>, centers: List<Pt2>, sigma: Float): FloatArray {
        val out = FloatArray(centers.size)
        if (pts.isEmpty()) return out
        val denom = 2f * sigma * sigma
        for (i in centers.indices) {
            val cPt = centers[i]
            var s = 0f
            for (p in pts) {
                val dx = cPt.x - p.x
                val dy = cPt.y - p.y
                s += exp(-(dx * dx + dy * dy) / denom)
            }
            out[i] = s
        }
        return out
    }

    private fun voidAt(voidMask: ByteArray?, w: Int, h: Int, pts: List<Pt2>): FloatArray {
        val out = FloatArray(pts.size)
        if (voidMask == null) return out
        for (i in pts.indices) {
            val x = pts[i].x.toInt()
            val y = pts[i].y.toInt()
            if (x in 0 until w && y in 0 until h && voidMask[y * w + x].toInt() != 0) out[i] = 1f
        }
        return out
    }

    private fun lineDanger(sc: Scene, pts: List<Pt2>): FloatArray {
        val out = FloatArray(pts.size)
        val p = curP ?: return out
        if (sc.bullets.isEmpty()) return out
        val denom = 2f * cfg.sigmaLine * cfg.sigmaLine
        for (i in sc.bullets.indices) {
            val b = sc.bullets[i]
            val toP = p - b
            val dist = toP.norm()
            if (dist > cfg.lineReach) continue
            val bd = sc.bulletDirs.getOrElse(i) { Pt2(0f, 0f) }
            val hasDir = bd.norm() > 0.5f
            if (!hasDir && dist > cfg.unknownReach) continue
            val aim = if (dist > 1e-6f) Pt2(toP.x / dist, toP.y / dist) else Pt2(0f, 1f)
            val (u, reach) = if (hasDir) {
                if (bd.dot(aim) > 0.2f) bd to min(max(dist, 50f) + 70f, 380f) else bd to 110f
            } else {
                aim to min(max(dist, 50f) + 70f, 380f)
            }
            val wMul = (if (hasDir) 1f else cfg.unknownW) * cfg.wLine
            for (j in pts.indices) {
                val rel = pts[j] - b
                val along = rel.x * u.x + rel.y * u.y
                if (along > -15f && along < reach) {
                    val perp = abs(rel.x * u.y - rel.y * u.x)
                    out[j] += wMul * exp(-(perp * perp) / denom)
                }
            }
        }
        for (j in out.indices) out[j] = min(out[j], 4f)
        return out
    }

    fun dangerAt(sc: Scene, pts: List<Pt2>, E: List<Pt2>): FloatArray {
        val ge = gaussSum(E, pts, cfg.sigmaEnemy)
        val gc = if (E.isNotEmpty()) gaussSum(E, pts, cfg.sigmaContact) else FloatArray(pts.size)
        val go = if (sc.obstacles.isNotEmpty()) gaussSum(sc.obstacles, pts, cfg.sigmaObst) else FloatArray(pts.size)
        val gb = gaussSum(sc.bullets, pts, cfg.sigmaBullet)
        val ld = lineDanger(sc, pts)
        val gBoss = effBoss?.let { gaussSum(listOf(it), pts, cfg.sigmaBoss) } ?: FloatArray(pts.size)

        return FloatArray(pts.size) { i ->
            var d = min(ge[i] / cfg.enemyNorm, cfg.enemyCap) * cfg.wEnemy * enemyScale
            if (E.isNotEmpty()) d += cfg.wContact * min(gc[i] / (cfg.enemyNorm * 0.4f), 1.5f) * enemyScale
            if (sc.obstacles.isNotEmpty()) d += cfg.wObst * min(go[i], 1.5f)
            d += cfg.wBullet * min(gb[i], 2f) + ld[i] + cfg.wBoss * gBoss[i]
            val pPt = pts[i]
            for (z in zones) {
                val dx = (pPt.x - z.cx) / (z.rx * cfg.zoneMargin)
                val dy = (pPt.y - z.cy) / (z.ry * cfg.zoneMargin)
                if (dx * dx + dy * dy < 1f) d += cfg.wZone
            }
            dash?.let { (u, _) ->
                effBoss?.let { bp ->
                    val rel = pPt - bp
                    val along = rel.x * u.x + rel.y * u.y
                    val perp = abs(rel.x * u.y - rel.y * u.x)
                    if (along > -20f && along < 380f && perp < 38f) d += cfg.wDash
                }
            }
            d
        }
    }

    private fun gridDir(sc: Scene, E: List<Pt2>, goFar: Boolean): Pt2? {
        val G = cfg.gridCell
        val w = sc.w
        val h = sc.h
        val P = sc.player
        val gx0 = 0f
        val gx1 = w.toFloat()
        val gy0 = 100f
        val gy1 = h - 30f
        val nx = ((gx1 - gx0) / G).toInt()
        val ny = ((gy1 - gy0) / G).toInt()
        if (nx <= 2 || ny <= 2) return null

        val xs = FloatArray(nx) { ix -> gx0 + (ix + 0.5f) * G }
        val ys = FloatArray(ny) { iy -> gy0 + (iy + 0.5f) * G }
        val centers = ArrayList<Pt2>(nx * ny)
        for (iy in 0 until ny) for (ix in 0 until nx) centers.add(Pt2(xs[ix], ys[iy]))

        val near = dangerAt(sc, centers, E)
        val bigRaw = gaussSum(E, centers, cfg.gridSigmaBig)
        val big = FloatArray(centers.size) { i -> min(bigRaw[i] / (cfg.enemyNorm * 2.5f), 3f) }
        val voidHits = voidAt(sc.voidMask, w, h, centers)

        val wall = BooleanArray(nx * ny) { idx ->
            val pt = centers[idx]
            var isW = voidHits[idx] > 0f
            if (!isW && sc.obstacles.any { (it - pt).norm() < cfg.obstRadius }) isW = true
            sc.bounds?.let { b ->
                if ((b.l != null && pt.x < b.l) || (b.r != null && pt.x > b.r) || (b.t != null && pt.y < b.t) || (b.b != null && pt.y > b.b)) {
                    isW = true
                }
            }
            isW
        }

        // Approximate wall distance transform on small grid (~28x42) using multi-source BFS
        val wallDist = FloatArray(nx * ny) { 999f }
        val bfsQ = IntArray(nx * ny)
        var qHead = 0
        var qTail = 0
        for (i in wall.indices) {
            if (wall[i]) {
                wallDist[i] = 0f
                bfsQ[qTail++] = i
            }
        }
        val d4x = intArrayOf(-1, 1, 0, 0)
        val d4y = intArrayOf(0, 0, -1, 1)
        while (qHead < qTail) {
            val cur = bfsQ[qHead++]
            val cy = cur / nx
            val cx = cur % nx
            val nd = wallDist[cur] + G
            for (d in 0 until 4) {
                val nxx = cx + d4x[d]
                val nyy = cy + d4y[d]
                if (nxx in 0 until nx && nyy in 0 until ny) {
                    val ni = nyy * nx + nxx
                    if (nd < wallDist[ni]) {
                        wallDist[ni] = nd
                        bfsQ[qTail++] = ni
                    }
                }
            }
        }

        // Dijkstra from player cell
        val sx = ((P.x - gx0) / G).toInt().coerceIn(0, nx - 1)
        val sy = ((P.y - gy0) / G).toInt().coerceIn(0, ny - 1)
        val inf = 1e18
        val cost = DoubleArray(nx * ny) { inf }
        val parent = IntArray(nx * ny) { -1 }
        val startIdx = sy * nx + sx
        cost[startIdx] = 0.0
        val pq = PriorityQueue<Pair<Double, Int>>(compareBy { it.first })
        pq.add(0.0 to startIdx)
        val r2 = cfg.gridRadius * cfg.gridRadius
        val pcx = xs[sx]
        val pcy = ys[sy]
        val n8x = intArrayOf(-1, 1, 0, 0, -1, -1, 1, 1)
        val n8y = intArrayOf(0, 0, -1, 1, -1, 1, -1, 1)
        val n8m = doubleArrayOf(1.0, 1.0, 1.0, 1.0, 1.414, 1.414, 1.414, 1.414)
        while (pq.isNotEmpty()) {
            val (d0, cur) = pq.poll() ?: break
            if (d0 > cost[cur]) continue
            val cy = cur / nx
            val cx = cur % nx
            for (k in 0 until 8) {
                val nxx = cx + n8x[k]
                val nyy = cy + n8y[k]
                if (nxx !in 0 until nx || nyy !in 0 until ny) continue
                val ni = nyy * nx + nxx
                if (wall[ni]) continue
                val ddx = xs[nxx] - pcx
                val ddy = ys[nyy] - pcy
                if (ddx * ddx + ddy * ddy > r2) continue
                val nd = d0 + G * n8m[k] * (1.0 + cfg.wPath * near[ni])
                if (nd < cost[ni]) {
                    cost[ni] = nd
                    parent[ni] = cur
                    pq.add(nd to ni)
                }
            }
        }

        val lfGrid = cfg.lootPriority == "loot_first" && targets.isNotEmpty() && !goFar
        val wBig = cfg.wGoalBig * (if (goFar) 2f else if (lfGrid) 0.45f else 1f)
        val cam = sc.cam
        val bnd = sc.bounds
        val ctrX = if (bnd?.l != null && bnd.r != null) (bnd.l + bnd.r) / 2f to max(40f, (bnd.r - bnd.l) / 2f) else null
        val ctrY = if (bnd?.t != null && bnd.b != null) (bnd.t + bnd.b) / 2f to max(40f, (bnd.b - bnd.t) / 2f) else null
        val wCtr = if (lfGrid) cfg.wCenter * 0.4f else cfg.wCenter
        val gs = goalW?.let { if (cam != null) it - cam else it }

        var bestCell = -1
        var bestScore = -1e18
        for (i in centers.indices) {
            if (cost[i] >= inf / 2) continue
            val pt = centers[i]
            val dd = hypot(pt.x - P.x, pt.y - P.y)
            val wpRatio = ((cfg.wallMargin - wallDist[i]) / cfg.wallMargin).coerceIn(0f, 1f)
            val wallPen = wpRatio * wpRatio
            var scCell = (-cfg.wGoalNear * near[i] - wBig * big[i] - cfg.wWall * wallPen
                - cfg.wExtraPath * max(0.0, cost[i] - dd) / 100.0 - cfg.wDist * dd / 100.0)
            if (ctrX != null) scCell -= wCtr * abs(pt.x - ctrX.first) / ctrX.second
            if (ctrY != null) scCell -= wCtr * abs(pt.y - ctrY.first) / ctrY.second
            for ((tPt, wt) in targets) {
                val dx = pt.x - tPt.x
                val dy = pt.y - tPt.y
                val d2t = dx * dx + dy * dy
                scCell += if (lfGrid) {
                    wt * exp(-d2t / (2f * 400f)) + 0.30f * wt * exp(-d2t / (2f * 5625f))
                } else {
                    wt * exp(-d2t / (2f * 169f))
                }
            }
            if (gs != null) {
                val dx = pt.x - gs.x
                val dy = pt.y - gs.y
                scCell += cfg.wPrev * exp(-(dx * dx + dy * dy) / (2f * 900f))
            }
            if (scCell > bestScore) {
                bestScore = scCell
                bestCell = i
            }
        }
        if (bestCell < 0) return null
        val goal = centers[bestCell]
        goalW = if (cam != null) goal + cam else goal
        val nearTarget = targets.any { (t, _) -> (goal - t).norm() < 24f }
        val stopR = (if (nearTarget) cfg.gridLootStop else 1.6f) * G
        if ((goal - P).norm() < stopR) return null

        val path = ArrayList<Int>()
        var cur = bestCell
        while (cur != startIdx && cur >= 0) {
            path.add(cur)
            cur = parent[cur]
        }
        path.add(startIdx)
        path.reverse()
        val k = min(3, path.size - 1)
        val targetCell = path[k]
        val step = Pt2(xs[targetCell % nx] - pcx, ys[targetCell / nx] - pcy)
        val n = step.norm()
        if (n < 1e-6f) return null
        val uStep = Pt2(step.x / n, step.y / n)
        return DIRS.maxBy { it.dot(uStep) }
    }

    fun plan(sc: Scene, now: Double, goFar: Boolean = false): Pair<Pt2?, String> {
        val P = sc.player
        curP = P
        lootDist = null
        val cam = sc.cam
        val hp = sc.hpFrac
        val safeOnly = cfg.lootPriority == "safe_only"
        val lootFirst = cfg.lootPriority == "loot_first"
        val lowHpNoBold = hp != null && hp < cfg.hpBoldMin
        val lowHpNoLoot = hp != null && hp < cfg.hpLootMin
        val lowHpChest = hp != null && hp < cfg.hpChestCautious
        bold = !lowHpNoBold && !safeOnly
        enemyScale = if (bold) cfg.boldEnemyScale else 1f
        if (now >= nextFlip) flip(now)

        if (sc.boss != null) {
            bossPos = sc.boss
            bossSeenAt = now
        }
        effBoss = if (now - bossSeenAt < 1.5) bossPos else null
        val boss = effBoss

        val bossRecent = (now - bossSeenAt) < 5.0
        if (bossRecent) {
            for (z in sc.zones) zones.add(StoredZone(z.cx, z.cy, z.rx, z.ry, now))
            zones.removeAll { now - it.tSeen >= cfg.zoneKeep }
            while (zones.size > 12) zones.removeAt(0)
        } else {
            zones.clear()
        }

        if (boss != null && prevBoss != null && sc.boss != null) {
            val mv = boss - prevBoss!!.first
            if (mv.norm() > cfg.dashSpeed && now - prevBoss!!.second < 0.8) {
                dash = unit(mv) to now
            }
        }
        if (dash != null && now - dash!!.second > 1.2) dash = null
        prevBoss = if (boss != null) boss to now else null

        var E = sc.enemies
        if (cam != null && (E.size >= 3 || boss != null)) {
            val curW = P + cam
            combatPos = combatPos?.let { Pt2(0.85f * it.x + 0.15f * curW.x, 0.85f * it.y + 0.15f * curW.y) } ?: curW
        }
        if (E.size > 160) {
            val step = ceil(E.size / 160.0).toInt()
            E = E.filterIndexed { i, _ -> i % step == 0 }
        }
        val hasHorde = E.size >= cfg.minPts

        val here0 = dangerAt(sc, listOf(P), E)[0]
        panic = here0 > cfg.panicDens
        urgent = here0 > cfg.panicDens * 1.3f
        for (i in sc.bullets.indices) {
            val b = sc.bullets[i]
            val d = sc.bulletDirs.getOrElse(i) { Pt2(0f, 0f) }
            val rel = P - b
            val dist = rel.norm()
            if (dist < cfg.urgentDist && d.norm() > 0.5f && d.dot(Pt2(rel.x / max(dist, 1e-6f), rel.y / max(dist, 1e-6f))) > 0.5f) {
                urgent = true
                break
            }
        }

        targets.clear()
        var focal: Pt2? = null
        var r = cfg.rHorde
        var mode = "seek"
        if (boss != null) {
            focal = boss; r = cfg.rBoss; mode = "boss"
        } else if (hasHorde) {
            focal = clusterFocal(E, P); mode = "horde"
        }
        if (goFar) {
            r = cfg.rFar
        } else if (cfg.rHorde <= 105f && hp != null && hp < cfg.hpBoldMin) {
            r += 35f
        }

        var want = Pt2(0f, 0f)
        if (focal != null) {
            val rv = focal - P
            val d = rv.norm()
            val u = unit(rv)
            val t = Pt2(-u.y, u.x) * orbit.toFloat()
            want = if (goFar) {
                if (d < r) t * 0.35f + u * (-1.2f) else t * 0.4f
            } else {
                val k = ((d - r) / 60f).coerceIn(-1f, 1f)
                val pullK = if (cfg.rHorde <= 105f && k > 0f && (hp == null || hp >= cfg.hpBoldMin)) 1.75f * k else 1.4f * k
                t + u * pullK
            }
        } else if (sc.minimapDir != null) {
            want += sc.minimapDir
        }

        // Loot selection
        lootGiveupPos = null
        val gAll = ArrayList<Triple<Pt2, String, Boolean>>()
        val gm = sc.gemsMem
        if (gm != null) {
            for (i in gm.indices) {
                gAll.add(Triple(gm[i], sc.gemsKinds.getOrElse(i) { "xp" }, sc.gemsVis?.getOrElse(i) { true } ?: true))
            }
        } else {
            sc.gems.forEach { gAll.add(Triple(it, "xp", true)) }
            sc.items.forEach { gAll.add(Triple(it, "gold", true)) }
            sc.hearts.forEach { gAll.add(Triple(it, "heart", true)) }
        }
        gemN = gAll.size
        val allowXpGold = !lowHpNoLoot
        val allowHeart = hp == null || hp >= 0.15f
        val lootBlocked = if (lootFirst) {
            here0 > cfg.panicDens * 1.45f || (urgent && hp != null && hp < 0.35f)
        } else {
            panic || urgent
        }
        val allowLoot = !goFar && (allowXpGold || allowHeart) && !lootBlocked && zones.isEmpty()

        data class LootCand(val score: Float, val pt: Pt2, val kind: String, val dg: Float, val gd: Float, val vis: Boolean)
        val safeCands = ArrayList<LootCand>()
        if (allowLoot && gAll.isNotEmpty()) {
            val gDanger = dangerAt(sc, gAll.map { it.first }, E)
            var gSafe = if (safeOnly) max(cfg.gemSafe, 110f) else if (bold) cfg.boldGemSafe else cfg.gemSafe
            var gDangMax = if (safeOnly) 0.7f else if (bold) cfg.boldGemDanger else 1.0f
            var gPathMax = if (safeOnly) min(cfg.gemPathMax, 0.7f) else if (bold) cfg.boldGemPathMax else cfg.gemPathMax
            if (lootFirst) {
                gSafe = if (bold) 14f else min(cfg.gemSafe, 36f)
                gDangMax = if (bold) max(cfg.boldGemDanger, 3.2f) else 2.2f
                gPathMax = if (bold) max(cfg.boldGemPathMax, 3.4f) else max(cfg.gemPathMax, 2.4f)
            }
            val validCands = ArrayList<LootCand>()
            for (idx in gAll.indices) {
                val (gPt, kind, vis) = gAll[idx]
                val gd = gDanger[idx]
                if (kind == "heart") {
                    if (!allowHeart) continue
                } else if (!allowXpGold) continue
                val dg = (gPt - P).norm()
                if (dg > cfg.gemRange || gd > gDangMax) continue
                if (hasHorde && E.minOf { (it - gPt).norm() } < gSafe) continue
                if (voidAt(sc.voidMask, sc.w, sc.h, listOf(gPt))[0] > 0f) continue
                if (sc.obstacles.any { (it - gPt).norm() < cfg.obstRadius + 6f }) continue
                val b = sc.bounds
                if (b != null && ((b.l != null && gPt.x < b.l + 10f) || (b.r != null && gPt.x > b.r - 10f) ||
                        (b.t != null && gPt.y < b.t + 10f) || (b.b != null && gPt.y > b.b - 10f))
                ) continue
                val n = (min(dg, 360f) / 45f).toInt()
                if (n >= 1) {
                    val uG = Pt2((gPt.x - P.x) / max(dg, 1e-6f), (gPt.y - P.y) / max(dg, 1e-6f))
                    val pathPts = (1..n).map { P + uG * (it * 45f) }
                    if (dangerAt(sc, pathPts, E).max() > gPathMax) continue
                }
                validCands.add(LootCand(0f, gPt, kind, dg, gd, vis))
            }

            val heartW = if (hp != null && hp < 0.85f) 2.5f else 0.5f
            val kwMap = when (cfg.lootPriority) {
                "loot_first" -> mapOf("gold" to 1.35f, "xp" to 1.35f, "heart" to heartW)
                "gold" -> mapOf("gold" to 1.6f, "xp" to 0.9f, "heart" to heartW)
                "xp" -> mapOf("xp" to 1.6f, "gold" to 0.9f, "heart" to heartW)
                else -> mapOf("gold" to 1.0f, "xp" to 1.0f, "heart" to heartW)
            }
            for (i in validCands.indices) {
                val c0 = validCands[i]
                val kw = kwMap[c0.kind] ?: 1.0f
                var cVal = 0f
                for (j in validCands.indices) {
                    if (i != j && (validCands[j].pt - c0.pt).norm() <= cfg.lootClusterR) {
                        val wj = kwMap[validCands[j].kind] ?: 1.0f
                        cVal += wj * (if (validCands[j].vis) 1f else 0.3f)
                    }
                }
                if (!c0.vis) cVal = min(cVal, 1f)
                var score = c0.dg / kw - min(cVal, 5f) * cfg.lootClusterBonus + 20f * c0.gd + (if (c0.vis) 0f else 120f)
                if (cam != null && gemTarget != null && ((c0.pt + cam) - gemTarget!!).norm() < 18f) {
                    score -= cfg.gemStick
                }
                safeCands.add(c0.copy(score = score))
            }
            safeCands.sortBy { it.score }
        }

        var bestLoot: LootCand? = safeCands.firstOrNull()
        if (bestLoot != null && cam != null && gemTarget != null && ((bestLoot.pt + cam) - gemTarget!!).norm() < 22f) {
            if (bestLoot.dg < gemBestD - 12f) {
                gemBestD = bestLoot.dg
                gemSince = now
            } else if (gemSince != null && now - gemSince!! > cfg.lootGiveup) {
                lootGiveupPos = bestLoot.pt
                safeCands.removeAt(0)
                gemTarget = null; gemSince = null; gemBestD = 1e9f
                bestLoot = safeCands.firstOrNull()
            }
        }

        var walkthrough = false
        var directWalk = false
        var aimPt: Pt2? = null
        if (bestLoot != null) {
            lootDist = bestLoot.dg
            val clumpD = focal?.let { (it - P).norm() } ?: 1e9f
            var pull = if (boss == null && clumpD > r + 40f) cfg.gemPullFree else cfg.gemPull
            if (bold) pull = max(pull, cfg.boldPull) else if (safeOnly) pull *= 0.75f

            aimPt = bestLoot.pt
            val effOver = if (bestLoot.dg < 24f) 3f else min(cfg.lootOvershoot, bestLoot.dg * 0.35f)
            val candAim = bestLoot.pt + unit(bestLoot.pt - P) * effOver
            var oob = voidAt(sc.voidMask, sc.w, sc.h, listOf(candAim))[0] > 0f
            sc.bounds?.let { b ->
                if ((b.l != null && candAim.x < b.l + 10f) || (b.r != null && candAim.x > b.r - 10f) ||
                    (b.t != null && candAim.y < b.t + 10f) || (b.b != null && candAim.y > b.b - 10f)
                ) oob = true
            }

            if (lootFirst && !goFar && !lootBlocked) {
                if (!oob) aimPt = candAim
                walkthrough = true
                want = unit(aimPt - P) * max(pull, 4.2f)
                directWalk = boss == null && zones.isEmpty() && dash == null && bestLoot.dg <= (if (bestLoot.vis) 280f else 160f) && here0 < 1.25f
                mode += "+loot1st!"
            } else {
                if (focal == null && bestLoot.dg < 260f) want = Pt2(0f, 0f)
                if (bestLoot.dg <= cfg.lootWalkthroughDist && here0 < 0.85f && !panic && !urgent) {
                    walkthrough = true
                    if (!oob) aimPt = candAim
                    want = want * 0.25f + unit(aimPt - P) * max(pull, 3f)
                    directWalk = sc.enemies.size < 80 && boss == null && zones.isEmpty() && dash == null &&
                        bestLoot.dg <= (if (bestLoot.vis) 105f else 75f) && here0 < 0.6f
                    mode += if (directWalk) "+loot!" else "+gem"
                } else {
                    want += unit(bestLoot.pt - P) * pull
                    mode += "+gem" + (if (bold) "!BOLD" else "")
                }
            }

            val baseWt = (if (bold) cfg.boldBonusGem else cfg.bonusGem) * (if (lootFirst) 2.6f else if (safeOnly) 0.75f else 1f)
            val added = ArrayList<Pt2>()
            for (scC in safeCands) {
                if (added.all { (scC.pt - it).norm() >= 45f }) {
                    val cvis = if (scC.vis) safeCands.count { it.vis && (it.pt - scC.pt).norm() <= cfg.lootClusterR } else 0
                    var wt = if (scC.vis) baseWt * (1f + 0.15f * min(cvis, 4)) else 0.5f * baseWt
                    if (added.isNotEmpty()) wt *= 0.65f
                    targets.add(scC.pt to wt)
                    added.add(scC.pt)
                    if (added.size >= cfg.gridMaxLoot) break
                }
            }
            if (cam != null) {
                val nt = bestLoot.pt + cam
                if (gemTarget == null || (nt - gemTarget!!).norm() >= 22f) {
                    gemSince = now; gemBestD = bestLoot.dg
                }
                gemTarget = nt
            } else {
                gemTarget = null; gemSince = null; gemBestD = 1e9f
            }
        } else {
            gemTarget = null; gemSince = null; gemBestD = 1e9f
        }

        // Chest priority
        chestMode = false
        chestGiveupPos = null
        val chList = sc.chestMem ?: if (sc.chest != null) listOf(sc.chest) else emptyList()
        if (chList.isNotEmpty() && !goFar) {
            val chMax = if (lowHpChest) min(cfg.chestPathMax, cfg.gemPathMax * 1.3f) else cfg.chestPathMax
            val ch = chList.sortedBy { (it - P).norm() }.firstOrNull { voidAt(sc.voidMask, sc.w, sc.h, listOf(it))[0] == 0f }
            if (ch != null) {
                val dc = (ch - P).norm()
                val n = (min(dc, 360f) / 40f).toInt()
                var pm = 0f
                if (n >= 1) {
                    val uC = Pt2((ch.x - P.x) / max(dc, 1e-6f), (ch.y - P.y) / max(dc, 1e-6f))
                    pm = dangerAt(sc, (1..n).map { P + uC * (it * 40f) }, E).max()
                }
                if (chestSince == null) chestSince = now
                if (now - chestSince!! > cfg.chestGiveup) {
                    chestGiveupPos = ch; chestSince = null
                } else if (pm <= chMax) {
                    want = want * 0.3f + unit(ch - P) * cfg.chestPull
                    val cdg = dangerAt(sc, listOf(ch), E)[0]
                    targets.add(ch to (cfg.bonusChest + 0.6f * cdg))
                    mode += "+CHEST"
                    chestMode = true
                } else {
                    want += unit(ch - P)
                    mode += "+chest?"
                }
            }
        } else {
            chestSince = null
        }

        // Post-kill arena patrol sweep for off-screen pickups
        if (E.isNotEmpty() || boss != null || bestLoot != null || chestMode) {
            sweepSince = now
        } else if (sc.minimapDir == null && !goFar && cam != null) {
            if (sweepSince == null) sweepSince = now
            var xLo = 35f
            var xHi = sc.w - 35f
            var yLo = 240f
            var yHi = sc.h - 55f
            sc.bounds?.let { b ->
                b.l?.let { xLo = max(xLo, it + 35f) }
                b.r?.let { xHi = min(xHi, it - 35f) }
                b.t?.let { yLo = max(yLo, it + 35f) }
                b.b?.let { yHi = min(yHi, it - 35f) }
                if (xLo > xHi) { xLo = 0.5f * (xLo + xHi); xHi = xLo }
                if (yLo > yHi) { yLo = 0.5f * (yLo + yHi); yHi = yLo }
            }
            var ctrS = combatPos?.let { Pt2((it - cam).x.coerceIn(xLo, xHi), (it - cam).y.coerceIn(yLo, yHi)) } ?: P
            if (now - sweepSince!! < 12.0) {
                var wp = ctrS
                for (attempt in 0 until 6) {
                    val ang = sweepIdx * (PI / 3.0)
                    wp = Pt2(
                        (ctrS.x + 120f * cos(ang).toFloat()).coerceIn(xLo, xHi),
                        (ctrS.y + 120f * sin(ang).toFloat()).coerceIn(yLo, yHi),
                    )
                    if ((wp - P).norm() < 32f || voidAt(sc.voidMask, sc.w, sc.h, listOf(wp))[0] > 0f) {
                        sweepIdx = (sweepIdx + 1) % 6
                    } else break
                }
                want = unit(wp - P) * 1.8f
                mode += "+sweep"
            } else if ((ctrS - P).norm() > 40f) {
                want = unit(ctrS - P) * 1.4f
                mode += "+center"
            }
        }

        if (chestMode) {
            directWalk = false; lootDist = null
        }
        if (!directWalk && (sc.enemies.size >= cfg.gridMinPts || boss != null || zones.isNotEmpty() || dash != null)) {
            val v = gridDir(sc, E, goFar)
            mode += "+grid"
            if (panic) mode += "!panic"
            return v to mode
        }

        if (directWalk && aimPt != null && !chestMode) {
            val uAim = unit(aimPt - P)
            if (uAim.norm() > 0.5f) {
                val probe = listOf(P + uAim * 28f, P + uAim * 52f)
                val vHit = voidAt(sc.voidMask, sc.w, sc.h, probe).max()
                val dHit = dangerAt(sc, probe, E).max()
                if (vHit == 0f && dHit < (if (lootFirst) 1.45f else 0.90f)) {
                    prevDirIdx = DIRS.indices.maxBy { DIRS[it].dot(uAim) }
                    return uAim to mode
                }
            }
        }

        val pts = ArrayList<Pt2>(48)
        for (i in 0 until 16) {
            for (l in cfg.look) pts.add(P + DIRS[i] * l)
        }
        val dangFlat = dangerAt(sc, pts, E)
        val voidFlat = voidAt(sc.voidMask, sc.w, sc.h, pts)
        val vw = floatArrayOf(1.4f, 1.0f, 0.7f)
        val danger = FloatArray(16)
        var edgeNear = false
        for (i in 0 until 16) {
            var ds = 0f
            for (k in 0 until 3) {
                val idx = i * 3 + k
                if (voidFlat[idx] > 0f) edgeNear = true
                ds += (dangFlat[idx] + cfg.wVoid * voidFlat[idx] * vw[k]) * cfg.lookW[k]
            }
            danger[i] = if (chestMode && !lowHpChest) ds * cfg.chestDangerScale else ds
        }

        val wn = want.norm()
        val wantU = if (wn > 1e-6f) Pt2(want.x / wn, want.y / wn) else Pt2(0f, 0f)
        val aScale = if (!panic) 1f else 0.25f
        val capW = if (chestMode || walkthrough) 3.4f else 2.0f
        val score = FloatArray(16) { i -> aScale * DIRS[i].dot(wantU) * min(wn, capW) - danger[i] }
        prevDirIdx?.let { prev ->
            score[prev] += cfg.stick
            score[(prev + 1) % 16] += cfg.stick * 0.5f
            score[(prev + 15) % 16] += cfg.stick * 0.5f
        }
        val bestI = score.indices.maxBy { score[it] }
        prevDirIdx = bestI
        if (edgeNear) mode += "!edge"
        if (panic) mode += "!panic"
        if (zones.isNotEmpty()) mode += "!ring"
        if (dash != null) mode += "!dash"
        if (wn < 1e-3f && danger[bestI] < 0.05f) return null to mode
        return DIRS[bestI] to mode
    }
}
