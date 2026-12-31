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
import androidx.compose.runtime.mutableStateOf
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import org.nihey.farview.LiveSession.State
import org.nihey.farview.RemoteSession.End

private sealed interface OverviewEntry {
    val key: String
    data class Direct(val computer: Computer, val monitor: Int) : OverviewEntry {
        override val key: String get() = "rdp:${computer.id}:$monitor"
        val label: String get() = if (computer.monitors > 1) "${computer.name} (m$monitor)" else computer.name
    }
    data class Relayed(val target: HubTarget) : OverviewEntry {
        override val key: String get() = "hub:${target.id}"
    }
}

/** Live multi-screen grid overseeing every saved computer, monitor, VNC Mac and USB phone. */
@Composable
fun OverviewScreen(
    computers: List<Computer>,
    hubClient: HubClient? = null,
    extraHubTargets: List<HubTarget> = emptyList(),
    statsByName: Map<String, HubStats?> = emptyMap(),
    passwordOf: (Computer) -> String?,
    open: (Computer, Int) -> Unit,
    openHub: (HubTarget) -> Unit = {},
    back: () -> Unit,
) = Surface(Modifier.fillMaxSize()) {
    val entries = remember(computers, extraHubTargets) {
        buildList {
            for (computer in computers) {
                for (monitor in 1..computer.monitors) {
                    add(OverviewEntry.Direct(computer, monitor))
                }
            }
            for (target in extraHubTargets) {
                add(OverviewEntry.Relayed(target))
            }
        }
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
            items(entries, key = { it.key }) { entry ->
                when (entry) {
                    is OverviewEntry.Direct -> OverviewTile(
                        target = entry,
                        password = remember(entry.computer.sealedPassword) { passwordOf(entry.computer) },
                        stats = statsByName[entry.computer.name.lowercase()],
                        open = { open(entry.computer, entry.monitor) },
                    )
                    is OverviewEntry.Relayed -> if (hubClient != null) {
                        HubOverviewTile(
                            client = hubClient,
                            target = entry.target,
                            open = { openHub(entry.target) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun OverviewTile(
    target: OverviewEntry.Direct,
    password: String?,
    stats: HubStats?,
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
            val statsText = stats?.text.orEmpty()
            if (statsText.isNotEmpty()) {
                Text(
                    statsText,
                    Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp),
                    color = statsColor(stats?.severity),
                    style = MaterialTheme.typography.labelSmall,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

@Composable
private fun HubOverviewTile(
    client: HubClient,
    target: HubTarget,
    open: () -> Unit,
) {
    var targetFps by remember(target.id) { mutableDoubleStateOf(target.fps ?: DEFAULT_OVERVIEW_FPS) }
    var liveFps by remember(target.id) { mutableDoubleStateOf(0.0) }
    var bitmap by remember(target.id) { mutableStateOf<Bitmap?>(null) }
    var errorText by remember(target.id) { mutableStateOf<String?>(null) }
    val fpsMeter = remember(target.id) { FpsMeter(windowMs = 4_000L) }

    LaunchedEffect(client, target.id) {
        while (isActive) {
            val started = android.os.SystemClock.elapsedRealtime()
            val result = client.fetchScreen(target.id, monitor = 1, maxW = 540, maxH = 540)
            result.onSuccess { frame ->
                bitmap = frame.bitmap
                errorText = null
                liveFps = fpsMeter.tick(android.os.SystemClock.elapsedRealtime())
            }.onFailure { err ->
                errorText = err.message ?: "Unavailable"
                liveFps = fpsMeter.fps(android.os.SystemClock.elapsedRealtime())
            }
            val elapsed = android.os.SystemClock.elapsedRealtime() - started
            val gap = (1000.0 / targetFps.coerceAtLeast(0.1)).toLong() - elapsed
            delay(if (result.isFailure) 3_000L else gap.coerceAtLeast(150L))
        }
    }

    val isLive = bitmap != null && errorText == null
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
                    target.name,
                    Modifier.weight(1f),
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    style = MaterialTheme.typography.labelLarge,
                )
                TextButton(
                    { targetFps = stepOverviewFps(targetFps, -1) },
                    contentPadding = PaddingValues(horizontal = 4.dp, vertical = 0.dp),
                ) { Text("−") }
                Text(
                    "${formatFps(liveFps)}/${formatTargetFps(targetFps)}",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelSmall,
                )
                TextButton(
                    { targetFps = stepOverviewFps(targetFps, 1) },
                    contentPadding = PaddingValues(horizontal = 4.dp, vertical = 0.dp),
                ) { Text("+") }
            }
            Box(
                Modifier.fillMaxWidth().aspectRatio(16f / 10f).background(Color.Black),
                contentAlignment = Alignment.Center,
            ) {
                val current = bitmap
                if (current != null && errorText == null) {
                    AndroidView(
                        factory = { ctx ->
                            ImageView(ctx).apply { scaleType = ImageView.ScaleType.FIT_CENTER }
                        },
                        modifier = Modifier.fillMaxSize(),
                        update = { view ->
                            view.setImageBitmap(current)
                            view.invalidate()
                        },
                    )
                } else {
                    Text(
                        errorText ?: stringResource(R.string.looking),
                        Modifier.padding(12.dp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
            val statsText = target.stats?.text.orEmpty()
            if (statsText.isNotEmpty()) {
                Text(
                    statsText,
                    Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp),
                    color = statsColor(target.stats?.severity),
                    style = MaterialTheme.typography.labelSmall,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}
