package app.utws5.companion.ui.audio

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Block
import androidx.compose.material.icons.rounded.BluetoothDisabled
import androidx.compose.material.icons.rounded.DeveloperMode
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.HighQuality
import androidx.compose.material.icons.rounded.Link
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.PhoneAndroid
import androidx.compose.material.icons.rounded.Restore
import androidx.compose.material.icons.rounded.Speaker
import androidx.compose.material.icons.rounded.Straighten
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.utws5.companion.R
import app.utws5.companion.phone.PhoneCodecConfig
import app.utws5.companion.phone.PhoneCodecState
import app.utws5.companion.phone.PhoneCodecs
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.components.ActionRow
import app.utws5.companion.ui.components.Footnote
import app.utws5.companion.ui.components.Group
import app.utws5.companion.ui.components.SwitchRow
import app.utws5.companion.ui.formatDecimal
import kotlinx.coroutines.delay

private enum class Choice { CODEC, SAMPLE_RATE, BITS, CHANNELS, LDAC }

/**
 * Die Bluetooth-Codec-Einstellungen des Telefons – das, was sonst in den Entwickleroptionen steht.
 * Gezeigt wird nur, was das System wirklich hergibt; verweigert es den Zugriff, steht das da,
 * zusammen mit dem Weg über die Entwickleroptionen.
 */
