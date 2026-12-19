package app.utws5.companion.ui.device

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Bluetooth
import androidx.compose.material.icons.rounded.Language
import androidx.compose.material.icons.rounded.Lightbulb
import androidx.compose.material.icons.rounded.LinkOff
import androidx.compose.material.icons.rounded.PhonelinkErase
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material.icons.rounded.Timer
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.utws5.companion.R
import app.utws5.companion.device.ConnectionState
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.ui.AppLocale
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.audio.ChoiceDialog
import app.utws5.companion.ui.components.ActionRow
import app.utws5.companion.ui.components.Footnote
import app.utws5.companion.ui.components.Group
import app.utws5.companion.ui.components.NoticeCard
import app.utws5.companion.ui.components.Screen
import app.utws5.companion.ui.components.SliderRow
import app.utws5.companion.ui.components.SwitchRow
import app.utws5.companion.ui.theme.StageColors
import kotlin.math.roundToInt

private enum class Confirm { SHUTDOWN, RESET_PAIRING }

@Composable
fun DeviceScreen(viewModel: AppViewModel) {
    val device by viewModel.device.collectAsStateWithLifecycle()
    val settings by viewModel.settings.collectAsStateWithLifecycle()
    val connected = device.isConnected
    val context = LocalContext.current

    var showPicker by remember { mutableStateOf(false) }
    var showLog by remember { mutableStateOf(false) }
    var showLanguages by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf<Confirm?>(null) }

    Screen(
        title = stringResource(R.string.device_title),
        actions = {
            IconButton(onClick = viewModel::refresh, enabled = connected) {
                Icon(Icons.Rounded.Refresh, contentDescription = stringResource(R.string.action_refresh))
            }
        },
    ) {
        Group(title = stringResource(R.string.device_group_behavior)) {
            item {
                SwitchRow(
                    icon = Icons.Rounded.Lightbulb,
                    title = stringResource(R.string.device_leds),
                    checked = device.ledsEnabled == true,
                    enabled = connected && device.ledsEnabled != null,
                    onCheckedChange = viewModel::setLedsEnabled,
                )
            }
            item {
                val minutes = device.idleOffMinutes
                SliderRow(
                    icon = Icons.Rounded.Timer,
                    title = stringResource(R.string.device_idle_off),
                    valueText = when (minutes) {
                        null -> stringResource(R.string.value_unknown)
                        0 -> stringResource(R.string.device_idle_never)
                        else -> pluralStringResource(R.plurals.minutes, minutes, minutes)
                    },
                    value = minutes?.toFloat(),
                    range = 0f..Utws5.IDLE_OFF_MAX_MINUTES.toFloat(),
                    enabled = connected,
                ) { viewModel.setIdleOffMinutes(it.roundToInt()) }
            }
        }

        device.buttonScheme?.let { scheme -> ButtonGuide(scheme) }

        Group(title = stringResource(R.string.device_group_actions)) {
            item {
                ActionRow(
                    icon = Icons.Rounded.PowerSettingsNew,
                    title = stringResource(R.string.device_shutdown),
                    subtitle = stringResource(R.string.device_shutdown_hint),
                    enabled = connected,
                    onClick = { confirm = Confirm.SHUTDOWN },
                )
            }
            item {
                ActionRow(
                    icon = Icons.Rounded.PhonelinkErase,
                    title = stringResource(R.string.device_reset_pairing),
                    subtitle = stringResource(R.string.device_reset_pairing_hint),
                    enabled = connected,
                    onClick = { confirm = Confirm.RESET_PAIRING },
                )
            }
        }

        Group(title = stringResource(R.string.device_group_connection)) {
            item {
                ActionRow(
                    icon = Icons.Rounded.Bluetooth,
                    title = settings.deviceName ?: stringResource(R.string.device_none),
                    subtitle = settings.deviceAddress ?: stringResource(R.string.setup_device_action),
                    onClick = { showPicker = true },
                )
            }
            if (device.connection != ConnectionState.DISCONNECTED) {
                item {
                    ActionRow(
                        icon = Icons.Rounded.LinkOff,
                        title = stringResource(R.string.action_disconnect),
                        subtitle = stringResource(R.string.device_disconnect_hint),
                        onClick = viewModel::disconnect,
                    )
                }
            } else if (settings.deviceAddress != null) {
                item {
                    ActionRow(
                        icon = Icons.Rounded.Bluetooth,
                        title = stringResource(R.string.action_connect),
                        subtitle = device.error?.let { stringResource(linkErrorText(it)) },
                        onClick = { viewModel.connect() },
                    )
                }
            }
        }

        Group(title = stringResource(R.string.device_group_app)) {
            item {
                val chosen = AppLocale.chosen(context, settings.language)
                ActionRow(
                    icon = Icons.Rounded.Language,
                    title = stringResource(R.string.app_language),
                    subtitle = AppLocale.LANGUAGES.find { it.first == chosen }?.second ?: stringResource(R.string.app_language_system),
                    onClick = { showLanguages = true },
                )
            }
        }

        Group(title = stringResource(R.string.device_group_diagnostics)) {
            item {
                ActionRow(
                    icon = Icons.Rounded.Terminal,
                    title = stringResource(R.string.device_log),
                    subtitle = stringResource(R.string.device_log_hint),
                    onClick = { showLog = true },
                )
            }
        }
    }

    if (showPicker) DevicePickerDialog(viewModel, settings.deviceAddress) { showPicker = false }
    if (showLog) LogDialog(viewModel) { showLog = false }
    if (showLanguages) {
        ChoiceDialog(
            title = stringResource(R.string.app_language),
            options = listOf<Pair<String?, String>>(null to stringResource(R.string.app_language_system)) + AppLocale.LANGUAGES,
            selected = AppLocale.chosen(context, settings.language),
            onDismiss = { showLanguages = false },
        ) { tag ->
            viewModel.setLanguage(context, tag)
            // Vor Android 13 gibt es keine Sprachwahl je App im System: die Oberfläche selbst neu aufbauen.
            if (android.os.Build.VERSION.SDK_INT < 33) (context as? android.app.Activity)?.recreate()
        }
    }
    when (confirm) {
        Confirm.SHUTDOWN -> AlertDialog(
            onDismissRequest = { confirm = null },
            icon = { Icon(Icons.Rounded.PowerSettingsNew, contentDescription = null) },
            title = { Text(stringResource(R.string.device_shutdown_title)) },
            text = { Text(stringResource(R.string.device_shutdown_text)) },
            confirmButton = {
                TextButton(onClick = {
                    confirm = null
                    viewModel.shutdownDevice()
                }) { Text(stringResource(R.string.device_shutdown_action)) }
            },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text(stringResource(R.string.action_cancel)) } },
        )
        Confirm.RESET_PAIRING -> ResetPairingDialog(
            onDismiss = { confirm = null },
            onConfirm = {
                confirm = null
                viewModel.resetPairing()
            },
        )
        null -> Unit
    }
}

