package app.utws5.companion

import app.utws5.companion.device.FakeUtws5
import app.utws5.companion.device.PeqCodec
import app.utws5.companion.eq.FilterType
import app.utws5.companion.eq.PeqBand
import app.utws5.companion.gaia.GaiaClient
import app.utws5.companion.gaia.GaiaCommandException
import app.utws5.companion.gaia.GaiaFrame
import app.utws5.companion.gaia.GaiaStreamParser
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.gaia.toHex
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Prüft Kodierung und Ablauf gegen die Roh-Frames aus docs/PROTOCOL.md. */
class GaiaProtocolTest {
    private fun hex(s: String) = s.replace(" ", "").chunked(2).map { it.toInt(16).toByte() }.toByteArray()

    @Test
    fun `frames match the captured bytes`() {
        assertEquals("ff 01 00 00 00 0a 00 05", GaiaFrame(Utws5.VENDOR_QTIL, 0x0005, version = 1).toHex())
        assertEquals("ff 03 00 01 00 1d cc 24 10", GaiaFrame(Utws5.VENDOR_FIIO, 0xCC24, byteArrayOf(0x10)).toHex())
        assertEquals("ff 03 00 00 00 1d cc 25", GaiaFrame(Utws5.VENDOR_FIIO, 0xCC25).toHex())
    }

    @Test
    fun `band payload matches the documented example`() {
        // Band 0 → +12 dB / 50 Hz / Q 0,5 / Peak
        val payload = PeqCodec.encodeBand(1, 0, PeqBand(FilterType.PEAK, freq = 50, gain = 12f, q = 0.5f))
        assertEquals("ff 03 00 09 00 1d cc 18 01 00 00 78 00 32 00 32 00", GaiaFrame(Utws5.VENDOR_FIIO, 0xCC18, payload).toHex())

        val negative = PeqCodec.encodeBand(1, 3, PeqBand(FilterType.HIGH_SHELF, freq = 10000, gain = -12f, q = 1.41f))
        assertEquals("01 03 ff 88 27 10 00 8d 02", negative.toHex())
        assertEquals(3 to PeqBand(FilterType.HIGH_SHELF, 10000, -12f, 1.41f), PeqCodec.decodeBand(negative))
    }

    @Test
    fun `master gain uses tenths of a decibel`() {
        assertEquals("01 ff 88", PeqCodec.encodeMasterGain(1, -12f).toHex())
        assertEquals(-12f, PeqCodec.decodeMasterGain(hex("01 ff 88")))
    }

    @Test
    fun `parser handles split, joined and 0xff-containing frames`() {
        val parser = GaiaStreamParser()
        // Gerätename: zwei Frames, Payload beginnt und endet mit 0xff.
        val stream = hex("ff03000a001dcd21 ff0a4649494f20555457") + hex("ff030003001dcd21 5335ff") + hex("ff030001001dcd25 08")

        val first = parser.feed(stream.copyOfRange(0, 11))
        assertTrue(first.isEmpty())
        val rest = parser.feed(stream.copyOfRange(11, stream.size))
        assertEquals(3, rest.size)
        assertEquals(0xCD21, rest[0].command)
        assertEquals(10, rest[0].payload.size)
        assertArrayEquals(hex("5335ff"), rest[1].payload)
        assertEquals(0xCD25, rest[2].command)
        assertArrayEquals(byteArrayOf(8), rest[2].payload)
    }

    @Test
    fun `parser resynchronises after garbage`() {
        val frames = GaiaStreamParser().feed(hex("00 12 ff 07") + hex("ff030001001dcd25 10"))
        assertEquals(1, frames.size)
        assertArrayEquals(byteArrayOf(0x10), frames[0].payload)
    }

