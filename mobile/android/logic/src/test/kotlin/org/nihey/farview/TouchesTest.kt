package org.nihey.farview

import kotlin.test.Test
import kotlin.test.assertEquals

class TouchesTest {
    private class Record : Touches.Hand {
        val log = mutableListOf<String>()
        override fun moveBy(dx: Float, dy: Float) { log += "move ${dx.toInt()} ${dy.toInt()}" }
        override fun pointAt(x: Float, y: Float) { log += "point ${x.toInt()} ${y.toInt()}" }
        override fun press(button: MouseButton, down: Boolean) {
            log += "${button.name.lowercase()} ${if (down) "down" else "up"}"
        }
        override fun scrollBy(dx: Float, dy: Float) { log += "scroll ${dx.toInt()} ${dy.toInt()}" }
        override fun zoomBy(factor: Float, x: Float, y: Float) { log += "zoom %.1f".format(java.util.Locale.ROOT, factor) }
        override fun panBy(dx: Float, dy: Float) { log += "pan ${dx.toInt()} ${dy.toInt()}" }
        override fun held() { log += "held" }
    }

    private val hand = Record()
    private fun touches(direct: Boolean) = Touches(hand, slop = 10f).also { it.direct = direct }
    private fun at(vararg points: Pair<Int, Int>) =
        points.mapIndexed { id, (x, y) -> Touch(id, x.toFloat(), y.toFloat()) }

    @Test
    fun `a tap on the trackpad clicks where the pointer is`() {
        touches(direct = false).run { update(at(50 to 50)); update(at(52 to 51)); update(at()) }
        assertEquals(listOf("left down", "left up"), hand.log)
    }

    @Test
    fun `a direct tap goes to that place first`() {
        touches(direct = true).run { update(at(50 to 60)); update(at()) }
        assertEquals(listOf("point 50 60", "left down", "left up"), hand.log)
    }

    @Test
    fun `sliding on the trackpad moves the pointer without clicking`() {
        touches(direct = false).run {
            update(at(50 to 50)); update(at(70 to 50)); update(at(75 to 45)); update(at())
        }
        assertEquals(listOf("move 20 0", "move 5 -5"), hand.log)
    }

    @Test
    fun `sliding directly pans the picture`() {
        touches(direct = true).run { update(at(50 to 50)); update(at(80 to 50)); update(at()) }
        assertEquals(listOf("pan 30 0"), hand.log)
    }

    @Test
    fun `holding still and letting go is a right click`() {
        touches(direct = true).run { update(at(50 to 50)); hold(); update(at()) }
        assertEquals(listOf("held", "point 50 50", "right down", "right up"), hand.log)
    }

    @Test
    fun `holding and then sliding drags`() {
        touches(direct = false).run {
            update(at(50 to 50)); hold(); update(at(70 to 50)); update(at(80 to 50)); update(at())
        }
        assertEquals(listOf("held", "left down", "move 20 0", "move 10 0", "left up"), hand.log)
    }

    @Test
    fun `a direct drag starts where the finger was`() {
        touches(direct = true).run {
            update(at(50 to 50)); hold(); update(at(70 to 50)); update(at())
        }
        assertEquals(listOf("held", "point 50 50", "left down", "point 70 50", "left up"), hand.log)
    }

    @Test
    fun `holding after moving does nothing`() {
        touches(direct = false).run { update(at(50 to 50)); update(at(70 to 50)); hold(); update(at()) }
        assertEquals(listOf("move 20 0"), hand.log)
    }

    @Test
    fun `a tap with two fingers is a right click`() {
        touches(direct = false).run {
            update(at(50 to 50)); update(at(50 to 50, 90 to 50)); update(at(50 to 50)); update(at())
        }
        assertEquals(listOf("right down", "right up"), hand.log)
    }

    @Test
    fun `a direct tap with two fingers clicks between them`() {
        touches(direct = true).run { update(at(50 to 50, 90 to 50)); update(at()) }
        assertEquals(listOf("point 70 50", "right down", "right up"), hand.log)
    }

    @Test
    fun `two fingers together scroll`() {
        touches(direct = false).run {
            update(at(50 to 50, 90 to 50)); update(at(50 to 70, 90 to 70)); update(at(50 to 75, 90 to 75))
            update(at())
        }
        assertEquals(listOf("scroll 0 20", "scroll 0 5"), hand.log)
    }

    @Test
    fun `two fingers directly scroll what is under them`() {
        touches(direct = true).run { update(at(50 to 50, 90 to 50)); update(at(50 to 70, 90 to 70)) }
        assertEquals(listOf("point 70 50", "scroll 0 20"), hand.log)
    }

    @Test
    fun `two fingers apart zoom and keep to it`() {
        touches(direct = false).run {
            update(at(50 to 50, 100 to 50)); update(at(25 to 50, 125 to 50)); update(at(35 to 50, 135 to 50))
            update(at())
        }
        assertEquals(listOf("zoom 2.0", "pan 0 0", "zoom 1.0", "pan 10 0"), hand.log)
    }

    @Test
    fun `lifting one of two fingers does not jump the pointer`() {
        touches(direct = false).run {
            update(at(50 to 50, 90 to 50)); update(at(50 to 80, 90 to 80)); update(at(50 to 80))
            update(at(50 to 200)); update(at())
        }
        assertEquals(listOf("scroll 0 30"), hand.log)
    }

    @Test
    fun `a second finger ends a drag`() {
        touches(direct = false).run {
            update(at(50 to 50)); hold(); update(at(70 to 50)); update(at(70 to 50, 90 to 50)); update(at())
        }
        assertEquals(listOf("held", "left down", "move 20 0", "left up"), hand.log)
    }

    @Test
    fun `cancelling lets go of the button and never clicks`() {
        touches(direct = false).run { update(at(50 to 50)); hold(); update(at(70 to 50)); cancel() }
        assertEquals("left up", hand.log.last())
        hand.log.clear()
        touches(direct = false).run { update(at(50 to 50)); cancel(); update(at()) }
        assertEquals(emptyList(), hand.log)
    }
}