/** Kopplung zurücksetzen trifft alle Geräte; deshalb erst nach einem zusätzlichen Haken. */
@Composable
private fun ResetPairingDialog(onDismiss: () -> Unit, onConfirm: () -> Unit) {
    var understood by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        icon = { Icon(Icons.Rounded.WarningAmber, contentDescription = null, tint = MaterialTheme.colorScheme.error) },
        title = { Text(stringResource(R.string.device_reset_pairing_title)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(stringResource(R.string.device_reset_pairing_text))
                Row(
                    Modifier.fillMaxWidth().toggleable(understood, role = Role.Checkbox, onValueChange = { understood = it }).padding(vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Checkbox(checked = understood, onCheckedChange = null)
                    Text(stringResource(R.string.device_reset_pairing_check), style = MaterialTheme.typography.bodyMedium)
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onConfirm, enabled = understood) {
                Text(stringResource(R.string.device_reset_pairing_action), color = if (understood) MaterialTheme.colorScheme.error else Color.Unspecified)
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) } },
    )
}

private class Gesture(val gesture: Int, val left: List<Int>, val right: List<Int>)

/** Belegung je Schema (cc15 = „Button function 1/2/3“ der FiiO-App). Die App liest das Schema nur. */
private val SCHEMES: Map<Int, List<Gesture>> = mapOf(
    3 to listOf(
        Gesture(R.string.btn_gesture_1x, listOf(R.string.btn_play, R.string.btn_volume_down, R.string.btn_answer), listOf(R.string.btn_play, R.string.btn_volume_up, R.string.btn_answer)),
        Gesture(R.string.btn_gesture_2x, listOf(R.string.btn_assistant, R.string.btn_reject), listOf(R.string.btn_pause, R.string.btn_reject)),
        Gesture(R.string.btn_gesture_3x, listOf(R.string.btn_ambient_unofficial), listOf(R.string.btn_none)),
        Gesture(R.string.btn_gesture_hold, listOf(R.string.btn_previous, R.string.btn_hang_up), listOf(R.string.btn_next, R.string.btn_hang_up)),
    ),
    2 to listOf(
        Gesture(R.string.btn_gesture_1x, listOf(R.string.btn_resume, R.string.btn_volume_down, R.string.btn_answer), listOf(R.string.btn_resume, R.string.btn_volume_up, R.string.btn_answer)),
        Gesture(R.string.btn_gesture_2x, listOf(R.string.btn_pause), listOf(R.string.btn_pause)),
        Gesture(R.string.btn_gesture_3x, listOf(R.string.btn_assistant), listOf(R.string.btn_ambient)),
        Gesture(R.string.btn_gesture_hold, listOf(R.string.btn_previous, R.string.btn_hang_up, R.string.btn_reject), listOf(R.string.btn_next, R.string.btn_hang_up, R.string.btn_reject)),
    ),
    1 to listOf(
        Gesture(R.string.btn_gesture_1x, listOf(R.string.btn_play_pause, R.string.btn_answer_hang_up), listOf(R.string.btn_play_pause, R.string.btn_answer_hang_up)),
        Gesture(R.string.btn_gesture_2x, listOf(R.string.btn_previous, R.string.btn_reject), listOf(R.string.btn_next, R.string.btn_reject)),
        Gesture(R.string.btn_gesture_3x, listOf(R.string.btn_assistant), listOf(R.string.btn_assistant)),
        Gesture(R.string.btn_gesture_press_hold, listOf(R.string.btn_volume_down), listOf(R.string.btn_volume_up)),
    ),
)

