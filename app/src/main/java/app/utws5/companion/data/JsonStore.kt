package app.utws5.companion.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.KSerializer
import kotlinx.serialization.json.Json
import java.io.File

/**
 * Kleiner Zustands-Speicher: ein Objekt als JSON-Datei, im Speicher als [StateFlow].
 * Der aktuelle Wert ist jederzeit synchron lesbar (wichtig für BroadcastReceiver und den
 * Verbindungsaufbau); geschrieben wird verzögert und gebündelt, damit ein gezogener Regler
 * nicht pro Schritt die Datei neu schreibt.
 */
class JsonStore<T>(
    private val file: File,
    private val serializer: KSerializer<T>,
    default: T,
    scope: CoroutineScope,
) {
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true; prettyPrint = true }
    private val loaded: T? = load()
    private val _state = MutableStateFlow(loaded ?: default)
    val state: StateFlow<T> = _state
    val value: T get() = _state.value

    init {
        scope.launch(Dispatchers.IO) {
            // Geschrieben wird alles, was vom Stand auf der Platte abweicht – auch eine Änderung,
            // die noch vor dem Start dieses Sammlers kam (Migration beim App-Start).
            var saved = loaded
            _state.collectLatest {
                if (it == saved) return@collectLatest
                delay(250)
                val tmp = File(file.parentFile, file.name + ".tmp")
                tmp.writeText(json.encodeToString(serializer, it))
                tmp.renameTo(file)
                saved = it
            }
        }
    }

    fun update(transform: (T) -> T) = _state.update(transform)

    private fun load(): T? = try {
        if (file.exists()) json.decodeFromString(serializer, file.readText()) else null
    } catch (e: Exception) {
        null
    }
}