    @Test
    fun `whitelist checks every command and refuses the rest`() = withClient { client, device ->
        val refused = listOf(
            Utws5.RESET_PAIRING to byteArrayOf(1), // cc07 mit Payload
            Utws5.RESET_PAIRING to byteArrayOf(), // cc07 geht nur über destructive()
            Utws5.SHUTDOWN to byteArrayOf(1), // cc09 ≠ 03
            Utws5.SHUTDOWN to byteArrayOf(3), // auch 03 nie über request()
            Utws5.SET_DAC_FILTER to byteArrayOf(), // cc01 leer
            Utws5.SET_DAC_FILTER to byteArrayOf(4),
            Utws5.SET_EQ_PRESET to byteArrayOf(9), // UserEq3 nie aktivieren
            Utws5.GET_BUTTON_SCHEME to byteArrayOf(3), // cc15 mit Payload = Schema schreiben
            Utws5.SET_CODECS to byteArrayOf(0x10), // unbenutztes Bit
            Utws5.SET_EQ_MASTER_GAIN to byteArrayOf(2, 0, 0), // UserEq3 ist kein Slot
            0x04 to byteArrayOf(), 0x14 to byteArrayOf(1), 0x23 to byteArrayOf(), 0x27 to byteArrayOf(), 0x7F to byteArrayOf(),
        )
        for ((id, payload) in refused) {
            assertThrows("cc%02x".format(id), IllegalArgumentException::class.java) { runBlocking { client.request(id, payload) } }
        }
        val forbidden = setOf(0x01, 0x04, 0x07, 0x09, 0x14, 0x1A, 0x23, 0x27, 0x28, 0x2B, 0x7F)
        assertFalse(synchronized(device.received) { device.received.any { (it.command and 0xFF) in forbidden || it.command == 0xCC15 && it.payload.isNotEmpty() } })
        // Die erlaubten Formen gehen durch.
        assertArrayEquals(byteArrayOf(3), client.request(Utws5.GET_BUTTON_SCHEME))
        client.request(Utws5.SET_DAC_FILTER, byteArrayOf(2))
        assertArrayEquals(byteArrayOf(2), client.request(Utws5.GET_DAC_FILTER))
        client.request(Utws5.SET_EQ_PRESET, byteArrayOf(7))
    }

    @Test
    fun `destructive commands carry only their fixed payload`() = withClient { client, device ->
        assertThrows(IllegalArgumentException::class.java) { runBlocking { client.destructive(Utws5.SET_AMBIENT) } }
        runCatching { client.destructive(Utws5.SHUTDOWN) }
        assertArrayEquals(byteArrayOf(3), device.memory.payloads(0xCC09).single())
        assertFalse(device.memory.powered)
    }

    @Test
    fun `client talks to the simulated device`() = withClient { client, device ->
        assertEquals(0x0005, device.received.first().command)
        assertEquals(1, device.received.first().version)

        client.request(Utws5.SET_AMBIENT, byteArrayOf(16))
        assertArrayEquals(byteArrayOf(16), client.request(Utws5.GET_AMBIENT))

        val name = client.request(Utws5.GET_NAME) { it.size >= 2 && it.size >= 2 + it[1] }
        assertEquals("FIIO UTWS5", String(name, 2, name[1].toInt()))

        val band = PeqBand(FilterType.LOW_SHELF, 105, 3.3f, 0.7f)
        client.request(Utws5.SET_EQ_BAND, PeqCodec.encodeBand(1, 4, band))
        val read = client.request(Utws5.GET_EQ_BAND, byteArrayOf(1, 4))
        assertEquals(4 to band, PeqCodec.decodeBand(read))
    }

    @Test
    fun `device errors surface without killing the link`() = withClient { client, device ->
        device.memory.failOnce += Utws5.GET_EQ_BAND
        // Band 12 gibt es nicht → cd99
        val error = assertThrows(GaiaCommandException::class.java) {
            runBlocking { client.request(Utws5.GET_EQ_BAND, byteArrayOf(1, 2)) }
        }
        assertFalse(error.timeout)
        assertArrayEquals(byteArrayOf(0x61, 0x64), client.request(Utws5.GET_BATTERY))
    }

    @Test
    fun `button presses arrive as notifications`() = withClient { client, device ->
        val scope = CoroutineScope(Dispatchers.Default)
        val seen = kotlinx.coroutines.CompletableDeferred<GaiaFrame>()
        // UNDISPATCHED: Der Sammler ist abonniert, bevor das Gerät meldet.
        scope.launch(start = CoroutineStart.UNDISPATCHED) { seen.complete(client.notifications.first()) }
        device.pressAmbientButton()
        val frame = withTimeout(2000) { seen.await() }
        assertEquals(0xCD25, frame.command)
        assertArrayEquals(byteArrayOf(0), frame.payload)
        scope.cancel()
    }

    private fun withClient(block: suspend (GaiaClient, FakeUtws5) -> Unit) = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val device = FakeUtws5()
        val client = GaiaClient(device)
        try {
            withTimeout(5000) {
                client.open(scope)
                block(client, device)
            }
        } finally {
            client.close()
            scope.cancel()
        }
    }
}
