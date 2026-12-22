package org.nihey.farview

import kotlin.test.Test
import kotlin.test.assertEquals

class TypingTest {
    @Test
    fun `new letters are typed`() = assertEquals(Typed(0, "b"), typedBetween("a", "ab"))

    @Test
    fun `an accent added to a letter replaces it`() =
        assertEquals(Typed(1, "ê"), typedBetween("voce", "você"))

    @Test
    fun `a corrected word is typed again from the first difference`() =
        assertEquals(Typed(3, "llo "), typedBetween("heklo", "hello "))

    @Test
    fun `deleting sends backspaces`() = assertEquals(Typed(2, ""), typedBetween("abc", "a"))

    @Test
    fun `an emoji is one character to delete`() = assertEquals(Typed(1, ""), typedBetween("a😀", "a"))

    @Test
    fun `emojis that share their first half are not cut in two`() =
        assertEquals(Typed(1, "😁"), typedBetween("😀", "😁"))

    @Test
    fun `nothing changed`() = assertEquals(Typed(0, ""), typedBetween("abc", "abc"))
}
