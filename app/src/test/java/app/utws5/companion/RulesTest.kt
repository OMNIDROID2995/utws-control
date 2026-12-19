package app.utws5.companion

import app.utws5.companion.data.ProfileLibrary
import app.utws5.companion.data.Settings
import app.utws5.companion.device.EqSlot
import app.utws5.companion.device.NameExt
import app.utws5.companion.device.NameKind
import app.utws5.companion.eq.PeqProfile
import app.utws5.companion.eq.defaultBands
import app.utws5.companion.sync.SyncEndpoint
import app.utws5.companion.sync.SyncProtocol
import app.utws5.companion.ui.quietlyLinked
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import kotlin.concurrent.thread

private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

/** Lange Namen gegen die Testvektoren des Reverse Engineerings – alle Felder. */
class NameExtTest {
    init {
        NameExt.dictionarySource = {
            Json.decodeFromString(ListSerializer(String.serializer()), File("src/main/assets/nameext2_dict.json").readText())
        }
    }

    @Test
    fun `test vectors match in every field`() {
        val vectors = Json.parseToJsonElement(javaClass.getResource("/nameext2_testvectors.json")!!.readText()).jsonArray
        assertEquals(7, vectors.size)
        for (entry in vectors) {
            val vector = entry.jsonObject
            val text = vector["text"]!!.jsonPrimitive.content
            val (stream, stored) = NameExt.fit(text)
            assertEquals(text, vector["stored"]!!.jsonPrimitive.content, stored)
            assertEquals(text, vector["stream_hex"]!!.jsonPrimitive.content, hex(stream))
            assertEquals(text, vector["name_field_hex"]!!.jsonPrimitive.content, hex(NameExt.nameField(stream)))
            assertEquals(text, stored, NameExt.decode(stream))
            assertEquals(text, stored, NameExt.storedText(text, extended = true))
            val bands = vector["bands_gain_freq_q100_filter"]
            if (bands == null || bands is JsonNull) {
                assertFalse(text, NameExt.needsBands(stream))
            } else {
                assertTrue(text, NameExt.needsBands(stream))
                val body = stream.copyOfRange(NameExt.HEAD, stream.size)
                val packed = NameExt.pack(body)
                val expected = (bands as JsonArray).map { row -> row.jsonArray.map { it.jsonPrimitive.int } }
                assertEquals(text, expected, packed.map { listOf(it.gain, it.freq, it.q, it.filter) })
                assertArrayEquals(text, body, NameExt.unpack(packed))
            }
        }
    }

    @Test
    fun `without the name store names are cut to eight bytes at a character boundary`() {
        assertEquals("Bässe +", NameExt.storedText("Bässe +3 für Zugfahrten", extended = false))
        assertEquals("Rock", NameExt.storedText("  Rock ", extended = false))
    }
}

/** Netzwerk-Sync: Testvektoren, Zusammenführen, eine echte Sitzung über Loopback. */
class SyncTest {
    private val key = SyncProtocol.deriveKey("K7PQ2XM4WD")
    private fun profile(id: String, name: String, modified: Long, preamp: Float = 0f) =
        PeqProfile(id = id, name = name, preamp = preamp, bands = defaultBands(), modified = modified)

    @Test
    fun `code, key, group tag and macs match the test vector`() {
        assertEquals("K7PQ2XM4WD", SyncProtocol.normalizeCode("k7pq2-xm4wd"))
        assertNull(SyncProtocol.normalizeCode("k7pq2-xm4w"))
        assertEquals("K7PQ2-XM4WD", SyncProtocol.formatCode("k7pq2xm4wd"))
        assertEquals("917374fe1e201420f048af1c447eb6605355fd9278de898487982e9c1bfefc80", hex(key))
        assertEquals("6ffdbe131fdd", SyncProtocol.groupTag(key))
        val c = "00112233445566778899aabbccddeeff"
        val s = "ffeeddccbbaa99887766554433221100"
        val body = """{"format":"utws5-peq-sync","version":1,"profiles":[],"deleted":{"a":1}}"""
        assertEquals("111f20c9a9dd81f035562d04c1522b2001be703a797c6cc737b98e399b83f848", SyncProtocol.sign(key, "c", c, s, body))
        assertEquals("0fcf6cc68188192e0c5b459e634d4c68e96e2c6e335d7c23ae11d356174fda7f", SyncProtocol.sign(key, "s", c, s, body))
        val body2 = """{"format":"utws5-peq-sync","version":1,"profiles":[{"id":"x","name":"Bässe ♪","preamp":-2.5,"bands":[],"source":null,"modified":1797681600000}],"deleted":{}}"""
        assertEquals("195a563299d2e8961aaa3c34dd1fa168a4ad34cc95dea33beb6ef2b07b623aad", SyncProtocol.sign(key, "c", c, s, body2))
        assertEquals(body, SyncProtocol.stateText(ProfileLibrary(deleted = mapOf("a" to 1L))))
    }

