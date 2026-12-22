package org.nihey.farview

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class PairingTest {
    private val print = List(32) { "ab" }.joinToString(":")
    private val code = """{"farview":1,"name":"Linux laptop","hosts":["192.0.2.7","100.64.0.10"],
        "port":3389,"username":"farview","password":"p\"1","keyboard":"br","certificate":"$print"}"""

    @Test
    fun `reads a code from the farview command`() = assertEquals(
        Pairing(
            name = "Linux laptop",
            hosts = listOf("192.0.2.7", "100.64.0.10"),
            username = "farview",
            password = "p\"1",
            port = 3389,
            keyboard = "br",
            certificate = print,
        ),
        readPairing(code),
    )

    @Test
    fun `keyboard, port and certificate can be left out`() {
        val short = """{"farview":1,"name":"A","hosts":["192.0.2.7"],"username":"u","password":"p"}"""
        assertEquals(Pairing("A", listOf("192.0.2.7"), "u", "p"), readPairing(short))
    }

    @Test
    fun `other codes are not ours`() {
        for (other in listOf("https://example.com", "{}", "", "[1]", code.replace("\"farview\":1", "\"farview\":2")))
            assertNull(readPairing(other), other)
    }

    @Test
    fun `broken values are refused`() {
        assertNull(readPairing(code.replace("3389", "0")))
        assertNull(readPairing(code.replace("3389", "70000")))
        assertNull(readPairing(code.replace("[\"192.0.2.7\",\"100.64.0.10\"]", "[]")))
        assertNull(readPairing(code.replace("[\"192.0.2.7\",\"100.64.0.10\"]", "[\" \"]")))
        assertNull(readPairing(code.replace(print, "ab:cd")))
    }
}
