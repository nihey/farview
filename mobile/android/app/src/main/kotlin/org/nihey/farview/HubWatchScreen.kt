package org.nihey.farview

import android.graphics.Bitmap
import android.os.SystemClock
import android.widget.ImageView
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

/** Live viewer (and touch/key controller for Android) for any screen relayed by the farview hub. */
@Composable
fun HubWatchScreen(
    client: HubClient,
    target: HubTarget,
    stats: HubStats?,
    close: () -> Unit,
) = Surface(Modifier.fillMaxSize(), color = Color.Black) {
    val scope = rememberCoroutineScope()
    var targetFps by remember(target.id) { mutableDoubleStateOf(target.fps ?: 2.0) }
    var liveFps by remember(target.id) { mutableDoubleStateOf(0.0) }
    var bitmap by remember(target.id) { mutableStateOf<Bitmap?>(null) }
    var origWidth by remember(target.id) { mutableIntStateOf(0) }
    var origHeight by remember(target.id) { mutableIntStateOf(0) }
    var errorText by remember(target.id) { mutableStateOf<String?>(null) }
    var viewSize by remember { mutableStateOf(IntSize.Zero) }
    var showTypeDialog by remember { mutableStateOf(false) }
    var typeText by remember { mutableStateOf("") }
    val fpsMeter = remember(target.id) { FpsMeter(windowMs = 4_000L) }

    LaunchedEffect(client, target.id) {
        while (isActive) {
            val started = SystemClock.elapsedRealtime()
            val maxDim = if (target.protocol == "vnc") 1440 else 1080
            val result = client.fetchScreen(target.id, monitor = 1, maxW = maxDim, maxH = maxDim)
            result.onSuccess { frame ->
                bitmap = frame.bitmap
                origWidth = frame.width
                origHeight = frame.height
                errorText = null
                liveFps = fpsMeter.tick(SystemClock.elapsedRealtime())
            }.onFailure { err ->
                errorText = err.message ?: "Unavailable"
                liveFps = fpsMeter.fps(SystemClock.elapsedRealtime())
            }
            val elapsed = SystemClock.elapsedRealtime() - started
            val gap = (1000.0 / targetFps.coerceAtLeast(0.1)).toLong() - elapsed
            delay(if (result.isFailure) 2_500L else gap.coerceAtLeast(100L))
        }
    }

    fun mapToRemote(offset: Offset): Pair<Int, Int>? {
        if (origWidth <= 0 || origHeight <= 0 || viewSize.width <= 0 || viewSize.height <= 0) return null
        val scale = minOf(viewSize.width.toFloat() / origWidth, viewSize.height.toFloat() / origHeight)
        val shownW = origWidth * scale
        val shownH = origHeight * scale
        val ox = (viewSize.width - shownW) / 2f
        val oy = (viewSize.height - shownH) / 2f
        val rx = (offset.x - ox) / scale
        val ry = (offset.y - oy) / scale
        if (rx < 0f || ry < 0f || rx > origWidth || ry > origHeight) return null
        return rx.roundToInt().coerceIn(0, origWidth - 1) to ry.roundToInt().coerceIn(0, origHeight - 1)
    }

    Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        Row(
            Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainer).padding(horizontal = 8.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            TextButton(close, contentPadding = PaddingValues(horizontal = 8.dp)) {
                Text(stringResource(R.string.back))
            }
            Text(
                "${target.name} · ${target.protocol.uppercase()}",
                Modifier.weight(1f),
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                style = MaterialTheme.typography.titleSmall,
            )
            TextButton(
                { targetFps = stepOverviewFps(targetFps, -1) },
                contentPadding = PaddingValues(horizontal = 6.dp),
            ) { Text("−") }
            Text(
                "${formatFps(liveFps)} / ${formatTargetFps(targetFps)}",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall,
            )
            TextButton(
                { targetFps = stepOverviewFps(targetFps, 1) },
                contentPadding = PaddingValues(horizontal = 6.dp),
            ) { Text("+") }
        }

        var dragStart by remember { mutableStateOf<Offset?>(null) }
        var dragEnd by remember { mutableStateOf<Offset?>(null) }
        val interactionModifier = if (target.controllable) {
            Modifier
                .pointerInput(target.id, origWidth, origHeight, viewSize) {
                    detectTapGestures(
                        onTap = { pos ->
                            mapToRemote(pos)?.let { (x, y) ->
                                scope.launch { client.sendControl(target.id, """{"action":"tap","x":$x,"y":$y}""") }
                            }
                        },
                        onLongPress = { pos ->
                            mapToRemote(pos)?.let { (x, y) ->
                                scope.launch { client.sendControl(target.id, """{"action":"long_press","x":$x,"y":$y}""") }
                            }
                        },
                    )
                }
                .pointerInput(target.id, origWidth, origHeight, viewSize) {
                    detectDragGestures(
                        onDragStart = { pos ->
                            dragStart = pos
                            dragEnd = pos
                        },
                        onDrag = { change, _ ->
                            dragEnd = change.position
                        },
                        onDragEnd = {
                            val s = dragStart?.let(::mapToRemote)
                            val e = dragEnd?.let(::mapToRemote)
                            if (s != null && e != null) {
                                scope.launch {
                                    client.sendControl(
                                        target.id,
                                        """{"action":"swipe","x1":${s.first},"y1":${s.second},"x2":${e.first},"y2":${e.second},"ms":300}""",
                                    )
                                }
                            }
                            dragStart = null
                            dragEnd = null
                        },
                    )
                }
        } else {
            Modifier
        }

        Box(
            Modifier
                .weight(1f)
                .fillMaxWidth()
                .onSizeChanged { viewSize = it }
                .then(interactionModifier),
            contentAlignment = Alignment.Center,
        ) {
            val current = bitmap
            if (current != null) {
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
                    Modifier.padding(24.dp),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    textAlign = TextAlign.Center,
                )
            }
        }

        if (target.controllable) {
            Row(
                Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainer).padding(horizontal = 8.dp),
                horizontalArrangement = Arrangement.SpaceEvenly,
            ) {
                TextButton({ scope.launch { client.sendControl(target.id, """{"action":"key","name":"back"}""") } }) {
                    Text("Back")
                }
                TextButton({ scope.launch { client.sendControl(target.id, """{"action":"key","name":"home"}""") } }) {
                    Text("Home")
                }
                TextButton({ scope.launch { client.sendControl(target.id, """{"action":"key","name":"recents"}""") } }) {
                    Text("Recents")
                }
                TextButton({ showTypeDialog = true }) {
                    Text(stringResource(R.string.keyboard))
                }
            }
        }

        val currentStats = stats?.text.orEmpty()
        if (currentStats.isNotEmpty()) {
            Text(
                currentStats,
                Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(horizontal = 12.dp, vertical = 6.dp),
                color = statsColor(stats?.severity),
                style = MaterialTheme.typography.labelSmall,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }

    if (showTypeDialog) {
        AlertDialog(
            onDismissRequest = { showTypeDialog = false },
            title = { Text(stringResource(R.string.keyboard)) },
            text = {
                OutlinedTextField(
                    value = typeText,
                    onValueChange = { typeText = it },
                    singleLine = true,
                )
            },
            confirmButton = {
                TextButton({
                    val sending = typeText
                    typeText = ""
                    showTypeDialog = false
                    if (sending.isNotEmpty()) {
                        val escaped = sending.replace("\\", "\\\\").replace("\"", "\\\"")
                        scope.launch {
                            client.sendControl(target.id, """{"action":"type","text":"$escaped"}""")
                        }
                    }
                }) { Text("Send") }
            },
            dismissButton = {
                TextButton({ showTypeDialog = false }) { Text(stringResource(R.string.cancel)) }
            },
        )
    }
}

@Composable
internal fun statsColor(severity: String?): Color = when (severity) {
    "hot" -> Color(0xFFE05252)
    "warm" -> Color(0xFFE8AE44)
    else -> MaterialTheme.colorScheme.onSurfaceVariant
}
