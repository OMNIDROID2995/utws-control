package app.utws5.companion.service

import android.bluetooth.BluetoothA2dp
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothProfile
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.content.IntentCompat
import app.utws5.companion.CompanionApp
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** Der UTWS5 ist als Audiogerät verbunden: die gemerkte Codec-Wahl des Telefons wieder einstellen. */
class AudioConnectReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != BluetoothA2dp.ACTION_CONNECTION_STATE_CHANGED) return
        val device = IntentCompat.getParcelableExtra(intent, BluetoothDevice.EXTRA_DEVICE, BluetoothDevice::class.java) ?: return
        val container = (context.applicationContext as CompanionApp).container
        if (!device.address.equals(container.settings.value.deviceAddress, ignoreCase = true)) return

        if (intent.getIntExtra(BluetoothProfile.EXTRA_STATE, -1) != BluetoothProfile.STATE_CONNECTED) {
            container.phoneCodecKeeper.disconnected()
            return
        }

        val pending = goAsync()
        container.scope.launch {
            try {
                // Android erlaubt einem Empfänger höchstens zehn Sekunden.
                withTimeoutOrNull(9000) { container.phoneCodecKeeper.connected() }
            } finally {
                pending.finish()
            }
        }
    }
}
