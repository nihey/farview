package org.nihey.farview

import android.graphics.Bitmap
import androidx.annotation.Keep

/** One session in the C library (core/farview.h). Any thread may call it, also after it ended. */
class RemoteSession(private val listener: Listener) : RemoteKeyboard.Keys {
    /** Called from threads of the library. */
    interface Listener {
        /** May take its time. The password is sent only after true. */
        fun certificate(fingerprint: String): Boolean
        /** A new picture, which the library then keeps up to date. */
        fun picture(bitmap: Bitmap)
        fun painted()
        fun copied(text: String)
        fun ended(end: End)
    }

    /** In the order of fv_end. */
    enum class End { CLOSED, UNREACHABLE, LOGIN_REFUSED, CERTIFICATE_REFUSED, LOST, FAILED }

    private var handle = 0L

    @Synchronized
    fun open(host: String, port: Int, username: String, password: String, keyboard: String) {
        check(handle == 0L)
        handle = nativeOpen(
            host.encodeToByteArray(), port, username.encodeToByteArray(),
            password.encodeToByteArray(), keyboard.encodeToByteArray(), WIDTH, HEIGHT,
        )
        if (handle == 0L) listener.ended(End.FAILED)
    }

    /** Waits for the library's threads, so not from the main thread or a callback. */
    fun close() {
        val closing = synchronized(this) { handle.also { handle = 0L } }
        if (closing != 0L) nativeClose(closing)
    }

    @Synchronized
    fun move(to: Spot) {
        if (handle != 0L) nativeMove(handle, to.x, to.y)
    }

    @Synchronized
    fun press(button: MouseButton, down: Boolean, at: Spot) {
        if (handle != 0L) nativePress(handle, button.ordinal + 1, down, at.x, at.y)
    }

    /** In steps of 120. Positive is right and up. */
    @Synchronized
    fun scroll(horizontal: Int, vertical: Int) {
        if (handle != 0L) nativeScroll(handle, horizontal, vertical)
    }

    @Synchronized
    override fun key(scancode: Int, down: Boolean) {
        if (handle != 0L) nativeKey(handle, scancode, down)
    }

    @Synchronized
    override fun type(text: String): Int =
        if (handle != 0L) nativeType(handle, text.encodeToByteArray()) else 0

    /** Puts text on the computer's clipboard. */
    @Synchronized
    fun copy(text: String) {
        if (handle != 0L) nativeCopy(handle, text.encodeToByteArray())
    }

    /** Asks the computer to pause or resume sending screen updates. */
    @Synchronized
    fun suppress(suppress: Boolean) {
        if (handle != 0L) nativeSuppress(handle, suppress)
    }

    @Keep
    private fun onCertificate(fingerprint: ByteArray) = listener.certificate(fingerprint.decodeToString())

    @Keep
    private fun onResized(width: Int, height: Int): Bitmap =
        Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888).also {
            it.setHasAlpha(false)
            listener.picture(it)
        }

    @Keep
    private fun onPainted() = listener.painted()

    @Keep
    private fun onCopied(text: ByteArray) = listener.copied(text.decodeToString())

    @Keep
    private fun onEnded(reason: Int) = listener.ended(End.entries[reason])

    private external fun nativeOpen(
        host: ByteArray, port: Int, username: ByteArray, password: ByteArray, keyboard: ByteArray,
        width: Int, height: Int,
    ): Long

    private external fun nativeClose(handle: Long)
    private external fun nativeMove(handle: Long, x: Int, y: Int)
    private external fun nativePress(handle: Long, button: Int, down: Boolean, x: Int, y: Int)
    private external fun nativeScroll(handle: Long, horizontal: Int, vertical: Int)
    private external fun nativeKey(handle: Long, scancode: Int, down: Boolean)
    private external fun nativeType(handle: Long, text: ByteArray): Int
    private external fun nativeCopy(handle: Long, text: ByteArray)
    private external fun nativeSuppress(handle: Long, suppress: Boolean)

    private companion object {
        // Only for a computer without a screen of its own.
        const val WIDTH = 1280
        const val HEIGHT = 800

        init {
            System.loadLibrary("farview_android")
        }
    }
}