@Composable
fun PhoneCodecSection(viewModel: AppViewModel, connected: Boolean, reveal: Boolean, onRevealed: () -> Unit) {
    val settings by viewModel.settings.collectAsStateWithLifecycle()
    val position = remember { BringIntoViewRequester() }
    LaunchedEffect(reveal) {
        if (reveal) {
            delay(300) // erst nach dem Seitenwechsel steht das Layout
            position.bringIntoView()
            onRevealed()
        }
    }
    val state by viewModel.phoneCodec.collectAsStateWithLifecycle()
    val context = LocalContext.current
    // Beim Zurückkehren auf die Seite beginnt das Sammeln neu und liest damit auch frisch.
    val developer by viewModel.developerOptions.collectAsStateWithLifecycle(viewModel.developerOptionsEnabled)
    var choosing by remember { mutableStateOf<Choice?>(null) }
    var guide by remember { mutableStateOf(false) }

    // Nach der Rückkehr aus den Systemeinstellungen oder der Verknüpfungs-Rückfrage neu lesen.
    LifecycleResumeEffect(connected) {
        viewModel.refreshPhoneCodec()
        onPauseOrDispose { }
    }
    val associate = rememberLauncherForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { result ->
        if (result.resultCode == Activity.RESULT_OK) viewModel.refreshPhoneCodec()
    }

    Column(Modifier.bringIntoViewRequester(position), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Group(title = stringResource(R.string.phone_codec_title)) {
            item {
                Column(Modifier.padding(16.dp)) { StatusText(Icons.Rounded.PhoneAndroid, stringResource(R.string.phone_codec_hint)) }
            }
            when (val current = state) {
                is PhoneCodecState.Ready -> {
                    val active = current.current
                    val capability = current.selectable.find { it.codecType == active.codecType }
                    item {
                        ActionRow(Icons.Rounded.Speaker, stringResource(R.string.phone_codec_codec), codecName(active.codecType)) { choosing = Choice.CODEC }
                    }
                    item {
                        ActionRow(
                            Icons.Rounded.GraphicEq, stringResource(R.string.phone_codec_sample_rate), sampleRateLabel(active.sampleRate),
                            enabled = capability != null,
                        ) { choosing = Choice.SAMPLE_RATE }
                    }
                    item {
                        ActionRow(
                            Icons.Rounded.Straighten, stringResource(R.string.phone_codec_bits), bitsLabel(active.bitsPerSample),
                            enabled = capability != null,
                        ) { choosing = Choice.BITS }
                    }
                    item {
                        ActionRow(
                            Icons.Rounded.Memory, stringResource(R.string.phone_codec_channels), channelLabel(active.channelMode),
                            enabled = capability != null,
                        ) { choosing = Choice.CHANNELS }
                    }
                    if (active.codecType == PhoneCodecs.CODEC_LDAC) {
                        item {
                            ActionRow(Icons.Rounded.HighQuality, stringResource(R.string.phone_codec_ldac), ldacLabel(active.codecSpecific1)) {
                                choosing = Choice.LDAC
                            }
                        }
                    }
                }
                is PhoneCodecState.Denied -> item {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        StatusText(
                            Icons.Rounded.Block,
                            stringResource(if (current.canAssociate) R.string.phone_codec_needs_link else R.string.phone_codec_denied),
                        )
                        if (current.canAssociate) {
                            Button(
                                onClick = {
                                    viewModel.associatePhone { sender -> associate.launch(IntentSenderRequest.Builder(sender).build()) }
                                },
                                modifier = Modifier.align(Alignment.End),
                            ) {
                                androidx.compose.material3.Icon(Icons.Rounded.Link, contentDescription = null)
                                Text(stringResource(R.string.phone_codec_link_action), modifier = Modifier.padding(start = 8.dp))
                            }
                        }
                    }
                }
                PhoneCodecState.Unsupported -> item {
                    Column(Modifier.padding(16.dp)) { StatusText(Icons.Rounded.Block, stringResource(R.string.phone_codec_unsupported)) }
                }
                PhoneCodecState.NotConnected, PhoneCodecState.Unknown -> item {
                    Column(Modifier.padding(16.dp)) { StatusText(Icons.Rounded.BluetoothDisabled, stringResource(R.string.phone_codec_not_connected)) }
                }
            }
            item {
                val saved = settings.phoneCodecSaved
                SwitchRow(
                    icon = Icons.Rounded.Restore,
                    title = stringResource(R.string.phone_codec_restore),
                    subtitle = stringResource(R.string.phone_codec_restore_hint) +
                        if (saved == null) "" else "\n" + stringResource(R.string.phone_codec_saved, summary(saved)),
                    checked = settings.restorePhoneCodec,
                    onCheckedChange = { viewModel.setRestorePhoneCodec(it) },
                )
            }
            item {
                ActionRow(
                    icon = Icons.Rounded.DeveloperMode,
                    title = stringResource(R.string.phone_dev_title),
                    subtitle = stringResource(if (developer) R.string.phone_dev_on else R.string.phone_dev_off),
                ) { guide = true }
            }
        }
        Footnote(stringResource(R.string.phone_codec_footnote))
    }

    val ready = state as? PhoneCodecState.Ready
    if (ready != null) {
        val active = ready.current
        val capability = ready.selectable.find { it.codecType == active.codecType }
        when (choosing) {
            Choice.CODEC -> ChoiceDialog(
                title = stringResource(R.string.phone_codec_codec),
                options = ready.selectable.map { it.codecType to codecName(it.codecType) },
                selected = active.codecType,
                onDismiss = { choosing = null },
            ) { type ->
                // Die übrigen Werte bleiben offen (0): Der Stack wählt das Beste, was beide Seiten können.
                viewModel.applyPhoneCodec(PhoneCodecConfig(type, 0, 0, 0, 0))
            }
            Choice.SAMPLE_RATE -> ChoiceDialog(
                title = stringResource(R.string.phone_codec_sample_rate),
                options = PhoneCodecs.SAMPLE_RATES.filter { (bit, _) -> (capability?.sampleRate ?: 0) and bit != 0 }.map { (bit, _) -> bit to sampleRateLabel(bit) },
                selected = active.sampleRate,
                onDismiss = { choosing = null },
            ) { viewModel.applyPhoneCodec(active.copy(sampleRate = it)) }
            Choice.BITS -> ChoiceDialog(
                title = stringResource(R.string.phone_codec_bits),
                options = PhoneCodecs.BITS_PER_SAMPLE.filter { (bit, _) -> (capability?.bitsPerSample ?: 0) and bit != 0 }.map { (bit, _) -> bit to bitsLabel(bit) },
                selected = active.bitsPerSample,
                onDismiss = { choosing = null },
            ) { viewModel.applyPhoneCodec(active.copy(bitsPerSample = it)) }
            Choice.CHANNELS -> ChoiceDialog(
                title = stringResource(R.string.phone_codec_channels),
                options = listOf(PhoneCodecs.CHANNEL_STEREO, PhoneCodecs.CHANNEL_MONO)
                    .filter { (capability?.channelMode ?: 0) and it != 0 }.map { it to channelLabel(it) },
                selected = active.channelMode,
                onDismiss = { choosing = null },
            ) { viewModel.applyPhoneCodec(active.copy(channelMode = it)) }
            Choice.LDAC -> ChoiceDialog(
                title = stringResource(R.string.phone_codec_ldac),
                options = PhoneCodecs.LDAC_QUALITIES.map { it to ldacLabel(it) },
                selected = active.codecSpecific1,
                onDismiss = { choosing = null },
            ) { viewModel.applyPhoneCodec(active.copy(codecSpecific1 = it)) }
            null -> Unit
        }
    }

    if (guide) DeveloperGuide(context, developer) { guide = false }
}

@Composable
private fun StatusText(icon: androidx.compose.ui.graphics.vector.ImageVector, text: String) {
    Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
        androidx.compose.material3.Icon(icon, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(text, style = MaterialTheme.typography.bodyMedium)
    }
}

