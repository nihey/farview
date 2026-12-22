package org.nihey.farview

import kotlin.math.roundToInt

/** A place on the computer's screen. */
data class Spot(val x: Int, val y: Int)

/** Which part of the computer's picture the phone shows, and how large. */
data class Viewport(
    val width: Float,
    val height: Float,
    val pictureWidth: Int,
    val pictureHeight: Int,
    /** 1 shows the whole picture. */
    val zoom: Float = 1f,
    private val wantedLeft: Float = 0f,
    private val wantedTop: Float = 0f,
) {
    val scale: Float get() = minOf(width / pictureWidth, height / pictureHeight) * zoom
    val left: Float get() = placed(wantedLeft, width, pictureWidth * scale)
    val top: Float get() = placed(wantedTop, height, pictureHeight * scale)

    fun toPicture(x: Float, y: Float) = Spot(
        ((x - left) / scale).toInt().coerceIn(0, pictureWidth - 1),
        ((y - top) / scale).toInt().coerceIn(0, pictureHeight - 1),
    )

    fun toView(spot: Spot): Pair<Float, Float> = Pair(left + spot.x * scale, top + spot.y * scale)

    /** Zooms around a point of the phone's screen. */
    fun zoomedBy(factor: Float, x: Float, y: Float): Viewport {
        val next = (zoom * factor).coerceIn(1f, MAX_ZOOM)
        if (next == zoom) return this
        val change = next / zoom
        return copy(zoom = next, wantedLeft = x - (x - left) * change, wantedTop = y - (y - top) * change).settled()
    }

    fun pannedBy(dx: Float, dy: Float) = copy(wantedLeft = left + dx, wantedTop = top + dy).settled()

    /** Moves just enough to keep the pointer in sight. */
    fun following(pointer: Spot): Viewport {
        val (x, y) = toView(pointer)
        val margin = minOf(width, height) * FOLLOW_MARGIN
        val dx = x.coerceIn(margin, width - margin) - x
        val dy = y.coerceIn(margin, height - margin) - y
        return if (dx == 0f && dy == 0f) this else pannedBy(dx, dy)
    }

    fun resized(width: Float, height: Float): Viewport {
        val middle = toPicture(this.width / 2, this.height / 2)
        val next = copy(width = width, height = height)
        val (x, y) = next.toView(middle)
        return next.pannedBy(width / 2 - x, height / 2 - y)
    }

    fun showing(pictureWidth: Int, pictureHeight: Int) =
        if (pictureWidth == this.pictureWidth && pictureHeight == this.pictureHeight) this
        else Viewport(width, height, pictureWidth, pictureHeight)

    private fun settled() = if (zoom == 1f) copy(wantedLeft = 0f, wantedTop = 0f) else copy(wantedLeft = left, wantedTop = top)

    /** Centred when smaller than the screen, otherwise without a gap at either edge. */
    private fun placed(wanted: Float, room: Float, size: Float) =
        if (size <= room) (room - size) / 2 else wanted.coerceIn(room - size, 0f)

    private companion object {
        const val MAX_ZOOM = 8f
        const val FOLLOW_MARGIN = 0.12f
    }
}

/** The pointer in trackpad use. Keeps fractions, so slow movements are not lost. */
class Pointer(private var x: Float = 0f, private var y: Float = 0f) {
    val spot: Spot get() = Spot(x.roundToInt(), y.roundToInt())

    fun moveTo(spot: Spot) {
        x = spot.x.toFloat()
        y = spot.y.toFloat()
    }

    fun moveBy(dx: Float, dy: Float, pictureWidth: Int, pictureHeight: Int) {
        x = (x + dx).coerceIn(0f, pictureWidth - 1f)
        y = (y + dy).coerceIn(0f, pictureHeight - 1f)
    }
}
