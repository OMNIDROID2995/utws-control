package app.utws5.companion.ui.device

import android.content.Intent
import android.provider.Settings
import androidx.annotation.StringRes
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Bluetooth
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Headphones
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import app.utws5.companion.R
import app.utws5.companion.gaia.LinkError
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.BondedDevice

/** Auswahl unter den bereits gekoppelten Bluetooth-Geräten; die App koppelt nicht selbst. */
@Composable
fun DevicePickerDialog(viewModel: AppViewModel, selectedAddress: String?, onDismiss: () -> Unit) {
    val devices = remember { viewModel.bondedDevices() }
    val context = LocalContext.current
    AlertDialog(
        onDismissRequest = onDismiss,
        icon = { Icon(Icons.Rounded.Bluetooth, contentDescription = null) },
        title = { Text(stringResource(R.string.picker_title)) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                if (devices.isEmpty()) Text(stringResource(R.string.picker_empty))
                devices.forEach { device ->
                    DeviceRow(device, selected = device.address.equals(selectedAddress, ignoreCase = true)) {
                        viewModel.selectDevice(device)
                        onDismiss()
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) } },
        dismissButton = {
            TextButton(onClick = { context.startActivity(Intent(Settings.ACTION_BLUETOOTH_SETTINGS)) }) {
                Text(stringResource(R.string.picker_open_settings))
            }
        },
    )
}

@Composable
private fun DeviceRow(device: BondedDevice, selected: Boolean, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Icon(Icons.Rounded.Headphones, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Column(Modifier.weight(1f)) {
            Text(device.name, style = MaterialTheme.typography.bodyLarge)
            Text(device.address, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (selected) Icon(Icons.Rounded.Check, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
    }
}

@StringRes
fun linkErrorText(error: LinkError): Int = when (error) {
    LinkError.NO_ADAPTER -> R.string.error_no_adapter
    LinkError.BLUETOOTH_OFF -> R.string.error_bluetooth_off
    LinkError.NO_PERMISSION -> R.string.error_no_permission
    LinkError.NO_DEVICE -> R.string.error_no_device
    LinkError.CONNECT_FAILED -> R.string.error_connect_failed
    LinkError.HANDSHAKE_FAILED -> R.string.error_handshake
    LinkError.LINK_LOST -> R.string.error_link_lost
    LinkError.NOT_RESPONDING -> R.string.error_not_responding
}
