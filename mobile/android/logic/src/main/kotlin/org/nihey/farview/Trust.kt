package org.nihey.farview

enum class Trust { NEW, KNOWN, CHANGED }

/** Compares a computer's certificate with the one accepted before. */
fun trustIn(accepted: String?, offered: String): Trust = when {
    accepted == null -> Trust.NEW
    accepted.equals(offered, ignoreCase = true) -> Trust.KNOWN
    else -> Trust.CHANGED
}
