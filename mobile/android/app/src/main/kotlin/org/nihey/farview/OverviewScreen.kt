package org.nihey.farview

import android.graphics.Bitmap
import android.widget.ImageView
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay
import org.nihey.farview.LiveSession.State
import org.nihey.farview.RemoteSession.End

private data class OverviewTarget(val computer: Computer, val monitor: Int) {
    val key: String get() = "${computer.id}:$monitor"
    val label: String get() = if (computer.monitors > 1) "${computer.name} (m$monitor)" else computer.name
}

/** Live multi-screen grid overseeing every saved computer and monitor at once. */
@Composable
fun OverviewScreen(
    computers: List<Computer>,
    passwordOf: (Computer) -> String?,
    open: (Computer, Int) -> Unit,
    back: () -> Unit,
) = Surface(Modifier.fillMaxSize()) {
    val targets = remember(computers) {
        computers.flatMap { computer -> (1..computer.monitors).map { OverviewTarget(computer, it) } }
    }
    Column(Modifier.safeDrawingPadding().padding(horizontal = 12.dp)) {
        Row(
            Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 8.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text(stringResource(R.string.overview_title), style = MaterialTheme.typography.headlineMedium)
                Text(
                    stringResource(R.string.overview_tap_hint),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            TextButton(back) { Text(stringResource(R.string.back)) }
        }
        LazyVerticalGrid(
            columns = GridCells.Adaptive(minSize = 170.dp),
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(10.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            contentPadding = PaddingValues(bottom = 16.dp),
        ) {
            items(targets, key = { it.key }) { target ->
                OverviewTile(
                    target = target,
                    password = remember(target.computer.sealedPassword) { passwordOf(target.computer) },
                    open = { open(target.computer, target.monitor) },
                )
            }
        }
    }
}

@Composable
private fun OverviewTile(
    target: OverviewTarget,
    password: String?,
    open: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var targetFps by remember(target.key) {
        mutableDoubleStateOf(target.computer.fps ?: DEFAULT_OVERVIEW_FPS)
    }
    val hasTrustedCert = target.computer.certificate != null
    val session = remember(target.key, target.computer.certificate, password) {
        if (!hasTrustedCert || password == null) null
        else LiveSession(
            computer = target.computer.copy(port = target.computer.port + target.monitor - 1),
            scope = scope,
            onAccepted = {},
            onCopied = {},
            requireKnownCertificate = true,
        ).apply { this.targetFps = targetFps }
    }

    DisposableEffect(session) {
        if (session != null && password != null) session.open(password)
        onDispose { session?.close() }
    }
    LaunchedEffect(session) {
        var suppressed = false
        while (session != null) {
            session.refreshFps()
            if (session.state == State.Live) {
                val fps = targetFps
                if (fps < 5.0) {
                    val started = android.os.SystemClock.elapsedRealtime()
                    val before = session.paintCount
                    if (suppressed) {
                        session.suppress(false)
                        var waited = 0L
                        while (session.paintCount == before && waited < 600L && session.state == State.Live) {
                            delay(30L)
                            waited += 30L
                        }
                    }
                    session.suppress(true)
                    suppressed = true
                    session.refreshFps()
                    val elapsed = android.os.SystemClock.elapsedRealtime() - started
                    val gap = (1000.0 / fps.coerceAtLeast(0.1)).toLong() - elapsed
                    delay(gap.coerceAtLeast(150L))
                } else {
                    if (suppressed) {
                        session.suppress(false)
                        suppressed = false
                    }
                    delay(600L)
                }
            } else {
                suppressed = false
                delay(400L)
            }
        }
    }

    val isLive = session?.state == State.Live
    Surface(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).clickable(onClick = open),
        shape = RoundedCornerShape(12.dp),
        color = MaterialTheme.colorScheme.surfaceContainer,
    ) {
        Column {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    Modifier.size(8.dp).clip(CircleShape).background(if (isLive) Lamp else Color(0xFFE8AE44)),
                )
                Spacer(Modifier.width(6.dp))
                Text(
                    target.label,
                    Modifier.weight(1f),
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    style = MaterialTheme.typography.labelLarge,
                )
                TextButton(
                    {
                        targetFps = stepOverviewFps(targetFps, -1)
                        session?.targetFps = targetFps
                    },
                    contentPadding = PaddingValues(horizontal = 4.dp, vertical = 0.dp),
                ) { Text("−") }
                Text(
                    "${formatFps(session?.liveFps ?: 0.0)}/${formatTargetFps(targetFps)}",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelSmall,
                )
                TextButton(
                    {
                        targetFps = stepOverviewFps(targetFps, 1)
                        session?.targetFps = targetFps
                    },
                    contentPadding = PaddingValues(horizontal = 4.dp, vertical = 0.dp),
                ) { Text("+") }
            }
            Box(
                Modifier.fillMaxWidth().aspectRatio(16f / 10f).background(Color.Black),
                contentAlignment = Alignment.Center,
            ) {
                val bitmap: Bitmap? = session?.bitmap
                val tick = session?.frameTick ?: 0
                if (isLive && bitmap != null) {
                    AndroidView(
                        factory = { ctx ->
                            ImageView(ctx).apply { scaleType = ImageView.ScaleType.FIT_CENTER }
                        },
                        modifier = Modifier.fillMaxSize(),
                        update = { view ->
                            // Read tick so Compose refreshes the ImageView on each paced frame.
                            if (tick >= 0) {
                                view.setImageBitmap(bitmap)
                                view.invalidate()
                            }
                        },
                    )
                } else {
                    val statusText = when {
                        password == null -> stringResource(R.string.password_lost)
                        !hasTrustedCert -> stringResource(R.string.verify_certificate)
                        session?.state is State.Ended -> when ((session.state as State.Ended).end) {
                            End.CERTIFICATE_REFUSED -> stringResource(R.string.verify_certificate)
                            End.UNREACHABLE -> stringResource(R.string.not_reachable)
                            End.LOGIN_REFUSED -> stringResource(R.string.ended_login)
                            else -> stringResource(R.string.ended_lost)
                        }
                        else -> stringResource(R.string.looking)
                    }
                    Text(
                        statusText,
                        Modifier.padding(12.dp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        }
    }
}
