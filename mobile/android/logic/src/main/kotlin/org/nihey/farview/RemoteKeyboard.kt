package org.nihey.farview

/** Keys that type nothing, by PC scan code. */
enum class Key(val scancode: Int) {
    ESCAPE(0x01),
    BACKSPACE(0x0E),
    TAB(0x0F),
    ENTER(0x1C),
    CONTROL(0x1D),
    SHIFT(0x2A),
    ALT(0x38),
    SUPER(0x15B),
    HOME(0x147),
    UP(0x148),
    PAGE_UP(0x149),
    LEFT(0x14B),
    RIGHT(0x14D),
    END(0x14F),
    DOWN(0x150),
    PAGE_DOWN(0x151),
    DELETE(0x153),
    F1(0x3B), F2(0x3C), F3(0x3D), F4(0x3E), F5(0x3F), F6(0x40),
    F7(0x41), F8(0x42), F9(0x43), F10(0x44), F11(0x57), F12(0x58),
}

/** The computer's keyboard. Modifiers wait for the next key, as a phone cannot hold two at once. */
class RemoteKeyboard(private val keys: Keys) {
    interface Keys {
        fun key(scancode: Int, down: Boolean)
        /** Returns how many characters the computer's keyboard does not have. */
        fun type(text: String): Int
    }

    var armed: Set<Key> = emptySet()
        private set

    /** Arms a modifier. A second time presses it alone, as to open the GNOME overview. */
    fun toggle(modifier: Key) {
        if (modifier in armed) {
            armed -= modifier
            press(modifier)
        } else {
            armed += modifier
        }
    }

    fun tap(key: Key) = withModifiers { press(key) }

    fun type(text: String): Int = withModifiers { keys.type(text) }

    fun apply(typed: Typed): Int {
        if (typed.backspaces > 0) withModifiers { repeat(typed.backspaces) { press(Key.BACKSPACE) } }
        return if (typed.text.isEmpty()) 0 else type(typed.text)
    }

    /** Terminals want Shift too: arm it, and this keeps it. */
    fun paste() {
        armed = armed.filterTo(mutableSetOf(Key.CONTROL)) { it == Key.SHIFT }
        type("v")
    }

    private fun press(key: Key) {
        keys.key(key.scancode, true)
        keys.key(key.scancode, false)
    }

    private fun <T> withModifiers(action: () -> T): T {
        val held = armed.toList()
        armed = emptySet()
        held.forEach { keys.key(it.scancode, true) }
        return action().also { held.asReversed().forEach { keys.key(it.scancode, false) } }
    }
}
