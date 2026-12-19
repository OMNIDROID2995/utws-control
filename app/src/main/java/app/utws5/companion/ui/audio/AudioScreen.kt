package app.utws5.companion.ui.audio

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.Call
import androidx.compose.material.icons.rounded.RecordVoiceOver
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.RestartAlt
import androidx.compose.material.icons.rounded.SwapHoriz
import androidx.compose.material.icons.rounded.Translate
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonGroupDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.ToggleButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.utws5.companion.R
import app.utws5.companion.device.DeviceState
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.codecBitLabel
import app.utws5.companion.ui.components.Footnote
import app.utws5.companion.ui.components.Group
import app.utws5.companion.ui.components.LeadingIcon
import app.utws5.companion.ui.components.NoticeCard
import app.utws5.companion.ui.components.Screen
import app.utws5.companion.ui.components.SliderRow
import kotlin.math.abs
import kotlin.math.roundToInt

/** Alles, was den Klang betrifft und nicht Equalizer ist: Lautstärken, Balance, DAC-Filter, Codecs, Ansagen. */
@Composable
fun AudioScreen(viewModel: AppViewModel, showPhoneCodec: Boolean, onPhoneCodecShown: () -> Unit) {
    val device by viewModel.device.collectAsStateWithLifecycle()
    val connected = device.isConnected
    val unknown = stringResource(R.string.value_unknown)

    Screen(
        title = stringResource(R.string.audio_title),
        actions = {
            IconButton(onClick = viewModel::refresh, enabled = connected) {
                Icon(Icons.Rounded.Refresh, contentDescription = stringResource(R.string.action_refresh))
            }
        },
    ) {
        if (device.restarting) {
            NoticeCard(Icons.Rounded.RestartAlt, stringResource(R.string.codecs_restarting))
        }

        Group(title = stringResource(R.string.device_group_volume)) {
            item {
                SliderRow(
                    icon = Icons.AutoMirrored.Rounded.VolumeUp,
                    title = stringResource(R.string.volume_media),
                    valueText = device.mediaVolume?.toString() ?: unknown,
                    value = device.mediaVolume?.toFloat(),
                    range = 0f..Utws5.VOLUME_MAX.toFloat(),
                    enabled = connected,
                ) { viewModel.setMediaVolume(it.roundToInt()) }
            }
            item {
                SliderRow(
                    icon = Icons.Rounded.Call,
                    title = stringResource(R.string.volume_call),
                    valueText = device.callVolume?.toString() ?: unknown,
                    value = device.callVolume?.toFloat(),
                    range = 0f..Utws5.VOLUME_MAX.toFloat(),
                    enabled = connected,
                ) { viewModel.setCallVolume(it.roundToInt()) }
            }
            item {
                SliderRow(
                    icon = Icons.Rounded.RecordVoiceOver,
                    title = stringResource(R.string.volume_tone),
                    valueText = device.toneVolume?.toString() ?: unknown,
                    value = device.toneVolume?.toFloat(),
                    range = 0f..Utws5.VOLUME_MAX.toFloat(),
                    enabled = connected,
                ) { viewModel.setToneVolume(it.roundToInt()) }
            }
            item {
                val balance = device.balance
                Column {
                    SliderRow(
                        icon = Icons.Rounded.SwapHoriz,
                        title = stringResource(R.string.audio_balance),
                        valueText = when {
                            balance == null -> unknown
                            balance == 0 -> stringResource(R.string.audio_balance_center)
                            balance < 0 -> stringResource(R.string.audio_balance_left, abs(balance))
                            else -> stringResource(R.string.audio_balance_right, balance)
                        },
                        value = balance?.toFloat(),
                        range = -Utws5.BALANCE_MAX.toFloat()..Utws5.BALANCE_MAX.toFloat(),
                        steps = 2 * Utws5.BALANCE_MAX - 1,
                        enabled = connected,
                        mirrored = false,
                    ) { viewModel.setBalance(it.roundToInt()) }
                    Text(
                        stringResource(R.string.audio_balance_hint),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(start = 56.dp, end = 16.dp, bottom = 14.dp),
                    )
                }
            }
        }

        PhoneCodecSection(viewModel, connected, showPhoneCodec, onPhoneCodecShown)

        DacFilterSection(active = device.dacFilter, enabled = connected, onSelect = viewModel::setDacFilter)

        HeadphoneCodecs(device, onApply = viewModel::setCodecs)

        Group(title = stringResource(R.string.audio_prompt_title)) {
            item {
                Column(Modifier.padding(horizontal = 16.dp, vertical = 14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                        LeadingIcon(Icons.Rounded.Translate)
                        Text(stringResource(R.string.audio_prompt_hint), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(ButtonGroupDefaults.ConnectedSpaceBetween)) {
                        ToggleButton(
                            checked = device.promptLanguage == Utws5.PROMPT_ENGLISH,
                            onCheckedChange = { viewModel.setPromptLanguage(Utws5.PROMPT_ENGLISH) },
                            enabled = connected && device.promptLanguage != null,
                            modifier = Modifier.weight(1f),
                            shapes = ButtonGroupDefaults.connectedLeadingButtonShapes(),
                        ) { Text(stringResource(R.string.audio_prompt_english), maxLines = 1) }
                        ToggleButton(
                            checked = device.promptLanguage == Utws5.PROMPT_CHINESE,
                            onCheckedChange = { viewModel.setPromptLanguage(Utws5.PROMPT_CHINESE) },
                            enabled = connected && device.promptLanguage != null,
                            modifier = Modifier.weight(1f),
                            shapes = ButtonGroupDefaults.connectedTrailingButtonShapes(),
                        ) { Text(stringResource(R.string.audio_prompt_chinese), maxLines = 1) }
                    }
                }
            }
        }
    }
}

/**
 * Welche Codecs der Hörer dem Telefon anbietet. Geändert wird erst mit „Übernehmen“ und nach
 * Rückfrage, weil der Hörer danach neu startet. SBC ist immer an und lässt sich nicht abwählen.
 */
@Composable
private fun HeadphoneCodecs(device: DeviceState, onApply: (Int) -> Unit) {
    val supported = device.codecsSupported
    val enabled = device.codecsEnabled
    var draft by remember(enabled) { mutableStateOf(enabled) }
    var confirming by remember { mutableStateOf(false) }
    val usable = device.isConnected && !device.restarting && supported != null && enabled != null

    Group(title = stringResource(R.string.codecs_title)) {
        item { CodecRow(stringResource(R.string.codec_sbc), stringResource(R.string.codecs_sbc_hint), checked = true, enabled = false) {} }
        for (bit in Utws5.CODEC_BITS) {
            if (supported != null && supported and bit == 0) continue
            item {
                CodecRow(
                    name = stringResource(codecBitLabel(bit)),
                    hint = null,
                    checked = (draft ?: 0) and bit != 0,
                    enabled = usable,
                ) { on -> draft = if (on) (draft ?: 0) or bit else (draft ?: 0) and bit.inv() }
            }
        }
        item {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(
                    stringResource(R.string.codecs_hint),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f),
                )
                Button(onClick = { confirming = true }, enabled = usable && draft != enabled) { Text(stringResource(R.string.action_apply)) }
            }
        }
    }

    if (confirming) {
        AlertDialog(
            onDismissRequest = { confirming = false },
            icon = { Icon(Icons.Rounded.RestartAlt, contentDescription = null) },
            title = { Text(stringResource(R.string.codecs_confirm_title)) },
            text = { Text(stringResource(R.string.codecs_confirm_text)) },
            confirmButton = {
                TextButton(onClick = {
                    confirming = false
                    draft?.let(onApply)
                }) { Text(stringResource(R.string.codecs_confirm_action)) }
            },
            dismissButton = { TextButton(onClick = { confirming = false }) { Text(stringResource(R.string.action_cancel)) } },
        )
    }
}

@Composable
private fun CodecRow(name: String, hint: String?, checked: Boolean, enabled: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .toggleable(checked, enabled = enabled, role = Role.Checkbox, onValueChange = onChange)
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Checkbox(checked = checked, onCheckedChange = null, enabled = enabled, modifier = Modifier.size(24.dp))
        Column(Modifier.weight(1f)) {
            Text(name, style = MaterialTheme.typography.bodyLarge)
            if (hint != null) Text(hint, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
