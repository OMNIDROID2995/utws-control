package app.utws5.companion.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.IBinder
import app.utws5.companion.CompanionApp
import app.utws5.companion.MainActivity
import app.utws5.companion.R
import app.utws5.companion.device.ConnectionState
import app.utws5.companion.device.DeviceState
import app.utws5.companion.ui.AppLocale
import app.utws5.companion.ui.activeCodecLabel
import android.os.Build
import kotlinx.coroutines.Job
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch

/**
 * Vordergrunddienst, der die GAIA-Verbindung ohne sichtbare App trägt. Zwei Aufgaben:
 *
 *  - Nach dem Einschalten des UTWS5 ([BluetoothConnectReceiver]) verbinden, damit der Controller
 *    den Ambient-Wunschpegel nachsetzt. Ohne weitere Optionen beendet er sich danach wieder.
 *  - Mit „Verbindung halten“ oder „Sprachoptimiertes Profil halten“ bleibt er, solange das Gerät da ist:
 *    nur so lassen sich Knopfdrücke mitlesen und der Dauer-Stream spielen.
 */
class ConnectionService : Service() {
    private val scope = MainScope()
    private val keepAlive = KeepAlivePlayer()
    private var observer: Job? = null

    private val container get() = (application as CompanionApp).container

    override fun attachBaseContext(newBase: Context) {
        val stored = (newBase.applicationContext as? CompanionApp)?.container?.settings?.value?.language
        super.attachBaseContext(AppLocale.wrap(newBase, stored))
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_DISCONNECT) {
            container.controller.setServiceHold(false)
            container.controller.disconnect()
            stopSelf()
            return START_NOT_STICKY
        }

        createChannel()
        startForeground(NOTIFICATION_ID, buildNotification(container.controller.state.value), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        container.controller.setServiceHold(true)
        if (!container.controller.connect(retries = 4, auto = true)) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (observer == null) observer = scope.launch { observe() }
        return START_NOT_STICKY
    }

    private suspend fun observe() {
        val notifications = getSystemService(NotificationManager::class.java)
        combine(container.controller.state, container.settings.state) { device, settings -> device to settings }
            .collect { (device, settings) ->
                when (device.connection) {
                    ConnectionState.CONNECTING -> Unit
                    ConnectionState.DISCONNECTED -> stopSelf()
                    ConnectionState.CONNECTED -> {
                        // Bis hierhin hat der Controller den Ambient-Pegel schon nachgesetzt.
                        if (!settings.keepConnected && !settings.keepAlive) {
                            stopSelf()
                            return@collect
                        }
                        keepAlive.setEnabled(settings.keepAlive)
                    }
                }
                notifications.notify(NOTIFICATION_ID, buildNotification(device))
            }
    }

    override fun onDestroy() {
        keepAlive.setEnabled(false)
        container.controller.setServiceHold(false)
        scope.cancel()
        super.onDestroy()
    }

    private fun createChannel() {
        val channel = NotificationChannel(CHANNEL_ID, getString(R.string.notification_channel), NotificationManager.IMPORTANCE_LOW)
        channel.setShowBadge(false)
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    /** Titel: Gerätename. Text: Akku links/rechts und der gerade verwendete Codec; aufgeklappt zusätzlich Ambient. */
    private fun buildNotification(device: DeviceState): Notification {
        val name = device.name ?: getString(R.string.device_fallback_name)
        val ambient = if ((device.ambientLevel ?: 0) > 0) getString(R.string.notification_ambient_on, device.ambientLevel) else getString(R.string.notification_ambient_off)
        val text = when {
            device.restarting -> getString(R.string.status_restarting)
            !device.isConnected -> getString(R.string.status_connecting)
            else -> {
                val left = device.batteryLeft?.let { getString(R.string.percent, it) } ?: getString(R.string.value_unknown)
                val right = device.batteryRight?.let { getString(R.string.percent, it) } ?: getString(R.string.value_unknown)
                getString(R.string.notification_status, left, right, getString(R.string.notification_codec, activeCodecLabel(this, device.activeCodec)))
            }
        }
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val disconnect = PendingIntent.getService(
            this, 1, Intent(this, ConnectionService::class.java).setAction(ACTION_DISCONNECT), PendingIntent.FLAG_IMMUTABLE,
        )
        val builder = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_earhooks)
            .setContentTitle(name)
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(Notification.Action.Builder(null, getString(R.string.action_disconnect), disconnect).build())
        if (device.isConnected) builder.setStyle(Notification.BigTextStyle().bigText(text + "\n" + ambient))
        return builder.build()
    }

    companion object {
        private const val CHANNEL_ID = "connection"
        private const val NOTIFICATION_ID = 1
        private const val ACTION_DISCONNECT = "app.utws5.companion.DISCONNECT"

        /** Bis Android 11 genügt die Berechtigung aus dem Manifest; ab Android 12 muss der Nutzer zustimmen. */
        fun hasBluetoothPermission(context: Context): Boolean =
            Build.VERSION.SDK_INT < 31 || context.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED

        /** Der Diensttyp `connectedDevice` setzt die Bluetooth-Berechtigung voraus; ohne sie gar nicht erst starten. */
        fun start(context: Context) {
            if (!hasBluetoothPermission(context)) return
            context.startForegroundService(Intent(context, ConnectionService::class.java))
        }
    }
}
