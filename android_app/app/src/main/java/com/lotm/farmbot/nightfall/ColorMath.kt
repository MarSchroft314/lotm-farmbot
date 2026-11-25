package com.lotm.farmbot.nightfall

import android.graphics.Bitmap
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

data class Blob(
    val x: Int,
    val y: Int,
    val w: Int,
    val h: Int,
    val area: Int,
    val cx: Float,
    val cy: Float,
)

object ColorMath {
    fun bitmapToPixels(bmp: Bitmap): IntArray {
        val w = bmp.width
        val h = bmp.height
        val px = IntArray(w * h)
        bmp.getPixels(px, 0, w, 0, 0, w, h)
        return px
    }

    /** Resize ARGB IntArray smoothly with bilinear/area subsampling into dstW x dstH. */
    fun resizePixels(src: IntArray, srcW: Int, srcH: Int, dstW: Int, dstH: Int): IntArray {
        if (srcW == dstW && srcH == dstH) return src
        val dst = IntArray(dstW * dstH)
        val sxRatio = srcW.toFloat() / dstW
        val syRatio = srcH.toFloat() / dstH
        for (y in 0 until dstH) {
            val fy = (y + 0.5f) * syRatio - 0.5f
            val y0 = max(0, min(srcH - 1, fy.toInt()))
            val y1 = min(srcH - 1, y0 + 1)
            val wy = (fy - y0).coerceIn(0f, 1f)
            val iwy = 1f - wy
            val row0 = y0 * srcW
            val row1 = y1 * srcW
            val outRow = y * dstW
            for (x in 0 until dstW) {
                val fx = (x + 0.5f) * sxRatio - 0.5f
                val x0 = max(0, min(srcW - 1, fx.toInt()))
                val x1 = min(srcW - 1, x0 + 1)
                val wx = (fx - x0).coerceIn(0f, 1f)
                val iwx = 1f - wx

                val p00 = src[row0 + x0]
                val p10 = src[row0 + x1]
                val p01 = src[row1 + x0]
                val p11 = src[row1 + x1]

                val w00 = iwx * iwy
                val w10 = wx * iwy
                val w01 = iwx * wy
                val w11 = wx * wy

                val r = (((p00 ushr 16) and 0xFF) * w00 + ((p10 ushr 16) and 0xFF) * w10 +
                    ((p01 ushr 16) and 0xFF) * w01 + ((p11 ushr 16) and 0xFF) * w11).toInt() and 0xFF
                val g = (((p00 ushr 8) and 0xFF) * w00 + ((p10 ushr 8) and 0xFF) * w10 +
                    ((p01 ushr 8) and 0xFF) * w01 + ((p11 ushr 8) and 0xFF) * w11).toInt() and 0xFF
                val b = ((p00 and 0xFF) * w00 + (p10 and 0xFF) * w10 +
                    (p01 and 0xFF) * w01 + (p11 and 0xFF) * w11).toInt() and 0xFF
                dst[outRow + x] = (0xFF shl 24) or (r shl 16) or (g shl 8) or b
            }
        }
        return dst
    }

    /** Compute OpenCV-equivalent HSV planes: H [0..179], S [0..255], V [0..255]. */
    fun rgbToHsvPlanes(pixels: IntArray, hOut: IntArray, sOut: IntArray, vOut: IntArray) {
        for (i in pixels.indices) {
            val c = pixels[i]
            val r = (c ushr 16) and 0xFF
            val g = (c ushr 8) and 0xFF
            val b = c and 0xFF
            val vmax = max(r, max(g, b))
            val vmin = min(r, min(g, b))
            val diff = vmax - vmin
            vOut[i] = vmax
            sOut[i] = if (vmax == 0) 0 else (255 * diff) / vmax
            if (diff == 0) {
                hOut[i] = 0
            } else {
                var h = when (vmax) {
                    r -> (60 * (g - b)) / diff
                    g -> 120 + (60 * (b - r)) / diff
                    else -> 240 + (60 * (r - g)) / diff
                }
                if (h < 0) h += 360
                hOut[i] = (h / 2) % 180
            }
        }
    }

    fun rgbToHsvSingle(c: Int): Triple<Int, Int, Int> {
        val r = (c ushr 16) and 0xFF
        val g = (c ushr 8) and 0xFF
        val b = c and 0xFF
        val vmax = max(r, max(g, b))
        val vmin = min(r, min(g, b))
        val diff = vmax - vmin
        val s = if (vmax == 0) 0 else (255 * diff) / vmax
        val h = if (diff == 0) 0 else {
            var hd = when (vmax) {
                r -> (60 * (g - b)) / diff
                g -> 120 + (60 * (b - r)) / diff
                else -> 240 + (60 * (r - g)) / diff
            }
            if (hd < 0) hd += 360
            (hd / 2) % 180
        }
        return Triple(h, s, vmax)
    }

