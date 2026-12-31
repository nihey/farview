package org.nihey.farview

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import kotlinx.coroutines.delay
import org.nihey.farview.LiveSession.State
import org.nihey.farview.RemoteSession.End

@Composable
fun WatchScreen(
    computer: Computer,
    password: String?,
    accepted: (fingerprint: String) -> Unit,
    edit: () -> Unit,
    close: () -> Unit,
    initialMonitor: Int = 1,
) = Surface(Modifier.fillMaxSize()) {
    if (password == null) {
        EndedText(stringResource(R.string.password_lost), null, edit, close)
        return@Surface
    }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var attempt by remember { mutableIntStateOf(0) }
    var monitor by remember { mutableIntStateOf(initialMonitor.coerceIn(1, computer.monitors)) }
    val direct = remember { mutableStateOf(false) }
    val targetFps = remember(computer.id) { mutableStateOf(computer.fps) }
    val session = remember(attempt, monitor) {
        LiveSession(
            computer = computer.copy(port = computer.port + monitor - 1),
            scope = scope,
            onAccepted = accepted,
            onCopied = { context.clipboard().setPrimaryClip(ClipData.newPlainText(computer.name, it)) },
        ).apply { this.targetFps = targetFps.value }
    }
    DisposableEffect(session) {
        session.open(password)
        onDispose(session::close)
    }

    // Also while connecting, so that the bars do not flash when the monitor changes.
    if (session.state == State.Connecting || session.state == State.Live) FullScreen()
    when (val state = session.state) {
        State.Connecting -> Waiting(stringResource(R.string.connecting, computer.name), close)
        is State.Question -> {
            Waiting(stringResource(R.string.connecting, computer.name), close)
            CertificateQuestion(state) { trusted ->
                session.answer(trusted)
                if (!trusted) close()
            }
        }
        State.Live -> LiveScreen(
            session, direct, targetFps,
            nextMonitor = if (computer.monitors > 1) monitor % computer.monitors + 1 else null,
            show = { monitor = it },
            close = close,
        )
        is State.Ended -> EndedText(
            when (state.end) {
                End.CLOSED -> stringResource(R.string.ended_closed)
                End.UNREACHABLE -> stringResource(R.string.ended_unreachable, computer.name)
                End.LOGIN_REFUSED -> stringResource(R.string.ended_login)
                End.LOST -> stringResource(R.string.ended_lost)
                End.CERTIFICATE_REFUSED, End.FAILED -> stringResource(R.string.ended_failed)
            },
            tryAgain = { attempt++ },
            edit = if (state.end == End.LOGIN_REFUSED) edit else null,
            close = close,
        )
    }
    if (session.state != State.Live) BackHandler(onBack = close)
}

@Composable
private fun LiveScreen(
    session: LiveSession,
    directState: MutableState<Boolean>,
    targetFpsState: MutableState<Double?>,
    nextMonitor: Int?,
    show: (monitor: Int) -> Unit,
    close: () -> Unit,
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val keyboard = remember(session) { RemoteKeyboard(session.remote) }
    var armed by remember { mutableStateOf(keyboard.armed) }
    var direct by directState
    var targetFps by targetFpsState
    var tuningFps by remember { mutableStateOf(false) }
    var closing by remember { mutableStateOf(false) }
    val say = { text: String -> Toast.makeText(context, text, Toast.LENGTH_LONG).show() }
    val type = { missing: Int ->
        armed = keyboard.armed
        if (missing > 0) say(resources.getQuantityString(R.plurals.missing_characters, missing, missing))
    }
    val screen = remember(session) { ScreenView(context, session.remote).apply { keepScreenOn = true } }
    val field = remember(session) {
        TypingField(context, { type(keyboard.apply(it)) }, { keyboard.tap(it); armed = keyboard.armed })
    }
    val typing = WindowInsets.ime.getBottom(LocalDensity.current) > 0

    LaunchedEffect(session) {
        while (true) {
            session.refreshFps()
            delay(500L)
        }
    }
    BackHandler { closing = true }
    DisposableEffect(session) {
        session.repaint = screen::postInvalidateOnAnimation
        onDispose { session.repaint = {} }
    }

    Column(Modifier.safeDrawingPadding()) {
        Box(Modifier.weight(1f).fillMaxWidth().clipToBounds().background(Color.Black)) {
            AndroidView({ field }, Modifier.size(1.dp))
            AndroidView({ screen }, Modifier.fillMaxSize()) { view ->
                view.direct = direct
                session.bitmap?.let(view::show)
                view.invalidate()
            }
        }
        if (typing) KeyRow(armed, { keyboard.toggle(it); armed = keyboard.armed }, { keyboard.tap(it); armed = keyboard.armed })
        if (tuningFps) FpsRow(
            liveFps = session.liveFps,
            targetFps = targetFps,
            change = { next ->
                targetFps = next
                session.targetFps = next
            },
        )
        // In two rows where one is too narrow, as with large text.
        FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
            BarButton({ if (typing) field.closeKeyboard() else field.openKeyboard() }, stringResource(R.string.keyboard))
            // These two are named after what a tap changes to.
            BarButton({ direct = !direct }, stringResource(if (direct) R.string.trackpad else R.string.touch))
            if (nextMonitor != null) BarButton({ show(nextMonitor) }, stringResource(R.string.monitor, nextMonitor))
            val fpsLabel = if (targetFps == null) formatFps(session.liveFps) else "${formatFps(session.liveFps)} / ${formatTargetFps(targetFps)}"
            BarButton({ tuningFps = !tuningFps }, fpsLabel)
            BarButton({
                val text = context.clipboardText()
                if (text.isNullOrEmpty()) say(resources.getString(R.string.nothing_to_paste)) else {
                    session.remote.copy(text)
                    keyboard.paste()
                }
            }, stringResource(R.string.paste))
            BarButton({ closing = true }, stringResource(R.string.close))
        }
    }

    if (closing) AlertDialog(
        onDismissRequest = { closing = false },
        title = { Text(stringResource(R.string.close_title)) },
        text = { Text(stringResource(R.string.close_text)) },
        confirmButton = { TextButton(close) { Text(stringResource(R.string.close)) } },
        dismissButton = { TextButton({ closing = false }) { Text(stringResource(R.string.stay)) } },
    )
}

