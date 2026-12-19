package app.utws5.companion.sync

import app.utws5.companion.data.ProfileLibrary
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.put
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.Socket

/**
 * Eine Seite des Abgleichs: führt eine Sitzung als Client oder bedient eine als Server.
 *
 * Protokoll (TCP, je eine JSON-Zeile):
 * ```
 * C→S  {"v":1,"id":…,"name":…,"nonce":…}
 * S→C  {"v":1,"id":…,"name":…,"nonce":…}
 * C→S  {"mac":HMAC(K,"c|nc|ns|body"),"body":"<Zustand>"}
 * S→C  {"mac":HMAC(K,"s|nc|ns|body"),"body":"<zusammengeführter Zustand>"}   oder {"error":"auth"}
 * ```
 *
 * @param read liefert die aktuelle Bibliothek
 * @param apply ersetzt sie atomar und gibt das Ergebnis zurück
 */
class SyncEndpoint(
    val id: String,
    val name: String,
    private val key: ByteArray,
    private val read: () -> ProfileLibrary,
    private val apply: ((ProfileLibrary) -> ProfileLibrary) -> ProfileLibrary,
    private val now: () -> Long = System::currentTimeMillis,
) {
    data class Partner(val id: String, val name: String)

    /** Ergebnis einer bedienten Sitzung; [partner] ist null, wenn sich niemand vorgestellt hat. */
    data class Served(val partner: Partner?, val problem: String?)

    /** Stand der Bibliothek nach dem letzten Abgleich (SHA-256 des Zustands), für „nur bei Neuigkeiten“. */
    @Volatile
    var lastDigest: String? = null
        private set

    /** Eine Sitzung als Client über eine bereits verbundene Leitung. */
    @Throws(SyncException::class, IOException::class)
    fun runClient(socket: Socket): Partner {
        socket.soTimeout = SyncProtocol.TIMEOUT_MS
        val input = socket.getInputStream().buffered()
        val output = socket.getOutputStream()
        val nonceC = SyncProtocol.nonce()
        sendLine(output, hello(nonceC))
        val (partner, nonceS) = parseHello(readLine(input))
        val body = SyncProtocol.stateText(read())
        sendLine(output, buildJsonObject {
            put("mac", SyncProtocol.sign(key, "c", nonceC, nonceS, body))
            put("body", body)
        })
        val answer = readLine(input)
        answer.string("error")?.let { error ->
            throw SyncException(if (error == SyncException.AUTH || error == SyncException.VERSION) error else SyncException.FORMAT)
        }
        val theirs = answer.string("body") ?: throw SyncException(SyncException.AUTH)
        if (!SyncProtocol.macEquals(answer.string("mac").orEmpty(), SyncProtocol.sign(key, "s", nonceC, nonceS, theirs))) {
            throw SyncException(SyncException.AUTH)
        }
        mergeIn(theirs)
        return partner
    }

    /** Bedient eine eingehende Sitzung und schließt die Leitung. */
    fun serve(socket: Socket): Served {
        var partner: Partner? = null
        var problem: String? = null
        try {
            socket.use {
                socket.soTimeout = SyncProtocol.TIMEOUT_MS
                val input = socket.getInputStream().buffered()
                val output = socket.getOutputStream()
                val nonceC: String
                try {
                    val (who, nonce) = parseHello(readLine(input))
                    partner = who
                    nonceC = nonce
                } catch (e: SyncException) {
                    sendLine(output, buildJsonObject { put("error", e.reason) })
                    return Served(null, e.reason)
                }
                val nonceS = SyncProtocol.nonce()
                sendLine(output, hello(nonceS))
                val message = readLine(input)
                val body = message.string("body")
                if (body == null || !SyncProtocol.macEquals(message.string("mac").orEmpty(), SyncProtocol.sign(key, "c", nonceC, nonceS, body))) {
                    sendLine(output, buildJsonObject { put("error", SyncException.AUTH) })
                    return Served(partner, SyncException.AUTH)
                }
                val merged = SyncProtocol.stateText(mergeIn(body))
                sendLine(output, buildJsonObject {
                    put("mac", SyncProtocol.sign(key, "s", nonceC, nonceS, merged))
                    put("body", merged)
                })
            }
        } catch (e: SyncException) {
            problem = e.reason
        } catch (e: IOException) {
            problem = SyncException.NETWORK
        }
        return Served(partner, problem)
    }

    private fun mergeIn(body: String): ProfileLibrary {
        val time = now()
        val remote = SyncProtocol.parseState(body, time)
        val merged = apply { local -> SyncProtocol.merge(local, remote, time) }
        lastDigest = SyncProtocol.digest(SyncProtocol.stateText(merged))
        return merged
    }

    private fun hello(nonce: String) = buildJsonObject {
        put("v", SyncProtocol.VERSION)
        put("id", id)
        put("name", name)
        put("nonce", nonce)
    }

    private fun parseHello(data: JsonObject): Pair<Partner, String> {
        if (data.string("error") == SyncException.VERSION) throw SyncException(SyncException.VERSION)
        if ((data["v"] as? JsonPrimitive)?.intOrNull != SyncProtocol.VERSION) throw SyncException(SyncException.VERSION)
        val peerId = data.string("id")
        val nonce = data.string("nonce")
        if (peerId == null || nonce == null || nonce.length !in 16..128 || peerId.isEmpty() || peerId.length > 100) {
            throw SyncException(SyncException.FORMAT)
        }
        return Partner(peerId, data.string("name").orEmpty().take(SyncProtocol.MAX_NAME)) to nonce
    }

    private fun JsonObject.string(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content

    private fun sendLine(output: OutputStream, data: JsonObject) {
        output.write(json.encodeToString(JsonObject.serializer(), data).toByteArray(Charsets.UTF_8))
        output.write('\n'.code)
        output.flush()
    }

    /** Liest genau eine Zeile; länger als [SyncProtocol.MAX_LINE] oder ohne Zeilenende gilt als Formatfehler. */
    private fun readLine(input: InputStream): JsonObject {
        val line = ByteArrayOutputStream()
        while (true) {
            val b = input.read()
            if (b < 0) throw SyncException(SyncException.FORMAT)
            if (b == '\n'.code) break
            line.write(b)
            if (line.size() > SyncProtocol.MAX_LINE) throw SyncException(SyncException.FORMAT)
        }
        return try {
            json.parseToJsonElement(line.toString(Charsets.UTF_8.name())) as? JsonObject ?: throw SyncException(SyncException.FORMAT)
        } catch (e: SerializationException) {
            throw SyncException(SyncException.FORMAT)
        }
    }

    private companion object {
        val json = Json
    }
}
