package org.nihey.farview

/** The keyboard layouts the library knows, in its order. */
val LAYOUTS: Map<String, String> = linkedMapOf(
    "us" to "English (US)",
    "us-intl" to "English (US, international)",
    "gb" to "English (UK)",
    "br" to "Portuguese (Brazil)",
    "pt" to "Portuguese (Portugal)",
    "es" to "Spanish",
    "latam" to "Spanish (Latin America)",
    "fr" to "French",
    "be" to "Belgian",
    "ch-de" to "Swiss German",
    "ch-fr" to "Swiss French",
    "de" to "German",
    "it" to "Italian",
    "dk" to "Danish",
    "no" to "Norwegian",
    "se" to "Swedish",
    "fi" to "Finnish",
    "pl" to "Polish",
    "cz" to "Czech",
    "tr" to "Turkish",
)

const val DEFAULT_LAYOUT = "us"

fun layoutFor(country: String): String = country.lowercase().takeIf { it in LAYOUTS } ?: DEFAULT_LAYOUT
