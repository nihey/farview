package org.nihey.farview

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import android.util.Base64
import java.io.File
import java.io.FileNotFoundException
import java.net.InetSocketAddress
import java.net.Socket
import java.security.GeneralSecurityException
import java.security.KeyStore
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.launch
import kotlinx.coroutines.runInterruptible
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

@Serializable
data class Computer(
    val name: String,
    /** The same computer on different networks. The first to answer is used. */
    val hosts: List<String>,
    val username: String,
    val port: Int = RDP_PORT,
    val keyboard: String = DEFAULT_LAYOUT,
    /** Each has its own port, counting up from the main monitor's. */
    val monitors: Int = 1,
    /** The certificate the person accepted, if any yet. */
    val certificate: String? = null,
    /** Optional target frames per second (null means Auto / uncapped). */
    val fps: Double? = null,
    val id: String = UUID.randomUUID().toString(),
    /** Encrypted with a key that never leaves the phone's Keystore. */
    val sealedPassword: String = "",
)

@Serializable
data class HubConfig(
    val name: String,
    val hosts: List<String>,
    val port: Int = HUB_PORT,
    val certificate: String,
    /** Encrypted with a key that never leaves the phone's Keystore. */
    val sealedToken: String = "",
)

private val computerJson = Json { ignoreUnknownKeys = true }

/** The person's computers and optional hub, in files only this app can read. */
class Computers(context: Context) {
    private val file = AtomicFile(File(context.filesDir, "computers.json"))
    private val hubFile = AtomicFile(File(context.filesDir, "hub.json"))
    private val vault = Vault()

    fun load(): List<Computer> = try {
        computerJson.decodeFromString(file.readFully().decodeToString())
    } catch (_: FileNotFoundException) {
        emptyList()
    }

    /** Adds or replaces. A null password keeps the one it has. */
    fun save(computer: Computer, password: String? = null): List<Computer> {
        val sealed = password?.let { computer.copy(sealedPassword = vault.seal(it, computer.id)) } ?: computer
        val all = load()
        return write(if (all.any { it.id == sealed.id }) all.map { if (it.id == sealed.id) sealed else it } else all + sealed)
    }

    fun remove(computer: Computer): List<Computer> = write(load().filter { it.id != computer.id })

    /** Null when the phone lost the key, as after moving to a new phone. */
    fun passwordOf(computer: Computer): String? = vault.open(computer.sealedPassword, computer.id)

    fun loadHub(): HubConfig? = try {
        computerJson.decodeFromString(hubFile.readFully().decodeToString())
    } catch (_: FileNotFoundException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    }

    fun saveHub(pairing: HubPairing): HubConfig {
        val saved = HubConfig(
            name = pairing.name,
            hosts = pairing.hosts,
            port = pairing.port,
            certificate = pairing.certificate,
            sealedToken = vault.seal(pairing.token, HUB_OWNER),
        )
        val stream = hubFile.startWrite()
        try {
            stream.write(Json.encodeToString(saved).encodeToByteArray())
            hubFile.finishWrite(stream)
        } catch (failure: java.io.IOException) {
            hubFile.failWrite(stream)
            throw failure
        }
        return saved
    }

    fun tokenOf(hub: HubConfig): String? = vault.open(hub.sealedToken, HUB_OWNER)

    private companion object {
        const val HUB_OWNER = "farview-hub"
    }

    private fun write(computers: List<Computer>): List<Computer> {
        val stream = file.startWrite()
        try {
            stream.write(Json.encodeToString(computers).encodeToByteArray())
            file.finishWrite(stream)
        } catch (failure: java.io.IOException) {
            file.failWrite(stream)
            throw failure
        }
        return computers
    }
}

/** Encrypts passwords with AES-GCM, each bound to its computer. */
private class Vault {
    fun seal(text: String, owner: String): String {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        cipher.updateAAD(owner.encodeToByteArray())
        return Base64.encodeToString(cipher.iv + cipher.doFinal(text.encodeToByteArray()), Base64.NO_WRAP)
    }

    fun open(sealed: String, owner: String): String? = try {
        val bytes = Base64.decode(sealed, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(TAG_BITS, bytes, 0, IV_BYTES))
        cipher.updateAAD(owner.encodeToByteArray())
        cipher.doFinal(bytes, IV_BYTES, bytes.size - IV_BYTES).decodeToString()
    } catch (_: GeneralSecurityException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance(STORE).apply { load(null) }
        (store.getKey(ALIAS, null) as SecretKey?)?.let { return it }
        val purposes = KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE)
        generator.init(
            KeyGenParameterSpec.Builder(ALIAS, purposes)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    private companion object {
        const val STORE = "AndroidKeyStore"
        const val ALIAS = "passwords"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val IV_BYTES = 12
        const val TAG_BITS = 128
    }
}

private const val PROBE_TIMEOUT_MS = 4000

/** The first of the computer's addresses that answers, or null when none does. */
suspend fun reachableHost(computer: Computer): String? = channelFlow {
    for (host in computer.hosts) launch {
        if (answers(host, computer.port)) send(host)
    }
}.firstOrNull()

/** The first of the hub's addresses that answers, or null when none does. */
suspend fun reachableHubHost(hub: HubConfig): String? = channelFlow {
    for (host in hub.hosts) launch {
        if (answers(host, hub.port)) send(host)
    }
}.firstOrNull()

private suspend fun answers(host: String, port: Int): Boolean = runInterruptible(Dispatchers.IO) {
    try {
        Socket().use { it.connect(InetSocketAddress(host, port), PROBE_TIMEOUT_MS) }
        true
    } catch (_: java.io.IOException) {
        false
    }
}