    @Test
    fun `merge keeps the newest version, honours deletions and clamps the clock`() {
        val now = 1_000_000L
        val local = ProfileLibrary(listOf(profile("a", "alt", 10), profile("b", "bleibt", 50), profile("t", "Gleichstand", 20, preamp = -1f)))
        val remote = ProfileLibrary(
            listOf(profile("a", "neu", 20), profile("t", "Gleichstand", 20, preamp = -2f), profile("z", "Zukunft", now + 3_600_000)),
            deleted = mapOf("b" to 60L, "a" to 15L),
        )
        val merged = SyncProtocol.merge(local, SyncProtocol.parseState(SyncProtocol.stateText(remote), now), now)
        // Die Gegenseite rechnet mit ihrem eigenen (hier: geprüften) Stand und kommt zum selben Ergebnis.
        val back = SyncProtocol.merge(SyncProtocol.parseState(SyncProtocol.stateText(remote), now), SyncProtocol.parseState(SyncProtocol.stateText(local), now), now)
        assertEquals(listOf("a", "t", "z"), merged.profiles.map { it.id })
        assertEquals("neu", merged.find("a")!!.name)
        assertFalse("a" in merged.deleted) // Löschung älter als das Profil
        assertEquals(60L, merged.deleted["b"]) // Löschung jünger: Profil weg, Vermerk bleibt
        // Gleichstand: beide Seiten entscheiden gleich (größerer Vergleichsschlüssel, −1,0 dB > −2,0 dB).
        assertEquals(-1f, merged.find("t")!!.preamp)
        assertEquals(merged.find("t"), back.find("t"))
        assertEquals(now + SyncProtocol.MAX_SKEW_MS, merged.find("z")!!.modified)
        assertEquals(merged.profiles.toSet(), back.profiles.toSet())
        assertEquals(merged.deleted, back.deleted)
    }

    @Test
    fun `server and client end up with the same library`() {
        var a = ProfileLibrary(listOf(profile("a", "nur A", 10)))
        var b = ProfileLibrary(listOf(profile("b", "nur B", 20)), deleted = mapOf("x" to 5L))
        val server = SyncEndpoint("id-a", "A", key, { a }, { t -> a = t(a); a })
        val client = SyncEndpoint("id-b", "B", key, { b }, { t -> b = t(b); b })
        ServerSocket(0, 1, InetAddress.getLoopbackAddress()).use { listener ->
            var served: SyncEndpoint.Served? = null
            val worker = thread { served = server.serve(listener.accept()) }
            val partner = client.runClient(Socket(InetAddress.getLoopbackAddress(), listener.localPort))
            worker.join(5000)
            assertEquals("id-a", partner.id)
            assertEquals(SyncEndpoint.Partner("id-b", "B"), served!!.partner)
            assertNull(served!!.problem)
        }
        assertEquals(setOf("a", "b"), a.profiles.map { it.id }.toSet())
        assertEquals(a.profiles.toSet(), b.profiles.toSet())
        assertEquals(a.deleted, b.deleted)

        // Mit falschem Code kommt nichts an.
        val stranger = SyncEndpoint("id-c", "C", SyncProtocol.deriveKey("AAAAAAAAAA"), { ProfileLibrary(deleted = mapOf("a" to 99L)) }, { t -> t(ProfileLibrary()) })
        ServerSocket(0, 1, InetAddress.getLoopbackAddress()).use { listener ->
            val worker = thread { server.serve(listener.accept()) }
            val failure = runCatching { stranger.runClient(Socket(InetAddress.getLoopbackAddress(), listener.localPort)) }
            worker.join(5000)
            assertTrue(failure.isFailure)
        }
        assertTrue(a.find("a") != null)
    }
}

/** Verknüpfung Slot ↔ Profil und die Übernahme der Einstellungen aus 0.1.x. */
class LinkTest {
    private fun slot(gain: Float) = EqSlot("UserEq", NameKind.PLAIN, defaultBands().map { it.copy(gain = gain) }, 0f)

    @Test
    fun `neutral slots are never linked quietly and a profile hangs on one slot only`() {
        val flat = PeqProfile(id = "flat", name = "Neu", bands = defaultBands())
        val curve = PeqProfile(id = "curve", name = "Kurve", bands = defaultBands().map { it.copy(gain = 2f) })
        val library = ProfileLibrary(listOf(flat, curve))
        // Leere Slots bleiben frei, auch wenn ein neutrales Profil existiert.
        assertEquals(Settings(), quietlyLinked(Settings(), listOf(slot(0f), slot(0f)), library))
        // Gleicher Inhalt in beiden Slots: Das Profil hängt nur am ersten.
        val linked = quietlyLinked(Settings(), listOf(slot(2f), slot(2f)), library)
        assertEquals("curve", linked.slot0ProfileId)
        assertNull(linked.slot1ProfileId)
        // Eine bestehende Verknüpfung bleibt, auch wenn der Inhalt abweicht; eine verwaiste fällt weg.
        assertEquals("curve", quietlyLinked(Settings(slot1ProfileId = "curve"), listOf(null, slot(5f)), library).slot1ProfileId)
        assertNull(quietlyLinked(Settings(slot0ProfileId = "weg"), listOf(slot(5f), null), library).slot0ProfileId)
    }

    @Test
    fun `the active profile of 0_1 moves to the second user slot`() {
        val migrated = Settings(activeProfileId = "p").migrated { "client" }
        assertNull(migrated.activeProfileId)
        assertNull(migrated.slot0ProfileId)
        assertEquals("p", migrated.slot1ProfileId)
        assertEquals("client", migrated.clientId)
        assertEquals(migrated, migrated.migrated { "anders" })
    }
}
