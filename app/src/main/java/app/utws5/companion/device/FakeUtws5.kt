package app.utws5.companion.device

import app.utws5.companion.eq.defaultBands
import app.utws5.companion.gaia.GaiaFrame
import app.utws5.companion.gaia.GaiaStreamParser
import app.utws5.companion.gaia.GaiaTransport
import app.utws5.companion.gaia.LinkError
import app.utws5.companion.gaia.LinkException
import app.utws5.companion.gaia.Utws5
import java.io.IOException
import java.util.concurrent.Executors
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.math.roundToInt

/**
 * Was der simulierte Hörer über Verbindungen hinweg behält – wie der Flash des echten Geräts.
 * Jede Verbindung ist ein eigenes [FakeUtws5] auf demselben Speicher; so lässt sich auch der
 * Neustart nach einer Codec-Änderung nachstellen.
 */
class FakeMemory {
    var ambient = Utws5.AMBIENT_BUTTON_LEVEL
    val bytes = mutableMapOf(
        Utws5.GET_MEDIA_VOLUME to 0x0F,
        Utws5.GET_TONE_VOLUME to 0x13,
        Utws5.GET_CALL_VOLUME to 0x14,
        Utws5.GET_IDLE_OFF to 0x0F,
        Utws5.GET_BUTTON_SCHEME to 0x03,
        Utws5.GET_EQ_ENABLED to 0x01,
        Utws5.GET_LEDS to 0x01,
        Utws5.GET_DAC_FILTER to 0x01,
        Utws5.GET_EQ_PRESET to 0x08,
        Utws5.GET_PROMPT_LANGUAGE to 0x01,
        Utws5.GET_SUPPORTED_CODECS to 0x4F,
        Utws5.GET_ACTIVE_CODEC to 0x0A,
    )
    var balance = byteArrayOf(0, 0)
    var codecs = byteArrayOf(0x04, 0x01)
    val names = arrayOf("UserEq1".toByteArray(), "UserEq2".toByteArray(), "UserEq3".toByteArray())
    val bands: Array<MutableList<RawBand>> = Array(3) { defaultBands().map { RawBand(0, it.freq, 141, 0) }.toMutableList() }
    val master = intArrayOf(0, 0)
    var battery = byteArrayOf(0x61, 0x64)

    /** Alle Requests, die je angekommen sind, über alle Verbindungen (für Tests). */
    val received = mutableListOf<GaiaFrame>()

    /** false: Der Handshake klappt, aber kein FiiO-Befehl wird beantwortet (hängender Feature-Handler). */
    @Volatile
    var responsive = true

    @Volatile
    var powered = true

    @Volatile
    var paired = true

    /** Bis zu diesem Zeitpunkt (ms, [System.nanoTime]-Basis) ist der Hörer nach einem Neustart nicht erreichbar. */
    @Volatile
    var restartUntil = 0L
    var restartMs = 300L

    /** IDs, deren Schreibbefehl quittiert, aber nicht übernommen wird (für die Readback-Prüfung). */
    val ignoreWrites = mutableSetOf<Int>()

    /** IDs, die einmalig unbeantwortet bleiben (für die Prüfung „GET ohne Antwort“). */
    val dropOnce = mutableSetOf<Int>()

    /** Befehle (ID), die einmalig mit einer Fehlerantwort (cd<id|80>) beantwortet werden. */
    val failOnce = mutableSetOf<Int>()

    fun sent(command: Int): Int = synchronized(received) { received.count { it.command == command } }

    fun payloads(command: Int): List<ByteArray> = synchronized(received) { received.filter { it.command == command }.map { it.payload } }

    internal fun nowMs() = System.nanoTime() / 1_000_000
}

/**
 * Simulierter UTWS5 für die Tests. Antwortet so, wie es die Mitschnitte zeigen – inklusive des
 * auf zwei Frames verteilten Gerätenamens, der Fehlerantwort `cd<id|0x80>` bei fehlenden
 * Argumenten, des Neustarts nach einer Codec-Änderung und des Verbindungsabbruchs nach
 * Ausschalten oder Kopplungs-Reset.
 */
class FakeUtws5(val memory: FakeMemory = FakeMemory()) : GaiaTransport {
    private val incoming = LinkedBlockingQueue<ByteArray>()
    private val parser = GaiaStreamParser()
    private val closedMarker = ByteArray(0)

    val received: List<GaiaFrame> get() = memory.received

    override fun open() {
        val m = memory
        if (!m.powered || !m.paired || m.nowMs() < m.restartUntil) throw LinkException(LinkError.CONNECT_FAILED)
    }

    override fun read(buffer: ByteArray): Int {
        val chunk = try {
            incoming.take()
        } catch (e: InterruptedException) {
            throw IOException(e)
        }
        if (chunk === closedMarker) return -1
        chunk.copyInto(buffer)
        return chunk.size
    }

    override fun write(bytes: ByteArray) {
        for (frame in parser.feed(bytes)) {
            synchronized(memory.received) { memory.received += frame }
            handle(frame)
        }
    }

    override fun close() {
        incoming.offer(closedMarker)
    }

    /** Simuliert den Hardware-Knopf: das Gerät meldet den neuen Pegel unaufgefordert. */
    fun pressAmbientButton() {
        memory.ambient = if (memory.ambient == 0) Utws5.AMBIENT_BUTTON_LEVEL else 0
        reply(Utws5.GET_AMBIENT, byteArrayOf(memory.ambient.toByte()))
    }

    /** Simuliert einen neu ausgehandelten A2DP-Codec (`cd2a` unaufgefordert). */
    fun announceCodec(codec: Int) {
        memory.bytes[Utws5.GET_ACTIVE_CODEC] = codec
        reply(Utws5.GET_ACTIVE_CODEC, byteArrayOf(codec.toByte()))
    }

