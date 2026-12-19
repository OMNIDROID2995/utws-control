package app.utws5.companion.gaia

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.IOException

/** Byte-Transport unter GAIA: echtes RFCOMM oder das simulierte Gerät der Tests. */
interface GaiaTransport : Closeable {
    @Throws(IOException::class)
    fun open()

    /** Blockiert, bis Daten da sind. Liefert -1 am Ende des Stroms. */
    @Throws(IOException::class)
    fun read(buffer: ByteArray): Int

    @Throws(IOException::class)
    fun write(bytes: ByteArray)
}

enum class LinkError {
    NO_ADAPTER, BLUETOOTH_OFF, NO_PERMISSION, NO_DEVICE, CONNECT_FAILED, HANDSHAKE_FAILED, LINK_LOST,

    /** Der Handshake klappt, aber der FiiO-Teil der Firmware beantwortet nichts (Ready-Check gescheitert). */
    NOT_RESPONDING,
}

/** Die Verbindung selbst ist weg oder kam nicht zustande. */
class LinkException(val reason: LinkError, cause: Throwable? = null) : IOException(reason.name, cause)

/** Das Gerät hat einen einzelnen Befehl abgelehnt oder nicht beantwortet; die Verbindung steht noch. */
class GaiaCommandException(val commandId: Int, val timeout: Boolean) :
    Exception("cc%02x %s".format(commandId, if (timeout) "ohne Antwort" else "abgelehnt"))

/**
 * Request/Response über GAIA. Es läuft immer nur ein Request gleichzeitig; alles, was nicht
 * zur offenen Anfrage passt, landet als Notification in [notifications] (z. B. `cd25` nach
 * einem Druck auf den Hardware-Knopf).
 */
