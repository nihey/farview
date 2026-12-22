package org.nihey.farview

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals

class LayoutsTest {
    @Test
    fun `every layout of the library has a name`() {
        val source = File("../../core/keymaps.c").readText().substringAfter("fv_keymaps[] = {")
        val codes = Regex("\\{\"([a-z-]+)\"").findAll(source).map { it.groupValues[1] }.toList()
        assertEquals(codes, LAYOUTS.keys.toList())
    }

    @Test
    fun `suggests the layout of the phone's country`() {
        assertEquals("br", layoutFor("BR"))
        assertEquals("us", layoutFor("JP"))
        assertEquals("us", layoutFor(""))
    }
}
