package app.utws5.companion.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import androidx.core.content.ContextCompat
import app.utws5.companion.data.JsonStore
import app.utws5.companion.data.Settings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * Regeln für das Merken der Codec-Wahl. [saved] ist die Wahl des Nutzers, [seen] der zuletzt gelesene
 * Stand dieser Verbindung. Nur was sich *innerhalb* einer Verbindung ändert, hat der Nutzer gewählt;
 * was beim Verbinden herauskommt, hat Android ausgehandelt und darf die Wahl nicht überschreiben.
 */
data class CodecMemory(val saved: PhoneCodecConfig?, val seen: PhoneCodecConfig?) {
    /** Neuer Messwert in einer laufenden Verbindung. */
    fun observed(current: PhoneCodecConfig): CodecMemory = when {
        saved == null -> CodecMemory(current, current)
        seen == null -> copy(seen = current)
        seen != current -> CodecMemory(current, current)
        else -> this
    }

    /** Was nach dem Verbinden zu setzen ist, oder null: nichts gemerkt, schon richtig oder gerade nicht möglich. */
    fun toRestore(state: PhoneCodecState.Ready): PhoneCodecConfig? {
        val wanted = saved ?: return null
        if (state.current.sameChoice(wanted)) return null
        val able = state.selectable.find { it.codecType == wanted.codecType } ?: return null
        // 0 heißt „offen“: Was Telefon und Verstärker nicht mehr gemeinsam können, wählt der Stack.
        return wanted.copy(
            sampleRate = wanted.sampleRate and able.sampleRate,
            bitsPerSample = wanted.bitsPerSample and able.bitsPerSample,
            channelMode = wanted.channelMode and able.channelMode,
        )
    }
}

/** Entspricht die geltende Einstellung dem Wunsch? Offene Werte (0) im Wunsch zählen nicht. */
fun PhoneCodecConfig.sameChoice(wanted: PhoneCodecConfig): Boolean =
    codecType == wanted.codecType &&
        (wanted.sampleRate == 0 || sampleRate == wanted.sampleRate) &&
        (wanted.bitsPerSample == 0 || bitsPerSample == wanted.bitsPerSample) &&
        (wanted.channelMode == 0 || channelMode == wanted.channelMode) &&
        (wanted.codecSpecific1 == 0L || codecSpecific1 == wanted.codecSpecific1)

/**
 * Merkt sich die Codec-Wahl des Telefons und setzt sie bei jeder neuen Audioverbindung wieder.
 * Änderungen in den Entwickleroptionen bemerkt die App sofort, solange ihr Prozess läuft, sonst beim
 * nächsten Öffnen während derselben Verbindung.
 */
class PhoneCodecKeeper(
    context: Context,
    private val scope: CoroutineScope,
    private val settings: JsonStore<Settings>,
    private val codecs: PhoneCodecs,
) {
    private val lock = Mutex()

    init {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                scope.launch { read() }
            }
        }
        ContextCompat.registerReceiver(context, receiver, IntentFilter(ACTION_CODEC_CHANGED), ContextCompat.RECEIVER_EXPORTED)
    }

    private var memory: CodecMemory
        get() = settings.value.let { CodecMemory(it.phoneCodecSaved, it.phoneCodecSeen) }
        set(value) {
            if (value != memory) settings.update { it.copy(phoneCodecSaved = value.saved, phoneCodecSeen = value.seen) }
        }

    /** Liest den Stand und merkt sich eine Änderung. Wartet, solange gerade wiederhergestellt wird. */
    suspend fun read(): PhoneCodecState = lock.withLock {
        val state = codecs.read(settings.value.deviceAddress)
        if (state is PhoneCodecState.Ready) memory = memory.observed(state.current)
        state
    }

    /** Setzt eine Wahl aus der App und liefert den Stand danach, oder null, wenn das System ablehnt. */
    suspend fun choose(config: PhoneCodecConfig): PhoneCodecState? = lock.withLock {
        val address = settings.value.deviceAddress
        if (!codecs.apply(address, config)) return@withLock null
        delay(SETTLE_MS)
        val state = codecs.read(address)
        if (state is PhoneCodecState.Ready && state.current.sameChoice(config)) memory = CodecMemory(state.current, state.current)
        state
    }

    /** Verbindung weg: Der nächste gelesene Stand gehört zu einer neuen und ist keine Wahl des Nutzers. */
    fun disconnected() = settings.update { it.copy(phoneCodecSeen = null) }

    /** Der Verstärker ist neu als Audiogerät verbunden. */
    suspend fun connected() = lock.withLock {
        // Erst vergessen: Bricht das hier ab, gilt der Stand danach nicht fälschlich als Wahl des Nutzers.
        memory = memory.copy(seen = null)
        delay(SETTLE_MS) // der Stack handelt den Codec noch aus
        val address = settings.value.deviceAddress
        var state = codecs.read(address)
        if (settings.value.restorePhoneCodec) {
            repeat(ATTEMPTS) {
                val wanted = (state as? PhoneCodecState.Ready)?.let(memory::toRestore) ?: return@repeat
                if (!codecs.apply(address, wanted)) return@repeat
                delay(SETTLE_MS)
                state = codecs.read(address)
            }
        }
        (state as? PhoneCodecState.Ready)?.let { memory = memory.observed(it.current) }
        Unit
    }

    private companion object {
        /** Bekannter Broadcast des A2DP-Dienstes; die Konstante ist nicht Teil der öffentlichen API. */
        const val ACTION_CODEC_CHANGED = "android.bluetooth.a2dp.profile.action.CODEC_CONFIG_CHANGED"
        const val SETTLE_MS = 1500L
        const val ATTEMPTS = 2
    }
}
