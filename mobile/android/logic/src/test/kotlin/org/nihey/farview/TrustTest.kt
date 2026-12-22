package org.nihey.farview

import kotlin.test.Test
import kotlin.test.assertEquals

class TrustTest {
    @Test
    fun `a computer seen for the first time is new`() = assertEquals(Trust.NEW, trustIn(null, "ab"))

    @Test
    fun `the same certificate is trusted, however it is written`() =
        assertEquals(Trust.KNOWN, trustIn("AB:CD", "ab:cd"))

    @Test
    fun `another certificate is a change`() = assertEquals(Trust.CHANGED, trustIn("ab:cd", "ab:ce"))
}
