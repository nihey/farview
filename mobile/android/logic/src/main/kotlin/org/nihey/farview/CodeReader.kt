package org.nihey.farview

import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader

/** Finds a QR code in a camera frame. */
class CodeReader {
    private val reader = QRCodeReader()

    /** Takes the brightness of each pixel, in rows of [stride] bytes. Returns the code's text. */
    fun read(brightness: ByteArray, stride: Int, width: Int, height: Int): String? {
        // The last row of a frame may be shorter than the stride.
        val rows = minOf(height, (brightness.size - width) / stride + 1)
        if (rows <= 0) return null
        val frame = if (brightness.size >= rows * stride) brightness else brightness.copyOf(rows * stride)
        val source = PlanarYUVLuminanceSource(frame, stride, rows, 0, 0, width, rows, false)
        // Terminals may show the code light on dark.
        for (seen in listOf(source, source.invert())) {
            try {
                return reader.decode(BinaryBitmap(HybridBinarizer(seen)), HINTS).text
            } catch (_: ReaderException) {
                // No code in this one.
            } finally {
                reader.reset()
            }
        }
        return null
    }

    private companion object {
        val HINTS = mapOf(
            DecodeHintType.TRY_HARDER to true,
            DecodeHintType.CHARACTER_SET to "UTF-8",
            DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
        )
    }
}
