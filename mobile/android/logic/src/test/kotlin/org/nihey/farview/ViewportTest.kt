package org.nihey.farview

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ViewportTest {
    private val phone = Viewport(1000f, 2000f, 2000, 1000)

    @Test
    fun `fits the whole picture, centred`() {
        assertEquals(0.5f, phone.scale)
        assertEquals(0f, phone.left)
        assertEquals(750f, phone.top)
    }

    @Test
    fun `turns a touch into a place on the computer`() {
        assertEquals(Spot(1000, 500), phone.toPicture(500f, 1000f))
        assertEquals(Spot(0, 0), phone.toPicture(0f, 750f))
    }

    @Test
    fun `a touch beside the picture lands on its edge`() {
        assertEquals(Spot(0, 0), phone.toPicture(-10f, 0f))
        assertEquals(Spot(1999, 999), phone.toPicture(5000f, 5000f))
    }

    @Test
    fun `zooming keeps what is under the fingers there`() {
        val before = phone.toPicture(300.2f, 900.2f)
        val zoomed = phone.zoomedBy(8f, 300.2f, 900.2f)
        assertEquals(before, zoomed.toPicture(300.2f, 900.2f))
        assertEquals(4f, zoomed.scale)
    }

    @Test
    fun `zoom stays between the whole picture and eight times that`() {
        assertEquals(phone, phone.zoomedBy(0.2f, 500f, 1000f))
        assertEquals(phone.scale * 8, phone.zoomedBy(100f, 500f, 1000f).scale)
    }

    @Test
    fun `panning stops at the edges`() {
        val zoomed = phone.zoomedBy(8f, 500f, 1000f)
        assertEquals(0f, zoomed.pannedBy(99999f, 99999f).left)
        assertEquals(0f, zoomed.pannedBy(99999f, 99999f).top)
        val far = zoomed.pannedBy(-99999f, -99999f)
        assertEquals(Spot(1999, 999), far.toPicture(999.9f, 1999.9f))
    }

    @Test
    fun `follows the pointer when it leaves the screen`() {
        val zoomed = phone.zoomedBy(8f, 500f, 1000f)
        val followed = zoomed.following(Spot(1990, 990))
        val (x, y) = followed.toView(Spot(1990, 990))
        assertTrue(x in 0f..1000f && y in 0f..2000f, "$x, $y")
        assertEquals(zoomed, zoomed.following(zoomed.toPicture(500f, 1000f)))
    }

    @Test
    fun `turning the phone or a new screen size keeps the zoom valid`() {
        val zoomed = phone.zoomedBy(8f, 0f, 1000f)
        val turned = zoomed.resized(2000f, 1000f)
        assertEquals(8f, turned.zoom)
        assertTrue(turned.left <= 0f && turned.top <= 0f)
        assertEquals(1f, zoomed.showing(800, 600).zoom)
    }
}
