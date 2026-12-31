package org.nihey.farview

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private const val LOOK_AGAIN_MS = 10_000L

@Composable
fun LockedScreen(canLock: Boolean, unlock: () -> Unit) = Surface(Modifier.fillMaxSize()) {
    val context = LocalContext.current
    Column(
        Modifier.safeDrawingPadding().padding(32.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Monitor(lit = false, Modifier.size(96.dp, 72.dp))
        Spacer(Modifier.height(24.dp))
        Text(
            stringResource(if (canLock) R.string.locked_text else R.string.no_screen_lock),
            style = MaterialTheme.typography.bodyLarge,
        )
        Spacer(Modifier.height(24.dp))
        if (canLock) Button(unlock) { Text(stringResource(R.string.unlock)) }
        else Button({ context.startActivity(Intent(Settings.ACTION_SECURITY_SETTINGS)) }) {
            Text(stringResource(R.string.open_settings))
        }
    }
}

@Composable
fun ComputersScreen(
    computers: List<Computer>,
    extraHubTargets: List<HubTarget> = emptyList(),
    statsByName: Map<String, HubStats?> = emptyMap(),
    hubName: String? = null,
    visible: Boolean,
    open: (Computer) -> Unit,
    openHub: (HubTarget) -> Unit = {},
    edit: (Computer) -> Unit,
    overview: () -> Unit,
    scan: () -> Unit,
    typeIn: () -> Unit,
) = Surface(Modifier.fillMaxSize()) {
    val answers = remember { mutableStateMapOf<String, Boolean>() }
    if (visible) LaunchedEffect(computers) {
        while (true) {
            for (computer in computers) launch { answers[computer.id] = reachableHost(computer) != null }
            delay(LOOK_AGAIN_MS)
        }
    }
    val hasAny = computers.isNotEmpty() || extraHubTargets.isNotEmpty()
    Column(Modifier.safeDrawingPadding().padding(horizontal = 20.dp)) {
        Row(
            Modifier.fillMaxWidth().padding(top = 28.dp, bottom = 20.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                stringResource(R.string.computers),
                style = MaterialTheme.typography.headlineLarge,
            )
            if (hasAny) {
                OutlinedButton(overview) { Text(stringResource(R.string.overview)) }
            }
        }
        if (!hasAny) {
            Column(Modifier.weight(1f)) {
                Text(stringResource(R.string.no_computers), style = MaterialTheme.typography.titleLarge)
                Spacer(Modifier.height(8.dp))
                Text(
                    stringResource(R.string.no_computers_text),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.bodyLarge,
                )
            }
        } else {
            LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                items(computers, key = { it.id }) { computer ->
                    ComputerRow(
                        computer = computer,
                        answers = answers[computer.id],
                        stats = statsByName[computer.name.lowercase()],
                        open = { open(computer) },
                        edit = { edit(computer) },
                    )
                }
                items(extraHubTargets, key = { "hub:${it.id}" }) { target ->
                    HubTargetRow(
                        target = target,
                        hubName = hubName,
                        open = { openHub(target) },
                    )
                }
            }
        }
        Row(Modifier.padding(vertical = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Button(scan, Modifier.weight(1f)) { Text(stringResource(R.string.scan)) }
            OutlinedButton(typeIn, Modifier.weight(1f)) { Text(stringResource(R.string.type_in)) }
        }
    }
}

@Composable
private fun ComputerRow(
    computer: Computer,
    answers: Boolean?,
    stats: HubStats?,
    open: () -> Unit,
    edit: () -> Unit,
) = Surface(
    Modifier.fillMaxWidth(),
    shape = RoundedCornerShape(16.dp),
    color = MaterialTheme.colorScheme.surfaceContainer,
) {
    Row(
        Modifier.clip(RoundedCornerShape(16.dp)).clickable(onClick = open).padding(start = 16.dp, top = 16.dp, bottom = 16.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Monitor(lit = answers == true, Modifier.size(56.dp, 42.dp))
        Spacer(Modifier.width(16.dp))
        Column(Modifier.weight(1f)) {
            Text(computer.name, style = MaterialTheme.typography.titleMedium)
            Text(
                stringResource(
                    when (answers) {
                        null -> R.string.looking
                        true -> R.string.ready
                        false -> R.string.not_reachable
                    },
                ),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.bodyMedium,
            )
            val statsText = stats?.text.orEmpty()
            if (statsText.isNotEmpty()) {
                Text(
                    statsText,
                    color = statsColor(stats?.severity),
                    style = MaterialTheme.typography.labelSmall,
                )
            }
        }
        TextButton(edit) { Text(stringResource(R.string.edit)) }
    }
}

@Composable
private fun HubTargetRow(
    target: HubTarget,
    hubName: String?,
    open: () -> Unit,
) = Surface(
    Modifier.fillMaxWidth(),
    shape = RoundedCornerShape(16.dp),
    color = MaterialTheme.colorScheme.surfaceContainer,
) {
    Row(
        Modifier.clip(RoundedCornerShape(16.dp)).clickable(onClick = open).padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Monitor(lit = true, Modifier.size(56.dp, 42.dp))
        Spacer(Modifier.width(16.dp))
        Column(Modifier.weight(1f)) {
            Text(target.name, style = MaterialTheme.typography.titleMedium)
            val via = if (hubName.isNullOrBlank()) target.protocol.uppercase() else "${target.protocol.uppercase()} · via $hubName"
            Text(
                via,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.bodyMedium,
            )
            val statsText = target.stats?.text.orEmpty()
            if (statsText.isNotEmpty()) {
                Text(
                    statsText,
                    color = statsColor(target.stats?.severity),
                    style = MaterialTheme.typography.labelSmall,
                )
            }
        }
    }
}

/** A small screen, lit when the computer answers. The text beside it says the same. */
@Composable
private fun Monitor(lit: Boolean, modifier: Modifier) {
    val line = MaterialTheme.colorScheme.outline
    Canvas(modifier) {
        val edge = size.height * 0.055f
        val screen = Size(size.width - edge, size.height * 0.76f)
        val corner = CornerRadius(size.height * 0.1f)
        val start = Offset(edge / 2, edge / 2)
        if (lit) drawRoundRect(Lamp, start, screen, corner)
        drawRoundRect(line, start, screen, corner, style = Stroke(edge))
        val foot = size.height * 0.94f
        drawLine(line, Offset(size.width / 2, screen.height), Offset(size.width / 2, foot), edge * 2)
        drawLine(line, Offset(size.width * 0.3f, foot), Offset(size.width * 0.7f, foot), edge)
    }
}
