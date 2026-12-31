package org.nihey.farview

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class PairingTest {
    private val print = List(32) { "ab" }.joinToString(":")
    private val code = """{"farview":1,"name":"Linux laptop","hosts":["192.0.2.7","100.64.0.10"],
        "port":3389,"username":"farview","password":"p\"1","keyboard":"br","monitors":3,"certificate":"$print"}"""

    @Test
    fun `reads a code from the farview command`() = assertEquals(
        Pairing(
            name = "Linux laptop",
            hosts = listOf("192.0.2.7", "100.64.0.10"),
            username = "farview",
            password = "p\"1",
            port = 3389,
            keyboard = "br",
            monitors = 3,
            certificate = print,
        ),
        readPairing(code),
    )

    @Test
    fun `keyboard, port, monitors and certificate can be left out`() {
        val short = """{"farview":1,"name":"A","hosts":["192.0.2.7"],"username":"u","password":"p"}"""
        assertEquals(Pairing("A", listOf("192.0.2.7"), "u", "p", port = 3389, monitors = 1), readPairing(short))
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
        assertNull(readPairing(code.replace("\"monitors\":3", "\"monitors\":0")))
        assertNull(readPairing(code.replace("\"monitors\":3", "\"monitors\":2147483647")))
        assertNull(readPairing(code.replace("3389", "65534")), "the third monitor has no port")
        assertNull(readPairing(code.replace("\"monitors\":3", "\"monitors\":3,\"fps\":0")))
        assertNull(readPairing(code.replace("\"monitors\":3", "\"monitors\":3,\"fps\":99")))
    }

    @Test
    fun `reads optional fps`() {
        val withFps = readPairing(code.replace("\"monitors\":3", "\"monitors\":3,\"fps\":15"))
        assertEquals(15.0, withFps?.fps)
    }

    @Test
    fun `reads a multi-computer pairing bundle`() {
        val bundle = """{"farview":1,"computers":[
            {"name":"Office","hosts":["100.64.0.10"],"port":3389,"username":"u","password":"p","monitors":3,"certificate":"$print"},
            {"name":"Lab","hosts":["100.64.0.11"],"username":"u2","password":"p2","fps":2}
        ]}"""
        val pairings = readPairings(bundle)
        assertEquals(2, pairings?.size)
        assertEquals("Office", pairings?.get(0)?.name)
        assertEquals(3, pairings?.get(0)?.monitors)
        assertEquals("Lab", pairings?.get(1)?.name)
        assertEquals(2.0, pairings?.get(1)?.fps)
        assertEquals(listOf(readPairing(code)!!), readPairings(code))
        assertNull(readPairings("""{"farview":1,"computers":[]}"""))
        assertNull(readPairings("""{"farview":2,"computers":[{"name":"A","hosts":["100.64.0.10"],"username":"u","password":"p"}]}"""))
    }
}