/** Gilt bei jeder Belegung. */
private val ALWAYS = listOf(
    Gesture(R.string.btn_gesture_off_hold, listOf(R.string.btn_power_on), listOf(R.string.btn_power_on)),
    Gesture(R.string.btn_gesture_hold_long, listOf(R.string.btn_power_off), listOf(R.string.btn_power_off)),
)

/**
 * Bedienung der Tasten beim aktiven Schema: Geste → links / rechts. Eine Schema-Nummer steht
 * bewusst nicht da. Bei unbekanntem Schema nur die Gesten, die immer gelten.
 */
@Composable
private fun ButtonGuide(scheme: Int) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (scheme != Utws5.REQUIRED_BUTTON_SCHEME) {
            NoticeCard(
                Icons.Rounded.WarningAmber,
                stringResource(R.string.device_button_scheme_wrong),
                container = MaterialTheme.colorScheme.errorContainer,
                content = MaterialTheme.colorScheme.onErrorContainer,
            )
        }
        Group(title = stringResource(R.string.device_buttons_title)) {
            for (row in SCHEMES[scheme].orEmpty() + ALWAYS) {
                item { GestureRow(row) }
            }
        }
        Footnote(stringResource(R.string.device_buttons_footnote) + " " + stringResource(R.string.device_buttons_readonly))
    }
}

@Composable
private fun GestureRow(row: Gesture) {
    Column(Modifier.padding(horizontal = 16.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(stringResource(row.gesture), style = MaterialTheme.typography.titleSmall)
        val left = row.left.map { stringResource(it) }.joinToString(" · ")
        val right = row.right.map { stringResource(it) }.joinToString(" · ")
        if (left == right) {
            Text(left, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        } else {
            Side(stringResource(R.string.side_left_badge), StageColors.left, left)
            Side(stringResource(R.string.side_right_badge), StageColors.right, right)
        }
    }
}

@Composable
private fun Side(badge: String, color: Color, text: String) {
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Surface(shape = CircleShape, color = color, contentColor = Color.White, modifier = Modifier.size(22.dp)) {
            Box(contentAlignment = Alignment.Center) {
                Text(badge, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            }
        }
        Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
    }
}

/** Die rohen GAIA-Frames beider Richtungen – zum Weiterforschen am Protokoll. */
@Composable
private fun LogDialog(viewModel: AppViewModel, onDismiss: () -> Unit) {
    val lines by viewModel.log.collectAsStateWithLifecycle()
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.device_log)) },
        text = {
            SelectionContainer {
                Column(
                    Modifier
                        .fillMaxWidth()
                        .heightIn(max = 420.dp)
                        .verticalScroll(rememberScrollState(), reverseScrolling = true)
                        .horizontalScroll(rememberScrollState()),
                ) {
                    if (lines.isEmpty()) Text(stringResource(R.string.device_log_empty))
                    lines.forEach {
                        Text(it, style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace, softWrap = false)
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_close)) } },
        dismissButton = { TextButton(onClick = viewModel::clearLog) { Text(stringResource(R.string.action_clear)) } },
    )
}
