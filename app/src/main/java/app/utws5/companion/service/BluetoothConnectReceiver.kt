package app.utws5.companion.service

import android.bluetooth.BluetoothDevice
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.content.IntentCompat
import app.utws5.companion.CompanionApp

/**
 * Der UTWS5 hat sich mit dem Telefon verbunden (eingeschaltet, aus dem Case genommen). Weil er
 * dabei den Ambient-Pegel vergisst, wird jetzt kurz der Dienst gestartet, der ihn nachsetzt.
 */
class BluetoothConnectReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != BluetoothDevice.ACTION_ACL_CONNECTED) return
        val device = IntentCompat.getParcelableExtra(intent, BluetoothDevice.EXTRA_DEVICE, BluetoothDevice::class.java) ?: return
        val container = (context.applicationContext as CompanionApp).container
        val settings = container.settings.value

        if (!device.address.equals(settings.deviceAddress, ignoreCase = true)) return
        // Der Hörer ist wieder da (eingeschaltet oder neu gekoppelt): Ab jetzt darf wieder von selbst verbunden werden.
        container.controller.allowAutoConnect()
        val reapply = settings.autoReapply && settings.ambientConfigured
        if (reapply || settings.keepConnected || settings.keepAlive) ConnectionService.start(context)
    }
}
