package com.lotm.farmbot.quiz

import android.graphics.Bitmap
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume
import kotlin.math.abs

class QuizOcr(private val scale: Float = 1.5f) {
    private val recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)

    suspend fun scan(bitmap: Bitmap): OcrScan {
        val w0 = bitmap.width
        val h0 = bitmap.height
        if (w0 <= 0 || h0 <= 0) return OcrScan(0, 0, emptyList(), emptyList())

        val sc = scale
        val target = if (abs(sc - 1.0f) > 1e-2f) {
            Bitmap.createScaledBitmap(bitmap, (w0 * sc).toInt(), (h0 * sc).toInt(), true)
        } else {
            bitmap
        }

        return try {
            val visionText = suspendCancellableCoroutine<com.google.mlkit.vision.text.Text?> { cont ->
                recognizer.process(InputImage.fromBitmap(target, 0))
                    .addOnSuccessListener { res -> if (cont.isActive) cont.resume(res) }
                    .addOnFailureListener { if (cont.isActive) cont.resume(null) }
            }
            if (visionText == null) return OcrScan(w0, h0, emptyList(), emptyList())
            val lines = ArrayList<OcrLine>()
            val words = ArrayList<OcrWord>()
            for (block in visionText.textBlocks) {
                for (ln in block.lines) {
                    val lb = ln.boundingBox
                    if (lb != null && ln.text.isNotBlank()) {
                        lines.add(
                            OcrLine(
                                x0 = lb.left / sc,
                                y0 = lb.top / sc,
                                x1 = lb.right / sc,
                                y1 = lb.bottom / sc,
                                text = ln.text.trim(),
                            )
                        )
                    }
                    for (el in ln.elements) {
                        val eb = el.boundingBox ?: continue
                        val t = el.text.trim()
                        if (t.isNotEmpty()) {
                            words.add(
                                OcrWord(
                                    x0 = eb.left / sc,
                                    y0 = eb.top / sc,
                                    x1 = eb.right / sc,
                                    y1 = eb.bottom / sc,
                                    text = t,
                                )
                            )
                        }
                    }
                }
            }
            OcrScan(w0, h0, lines, words)
        } catch (_: Exception) {
            OcrScan(w0, h0, emptyList(), emptyList())
        } finally {
            if (target !== bitmap && !target.isRecycled) {
                target.recycle()
            }
        }
    }

    fun close() {
        try {
            recognizer.close()
        } catch (_: Exception) {
        }
    }
}
