package org.nihey.farview

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class FrameRateTest {
    @Test
    fun `measures rolling fps over the window`() {
        val meter = FpsMeter(windowMs = 4_000L)
        assertEquals(0.0, meter.fps(0L))
        for (i in 0..4) meter.tick(i * 1_000L)
        assertEquals(1.0, meter.fps(4_000L), 0.01)
    }

    @Test
    fun `formats live and target fps`() {
        assertEquals("0 fps", formatFps(0.0))
        assertEquals("1.8 fps", formatFps(1.76))
        assertEquals("24 fps", formatFps(24.4))
        assertEquals("Auto", formatTargetFps(null))
        assertEquals("0.5", formatTargetFps(0.5))
        assertEquals("15", formatTargetFps(15.0))
    }

    @Test
    fun `steps watch and overview fps cleanly`() {
        assertEquals(30.0, stepWatchFps(null, -1))
        assertNull(stepWatchFps(null, 1))
        assertEquals(15.0, stepWatchFps(10.0, 1))
        assertNull(stepWatchFps(60.0, 1))
        assertEquals(5.0, stepOverviewFps(2.0, 1))
        assertEquals(1.0, stepOverviewFps(2.0, -1))
        assertEquals(0.5, stepOverviewFps(0.5, -1))
        assertEquals(60.0, stepOverviewFps(60.0, 1))
    }

    @Test
    fun `paces frames according to target fps`() {
        val pacer = FramePacer()
        assertTrue(pacer.shouldDraw(1_000L, 2.0))
        assertFalse(pacer.shouldDraw(1_200L, 2.0))
        assertTrue(pacer.shouldDraw(1_500L, 2.0))
        assertTrue(pacer.shouldDraw(1_501L, null))
    }

    @Test
    fun `validates fps input`() {
        assertNull(parseFpsInput("  ").getOrThrow())
        assertEquals(15.0, parseFpsInput("15").getOrThrow())
        assertTrue(parseFpsInput("0").isFailure)
        assertTrue(parseFpsInput("90").isFailure)
        assertTrue(parseFpsInput("abc").isFailure)
    }
}
