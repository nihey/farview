package org.nihey.farview

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

const val RDP_PORT = 3389
const val HUB_PORT = 3399

/** A computer as "farview --pair" describes it in a QR code. */
@Serializable
data class Pairing(
    val name: String,
    /** The same computer on different networks, such as at home and over Tailscale. */
    val hosts: List<String>,
    val username: String,
    val password: String,
    val port: Int = RDP_PORT,
    val keyboard: String? = null,
    /** Each has its own port, counting up from the main monitor's. */
    val monitors: Int = 1,
    /** The SHA-256 fingerprint of its certificate, so the first connection is safe too. */
    val certificate: String? = null,
    /** Optional target frames per second (0 < fps <= 60). */
    val fps: Double? = null,
    @SerialName("farview") private val version: Int = PAIRING_VERSION,
) {
    init {
        require(version == PAIRING_VERSION)
        require(hosts.isNotEmpty() && hosts.none { it.isBlank() })
        require(port in 1..65535 && monitors in 1..65536 - port)
        require(certificate == null || FINGERPRINT.matches(certificate))
        require(fps == null || isValidFps(fps))
    }
}

/** An authenticated farview hub exposing VNC, USB phones and live stats over TLS. */
@Serializable
data class HubPairing(
    val name: String,
    val hosts: List<String>,
    val port: Int = HUB_PORT,
    val token: String,
    val certificate: String,
) {
    init {
        require(hosts.isNotEmpty() && hosts.none { it.isBlank() })
        require(port in 1..65535)
        require(token.isNotBlank())
        require(FINGERPRINT.matches(certificate))
    }
}

/** Everything extracted from scanning one QR code. */
data class PairingPayload(
    val computers: List<Pairing>,
    val hub: HubPairing? = null,
)

private const val PAIRING_VERSION = 1
private val FINGERPRINT = Regex("([0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2}")
private val format = Json { ignoreUnknownKeys = true }

@Serializable
private data class PairingBundle(
    val computers: List<Pairing> = emptyList(),
    val hub: HubPairing? = null,
    @SerialName("farview") val version: Int,
) {
    init {
        require(version == PAIRING_VERSION)
        require(computers.isNotEmpty() || hub != null)
    }
}

/** Null when the text is not a single-computer farview code. */
fun readPairing(text: String): Pairing? {
    if ("\"farview\"" !in text) return null
    return try {
        format.decodeFromString<Pairing>(text)
    } catch (_: IllegalArgumentException) {
        null
    }
}

/** Reads a single-computer code or an all-computers + optional hub bundle from "farview --pair". */
fun readPairingPayload(text: String): PairingPayload? {
    if ("\"farview\"" !in text) return null
    if ("\"computers\"" in text || "\"hub\"" in text) {
        val bundle = try {
            format.decodeFromString<PairingBundle>(text)
        } catch (_: IllegalArgumentException) {
            null
        }
        if (bundle != null) return PairingPayload(bundle.computers, bundle.hub)
    }
    return readPairing(text)?.let { PairingPayload(listOf(it)) }
}

/** Reads either a single-computer code or an all-computers bundle from "farview --pair". */
fun readPairings(text: String): List<Pairing>? =
    readPairingPayload(text)?.computers?.takeIf { it.isNotEmpty() }
