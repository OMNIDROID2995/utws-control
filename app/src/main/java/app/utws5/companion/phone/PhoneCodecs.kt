package app.utws5.companion.phone

import android.annotation.SuppressLint
import android.bluetooth.BluetoothA2dp
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothCodecConfig
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.companion.AssociationRequest
import android.companion.BluetoothDeviceFilter
import android.companion.CompanionDeviceManager
import android.content.Context
import android.content.IntentSender
import android.content.pm.PackageManager
import android.database.ContentObserver
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import java.lang.reflect.InvocationTargetException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.Serializable

/** Eine A2DP-Codec-Einstellung des Telefons; die Werte sind die Konstanten aus `BluetoothCodecConfig`. */
@Serializable
data class PhoneCodecConfig(
    val codecType: Int,
    /** Bitmaske; in der aktiven Einstellung genau ein Bit, in den Fähigkeiten alle wählbaren. */
    val sampleRate: Int,
    val bitsPerSample: Int,
    val channelMode: Int,
    /** Bei LDAC die Qualität: 1000 = 990 kbit/s, 1001 = 660, 1002 = 330, 1003 = adaptiv; 0 = Vorgabe. */
    val codecSpecific1: Long,
)

sealed interface PhoneCodecState {
    /** Noch nicht abgefragt. */
    data object Unknown : PhoneCodecState

    /** Bluetooth aus, keine Berechtigung, oder der Hörer ist nicht als Audiogerät verbunden. */
    data object NotConnected : PhoneCodecState

    /**
     * Das System hat den Zugriff verweigert.
     * @param canAssociate eine Verknüpfung als Begleitgerät ist möglich und noch nicht eingerichtet
     */
    data class Denied(val canAssociate: Boolean) : PhoneCodecState

    /** Diese Android-Version bietet die Schnittstelle so nicht an. */
    data object Unsupported : PhoneCodecState

    data class Ready(
        val current: PhoneCodecConfig,
        /** Was Telefon und Hörer gemeinsam können, je Codec ein Eintrag. */
        val selectable: List<PhoneCodecConfig>,
    ) : PhoneCodecState
}

/**
 * Liest und ändert, was sonst in den Entwickleroptionen unter „Bluetooth-Audio-Codec“ steht.
 *
 * Diese Einstellungen sind keine Systemeinstellungen, die man schreiben könnte, sondern Aufrufe
 * am A2DP-Dienst: `BluetoothA2dp.getCodecStatus` und `setCodecConfigPreference`. Beide sind für
 * normale Apps nicht Teil der öffentlichen API und werden hier über Reflection erreicht.
 * Stand der AOSP-Quellen:
 *
 *  - Android 10–12: versteckt, aber nur durch die Bluetooth-Berechtigung geschützt.
 *  - Android 13: System-API; der Dienst prüft in der ersten Fassung nur die Bluetooth-Berechtigung.
 *  - Android 14–17: ohne Systemberechtigung nur, wenn die App per `CompanionDeviceManager` mit
 *    dem Gerät verknüpft ist (einmalige Rückfrage des Systems).
 *
 * Hersteller können das enger fassen. Deshalb gilt hier nur, was der Aufruf tatsächlich ergibt:
 * Verweigert das System, meldet [read] das ehrlich als [PhoneCodecState.Denied] oder
 * [PhoneCodecState.Unsupported], und die App verweist auf die Entwickleroptionen.
 */
class PhoneCodecs(private val context: Context) {
    private val adapter: BluetoothAdapter? get() = context.getSystemService(BluetoothManager::class.java)?.adapter
    private var proxy: BluetoothA2dp? = null

    /**
     * Sind die Entwickleroptionen sicher eingeschaltet? Lesbar ohne Berechtigung und unabhängig vom
     * Verstärker. `false` heißt nur „nicht erkannt“: Nicht jedes Telefon führt den Wert zuverlässig.
     * USB-Debugging gibt es nur mit eingeschalteten Entwickleroptionen und zählt deshalb mit.
     */
    fun developerOptionsEnabled(): Boolean = DEVELOPER_KEYS.any { key ->
        try {
            Settings.Global.getInt(context.contentResolver, key, 0) != 0
        } catch (e: RuntimeException) {
            false
        }
    }