    private fun reply(id: Int, payload: ByteArray = GaiaFrame.EMPTY) {
        incoming.offer(GaiaFrame(Utws5.VENDOR_FIIO, Utws5.RESPONSE or id, payload).encode())
    }

    private fun dropLink(delayMs: Long = 50) {
        DROPPER.schedule({ close() }, delayMs, TimeUnit.MILLISECONDS)
    }

    private fun handle(frame: GaiaFrame) {
        val m = memory
        if (frame.vendor == Utws5.VENDOR_QTIL && frame.command == 0x0005) {
            incoming.offer(GaiaFrame(Utws5.VENDOR_QTIL, 0x8005, byteArrayOf(0x01)).encode())
            return
        }
        if (frame.vendor != Utws5.VENDOR_FIIO || frame.command and 0xFF00 != Utws5.REQUEST || !m.responsive) return
        val id = frame.command and 0xFF
        if (m.dropOnce.remove(id)) return
        val p = frame.payload
        val ignored = id in m.ignoreWrites
        fun arg(i: Int) = p[i].toInt() and 0xFF
        fun error() = reply(id or Utws5.ERROR_BIT)
        if (m.failOnce.remove(id)) return error()

        when (id) {
            Utws5.GET_BATTERY -> reply(id, m.battery)
            Utws5.GET_NAME -> {
                val full = byteArrayOf(0xFF.toByte(), 0x0A) + "FIIO UTWS5".toByteArray() + byteArrayOf(0xFF.toByte())
                reply(id, full.copyOfRange(0, 10))
                reply(id, full.copyOfRange(10, full.size))
            }
            Utws5.SET_AMBIENT -> {
                if (p.isEmpty()) return error()
                m.ambient = arg(0).coerceAtMost(Utws5.AMBIENT_MAX)
                reply(id)
            }
            Utws5.GET_AMBIENT -> reply(id, byteArrayOf(m.ambient.toByte()))
            Utws5.SET_MEDIA_VOLUME, Utws5.SET_TONE_VOLUME, Utws5.SET_CALL_VOLUME, Utws5.SET_IDLE_OFF,
            Utws5.SET_EQ_ENABLED, Utws5.SET_LEDS, Utws5.SET_DAC_FILTER, Utws5.SET_EQ_PRESET, Utws5.SET_PROMPT_LANGUAGE -> {
                if (p.isEmpty()) return error()
                if (!ignored) m.bytes[id + 1] = arg(0)
                reply(id)
            }
            Utws5.SET_BALANCE -> {
                if (p.size < 2) return error()
                m.balance = p.copyOf(2)
                reply(id)
            }
            Utws5.GET_BALANCE -> reply(id, m.balance)
            Utws5.SET_CODECS -> {
                if (p.isEmpty()) return error()
                // Wie im Mitschnitt: quittieren, das zweite Byte fällt auf 00, kurz darauf startet der Hörer neu.
                if (!ignored) m.codecs = byteArrayOf(p[0], 0)
                m.restartUntil = m.nowMs() + m.restartMs
                reply(id)
                dropLink()
            }
            Utws5.GET_CODECS -> reply(id, m.codecs)
            Utws5.SHUTDOWN -> {
                if (!p.contentEquals(byteArrayOf(0x03))) return error()
                m.powered = false
                reply(id)
                dropLink()
            }
            Utws5.RESET_PAIRING -> {
                m.paired = false
                reply(id)
                dropLink()
            }
            Utws5.SET_EQ_BAND -> {
                val values = PeqCodec.decodeRawBand(p)
                if (values == null || arg(0) > 2 || arg(1) >= Utws5.EQ_BANDS) return error()
                if (!ignored) m.bands[arg(0)][arg(1)] = values
                // Wie die echte Firmware: Ein geschriebenes Band schaltet den EQ ein.
                m.bytes[Utws5.GET_EQ_ENABLED] = 1
                reply(id)
            }
            Utws5.GET_EQ_BAND -> {
                if (p.size < 2 || arg(0) > 2 || arg(1) >= Utws5.EQ_BANDS) return error()
                reply(id, PeqCodec.encodeRawBand(arg(0), arg(1), m.bands[arg(0)][arg(1)]))
            }
            Utws5.SET_EQ_MASTER_GAIN -> {
                val value = PeqCodec.decodeMasterGain(p)
                if (value == null || p.size < 3 || arg(0) > 1) return error()
                if (!ignored) m.master[arg(0)] = (value * 10).roundToInt()
                reply(id)
            }
            Utws5.GET_EQ_MASTER_GAIN -> {
                if (p.isEmpty() || arg(0) > 1) return error()
                reply(id, PeqCodec.encodeMasterGain(arg(0), m.master[arg(0)] / 10f))
            }
            Utws5.GET_EQ_PRESET_NAME -> {
                if (p.isEmpty() || arg(0) > 2) return error()
                reply(id, byteArrayOf(p[0]) + m.names[arg(0)])
            }
            Utws5.SET_EQ_PRESET_NAME -> {
                if (p.size < 2 || arg(0) > 2) return error()
                // C-String: endet am ersten Nullbyte, höchstens acht Byte.
                val field = p.copyOfRange(1, minOf(p.size, 9))
                val end = field.indexOf(0)
                if (!ignored) m.names[arg(0)] = if (end < 0) field else field.copyOf(end)
                reply(id)
            }
            else -> m.bytes[id]?.let { reply(id, byteArrayOf(it.toByte())) } ?: error()
        }
    }

    private companion object {
        val DROPPER = Executors.newSingleThreadScheduledExecutor { task -> Thread(task, "fake-utws5").apply { isDaemon = true } }
    }
}
