package org.nihey.farview

import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class CodeReaderTest {
    private val text = """{"farview":1,"name":"Escritório","password":"${"x".repeat(150)}"}"""
    private val width = 640
    private val height = 480

    /** A frame with the code in it, and rows longer than the picture as cameras give them. */
    private fun frame(stride: Int, dark: Int = 40, light: Int = 200, turned: Boolean = false): ByteArray {
        val code = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, 400, 400, mapOf(EncodeHintType.CHARACTER_SET to "UTF-8"))
        return ByteArray(stride * height) { index ->
            val x = index % stride - 120
            val y = index / stride - 40
            val inside = x in 0 until 400 && y in 0 until 400
            (if (inside && (if (turned) code[y, 399 - x] else code[x, y])) dark else light).toByte()
        }
    }

    @Test
    fun `reads a code`() = assertEquals(text, CodeReader().read(frame(width), width, width, height))

    @Test
    fun `reads rows with padding, also when the last one lacks it`() {
        val full = frame(704)
        assertEquals(text, CodeReader().read(full, 704, width, height))
        assertEquals(text, CodeReader().read(full.copyOf(full.size - 64), 704, width, height))
    }

    @Test
    fun `reads a turned phone and a light code on dark`() {
        assertEquals(text, CodeReader().read(frame(width, turned = true), width, width, height))
        assertEquals(text, CodeReader().read(frame(width, dark = 220, light = 20), width, width, height))
    }

    @Test
    fun `sees nothing in an empty frame`() {
        assertNull(CodeReader().read(ByteArray(width * height), width, width, height))
        assertNull(CodeReader().read(ByteArray(0), width, width, height))
    }
}
