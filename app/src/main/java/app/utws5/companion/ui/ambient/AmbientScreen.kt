package app.utws5.companion.ui.ambient

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Autorenew
import androidx.compose.material.icons.rounded.RecordVoiceOver
import androidx.compose.material.icons.rounded.Hearing
import androidx.compose.material.icons.rounded.HearingDisabled
import androidx.compose.material.icons.rounded.Link
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material.icons.rounded.TouchApp
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.utws5.companion.R
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.components.Group
import app.utws5.companion.ui.components.Screen
import app.utws5.companion.ui.components.SwitchRow
import app.utws5.companion.ui.components.ValueSlider
import kotlin.math.roundToInt

@Composable
fun AmbientScreen(viewModel: AppViewModel) {
    val device by viewModel.device.collectAsStateWithLifecycle()
    val settings by viewModel.settings.collectAsStateWithLifecycle()

    // Verbunden zählt der echte Gerätepegel (der Hardware-Knopf kann ihn ändern), sonst der Wunsch aus der App.
    val actual = device.ambientLevel ?: if (settings.ambientEnabled) settings.ambientLevel else 0
    val on = actual > 0
    val level = if (on) actual else settings.ambientLevel

    Screen(title = stringResource(R.string.ambient_title)) {
        Surface(
            checked = on,
            onCheckedChange = viewModel::setAmbientEnabled,
            shape = RoundedCornerShape(36.dp),
            color = if (on) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceBright,
            contentColor = if (on) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurface,
        ) {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 28.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(18.dp),
            ) {
                Icon(if (on) Icons.Rounded.Hearing else Icons.Rounded.HearingDisabled, contentDescription = null, modifier = Modifier.size(36.dp))
                Column(Modifier.weight(1f)) {
                    Text(stringResource(R.string.ambient_switch), style = MaterialTheme.typography.titleLarge)
                    Text(
                        stringResource(if (on) R.string.ambient_switch_on else R.string.ambient_switch_off),
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
                Switch(checked = on, onCheckedChange = null)
            }
        }

        Surface(shape = RoundedCornerShape(28.dp), color = MaterialTheme.colorScheme.surfaceBright) {
            Column(Modifier.padding(start = 20.dp, end = 20.dp, top = 20.dp, bottom = 12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(
                            stringResource(R.string.ambient_level),
                            style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(level.toString(), style = MaterialTheme.typography.displayMedium)
                            Text(
                                stringResource(R.string.ambient_level_of, Utws5.AMBIENT_MAX),
                                style = MaterialTheme.typography.titleLarge,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(bottom = 6.dp),
                            )
                        }
                    }
                    FilledTonalIconButton(onClick = { viewModel.setAmbientLevel(level - 1) }, enabled = level > 1) {
                        Icon(Icons.Rounded.Remove, contentDescription = stringResource(R.string.action_decrease))
                    }
                    Spacer(Modifier.size(8.dp))
                    FilledTonalIconButton(onClick = { viewModel.setAmbientLevel(level + 1) }, enabled = level < Utws5.AMBIENT_MAX) {
                        Icon(Icons.Rounded.Add, contentDescription = stringResource(R.string.action_increase))
                    }
                }
                ValueSlider(
                    value = level.toFloat(),
                    onValueChange = { viewModel.setAmbientLevel(it.roundToInt()) },
                    valueRange = 1f..Utws5.AMBIENT_MAX.toFloat(),
                    steps = Utws5.AMBIENT_MAX - 2,
                )
                Text(
                    stringResource(R.string.ambient_level_hint),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(bottom = 8.dp),
                )
            }
        }

        Group(title = stringResource(R.string.ambient_group_behavior)) {
            item {
                SwitchRow(
                    icon = Icons.Rounded.Autorenew,
                    title = stringResource(R.string.ambient_reapply),
                    subtitle = stringResource(R.string.ambient_reapply_hint),
                    checked = settings.autoReapply,
                ) { on -> viewModel.updateSettings { it.copy(autoReapply = on) } }
            }
            item {
                SwitchRow(
                    icon = Icons.Rounded.TouchApp,
                    title = stringResource(R.string.ambient_button_remap),
                    subtitle = stringResource(R.string.ambient_button_remap_hint),
                    checked = settings.buttonRemap,
                ) { on -> viewModel.updateSettings { it.copy(buttonRemap = on, keepConnected = it.keepConnected || on) } }
            }
        }

        Group(title = stringResource(R.string.ambient_group_background)) {
            item {
                SwitchRow(
                    icon = Icons.Rounded.Link,
                    title = stringResource(R.string.ambient_keep_connected),
                    subtitle = stringResource(R.string.ambient_keep_connected_hint),
                    checked = settings.keepConnected,
                ) { on -> viewModel.updateSettings { it.copy(keepConnected = on, buttonRemap = it.buttonRemap && on) } }
            }
            item {
                SwitchRow(
                    icon = Icons.Rounded.RecordVoiceOver,
                    title = stringResource(R.string.ambient_keep_alive),
                    subtitle = stringResource(R.string.ambient_keep_alive_hint),
                    checked = settings.keepAlive,
                ) { on -> viewModel.updateSettings { it.copy(keepAlive = on) } }
            }
        }
    }
}
