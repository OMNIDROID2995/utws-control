package app.utws5.companion

import android.app.Application
import app.utws5.companion.data.JsonStore
import app.utws5.companion.data.ProfileLibrary
import app.utws5.companion.data.Settings
import app.utws5.companion.device.ConnectionState
import app.utws5.companion.device.FakeMemory
import app.utws5.companion.device.FakeUtws5
import app.utws5.companion.device.NameExt
import app.utws5.companion.device.RawBand
import app.utws5.companion.device.Utws5Controller
import app.utws5.companion.eq.AutoEqRepository
import app.utws5.companion.gaia.RfcommTransport
import app.utws5.companion.phone.PhoneCodecKeeper
import app.utws5.companion.phone.PhoneCodecs
import app.utws5.companion.sync.SyncManager
import kotlinx.coroutines.MainScope
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json
import java.io.File
import java.util.UUID

class CompanionApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
    }
}

/** Die wenigen langlebigen Objekte der App, von Hand verdrahtet. */
class AppContainer(app: Application) {
    val scope = MainScope()
    val settings = JsonStore(File(app.filesDir, "settings.json"), Settings.serializer(), Settings(), scope).also { store ->
        store.update { it.migrated { UUID.randomUUID().toString() } }
    }
    val profiles = JsonStore(File(app.filesDir, "profiles.json"), ProfileLibrary.serializer(), ProfileLibrary(), scope).also { store ->
        store.update { it.pruned(System.currentTimeMillis()) }
    }

    /** Nur in Debug-Builds und nur über den Startparameter von [MainActivity] gesetzt – für Bildschirmfotos im Emulator. */
    private var simulated: FakeMemory? = null

    val controller = Utws5Controller(settings, scope, { config ->
        simulated?.let(::FakeUtws5) ?: RfcommTransport(app, config.deviceAddress!!)
    })
    val autoEq = AutoEqRepository(app.cacheDir)
    val sync = SyncManager(app, scope, settings, profiles)
    val phoneCodecs = PhoneCodecs(app)
    val phoneCodecKeeper = PhoneCodecKeeper(app, scope, settings, phoneCodecs)

    private var startAnimationPending = true

    /** Nur beim ersten Öffnen nach einem echten Neustart – nicht, wenn die App schon im Hintergrund verbunden ist. */
    fun takeStartAnimation(): Boolean {
        val play = startAnimationPending && controller.state.value.connection == ConnectionState.DISCONNECTED
        startAnimationPending = false
        return play
    }

    init {
        // Das Wörterbuch für lange Preset-Namen (223 kB) wird erst gelesen, wenn ein langer Name vorkommt.
        NameExt.dictionarySource = {
            app.assets.open("nameext2_dict.json").use { stream ->
                Json.decodeFromString(ListSerializer(String.serializer()), stream.readBytes().decodeToString())
            }
        }
    }

    /** Ersetzt die Bluetooth-Verbindung durch ein simuliertes Gerät. Wirkt nur in Debug-Builds. */
    fun useSimulatedDevice() {
        if (!BuildConfig.DEBUG || simulated != null) return
        simulated = FakeMemory().apply {
            // Etwas Inhalt, damit die Seiten nicht leer aussehen.
            val curve = listOf(-20, 15, 30, 0, -25, -40, 10, 35, 20, -15)
            bands[1].indices.forEach { i -> bands[1][i] = RawBand(curve[i], bands[1][i].freq, 141, if (i == 0) 1 else 0) }
            master[1] = -35
            names[1] = "Hexa".toByteArray()
        }
        settings.update { if (it.deviceAddress == null) it.copy(deviceAddress = "00:11:22:33:44:55", deviceName = "FIIO UTWS5") else it }
    }
}