    /** Meldet Änderungen der Entwickleroptionen, solange der Flow gesammelt wird; beginnt mit dem jetzigen Stand. */
    fun developerOptions(): Flow<Boolean> = callbackFlow {
        val observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
            override fun onChange(selfChange: Boolean) {
                trySend(developerOptionsEnabled())
            }
        }
        DEVELOPER_KEYS.forEach { context.contentResolver.registerContentObserver(Settings.Global.getUriFor(it), false, observer) }
        trySend(developerOptionsEnabled())
        awaitClose { context.contentResolver.unregisterContentObserver(observer) }
    }.distinctUntilChanged()

    private suspend fun a2dp(): BluetoothA2dp? {
        proxy?.let { return it }
        val adapter = adapter ?: return null
        val result = CompletableDeferred<BluetoothA2dp?>()
        val listener = object : BluetoothProfile.ServiceListener {
            override fun onServiceConnected(profile: Int, service: BluetoothProfile) {
                result.complete(service as? BluetoothA2dp)
            }

            override fun onServiceDisconnected(profile: Int) {
                proxy = null
            }
        }
        val requested = try {
            adapter.getProfileProxy(context, listener, BluetoothProfile.A2DP)
        } catch (e: SecurityException) {
            false
        }
        if (!requested) return null
        return withTimeoutOrNull(3000) { result.await() }?.also { proxy = it }
    }

    fun close() {
        val service = proxy ?: return
        proxy = null
        runCatching { adapter?.closeProfileProxy(BluetoothProfile.A2DP, service) }
    }

    @SuppressLint("MissingPermission")
    private suspend fun connectedDevice(address: String): Pair<BluetoothA2dp, BluetoothDevice>? {
        val adapter = adapter ?: return null
        if (!BluetoothAdapter.checkBluetoothAddress(address.uppercase())) return null
        val service = a2dp() ?: return null
        return try {
            if (!adapter.isEnabled) return null
            val device = adapter.getRemoteDevice(address.uppercase())
            if (service.getConnectionState(device) != BluetoothProfile.STATE_CONNECTED) null else service to device
        } catch (e: SecurityException) {
            null
        }
    }

    /** Aktuelle Codec-Einstellung des Telefons für den Hörer. */
    suspend fun read(address: String?): PhoneCodecState = withContext(Dispatchers.Default) {
        val (service, device) = address?.let { connectedDevice(it) } ?: return@withContext PhoneCodecState.NotConnected
        try {
            val status = BluetoothA2dp::class.java.getMethod("getCodecStatus", BluetoothDevice::class.java).invoke(service, device)
                ?: return@withContext PhoneCodecState.NotConnected
            val current = status.javaClass.getMethod("getCodecConfig").invoke(status)?.let(::toConfig)
                ?: return@withContext PhoneCodecState.NotConnected
            val selectable = items(status.javaClass.getMethod("getCodecsSelectableCapabilities").invoke(status)).mapNotNull(::toConfig)
            PhoneCodecState.Ready(current, selectable)
        } catch (e: InvocationTargetException) {
            if (e.targetException is SecurityException) denied(address) else PhoneCodecState.Unsupported
        } catch (e: SecurityException) {
            denied(address)
        } catch (e: ReflectiveOperationException) {
            PhoneCodecState.Unsupported
        } catch (e: RuntimeException) {
            PhoneCodecState.Unsupported
        }
    }

    /**
     * Setzt die gewünschte Einstellung. Ob sie gilt, zeigt erst das erneute Lesen: Der Stack
     * handelt den Codec neu aus und kann den Wunsch verwerfen.
     * @return false, wenn das System den Aufruf abgelehnt hat
     */
    suspend fun apply(address: String?, wanted: PhoneCodecConfig): Boolean = withContext(Dispatchers.Default) {
        val (service, device) = address?.let { connectedDevice(it) } ?: return@withContext false
        try {
            val config = build(wanted)
            BluetoothA2dp::class.java
                .getMethod("setCodecConfigPreference", BluetoothDevice::class.java, Class.forName(CONFIG_CLASS))
                .invoke(service, device, config)
            true
        } catch (e: ReflectiveOperationException) {
            false
        } catch (e: RuntimeException) {
            false
        }
    }

    private fun denied(address: String): PhoneCodecState = PhoneCodecState.Denied(canAssociate = canAssociate() && !isAssociated(address))

    private fun items(value: Any?): List<Any> = when (value) {
        is List<*> -> value.filterNotNull() // ab Android 13
        is Array<*> -> value.filterNotNull() // bis Android 12
        else -> emptyList()
    }

    private fun toConfig(config: Any): PhoneCodecConfig? = try {
        val type = config.javaClass
        PhoneCodecConfig(
            codecType = type.getMethod("getCodecType").invoke(config) as Int,
            sampleRate = type.getMethod("getSampleRate").invoke(config) as Int,
            bitsPerSample = type.getMethod("getBitsPerSample").invoke(config) as Int,
            channelMode = type.getMethod("getChannelMode").invoke(config) as Int,
            codecSpecific1 = type.getMethod("getCodecSpecific1").invoke(config) as Long,
        )
    } catch (e: ReflectiveOperationException) {
        null
    } catch (e: ClassCastException) {
        null
    }

    /** Höchste Priorität, damit der Stack genau diesen Codec nimmt – so macht es auch die Einstellungen-App. */
    private fun build(wanted: PhoneCodecConfig): Any =
        if (Build.VERSION.SDK_INT >= 33) {
            @Suppress("DEPRECATION")
            BluetoothCodecConfig.Builder()
                .setCodecType(wanted.codecType)
                .setCodecPriority(CODEC_PRIORITY_HIGHEST)
                .setSampleRate(wanted.sampleRate)
                .setBitsPerSample(wanted.bitsPerSample)
                .setChannelMode(wanted.channelMode)
                .setCodecSpecific1(wanted.codecSpecific1)
                .build()
        } else {
            // Bis Android 12 gibt es nur den versteckten Konstruktor.
            Class.forName(CONFIG_CLASS).getConstructor(
                Int::class.javaPrimitiveType, Int::class.javaPrimitiveType, Int::class.javaPrimitiveType,
                Int::class.javaPrimitiveType, Int::class.javaPrimitiveType,
                Long::class.javaPrimitiveType, Long::class.javaPrimitiveType, Long::class.javaPrimitiveType, Long::class.javaPrimitiveType,
            ).newInstance(
                wanted.codecType, CODEC_PRIORITY_HIGHEST, wanted.sampleRate, wanted.bitsPerSample, wanted.channelMode,
                wanted.codecSpecific1, 0L, 0L, 0L,
            )
        }

    // ------------------------------------------------------------------ Verknüpfung als Begleitgerät

    private val companions: CompanionDeviceManager?
        get() = if (canAssociate()) context.getSystemService(CompanionDeviceManager::class.java) else null

    fun canAssociate(): Boolean = context.packageManager.hasSystemFeature(PackageManager.FEATURE_COMPANION_DEVICE_SETUP)

    fun isAssociated(address: String): Boolean = try {
        val manager = companions
        when {
            manager == null -> false
            Build.VERSION.SDK_INT >= 33 -> manager.myAssociations.any { it.deviceMacAddress?.toString().equals(address, ignoreCase = true) }
            else -> @Suppress("DEPRECATION") manager.associations.any { it.equals(address, ignoreCase = true) }
        }
    } catch (e: RuntimeException) {
        false
    }

    /**
     * Bittet das System, die App mit dem Hörer zu verknüpfen. Das System zeigt dazu eine eigene
     * Rückfrage; [onPrompt] bekommt den Auftrag, der sie öffnet.
     */
    fun associate(address: String, onPrompt: (IntentSender) -> Unit, onFailure: () -> Unit) {
        val manager = companions
        if (manager == null) {
            onFailure()
            return
        }
        val request = AssociationRequest.Builder()
            .addDeviceFilter(BluetoothDeviceFilter.Builder().setAddress(address.uppercase()).build())
            .setSingleDevice(true)
            .build()
        val callback = object : CompanionDeviceManager.Callback() {
            @Deprecated("bis Android 12")
            override fun onDeviceFound(chooserLauncher: IntentSender) = onPrompt(chooserLauncher)

            override fun onAssociationPending(intentSender: IntentSender) = onPrompt(intentSender)

            override fun onFailure(error: CharSequence?) = onFailure()
        }
        try {
            manager.associate(request, callback, null)
        } catch (e: RuntimeException) {
            onFailure()
        }
    }

    companion object {
        const val CODEC_SBC = 0
        const val CODEC_AAC = 1
        const val CODEC_APTX = 2
        const val CODEC_APTX_HD = 3
        const val CODEC_LDAC = 4
        const val CODEC_LC3 = 5
        const val CODEC_OPUS = 6
        private val DEVELOPER_KEYS = listOf(Settings.Global.DEVELOPMENT_SETTINGS_ENABLED, Settings.Global.ADB_ENABLED)
        private const val CODEC_PRIORITY_HIGHEST = 1000 * 1000
        private const val CONFIG_CLASS = "android.bluetooth.BluetoothCodecConfig"

        /** Bits der Abtastraten in aufsteigender Reihenfolge, mit dem Wert in Hz. */
        val SAMPLE_RATES = listOf(0x01 to 44_100, 0x02 to 48_000, 0x04 to 88_200, 0x08 to 96_000, 0x10 to 176_400, 0x20 to 192_000)
        val BITS_PER_SAMPLE = listOf(0x01 to 16, 0x02 to 24, 0x04 to 32)
        const val CHANNEL_MONO = 0x01
        const val CHANNEL_STEREO = 0x02

        const val LDAC_QUALITY_HIGH = 1000L
        const val LDAC_QUALITY_MID = 1001L
        const val LDAC_QUALITY_LOW = 1002L
        const val LDAC_QUALITY_ADAPTIVE = 1003L
        val LDAC_QUALITIES = listOf(LDAC_QUALITY_ADAPTIVE, LDAC_QUALITY_HIGH, LDAC_QUALITY_MID, LDAC_QUALITY_LOW)
    }
}