class GaiaClient(
    private val transport: GaiaTransport,
    private val trace: (String) -> Unit = {},
) {
    private class Pending(
        val vendor: Int,
        val okCommand: Int,
        val errorCommand: Int,
        val isComplete: (ByteArray) -> Boolean,
    ) {
        val data = ByteArrayOutputStream()
        val result = CompletableDeferred<ByteArray?>()
    }

    private val parser = GaiaStreamParser()
    private val mutex = Mutex()
    private val closed = CompletableDeferred<Unit>()

    @Volatile
    private var pending: Pending? = null

    private val _notifications = MutableSharedFlow<GaiaFrame>(
        extraBufferCapacity = 64,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val notifications: SharedFlow<GaiaFrame> = _notifications

    /**
     * Baut die Verbindung auf, startet den Leser und macht den Init-Handshake.
     *
     * Verbindungsaufbau und Lesen blockieren im Bluetooth-Stack und reagieren nicht auf
     * Coroutine-Abbruch. Beides läuft deshalb in [scope] (dem langlebigen App-Scope) und wird
     * über das Schließen des Transports beendet – wer abbricht, muss [close] aufrufen.
     */
    suspend fun open(scope: CoroutineScope) {
        val opening = scope.async(Dispatchers.IO) { runCatching { transport.open() } }
        try {
            opening.await().getOrThrow()
        } catch (e: CancellationException) {
            close()
            throw e
        }
        scope.launch(Dispatchers.IO) { readLoop() }

        // Die FiiO-App eröffnet mit einem v1-Frame "Get API version"; das Gerät antwortet in v3.
        val handshake = GaiaFrame(Utws5.VENDOR_QTIL, 0x0005, version = 1)
        val reply = exchange(handshake, okCommand = 0x8005, errorCommand = -1, timeoutMs = 3000) { true }
        if (reply == null) throw LinkException(LinkError.HANDSHAKE_FAILED)
    }

    /**
     * Schickt `cc<commandId>` und liefert die Payload der Antwort `cd<commandId>`.
     *
     * @param isComplete für Antworten, die das Gerät auf mehrere Frames verteilt (Gerätename).
     * @throws IllegalArgumentException wenn Befehl oder Payload nicht auf der Whitelist stehen
     * @throws GaiaCommandException wenn das Gerät ablehnt oder nicht antwortet
     * @throws LinkException wenn die Verbindung dabei abbricht
     */
    suspend fun request(
        commandId: Int,
        payload: ByteArray = GaiaFrame.EMPTY,
        timeoutMs: Long = 1500,
        isComplete: (ByteArray) -> Boolean = { true },
    ): ByteArray {
        val check = Utws5.ALLOWED[commandId]
        require(check != null) { "Befehl cc%02x steht nicht auf der Whitelist".format(commandId) }
        require(check(payload)) { "cc%02x: Payload %s ist nicht erlaubt".format(commandId, payload.toHex().ifEmpty { "(leer)" }) }
        return send(commandId, payload, timeoutMs, isComplete)
    }

    /**
     * Ausschalten (`cc09 03`) oder Kopplung zurücksetzen (`cc07`). Die Payload liegt fest und kommt
     * nicht vom Aufrufer. Nur auf ausdrücklichen Wunsch des Nutzers aufrufen, nie automatisch.
     */
    suspend fun destructive(commandId: Int, timeoutMs: Long = 2000): ByteArray {
        val payload = Utws5.DESTRUCTIVE[commandId]
        require(payload != null) { "cc%02x ist kein Aktionsbefehl".format(commandId) }
        return send(commandId, payload, timeoutMs) { true }
    }

    /**
     * Antwortet der FiiO-Teil der Firmware? Der Handshake allein sagt das nicht. Fragt den Akku ab
     * (harmlos) und liefert die Antwort, sonst null – dann darf nichts weiter gesendet werden.
     */
    suspend fun readyCheck(tries: Int = 3, timeoutMs: Long = 1000): ByteArray? {
        repeat(tries) {
            try {
                return request(Utws5.GET_BATTERY, timeoutMs = timeoutMs)
            } catch (e: GaiaCommandException) {
                if (!e.timeout) return null
            }
        }
        return null
    }

    private suspend fun send(commandId: Int, payload: ByteArray, timeoutMs: Long, isComplete: (ByteArray) -> Boolean): ByteArray {
        val frame = GaiaFrame(Utws5.VENDOR_FIIO, Utws5.REQUEST or commandId, payload)
        val ok = Utws5.RESPONSE or commandId
        return exchange(frame, ok, ok or Utws5.ERROR_BIT, timeoutMs, isComplete)
            ?: throw GaiaCommandException(commandId, timeout = true)
    }

    private suspend fun exchange(
        frame: GaiaFrame,
        okCommand: Int,
        errorCommand: Int,
        timeoutMs: Long,
        isComplete: (ByteArray) -> Boolean,
    ): ByteArray? = mutex.withLock {
        if (closed.isCompleted) throw LinkException(LinkError.LINK_LOST)
        val request = Pending(frame.vendor, okCommand, errorCommand, isComplete)
        pending = request
        try {
            trace("OUT ${frame.toHex()}")
            withContext(Dispatchers.IO) {
                try {
                    transport.write(frame.encode())
                } catch (e: IOException) {
                    throw LinkException(LinkError.LINK_LOST, e)
                }
            }
            val reply = withTimeoutOrNull(timeoutMs) { request.result.await() }
            if (reply == null && request.result.isCompleted) {
                // Antwort war da, aber als Fehler (cd<id|0x80>) oder die Verbindung ist weg.
                if (closed.isCompleted) throw LinkException(LinkError.LINK_LOST)
                throw GaiaCommandException(okCommand and 0x7F, timeout = false)
            }
            reply
        } finally {
            pending = null
        }
    }

    private fun readLoop() {
        val buffer = ByteArray(1024)
        try {
            while (true) {
                val count = transport.read(buffer)
                if (count < 0) break
                for (frame in parser.feed(buffer, count)) {
                    trace("IN  ${frame.toHex()}")
                    dispatch(frame)
                }
            }
        } catch (_: IOException) {
            // Socket geschlossen oder Gerät außer Reichweite.
        } finally {
            close()
        }
    }

    private fun dispatch(frame: GaiaFrame) {
        val request = pending
        if (request != null && frame.vendor == request.vendor && !request.result.isCompleted) {
            if (frame.command == request.okCommand) {
                request.data.write(frame.payload)
                val collected = request.data.toByteArray()
                if (request.isComplete(collected)) request.result.complete(collected)
                return
            }
            if (frame.command == request.errorCommand) {
                request.result.complete(null)
                return
            }
        }
        _notifications.tryEmit(frame)
    }

    suspend fun awaitClosed() = closed.await()

    fun close() {
        try {
            transport.close()
        } catch (_: IOException) {
        }
        closed.complete(Unit)
        pending?.result?.complete(null)
    }
}
