package app.utws5.companion.ui.home

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.BluetoothSearching
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.Bluetooth
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.Hearing
import androidx.compose.material.icons.rounded.PhoneAndroid
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Button
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.LoadingIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.utws5.companion.R
import app.utws5.companion.device.ConnectionState
import app.utws5.companion.device.DeviceState
import app.utws5.companion.gaia.LinkError
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.KeepLeftToRight
import app.utws5.companion.ui.Tab
import app.utws5.companion.ui.activeCodecLabel
import app.utws5.companion.ui.STOCK_PRESET_LABELS
import androidx.compose.ui.platform.LocalContext
import app.utws5.companion.ui.components.ActionRow
import app.utws5.companion.ui.components.Group
import app.utws5.companion.ui.components.Screen
import app.utws5.companion.ui.components.SliderRow
import app.utws5.companion.ui.components.StatusDot
import app.utws5.companion.ui.components.ToggleTile
import app.utws5.companion.ui.device.DevicePickerDialog
import app.utws5.companion.ui.device.linkErrorText
import app.utws5.companion.ui.theme.StageColors
import kotlin.math.roundToInt

@Composable
fun HomeScreen(viewModel: AppViewModel, onOpenPhoneCodec: () -> Unit) {
    val device by viewModel.device.collectAsStateWithLifecycle()
    val settings by viewModel.settings.collectAsStateWithLifecycle()

    var hasPermission by remember { mutableStateOf(viewModel.hasBluetoothPermission) }
    var showPicker by remember { mutableStateOf(false) }
    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        hasPermission = viewModel.hasBluetoothPermission
        if (hasPermission) viewModel.connect()
    }
    // Die Berechtigung kann auch in den Systemeinstellungen erteilt worden sein.
    LifecycleResumeEffect(Unit) {
        hasPermission = viewModel.hasBluetoothPermission
        onPauseOrDispose { }
    }

    val needsPermission = !hasPermission
    val needsDevice = settings.deviceAddress == null
    val connected = device.isConnected

    Screen(
        title = device.name ?: settings.deviceName ?: stringResource(R.string.app_name),
    ) {
        Stage(device, canConnect = !needsPermission && !needsDevice, onConnect = { viewModel.connect() }, onRefresh = viewModel::refresh, onCodec = onOpenPhoneCodec)

        when {
            needsPermission -> Notice(
                icon = Icons.Rounded.Bluetooth,
                text = stringResource(R.string.setup_permission),
                action = stringResource(R.string.setup_permission_action),
            ) {
                val wanted = buildList {
                    if (Build.VERSION.SDK_INT >= 31) add(Manifest.permission.BLUETOOTH_CONNECT)
                    if (Build.VERSION.SDK_INT >= 33) add(Manifest.permission.POST_NOTIFICATIONS)
                }
                permissions.launch(wanted.toTypedArray())
            }
            needsDevice -> Notice(
                icon = Icons.AutoMirrored.Rounded.BluetoothSearching,
                text = stringResource(R.string.setup_device),
                action = stringResource(R.string.setup_device_action),
            ) { showPicker = true }
            device.connection == ConnectionState.DISCONNECTED && device.error != null && device.error != LinkError.NO_DEVICE -> Notice(
                icon = Icons.Rounded.WarningAmber,
                text = stringResource(linkErrorText(device.error!!)),
                action = stringResource(R.string.action_retry),
                onAction = { viewModel.connect() },
            )
        }

        // Ambient zeigt den Wunsch aus der App, solange das Gerät nicht verbunden ist.
        val ambientLevel = device.ambientLevel ?: if (settings.ambientEnabled) settings.ambientLevel else 0
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            ToggleTile(
                icon = Icons.Rounded.Hearing,
                title = stringResource(R.string.tab_ambient),
                state = if (ambientLevel > 0) stringResource(R.string.ambient_level_value, ambientLevel) else stringResource(R.string.label_off),
                checked = ambientLevel > 0,
                onCheckedChange = viewModel::setAmbientEnabled,
                modifier = Modifier.weight(1f),
            )
            ToggleTile(
                icon = Icons.Rounded.GraphicEq,
                title = stringResource(R.string.tab_eq),
                state = when (device.eqEnabled) {
                    null -> stringResource(R.string.value_unknown)
                    false -> stringResource(R.string.label_off)
                    true -> activePresetName(device) ?: stringResource(R.string.label_on)
                },
                checked = device.eqEnabled == true,
                enabled = connected,
                onCheckedChange = viewModel::setEqEnabled,
                modifier = Modifier.weight(1f),
            )
        }

        Group {
            item {
                SliderRow(
                    icon = Icons.AutoMirrored.Rounded.VolumeUp,
                    title = stringResource(R.string.volume_media),
                    valueText = device.mediaVolume?.toString() ?: stringResource(R.string.value_unknown),
                    value = device.mediaVolume?.toFloat(),
                    range = 0f..Utws5.VOLUME_MAX.toFloat(),
                    enabled = connected,
                    onValueChange = { viewModel.setMediaVolume(it.roundToInt()) },
                )
            }
            item {
                ActionRow(
                    icon = Icons.Rounded.PhoneAndroid,
                    title = stringResource(R.string.home_phone_codec),
                    subtitle = if (connected && device.activeCodec != null) {
                        stringResource(R.string.home_phone_codec_now, activeCodecLabel(LocalContext.current, device.activeCodec))
                    } else {
                        stringResource(R.string.home_phone_codec_hint)
                    },
                    trailing = { Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, contentDescription = null) },
                    onClick = onOpenPhoneCodec,
                )
            }
        }
    }

    if (showPicker) DevicePickerDialog(viewModel, settings.deviceAddress) { showPicker = false }
}

