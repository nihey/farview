package org.nihey.farview

/** What to send after the phone's keyboard changed its text: backspaces, then new characters. */
data class Typed(val backspaces: Int, val text: String)

/** The phone's keyboard may also rewrite what it typed, for accents and corrections. */
fun typedBetween(before: String, after: String): Typed {
    var same = before.commonPrefixWith(after).length
    if (same > 0 && before[same - 1].isHighSurrogate()) same--
    return Typed(before.codePointCount(same, before.length), after.substring(same))
}
