package org.nihey.farview

import kotlin.math.abs
import kotlin.math.hypot

enum class MouseButton { LEFT, MIDDLE, RIGHT }

/** A finger on the screen. */
data class Touch(val id: Int, val x: Float, val y: Float)

/**
 * Turns fingers into mouse actions.
 *
 * One finger moves the pointer, or the picture when [direct]. Two fingers scroll or zoom. A tap is a
 * click, a tap with two fingers a right click. Holding still is a right click too, or a drag if the
 * finger then moves.
 */
class Touches(private val hand: Hand, private val slop: Float) {
    interface Hand {
        fun moveBy(dx: Float, dy: Float)
        fun pointAt(x: Float, y: Float)
        fun press(button: MouseButton, down: Boolean)
        fun scrollBy(dx: Float, dy: Float)
        fun zoomBy(factor: Float, x: Float, y: Float)
        fun panBy(dx: Float, dy: Float)
        /** The finger was still long enough: time to buzz. */
        fun held()
    }

    private enum class Phase { IDLE, PRESSED, HELD, SLIDING, DRAGGING, TWO_PRESSED, SCROLLING, ZOOMING, FINISHED }

    /** Fingers point at places of the picture, rather than using the screen as a trackpad. */
    var direct = false

    private var phase = Phase.IDLE
    private var startX = 0f
    private var startY = 0f
    private var startSpread = 0f
    private var x = 0f
    private var y = 0f
    private var spread = 0f

    /** Takes the fingers now on the screen. */
    fun update(touches: List<Touch>) {
        when {
            touches.isEmpty() -> lifted()
            touches.size == 1 -> one(touches[0])
            else -> two(touches[0], touches[1])
        }
    }

    /** Call when a finger has been down for the time of a long press. */
    fun hold() {
        if (phase != Phase.PRESSED) return
        phase = Phase.HELD
        hand.held()
    }

    /** The system took the touch away. */
    fun cancel() {
        if (phase == Phase.DRAGGING) hand.press(MouseButton.LEFT, false)
        phase = Phase.IDLE
    }

    private fun one(touch: Touch) {
        when (phase) {
            Phase.IDLE -> {
                start(touch.x, touch.y, 0f)
                phase = Phase.PRESSED
            }
            Phase.PRESSED, Phase.HELD -> if (hypot(touch.x - startX, touch.y - startY) > slop) {
                if (phase == Phase.HELD) {
                    if (direct) hand.pointAt(startX, startY)
                    hand.press(MouseButton.LEFT, true)
                    phase = Phase.DRAGGING
                } else {
                    phase = Phase.SLIDING
                }
                slide(touch)
            }
            Phase.SLIDING, Phase.DRAGGING -> slide(touch)
            // One of two fingers was lifted: what is left of the gesture means nothing.
            Phase.SCROLLING, Phase.ZOOMING -> phase = Phase.FINISHED
            Phase.TWO_PRESSED, Phase.FINISHED -> Unit
        }
    }

    private fun slide(touch: Touch) {
        val dx = touch.x - x
        val dy = touch.y - y
        x = touch.x
        y = touch.y
        when {
            !direct -> hand.moveBy(dx, dy)
            phase == Phase.DRAGGING -> hand.pointAt(x, y)
            else -> hand.panBy(dx, dy)
        }
    }

    private fun two(a: Touch, b: Touch) {
        val middleX = (a.x + b.x) / 2
        val middleY = (a.y + b.y) / 2
        val apart = hypot(a.x - b.x, a.y - b.y)
        when (phase) {
            Phase.IDLE, Phase.PRESSED, Phase.HELD -> {
                start(middleX, middleY, apart)
                phase = Phase.TWO_PRESSED
                return
            }
            Phase.DRAGGING -> {
                hand.press(MouseButton.LEFT, false)
                phase = Phase.FINISHED
            }
            Phase.SLIDING -> {
                start(middleX, middleY, apart)
                phase = Phase.TWO_PRESSED
            }
            Phase.TWO_PRESSED -> when {
                abs(apart - startSpread) > slop -> phase = Phase.ZOOMING
                hypot(middleX - startX, middleY - startY) > slop -> {
                    if (direct) hand.pointAt(startX, startY)
                    phase = Phase.SCROLLING
                }
            }
            else -> Unit
        }
        if (phase == Phase.SCROLLING) hand.scrollBy(middleX - x, middleY - y)
        if (phase == Phase.ZOOMING && spread > 0f) {
            hand.zoomBy(apart / spread, middleX, middleY)
            hand.panBy(middleX - x, middleY - y)
        }
        if (phase == Phase.SCROLLING || phase == Phase.ZOOMING) {
            x = middleX
            y = middleY
            spread = apart
        }
    }

    private fun lifted() {
        when (phase) {
            Phase.PRESSED -> click(MouseButton.LEFT)
            Phase.HELD, Phase.TWO_PRESSED -> click(MouseButton.RIGHT)
            Phase.DRAGGING -> hand.press(MouseButton.LEFT, false)
            else -> Unit
        }
        phase = Phase.IDLE
    }

    private fun click(button: MouseButton) {
        if (direct) hand.pointAt(startX, startY)
        hand.press(button, true)
        hand.press(button, false)
    }

    private fun start(x: Float, y: Float, spread: Float) {
        startX = x
        startY = y
        startSpread = spread
        this.x = x
        this.y = y
        this.spread = spread
    }
}