    fun grayPlane(pixels: IntArray): IntArray {
        val g = IntArray(pixels.size)
        for (i in pixels.indices) {
            val c = pixels[i]
            val r = (c ushr 16) and 0xFF
            val gr = (c ushr 8) and 0xFF
            val b = c and 0xFF
            g[i] = (77 * r + 150 * gr + 29 * b) ushr 8
        }
        return g
    }

    /** Separable rectangular binary dilation (kernel width kw, height kh). */
    fun dilateRect(mask: ByteArray, w: Int, h: Int, kw: Int, kh: Int): ByteArray {
        val rx = kw / 2
        val ry = kh / 2
        val horiz = ByteArray(w * h)
        for (y in 0 until h) {
            val row = y * w
            var run = 0
            for (x in 0 until min(w, rx + 1)) {
                if (mask[row + x].toInt() != 0) run++
            }
            for (x in 0 until w) {
                if (x + rx < w && x > 0 && mask[row + x + rx].toInt() != 0) run++
                if (x - rx - 1 >= 0 && mask[row + x - rx - 1].toInt() != 0) run--
                if (run > 0) horiz[row + x] = 1
            }
        }
        if (ry == 0) return horiz
        val out = ByteArray(w * h)
        for (x in 0 until w) {
            var run = 0
            for (y in 0 until min(h, ry + 1)) {
                if (horiz[y * w + x].toInt() != 0) run++
            }
            for (y in 0 until h) {
                if (y + ry < h && y > 0 && horiz[(y + ry) * w + x].toInt() != 0) run++
                if (y - ry - 1 >= 0 && horiz[(y - ry - 1) * w + x].toInt() != 0) run--
                if (run > 0) out[y * w + x] = 1
            }
        }
        return out
    }

    /** Separable rectangular binary erosion. */
    fun erodeRect(mask: ByteArray, w: Int, h: Int, kw: Int, kh: Int): ByteArray {
        val rx = kw / 2
        val ry = kh / 2
        val inv = ByteArray(mask.size) { i -> if (mask[i].toInt() == 0) 1 else 0 }
        val dilInv = dilateRect(inv, w, h, kw, kh)
        return ByteArray(mask.size) { i ->
            val x = i % w
            val y = i / w
            if (dilInv[i].toInt() == 0 && x >= rx && x < w - rx && y >= ry && y < h - ry) 1 else 0
        }
    }

    fun closeRect(mask: ByteArray, w: Int, h: Int, kw: Int, kh: Int): ByteArray =
        erodeRect(dilateRect(mask, w, h, kw, kh), w, h, kw, kh)

    fun openRect(mask: ByteArray, w: Int, h: Int, kw: Int, kh: Int): ByteArray =
        dilateRect(erodeRect(mask, w, h, kw, kh), w, h, kw, kh)

    /** 8-connected components with bounding boxes and centroids (iterative BFS). */
    fun connectedComponents(mask: ByteArray, w: Int, h: Int, minArea: Int = 1): List<Blob> {
        val visited = ByteArray(w * h)
        val qx = IntArray(w * h)
        val qy = IntArray(w * h)
        val out = ArrayList<Blob>()
        for (y in 0 until h) {
            val row = y * w
            for (x in 0 until w) {
                val start = row + x
                if (mask[start].toInt() == 0 || visited[start].toInt() != 0) continue
                var head = 0
                var tail = 0
                qx[tail] = x
                qy[tail] = y
                tail++
                visited[start] = 1
                var minX = x
                var maxX = x
                var minY = y
                var maxY = y
                var sumX = 0.0
                var sumY = 0.0
                var area = 0
                while (head < tail) {
                    val cx = qx[head]
                    val cy = qy[head]
                    head++
                    area++
                    sumX += cx
                    sumY += cy
                    if (cx < minX) minX = cx
                    if (cx > maxX) maxX = cx
                    if (cy < minY) minY = cy
                    if (cy > maxY) maxY = cy
                    val y0 = max(0, cy - 1)
                    val y1 = min(h - 1, cy + 1)
                    val x0 = max(0, cx - 1)
                    val x1 = min(w - 1, cx + 1)
                    for (ny in y0..y1) {
                        val nRow = ny * w
                        for (nx in x0..x1) {
                            val nIdx = nRow + nx
                            if (mask[nIdx].toInt() != 0 && visited[nIdx].toInt() == 0) {
                                visited[nIdx] = 1
                                qx[tail] = nx
                                qy[tail] = ny
                                tail++
                            }
                        }
                    }
                }
                if (area >= minArea) {
                    out.add(
                        Blob(
                            x = minX,
                            y = minY,
                            w = maxX - minX + 1,
                            h = maxY - minY + 1,
                            area = area,
                            cx = (sumX / area).toFloat(),
                            cy = (sumY / area).toFloat(),
                        )
                    )
                }
            }
        }
        return out
    }
}
