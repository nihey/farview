package org.nihey.farview

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.view.CameraController
import androidx.camera.view.LifecycleCameraController
import androidx.camera.view.PreviewView
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.util.Locale
import java.util.concurrent.Executors

@Composable
fun EditScreen(
    computer: Computer?,
    save: (Computer, String?) -> Unit,
    remove: (Computer) -> Unit,
    back: () -> Unit,
) = Surface(Modifier.fillMaxSize()) {
    var name by remember { mutableStateOf(computer?.name.orEmpty()) }
    var hosts by remember { mutableStateOf(computer?.hosts.orEmpty().joinToString(" ")) }
    var port by remember { mutableStateOf((computer?.port ?: RDP_PORT).toString()) }
    var username by remember { mutableStateOf(computer?.username.orEmpty()) }
    var password by remember { mutableStateOf("") }
    var layout by remember { mutableStateOf(computer?.keyboard ?: layoutFor(Locale.getDefault().country)) }
    var fpsText by remember { mutableStateOf(computer?.fps?.let(::formatTargetFps).orEmpty()) }
    var removing by remember { mutableStateOf(false) }

    val hostList = hosts.split(' ', ',', ';', '\n').filter { it.isNotBlank() }
    val portNumber = port.toIntOrNull()?.takeIf { it in 1..65535 }
    val parsedFps = parseFpsInput(fpsText)
    val complete = hostList.isNotEmpty() && portNumber != null && username.isNotBlank() &&
        parsedFps.isSuccess && (password.isNotEmpty() || computer != null)
    val exact = KeyboardOptions(capitalization = KeyboardCapitalization.None, autoCorrectEnabled = false, keyboardType = KeyboardType.Uri)

    Column(
        Modifier.safeDrawingPadding().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(
            stringResource(if (computer == null) R.string.new_computer else R.string.edit_computer),
            Modifier.padding(top = 28.dp, bottom = 8.dp),
            style = MaterialTheme.typography.headlineLarge,
        )
        val wide = Modifier.fillMaxWidth()
        OutlinedTextField(name, { name = it }, wide, label = { Text(stringResource(R.string.name)) }, singleLine = true)
        OutlinedTextField(
            hosts, { hosts = it }, wide,
            label = { Text(stringResource(R.string.addresses)) },
            supportingText = { Text(stringResource(R.string.addresses_help)) },
            keyboardOptions = exact,
        )
        OutlinedTextField(
            port, { port = it }, wide,
            label = { Text(stringResource(R.string.port)) },
            isError = portNumber == null,
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        )
        OutlinedTextField(
            username, { username = it }, wide,
            label = { Text(stringResource(R.string.username)) },
            singleLine = true,
            keyboardOptions = exact,
        )
        OutlinedTextField(
            password, { password = it }, wide,
            label = { Text(stringResource(R.string.password)) },
            supportingText = if (computer == null) null else ({ Text(stringResource(R.string.password_kept)) }),
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        )
        LayoutChoice(layout) { layout = it }
        OutlinedTextField(
            fpsText, { fpsText = it }, wide,
            label = { Text(stringResource(R.string.target_fps)) },
            supportingText = { Text(stringResource(R.string.target_fps_help)) },
            isError = parsedFps.isFailure,
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
        )
        Row(Modifier.padding(vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Button(
                {
                    val base = computer ?: Computer(name = "", hosts = emptyList(), username = "")
                    val edited = base.copy(
                        name = name.trim().ifEmpty { hostList.first() },
                        hosts = hostList,
                        port = portNumber ?: RDP_PORT,
                        username = username.trim(),
                        keyboard = layout,
                        fps = parsedFps.getOrNull(),
                    )
                    save(edited, password.ifEmpty { null })
                },
                enabled = complete,
            ) { Text(stringResource(R.string.save)) }
            TextButton(back) { Text(stringResource(R.string.cancel)) }
            Spacer(Modifier.weight(1f))
            if (computer != null) TextButton({ removing = true }) {
                Text(stringResource(R.string.remove), color = MaterialTheme.colorScheme.error)
            }
        }
    }

    if (removing && computer != null) AlertDialog(
        onDismissRequest = { removing = false },
        title = { Text(stringResource(R.string.remove_title, computer.name)) },
        text = { Text(stringResource(R.string.remove_text)) },
        confirmButton = {
            TextButton({ remove(computer) }) {
                Text(stringResource(R.string.remove), color = MaterialTheme.colorScheme.error)
            }
        },
        dismissButton = { TextButton({ removing = false }) { Text(stringResource(R.string.cancel)) } },
    )
}

@Composable
private fun LayoutChoice(chosen: String, choose: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Column {
        Text(
            stringResource(R.string.keyboard_layout),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            style = MaterialTheme.typography.bodySmall,
        )
        Box {
            OutlinedButton({ open = true }) { Text(LAYOUTS[chosen] ?: chosen) }
            DropdownMenu(open, { open = false }) {
                for ((code, label) in LAYOUTS) DropdownMenuItem({ Text(label) }, {
                    choose(code)
                    open = false
                })
            }
        }
    }
}

@Composable
fun ScanScreen(visible: Boolean, found: (PairingPayload) -> Unit, typeIn: () -> Unit, back: () -> Unit) = Surface(Modifier.fillMaxSize()) {
    val context = LocalContext.current
    var allowed by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
    }
    var other by remember { mutableStateOf(false) }
    val ask = rememberLauncherForActivityResult(RequestPermission()) { allowed = it }
    LaunchedEffect(Unit) { if (!allowed) ask.launch(Manifest.permission.CAMERA) }

    Column(Modifier.safeDrawingPadding().padding(horizontal = 20.dp)) {
        Text(
            stringResource(R.string.scan_title),
            Modifier.padding(top = 28.dp, bottom = 8.dp),
            style = MaterialTheme.typography.headlineLarge,
        )
        Text(
            stringResource(if (!allowed) R.string.camera_needed else if (other) R.string.scan_other else R.string.scan_text),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            style = MaterialTheme.typography.bodyLarge,
        )
        Spacer(Modifier.height(20.dp))
        Box(Modifier.weight(1f).fillMaxWidth().clip(RoundedCornerShape(16.dp))) {
            if (allowed && visible) CodeCamera { text ->
                val payload = readPairingPayload(text)
                if (payload == null) other = true else found(payload)
            }
        }
        Row(Modifier.padding(vertical = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            OutlinedButton(typeIn) { Text(stringResource(R.string.type_in)) }
            TextButton(back) { Text(stringResource(R.string.cancel)) }
        }
    }
}

/** Shows the camera and reports the text of every QR code it sees, on the main thread. */
@Composable
private fun CodeCamera(read: (String) -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val main = remember { ContextCompat.getMainExecutor(context) }
    val worker = remember { Executors.newSingleThreadExecutor() }
    val controller = remember { LifecycleCameraController(context) }
    DisposableEffect(owner) {
        var watching = true
        val reader = CodeReader()
        controller.cameraSelector = CameraSelector.DEFAULT_BACK_CAMERA
        controller.setEnabledUseCases(CameraController.IMAGE_ANALYSIS)
        controller.imageAnalysisBackpressureStrategy = ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST
        controller.setImageAnalysisAnalyzer(worker) { image ->
            image.use(reader::read)?.let { text -> main.execute { if (watching) read(text) } }
        }
        controller.bindToLifecycle(owner)
        onDispose {
            watching = false
            controller.unbind()
            worker.shutdown()
        }
    }
    AndroidView({ PreviewView(it).apply { this.controller = controller } }, Modifier.fillMaxSize())
}

private fun CodeReader.read(image: ImageProxy): String? {
    // The first plane is the brightness, which is all a code needs.
    val plane = image.planes[0]
    val bytes = ByteArray(plane.buffer.remaining()).also(plane.buffer::get)
    return read(bytes, plane.rowStride, image.width, image.height)
}