/** Das Gerät auf seiner Bühne, mit Verbindungsstatus und dem Akkustand beider Seiten. */
@Composable
private fun Stage(device: DeviceState, canConnect: Boolean, onConnect: () -> Unit, onRefresh: () -> Unit, onCodec: () -> Unit) {
    val connected = device.isConnected
    val imageAlpha by animateFloatAsState(if (connected) 1f else 0.45f, MaterialTheme.motionScheme.slowEffectsSpec(), label = "stage")

    Surface(shape = RoundedCornerShape(36.dp), color = StageColors.container, contentColor = StageColors.onContainer) {
        Column(Modifier.padding(20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                Surface(shape = CircleShape, color = Color.White.copy(alpha = 0.7f), contentColor = StageColors.onContainer) {
                    Row(
                        Modifier.padding(horizontal = 14.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        when (device.connection) {
                            ConnectionState.CONNECTED -> StatusDot(Color(0xFF2E9E5B))
                            ConnectionState.CONNECTING -> LoadingIndicator(Modifier.size(18.dp), color = StageColors.accent)
                            ConnectionState.DISCONNECTED -> StatusDot(StageColors.onContainerVariant.copy(alpha = 0.6f))
                        }
                        Text(
                            stringResource(
                                when {
                                    device.restarting -> R.string.status_restarting
                                    device.connection == ConnectionState.CONNECTED -> R.string.status_connected
                                    device.connection == ConnectionState.CONNECTING -> R.string.status_connecting
                                    else -> R.string.status_disconnected
                                },
                            ),
                            style = MaterialTheme.typography.labelLarge,
                            maxLines = 1,
                        )
                    }
                }
                Spacer(Modifier.weight(1f))
                if (connected && device.activeCodec != null) {
                    // Der Codec, den Telefon und Hörer gerade ausgehandelt haben.
                    val codec = activeCodecLabel(LocalContext.current, device.activeCodec)
                    val codecDescription = stringResource(R.string.home_codec, codec)
                    Surface(
                        onClick = onCodec,
                        shape = CircleShape,
                        color = Color.White.copy(alpha = 0.7f),
                        contentColor = StageColors.onContainer,
                        modifier = Modifier.padding(end = 8.dp).semantics { contentDescription = codecDescription },
                    ) {
                        Row(
                            Modifier.padding(horizontal = 14.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Icon(Icons.Rounded.Bluetooth, contentDescription = null, modifier = Modifier.size(16.dp))
                            Text(codec, style = MaterialTheme.typography.labelLarge, maxLines = 1)
                        }
                    }
                }
                if (connected || (canConnect && device.connection == ConnectionState.DISCONNECTED)) {
                    FilledIconButton(
                        onClick = if (connected) onRefresh else onConnect,
                        colors = IconButtonDefaults.filledIconButtonColors(containerColor = StageColors.accent, contentColor = Color.White),
                    ) {
                        Icon(
                            if (connected) Icons.Rounded.Refresh else Icons.Rounded.Bluetooth,
                            contentDescription = stringResource(if (connected) R.string.action_refresh else R.string.action_connect),
                        )
                    }
                }
            }

            Image(
                painter = painterResource(R.drawable.amplifier),
                contentDescription = null,
                modifier = Modifier
                    .padding(vertical = 12.dp)
                    .widthIn(max = 300.dp)
                    .fillMaxWidth(0.82f)
                    .aspectRatio(642f / 512f)
                    .alpha(imageAlpha),
            )

            // Links bleibt links, wie auf dem Bild darüber.
            KeepLeftToRight {
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Battery(stringResource(R.string.side_left), stringResource(R.string.side_left_badge), device.batteryLeft, StageColors.left, Modifier.weight(1f))
                    Battery(stringResource(R.string.side_right), stringResource(R.string.side_right_badge), device.batteryRight, StageColors.right, Modifier.weight(1f))
                }
            }
        }
    }
}

@Composable
private fun Battery(side: String, badge: String, percent: Int?, color: Color, modifier: Modifier = Modifier) {
    val description = if (percent != null) stringResource(R.string.battery_description, side, stringResource(R.string.percent, percent)) else side
    Surface(
        shape = RoundedCornerShape(24.dp),
        color = Color.White.copy(alpha = 0.7f),
        contentColor = StageColors.onContainer,
        modifier = modifier.clearAndSetSemantics { contentDescription = description },
    ) {
        Column(Modifier.padding(horizontal = 16.dp, vertical = 14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Surface(shape = CircleShape, color = color, contentColor = Color.White, modifier = Modifier.size(28.dp)) {
                    Box(contentAlignment = Alignment.Center) {
                        Text(badge, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
                    }
                }
                Spacer(Modifier.weight(1f))
                Text(
                    if (percent != null) stringResource(R.string.percent, percent) else stringResource(R.string.value_unknown),
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                )
            }
            LinearProgressIndicator(
                progress = { (percent ?: 0) / 100f },
                modifier = Modifier.fillMaxWidth().height(8.dp),
                color = color,
                trackColor = StageColors.track,
                strokeCap = StrokeCap.Round,
                gapSize = 0.dp,
                drawStopIndicator = {},
            )
        }
    }
}

/** Hinweis mit genau einer Handlung: Berechtigung erteilen, Gerät wählen, erneut verbinden. */
@Composable
private fun Notice(icon: ImageVector, text: String, action: String, onAction: () -> Unit) {
    Surface(shape = RoundedCornerShape(28.dp), color = MaterialTheme.colorScheme.secondaryContainer, contentColor = MaterialTheme.colorScheme.onSecondaryContainer) {
        Column(Modifier.fillMaxWidth().padding(20.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                Icon(icon, contentDescription = null)
                Text(text, style = MaterialTheme.typography.bodyLarge)
            }
            Button(onClick = onAction, modifier = Modifier.align(Alignment.End)) { Text(action) }
        }
    }
}

/** Name des aktiven Presets: festes Preset der Firmware oder der Name des User-Slots. */
@Composable
fun activePresetName(device: DeviceState): String? {
    val preset = device.eqPreset ?: return null
    STOCK_PRESET_LABELS.getOrNull(preset)?.let { return stringResource(it) }
    val slot = device.activeSlot ?: return null
    return device.slots.getOrNull(slot)?.name?.takeIf { it.isNotBlank() } ?: stringResource(R.string.eq_slot, slot + 1)
}
