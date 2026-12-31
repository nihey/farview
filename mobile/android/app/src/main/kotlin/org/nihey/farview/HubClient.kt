package org.nihey.farview

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import java.io.IOException
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

@Serializable
data class HubStats(
    val text: String = "",
    val severity: String = "ok",
)

@Serializable
data class HubTarget(
    val id: String,
    val name: String,
    val protocol: String,
    val monitors: Int = 1,
    val controllable: Boolean = false,
    val fps: Double? = null,
    val stats: HubStats? = null,
)

@Serializable
private data class HubTargetsResponse(
    val targets: List<HubTarget> = emptyList(),
)

data class HubFrame(
    val bitmap: Bitmap,
    val width: Int,
    val height: Int,
    val controllable: Boolean,
)

private val hubJson = Json { ignoreUnknownKeys = true }

/** Authenticated HTTPS client pinned to the hub's TLS SHA-256 certificate fingerprint. */
class HubClient(
    val hub: HubConfig,
    private val token: String,
) {
    private val socketFactory: SSLSocketFactory = pinnedSocketFactory(hub.certificate)
    private val verifier = HostnameVerifier { _, _ -> true }
    @Volatile private var activeHost: String? = null

    private suspend fun host(): String? {
        activeHost?.let { return it }
        return reachableHubHost(hub)?.also { activeHost = it }
    }

    private fun openConnection(host: String, path: String, method: String = "GET"): HttpsURLConnection {
        val url = URL("https://$host:${hub.port}$path")
        return (url.openConnection() as HttpsURLConnection).apply {
            sslSocketFactory = socketFactory
            hostnameVerifier = verifier
            requestMethod = method
            connectTimeout = 5_000
            readTimeout = 15_000
            setRequestProperty("Authorization", "Bearer $token")
            useCaches = false
        }
    }

    suspend fun fetchTargets(): List<HubTarget>? = withContext(Dispatchers.IO) {
        val h = host() ?: return@withContext null
        try {
            val conn = openConnection(h, "/api/targets")
            try {
                if (conn.responseCode != 200) return@withContext null
                val body = conn.inputStream.bufferedReader().use { it.readText() }
                hubJson.decodeFromString<HubTargetsResponse>(body).targets
            } finally {
                conn.disconnect()
            }
        } catch (_: Exception) {
            activeHost = null
            null
        }
    }

    suspend fun fetchScreen(
        id: String,
        monitor: Int = 1,
        maxW: Int = 720,
        maxH: Int = 720,
    ): Result<HubFrame> = withContext(Dispatchers.IO) {
        val h = host() ?: return@withContext Result.failure(IOException("Hub is not reachable"))
        val safeId = URLEncoder.encode(id, "UTF-8")
        try {
            val conn = openConnection(h, "/api/screen/$safeId?monitor=$monitor&max_w=$maxW&max_h=$maxH")
            try {
                if (conn.responseCode != 200) {
                    val err = conn.errorStream?.bufferedReader()?.use { it.readText() }.orEmpty()
                    val msg = extractError(err).ifBlank { "HTTP ${conn.responseCode}" }
                    return@withContext Result.failure(IOException(msg))
                }
                val bytes = conn.inputStream.use { it.readBytes() }
                val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                    ?: return@withContext Result.failure(IOException("Could not decode image"))
                val ow = conn.getHeaderField("X-Farview-Width")?.toIntOrNull() ?: bmp.width
                val oh = conn.getHeaderField("X-Farview-Height")?.toIntOrNull() ?: bmp.height
                val ctrl = conn.getHeaderField("X-Farview-Control") == "1"
                Result.success(HubFrame(bmp, ow, oh, ctrl))
            } finally {
                conn.disconnect()
            }
        } catch (error: Exception) {
            activeHost = null
            Result.failure(error)
        }
    }

    suspend fun sendControl(id: String, jsonBody: String): Boolean = withContext(Dispatchers.IO) {
        val h = host() ?: return@withContext false
        val safeId = URLEncoder.encode(id, "UTF-8")
        try {
            val conn = openConnection(h, "/api/control/$safeId", method = "POST").apply {
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
            }
            try {
                conn.outputStream.use { it.write(jsonBody.toByteArray(Charsets.UTF_8)) }
                conn.responseCode == 200
            } finally {
                conn.disconnect()
            }
        } catch (_: Exception) {
            activeHost = null
            false
        }
    }

    private fun extractError(body: String): String {
        val marker = "\"error\""
        val idx = body.indexOf(marker)
        if (idx < 0) return ""
        val start = body.indexOf('"', idx + marker.length + 1)
        if (start < 0) return ""
        val end = body.indexOf('"', start + 1)
        return if (end > start) body.substring(start + 1, end) else ""
    }
}

private fun pinnedSocketFactory(expectedFingerprint: String): SSLSocketFactory {
    val expected = expectedFingerprint.lowercase()
    val manager = object : X509TrustManager {
        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) = Unit
        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            val leaf = chain?.firstOrNull() ?: throw CertificateException("Missing certificate")
            val digest = MessageDigest.getInstance("SHA-256").digest(leaf.encoded)
            val actual = digest.joinToString(":") { "%02x".format(it) }
            if (!MessageDigest.isEqual(actual.toByteArray(), expected.toByteArray())) {
                throw CertificateException("Hub certificate mismatch")
            }
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
    }
    return SSLContext.getInstance("TLS").apply {
        init(null, arrayOf(manager), null)
    }.socketFactory
}
