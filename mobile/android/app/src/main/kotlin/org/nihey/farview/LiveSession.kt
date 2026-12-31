package org.nihey.farview

import android.graphics.Bitmap
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.concurrent.CompletableFuture
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import org.nihey.farview.RemoteSession.End

/** A session as the screen shows it, from looking for the computer to the reason it ended. */
class LiveSession(
    private val computer: Computer,
    private val scope: CoroutineScope,
    private val onAccepted: (fingerprint: String) -> Unit,
    private val onCopied: (String) -> Unit,
    private val requireKnownCertificate: Boolean = false,
) : RemoteSession.Listener {
    sealed interface State {
        data object Connecting : State
        data class Question(val trust: Trust, val fingerprint: String) : State
        data object Live : State
        data class Ended(val end: End) : State
    }

    var state: State by mutableStateOf(State.Connecting)
        private set
    var bitmap: Bitmap? by mutableStateOf(null)
        private set
    var frameTick: Int by mutableIntStateOf(0)
        private set
    var liveFps: Double by mutableDoubleStateOf(0.0)
        private set
    @Volatile var targetFps: Double? = computer.fps
    @Volatile var paintCount: Int = 0
        private set
    var repaint: () -> Unit = {}

    val remote = RemoteSession(this)
    private val answer = CompletableFuture<Boolean>()
    private val meterLock = Any()
    private val fpsMeter = FpsMeter()
    private val framePacer = FramePacer()
    private var search: Job? = null

    fun open(password: String) {
        search = scope.launch {
            val host = reachableHost(computer)
            if (host == null) state = State.Ended(End.UNREACHABLE)
            else remote.open(host, computer.port, computer.username, password, computer.keyboard)
        }
    }

    fun refreshFps() {
        liveFps = synchronized(meterLock) { fpsMeter.fps(SystemClock.elapsedRealtime()) }
    }

    fun suppress(suppress: Boolean) {
        remote.suppress(suppress)
    }

    fun answer(trusted: Boolean) {
        answer.complete(trusted)
    }

    fun close() {
        search?.cancel()
        answer.complete(false)
        // Closing waits for the library, which may be waiting for the network.
        CoroutineScope(Dispatchers.IO).launch { remote.close() }
    }

    override fun certificate(fingerprint: String): Boolean {
        val trust = trustIn(computer.certificate, fingerprint)
        if (trust == Trust.KNOWN) return true
        if (requireKnownCertificate) return false
        state = State.Question(trust, fingerprint)
        val trusted = answer.get()
        if (trusted) {
            state = State.Connecting
            scope.launch { onAccepted(fingerprint) }
        }
        return trusted
    }

    override fun picture(bitmap: Bitmap) {
        val now = SystemClock.elapsedRealtime()
        paintCount++
        val measured = synchronized(meterLock) {
            framePacer.shouldDraw(now, null)
            fpsMeter.tick(now)
        }
        this.bitmap = bitmap
        liveFps = measured
        frameTick++
        state = State.Live
    }

    override fun painted() {
        val now = SystemClock.elapsedRealtime()
        paintCount++
        val measured = synchronized(meterLock) {
            if (!framePacer.shouldDraw(now, targetFps)) return
            fpsMeter.tick(now)
        }
        liveFps = measured
        frameTick++
        repaint()
    }

    override fun copied(text: String) {
        scope.launch { onCopied(text) }
    }

    override fun ended(end: End) {
        state = State.Ended(end)
    }
}