@Composable
private fun FpsRow(liveFps: Double, targetFps: Double?, change: (Double?) -> Unit) = Row(
    Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 2.dp),
    horizontalArrangement = Arrangement.SpaceBetween,
    verticalAlignment = Alignment.CenterVertically,
) {
    Text(
        formatFps(liveFps),
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        style = MaterialTheme.typography.bodyMedium,
    )
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        BarButton({ change(stepWatchFps(targetFps, -1)) }, "−")
        Text(
            stringResource(R.string.fps_target_label, formatTargetFps(targetFps)),
            style = MaterialTheme.typography.bodyMedium,
        )
        BarButton({ change(stepWatchFps(targetFps, 1)) }, "+")
    }
}

@Composable
private fun BarButton(action: () -> Unit, label: String) =
    TextButton(action, contentPadding = PaddingValues(horizontal = 8.dp)) { Text(label) }

private val MODIFIERS = listOf(Key.CONTROL to "Ctrl", Key.ALT to "Alt", Key.SHIFT to "Shift", Key.SUPER to "Super")
private val FIRST_KEYS = listOf(Key.ESCAPE to "Esc", Key.TAB to "Tab")
private val MORE_KEYS = listOf(
    Key.LEFT to "←", Key.UP to "↑", Key.DOWN to "↓", Key.RIGHT to "→",
    Key.HOME to "Home", Key.END to "End", Key.PAGE_UP to "PgUp", Key.PAGE_DOWN to "PgDn", Key.DELETE to "Del",
) + (Key.F1.ordinal..Key.F12.ordinal).map { Key.entries[it] to Key.entries[it].name }

/** The keys a phone's keyboard lacks. */
@Composable
private fun KeyRow(armed: Set<Key>, toggle: (Key) -> Unit, tap: (Key) -> Unit) = Row(
    Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 8.dp),
    horizontalArrangement = Arrangement.spacedBy(4.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    for ((key, label) in FIRST_KEYS) TextButton({ tap(key) }) { Text(label) }
    for ((key, label) in MODIFIERS) FilterChip(key in armed, { toggle(key) }, { Text(label) })
    for ((key, label) in MORE_KEYS) TextButton({ tap(key) }) { Text(label) }
}

/** Hides the phone's bars, which would cover part of the computer's screen. */
@Composable
private fun FullScreen() {
    val view = LocalView.current
    DisposableEffect(view) {
        val controller = WindowCompat.getInsetsController((view.context as Activity).window, view)
        controller.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        controller.hide(WindowInsetsCompat.Type.systemBars())
        onDispose { controller.show(WindowInsetsCompat.Type.systemBars()) }
    }
}

@Composable
private fun Waiting(text: String, close: () -> Unit) = Centred {
    CircularProgressIndicator()
    Spacer(Modifier.height(24.dp))
    Text(text, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodyLarge)
    Spacer(Modifier.height(16.dp))
    TextButton(close) { Text(stringResource(R.string.cancel)) }
}

@Composable
private fun EndedText(text: String, tryAgain: (() -> Unit)?, edit: (() -> Unit)?, close: () -> Unit) = Centred {
    Text(text, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodyLarge)
    Spacer(Modifier.height(24.dp))
    if (tryAgain != null) Button(tryAgain) { Text(stringResource(R.string.try_again)) }
    if (edit != null) TextButton(edit) { Text(stringResource(R.string.edit_computer)) }
    TextButton(close) { Text(stringResource(R.string.back)) }
}

@Composable
private fun Centred(content: @Composable () -> Unit) = Column(
    Modifier.fillMaxSize().safeDrawingPadding().padding(32.dp),
    verticalArrangement = Arrangement.Center,
    horizontalAlignment = Alignment.CenterHorizontally,
) { content() }

@Composable
private fun CertificateQuestion(question: State.Question, answer: (Boolean) -> Unit) {
    val changed = question.trust == Trust.CHANGED
    AlertDialog(
        onDismissRequest = { answer(false) },
        title = { Text(stringResource(if (changed) R.string.changed_certificate else R.string.new_certificate)) },
        text = {
            Column {
                Text(stringResource(if (changed) R.string.changed_certificate_text else R.string.new_certificate_text))
                Spacer(Modifier.height(16.dp))
                Text(
                    question.fingerprint.split(':').chunked(8).joinToString("\n") { it.joinToString(" ") },
                    fontFamily = FontFamily.Monospace,
                )
            }
        },
        confirmButton = {
            TextButton({ answer(true) }) { Text(stringResource(if (changed) R.string.trust_anyway else R.string.trust)) }
        },
        dismissButton = { TextButton({ answer(false) }) { Text(stringResource(R.string.cancel)) } },
    )
}

private fun Context.clipboard() = getSystemService(ClipboardManager::class.java)

private fun Context.clipboardText(): String? =
    clipboard().primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)?.toString()
