package app.utws5.companion

import app.utws5.companion.eq.Biquad
import app.utws5.companion.eq.EqExport
import app.utws5.companion.eq.EqImport
import app.utws5.companion.eq.FilterType
import app.utws5.companion.eq.ImportException
import app.utws5.companion.eq.ImportNote
import app.utws5.companion.eq.PeqBand
import app.utws5.companion.eq.PeqProfile
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs

class EqImportTest {
    /** Unverändert aus der AutoEq-Datenbank: oratory1990 / Moondrop Blessing 2. */
    private val autoEq = """
        Preamp: -3.3 dB
        Filter 1: ON LSC Fc 105 Hz Gain 3.3 dB Q 0.70
        Filter 2: ON PK Fc 1788 Hz Gain -3.0 dB Q 0.66
        Filter 3: ON PK Fc 820 Hz Gain 2.2 dB Q 1.20
        Filter 4: ON PK Fc 183 Hz Gain -1.4 dB Q 0.98
        Filter 5: ON PK Fc 4409 Hz Gain 2.4 dB Q 0.47
        Filter 6: ON HSC Fc 10000 Hz Gain -4.5 dB Q 0.70
        Filter 7: ON PK Fc 4129 Hz Gain 0.9 dB Q 3.28
        Filter 8: ON PK Fc 2785 Hz Gain -0.8 dB Q 3.98
        Filter 9: ON PK Fc 1939 Hz Gain 0.5 dB Q 3.63
        Filter 10: ON PK Fc 1358 Hz Gain -0.4 dB Q 4.13
    """.trimIndent()

    @Test
    fun `reads an AutoEq parametric file`() {
        val result = EqImport.parse(autoEq, "Blessing 2")
        val profile = result.profiles.single()
        assertTrue(result.notes.isEmpty())
        assertEquals("Blessing 2", profile.name)
        assertEquals(-3.3f, profile.preamp)
        assertEquals(10, profile.bands.size)
        assertEquals(PeqBand(FilterType.LOW_SHELF, 105, 3.3f, 0.7f), profile.bands[0])
        assertEquals(PeqBand(FilterType.HIGH_SHELF, 10000, -4.5f, 0.7f), profile.bands[5])
        assertEquals(PeqBand(FilterType.PEAK, 1358, -0.4f, 4.13f), profile.bands[9])
    }

    @Test
    fun `exported text reads back identically`() {
        val original = EqImport.parse(autoEq, "x").profiles.single()
        val again = EqImport.parse(EqExport.toParametricText(original), "x").profiles.single()
        assertEquals(original.bands, again.bands)
        assertEquals(original.preamp, again.preamp)
    }

    @Test
    fun `json export keeps names and gets fresh ids`() {
        val profiles = listOf(PeqProfile(name = "A", preamp = -2f), PeqProfile(name = "B"))
        val back = EqImport.parse(EqExport.toJson(profiles), "ignored").profiles
        assertEquals(listOf("A", "B"), back.map { it.name })
        assertEquals(-2f, back[0].preamp)
        assertNotEquals(profiles[0].id, back[0].id)
    }

    @Test
    fun `handles REW spacing, disabled, unsupported and surplus filters`() {
        val text = buildString {
            appendLine("Filter  1: ON  PK       Fc   1,788 Hz  Gain  -3.0 dB  Q  0.660")
            appendLine("Filter  2: OFF PK       Fc     555 Hz  Gain   9.0 dB  Q  1.000")
            appendLine("Filter  3: ON  HP       Fc      20 Hz")
            appendLine("Filter  4: ON  LS       Fc     100 Hz  Gain  20.0 dB")
            for (i in 0 until 10) appendLine("Filter ${5 + i}: ON PK Fc ${200 + i * 100} Hz Gain ${0.1f * (i + 1)} dB Q 1.00")
        }
        val result = EqImport.parse(text, "x")
        val bands = result.profiles.single().bands
        assertEquals(10, bands.size)
        assertEquals(PeqBand(FilterType.PEAK, 1788, -3f, 0.66f), bands[0])
        // Shelf ohne Q bekommt 0,71; +20 dB wird auf das Gerätemaximum begrenzt.
        assertEquals(PeqBand(FilterType.LOW_SHELF, 100, 12f, 0.71f), bands[1])
        assertTrue(bands.none { it.freq == 555 })
        assertTrue(result.notes.contains(ImportNote.UnsupportedFilters(listOf("HP"))))
        assertTrue(result.notes.contains(ImportNote.TooManyFilters(total = 12, dropped = 2)))
        assertTrue(result.notes.contains(ImportNote.Clamped(1)))
        // Weggefallen sind die beiden schwächsten (0,1 und 0,2 dB).
        assertTrue(bands.none { it.gain == 0.1f || it.gain == 0.2f })
    }

    @Test
    fun `fits a graphic eq curve`() {
        // Kurve aus einem bekannten Profil erzeugen und prüfen, dass die Annäherung sie trifft.
        val reference = listOf(PeqBand(FilterType.PEAK, 125, 4f, 1.41f), PeqBand(FilterType.PEAK, 4000, -5f, 1.41f))
        val line = "GraphicEQ: " + Biquad.logFrequencies(127).joinToString("; ") {
            "%.0f %.1f".format(java.util.Locale.ROOT, it, Biquad.gainAt(reference, it) - 6.0)
        }
        val result = EqImport.parse(line, "Wavelet")
        val profile = result.profiles.single()
        val note = result.notes.single() as ImportNote.FittedFromGraphicEq
        assertTrue("Abweichung ${note.maxErrorDb} dB", note.maxErrorDb < 1.0f)
        for (hz in listOf(125.0, 1000.0, 4000.0)) {
            val wanted = Biquad.gainAt(reference, hz) - 6.0
            val got = profile.preamp + Biquad.gainAt(profile.bands, hz)
            assertTrue("bei $hz Hz: $got statt $wanted", abs(wanted - got) < 1.0)
        }
    }

    @Test
    fun `rejects text without filters`() {
        assertEquals(ImportException.Reason.NO_FILTERS, assertThrows(ImportException::class.java) { EqImport.parse("Hallo Welt", "x") }.reason)
        assertEquals(ImportException.Reason.EMPTY, assertThrows(ImportException::class.java) { EqImport.parse("  ", "x") }.reason)
        assertEquals(ImportException.Reason.BAD_JSON, assertThrows(ImportException::class.java) { EqImport.parse("{\"foo\": 1}", "x") }.reason)
    }

    @Test
    fun `biquad response hits the band gain at its centre`() {
        val peak = PeqBand(FilterType.PEAK, 1000, 6f, 1.41f)
        assertEquals(6.0, Biquad.gainAt(peak, 1000.0), 0.01)
        assertEquals(0.0, Biquad.gainAt(peak, 20.0), 0.1)
        val shelf = PeqBand(FilterType.LOW_SHELF, 200, -4f, 0.71f)
        assertEquals(-4.0, Biquad.gainAt(shelf, 20.0), 0.1)
        assertEquals(0.0, Biquad.gainAt(shelf, 10000.0), 0.05)
    }
}
