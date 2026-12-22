package org.nihey.farview

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class RemoteKeyboardTest {
    private val log = mutableListOf<String>()
    private val keyboard = RemoteKeyboard(object : RemoteKeyboard.Keys {
        override fun key(scancode: Int, down: Boolean) {
            log += "%02x %s".format(scancode, if (down) "down" else "up")
        }
        override fun type(text: String): Int {
            log += "type $text"
            return text.count { it == '€' }
        }
    })

    @Test
    fun `typing sends the text`() {
        assertEquals(0, keyboard.type("hi"))
        assertEquals(listOf("type hi"), log)
    }

    @Test
    fun `tells how many characters the computer's keyboard lacks`() = assertEquals(2, keyboard.type("€a€"))

    @Test
    fun `a modifier is held for the next key only`() {
        keyboard.toggle(Key.CONTROL)
        assertEquals(setOf(Key.CONTROL), keyboard.armed)
        keyboard.type("c")
        keyboard.type("d")
        assertEquals(listOf("1d down", "type c", "1d up", "type d"), log)
        assertTrue(keyboard.armed.isEmpty())
    }

    @Test
    fun `modifiers combine and let go in reverse order`() {
        keyboard.toggle(Key.CONTROL)
        keyboard.toggle(Key.ALT)
        keyboard.tap(Key.DELETE)
        assertEquals(listOf("1d down", "38 down", "153 down", "153 up", "38 up", "1d up"), log)
    }

    @Test
    fun `tapping an armed modifier again presses it alone`() {
        keyboard.toggle(Key.SUPER)
        keyboard.toggle(Key.SUPER)
        assertEquals(listOf("15b down", "15b up"), log)
        assertTrue(keyboard.armed.isEmpty())
    }

    @Test
    fun `corrections become backspaces and new letters`() {
        keyboard.apply(Typed(2, "ê"))
        assertEquals(listOf("0e down", "0e up", "0e down", "0e up", "type ê"), log)
    }

    @Test
    fun `nothing typed keeps a modifier armed`() {
        keyboard.toggle(Key.CONTROL)
        keyboard.apply(Typed(0, ""))
        assertEquals(setOf(Key.CONTROL), keyboard.armed)
        assertTrue(log.isEmpty())
    }

    @Test
    fun `pasting is control and v, whatever was armed`() {
        keyboard.toggle(Key.CONTROL)
        keyboard.paste()
        assertEquals(listOf("1d down", "type v", "1d up"), log)
        assertTrue(keyboard.armed.isEmpty())
    }
}