/** „LDAC · 96 kHz · Beste Klangqualität …“ */
@Composable
private fun summary(config: PhoneCodecConfig): String = listOfNotNull(
    codecName(config.codecType),
    if (config.sampleRate != 0) sampleRateLabel(config.sampleRate) else null,
    if (config.codecType == PhoneCodecs.CODEC_LDAC && config.codecSpecific1 != 0L) ldacLabel(config.codecSpecific1) else null,
).joinToString(" · ")

@Composable
private fun codecName(type: Int): String = when (type) {
    PhoneCodecs.CODEC_SBC -> stringResource(R.string.codec_sbc)
    PhoneCodecs.CODEC_AAC -> stringResource(R.string.codec_aac)
    PhoneCodecs.CODEC_APTX -> stringResource(R.string.codec_aptx)
    PhoneCodecs.CODEC_APTX_HD -> stringResource(R.string.codec_aptx_hd)
    PhoneCodecs.CODEC_LDAC -> stringResource(R.string.codec_ldac)
    PhoneCodecs.CODEC_LC3 -> stringResource(R.string.codec_lc3)
    PhoneCodecs.CODEC_OPUS -> stringResource(R.string.codec_opus)
    else -> stringResource(R.string.phone_codec_other, type)
}

@Composable
private fun sampleRateLabel(mask: Int): String {
    val hz = PhoneCodecs.SAMPLE_RATES.find { it.first == mask }?.second ?: return stringResource(R.string.phone_codec_auto)
    return stringResource(R.string.value_khz, formatDecimal(hz / 1000f, if (hz % 1000 == 0) 0 else 1))
}

@Composable
private fun bitsLabel(mask: Int): String {
    val bits = PhoneCodecs.BITS_PER_SAMPLE.find { it.first == mask }?.second ?: return stringResource(R.string.phone_codec_auto)
    return stringResource(R.string.value_bits, bits)
}

@Composable
private fun channelLabel(mask: Int): String = when (mask) {
    PhoneCodecs.CHANNEL_MONO -> stringResource(R.string.phone_codec_mono)
    PhoneCodecs.CHANNEL_STEREO -> stringResource(R.string.phone_codec_stereo)
    else -> stringResource(R.string.phone_codec_auto)
}

@Composable
private fun ldacLabel(value: Long): String = when (value) {
    PhoneCodecs.LDAC_QUALITY_HIGH -> stringResource(R.string.phone_ldac_high)
    PhoneCodecs.LDAC_QUALITY_MID -> stringResource(R.string.phone_ldac_mid)
    PhoneCodecs.LDAC_QUALITY_LOW -> stringResource(R.string.phone_ldac_low)
    PhoneCodecs.LDAC_QUALITY_ADAPTIVE -> stringResource(R.string.phone_ldac_adaptive)
    else -> stringResource(R.string.phone_codec_auto)
}

/** Auswahl aus einer kurzen Liste; Antippen wählt und schließt. */
@Composable
fun <T> ChoiceDialog(title: String, options: List<Pair<T, String>>, selected: T?, onDismiss: () -> Unit, onSelect: (T) -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                options.forEach { (value, label) ->
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(16.dp))
                            .clickable {
                                onDismiss()
                                if (value != selected) onSelect(value)
                            }
                            .padding(horizontal = 8.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(16.dp),
                    ) {
                        RadioButton(selected = value == selected, onClick = null)
                        Text(label, style = MaterialTheme.typography.bodyLarge)
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) } },
    )
}

/** Erklärt, wie man die Entwickleroptionen einschaltet, und öffnet die passenden Systemseiten. */
@Composable
private fun DeveloperGuide(context: Context, enabled: Boolean, onDismiss: () -> Unit) {
    fun open(action: String) {
        try {
            context.startActivity(Intent(action).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: ActivityNotFoundException) {
            // Manche Hersteller verstecken die Seite; dann bleibt der Weg über die Einstellungen-App.
            runCatching { context.startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
        } catch (e: SecurityException) {
            runCatching { context.startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
        }
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        icon = { androidx.compose.material3.Icon(Icons.Rounded.DeveloperMode, contentDescription = null) },
        title = { Text(stringResource(R.string.phone_dev_title)) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(stringResource(if (enabled) R.string.phone_dev_guide_on else R.string.phone_dev_guide_off))
                if (!enabled) {
                    Text(stringResource(R.string.phone_dev_step_1))
                    Text(stringResource(R.string.phone_dev_step_2))
                    Text(stringResource(R.string.phone_dev_step_3))
                    OutlinedButton(onClick = { open(Settings.ACTION_DEVICE_INFO_SETTINGS) }, modifier = Modifier.fillMaxWidth()) {
                        Text(stringResource(R.string.phone_dev_open_about))
                    }
                }
                Text(stringResource(R.string.phone_dev_where), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        },
        confirmButton = {
            TextButton(onClick = { open(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS) }) {
                Text(stringResource(R.string.phone_dev_open))
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_close)) } },
    )
}
