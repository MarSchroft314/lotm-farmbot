package com.lotm.farmbot

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.DisplayMetrics
import android.view.WindowManager
import java.nio.ByteBuffer
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * Captures frames cleanly via MediaProjection + VirtualDisplay + ImageReader,
 * handling Android 14+ MediaProjection callbacks and buffer rowStride padding.
 */
class ScreenCaptureManager(private val context: Context) {

    @Volatile
    var displayWidth = 0
        private set

    @Volatile
    var displayHeight = 0
        private set

    @Volatile
    var captureWidth = 0
        private set

    @Volatile
    var captureHeight = 0
        private set

    val scaleX: Float
        get() = if (captureWidth > 0) displayWidth.toFloat() / captureWidth else 1f

    val scaleY: Float
        get() = if (captureHeight > 0) displayHeight.toFloat() / captureHeight else 1f

    val isReady: Boolean
        get() = mediaProjection != null && virtualDisplay != null

    private var mediaProjection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null
    private var handlerThread: HandlerThread? = null
    private var bgHandler: Handler? = null

    private val frameLock = Any()
    private var latestBitmap: Bitmap? = null
    private var latestTsMs = 0L
    private var rowBufferBitmap: Bitmap? = null

    private val projectionCallback = object : MediaProjection.Callback() {
        override fun onStop() {
            BotLogBus.log("Screen capture stopped by system")
            release()
            BotLogBus.updateStatus { it.copy(hasProjection = false, runningMode = BotRunMode.IDLE, modeLabel = "Idle") }
        }
    }

    fun start(resultCode: Int, resultData: Intent): Boolean {
        release()
        val mgr = context.getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val projection = try {
            mgr.getMediaProjection(resultCode, resultData)
        } catch (t: Throwable) {
            BotLogBus.log("MediaProjection start error: ${t.message}")
            return false
        } ?: return false

        val (realW, realH, realDpi) = queryDisplayMetrics()
        displayWidth = realW
        displayHeight = realH
        // Cap capture width to 720px for fast OCR + low GC while preserving full display scale mapping.
        val maxCapW = 720
        if (realW > maxCapW) {
            val s = realW.toFloat() / maxCapW
            captureWidth = maxCapW
            captureHeight = max(1, (realH / s).roundToInt())
        } else {
            captureWidth = realW
            captureHeight = realH
        }
        val capDpi = max(72, (realDpi.toFloat() * captureWidth / max(1, realW)).roundToInt())

        val thread = HandlerThread("lotm-capture").apply { start() }
        val h = Handler(thread.looper)
        handlerThread = thread
        bgHandler = h
        mediaProjection = projection
        projection.registerCallback(projectionCallback, h)

        val reader = ImageReader.newInstance(captureWidth, captureHeight, PixelFormat.RGBA_8888, 3)
        reader.setOnImageAvailableListener({ ir ->
            var img: Image? = null
            try {
                img = ir.acquireLatestImage() ?: return@setOnImageAvailableListener
                val now = SystemClock.uptimeMillis()
                // Throttle bitmap conversion slightly while always draining ImageReader so SurfaceFlinger stays smooth.
                synchronized(frameLock) {
                    if (now - latestTsMs < 130L && latestBitmap != null) {
                        return@setOnImageAvailableListener
                    }
                }
                val bmp = imageToBitmap(img, captureWidth, captureHeight) ?: return@setOnImageAvailableListener
                synchronized(frameLock) {
                    val prev = latestBitmap
                    latestBitmap = bmp
                    latestTsMs = now
                    if (prev != null && prev !== bmp && !prev.isRecycled) {
                        prev.recycle()
                    }
                }
            } catch (_: Throwable) {
            } finally {
                try {
                    img?.close()
                } catch (_: Throwable) {
                }
            }
        }, h)
        imageReader = reader

        virtualDisplay = projection.createVirtualDisplay(
            "LOTM-FarmBot-Cap",
            captureWidth,
            captureHeight,
            capDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            reader.surface,
            null,
            h,
        )
        BotLogBus.updateStatus { it.copy(hasProjection = true) }
        BotLogBus.log("Screen capture active: ${realW}x${realH} (processing ${captureWidth}x${captureHeight})")
        return true
    }

    /** Returns an independent Bitmap copy safe for caller processing and recycling, or null if not ready yet. */
    fun captureBitmap(): Bitmap? {
        synchronized(frameLock) {
            val src = latestBitmap
            if (src != null && !src.isRecycled) {
                return src.copy(Bitmap.Config.ARGB_8888, false)
            }
        }
        // Fallback: try direct acquire in case listener hasn't fired yet
        val reader = imageReader ?: return null
        var img: Image? = null
        return try {
            img = reader.acquireLatestImage() ?: return null
            imageToBitmap(img, captureWidth, captureHeight)
        } catch (_: Throwable) {
            null
        } finally {
            try {
                img?.close()
            } catch (_: Throwable) {
            }
        }
    }

    fun toDisplayX(capX: Float): Float = capX * scaleX
    fun toDisplayY(capY: Float): Float = capY * scaleY

    private fun imageToBitmap(img: Image, targetW: Int, targetH: Int): Bitmap? {
        val plane = img.planes.firstOrNull() ?: return null
        val buffer: ByteBuffer = plane.buffer
        val pixelStride = plane.pixelStride
        val rowStride = plane.rowStride
        if (pixelStride <= 0) return null
        val rowPadding = rowStride - pixelStride * targetW
        val paddedW = targetW + rowPadding / pixelStride
        var scratch = rowBufferBitmap
        if (scratch == null || scratch.isRecycled || scratch.width != paddedW || scratch.height != targetH) {
            scratch?.recycle()
            scratch = Bitmap.createBitmap(paddedW, targetH, Bitmap.Config.ARGB_8888)
            rowBufferBitmap = scratch
        }
        buffer.rewind()
        scratch.copyPixelsFromBuffer(buffer)
        return Bitmap.createBitmap(scratch, 0, 0, targetW, targetH)
    }

    private fun queryDisplayMetrics(): Triple<Int, Int, Int> {
        val wm = context.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val densityDpi = context.resources.displayMetrics.densityDpi
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val b = wm.maximumWindowMetrics.bounds
            return Triple(max(1, b.width()), max(1, b.height()), densityDpi)
        }
        val m = DisplayMetrics()
        @Suppress("DEPRECATION")
        wm.defaultDisplay.getRealMetrics(m)
        return Triple(max(1, m.widthPixels), max(1, m.heightPixels), max(72, m.densityDpi))
    }

    fun release() {
        try {
            virtualDisplay?.release()
        } catch (_: Throwable) {
        }
        virtualDisplay = null
        try {
            imageReader?.setOnImageAvailableListener(null, null)
            imageReader?.close()
        } catch (_: Throwable) {
        }
        imageReader = null
        try {
            mediaProjection?.unregisterCallback(projectionCallback)
        } catch (_: Throwable) {
        }
        try {
            mediaProjection?.stop()
        } catch (_: Throwable) {
        }
        mediaProjection = null
        synchronized(frameLock) {
            latestBitmap?.let { if (!it.isRecycled) it.recycle() }
            latestBitmap = null
            latestTsMs = 0L
        }
        rowBufferBitmap?.let { if (!it.isRecycled) it.recycle() }
        rowBufferBitmap = null
        try {
            handlerThread?.quitSafely()
        } catch (_: Throwable) {
        }
        handlerThread = null
        bgHandler = null
    }
}
