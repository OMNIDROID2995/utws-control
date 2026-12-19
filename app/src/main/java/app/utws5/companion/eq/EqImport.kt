package app.utws5.companion.eq

import app.utws5.companion.gaia.Utws5
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlin.math.abs
import kotlin.math.ln
import kotlin.math.roundToInt

/** Hinweise, die beim Import angefallen sind. Die UI übersetzt sie in Text. */
sealed interface ImportNote {
    /** Mehr Filter als Bänder; [dropped] mit der kleinsten Wirkung wurden weggelassen. */
    data class TooManyFilters(val total: Int, val dropped: Int) : ImportNote

    /** Filtertypen, die das Gerät nicht kann (Hoch-/Tiefpass, Notch …). */
    data class UnsupportedFilters(val types: List<String>) : ImportNote

    /** Werte lagen außerhalb der Gerätegrenzen und wurden begrenzt. */
    data class Clamped(val count: Int) : ImportNote

    /** GraphicEQ-Kurve wurde auf 10 feste Bänder angenähert. */
    data class FittedFromGraphicEq(val maxErrorDb: Float) : ImportNote
}

data class ImportResult(val profiles: List<PeqProfile>, val notes: List<ImportNote> = emptyList())

class ImportException(val reason: Reason) : Exception(reason.name) {
    enum class Reason { EMPTY, NO_FILTERS, BAD_JSON }
}

/** Dateiformat für Export und Backup der App. */
@Serializable
data class ProfileFile(
    val format: String = FORMAT,
    val version: Int = 1,
    val profiles: List<PeqProfile>,
) {
    companion object {
        const val FORMAT = "utws5-peq"
    }
}

/**
 * Liest EQ-Einstellungen aus Text. Unterstützt:
 *  - Equalizer-APO-Parametrik (`Preamp:` / `Filter n: ON PK Fc … Hz Gain … dB Q …`) – das Format von
 *    AutoEq (`ParametricEQ.txt`, `FixedBandEQ.txt`), Crinacles Graph-Tool, squig.link, Peace und REW
 *  - GraphicEQ-Zeilen (`GraphicEQ: 20 -1.2; 21 -1.3; …`) wie in AutoEqs `GraphicEQ.txt` für Wavelet
 *  - das eigene JSON-Format ([ProfileFile]) mit einem oder mehreren Profilen
 */
object EqImport {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }

    private val preampRegex = Regex("""preamp\s*:\s*(-?\d+(?:[.,]\d+)?)\s*dB""", RegexOption.IGNORE_CASE)
    private val filterRegex = Regex(
        """filter\s*\d*\s*:\s*(ON|OFF)\s+([A-Z]+)(?:\s+\d+(?:[.,]\d+)?\s*dB)?\s+Fc\s+(\d[\d.,]*)\s*Hz""" +
            """(?:\s+Gain\s+(-?\d+(?:[.,]\d+)?)\s*dB)?(?:\s+Q\s+(\d+(?:[.,]\d+)?))?""",
        RegexOption.IGNORE_CASE,
    )
    private val graphicRegex = Regex("""GraphicEQ\s*:\s*(.+)""", RegexOption.IGNORE_CASE)

    fun parse(text: String, fallbackName: String, source: String? = null): ImportResult {
        val trimmed = text.trim().removePrefix("\uFEFF")
        if (trimmed.isEmpty()) throw ImportException(ImportException.Reason.EMPTY)
        return when {
            trimmed.startsWith("{") || trimmed.startsWith("[") -> parseJson(trimmed)
            filterRegex.containsMatchIn(trimmed) -> parseParametric(trimmed, fallbackName, source)
            graphicRegex.containsMatchIn(trimmed) -> parseGraphic(trimmed, fallbackName, source)
            else -> throw ImportException(ImportException.Reason.NO_FILTERS)
        }
    }

    private fun parseJson(text: String): ImportResult {
        val profiles = try {
            when (val element = json.parseToJsonElement(text)) {
                is JsonArray -> json.decodeFromJsonElement<List<PeqProfile>>(element)
                is JsonObject ->
                    if ("profiles" in element) json.decodeFromJsonElement<ProfileFile>(element).profiles
                    else listOf(json.decodeFromJsonElement<PeqProfile>(element))
                else -> emptyList()
            }
        } catch (e: Exception) {
            throw ImportException(ImportException.Reason.BAD_JSON)
        }
        if (profiles.isEmpty()) throw ImportException(ImportException.Reason.NO_FILTERS)
        // Neue IDs, damit ein Re-Import nichts Vorhandenes überschreibt.
        return ImportResult(profiles.map { it.normalized().copy(id = java.util.UUID.randomUUID().toString()) })
    }

    private fun number(s: String): Float {
        // "1,788" (REW, Tausendertrenner) vs. "0,7" (Dezimalkomma)
        val cleaned = if (Regex("""^\d{1,3}(,\d{3})+(\.\d+)?$""").matches(s)) s.replace(",", "") else s.replace(',', '.')
        return cleaned.toFloat()
    }

    private fun parseParametric(text: String, name: String, source: String?): ImportResult {
        val notes = mutableListOf<ImportNote>()
        val unsupported = mutableListOf<String>()
        val bands = mutableListOf<PeqBand>()

        for (match in filterRegex.findAll(text)) {
            val (state, rawType, fc, gain, q) = match.destructured
            if (state.equals("OFF", ignoreCase = true)) continue
            val type = when (rawType.uppercase()) {
                "PK", "PEQ", "PEAK", "MODAL" -> FilterType.PEAK
                "LS", "LSC", "LSQ" -> FilterType.LOW_SHELF
                "HS", "HSC", "HSQ" -> FilterType.HIGH_SHELF
                else -> {
                    unsupported += rawType.uppercase()
                    continue
                }
            }
            if (gain.isEmpty()) continue
            bands += PeqBand(
                type = type,
                freq = number(fc).roundToInt(),
                gain = number(gain),
                q = if (q.isEmpty()) (if (type == FilterType.PEAK) 1.41f else 0.71f) else number(q),
            )
        }
        if (bands.isEmpty()) throw ImportException(ImportException.Reason.NO_FILTERS)
        if (unsupported.isNotEmpty()) notes += ImportNote.UnsupportedFilters(unsupported.distinct())

        var kept: List<PeqBand> = bands
        if (bands.size > Utws5.EQ_BANDS) {
            // Die Filter mit der größten Wirkung behalten, ursprüngliche Reihenfolge wahren.
            val strongest = bands.withIndex().sortedByDescending { abs(it.value.gain) }.take(Utws5.EQ_BANDS).map { it.index }.toSet()
            kept = bands.filterIndexed { index, _ -> index in strongest }
            notes += ImportNote.TooManyFilters(bands.size, bands.size - kept.size)
        }

        val preamp = preampRegex.find(text)?.groupValues?.get(1)?.let(::number) ?: 0f
        val normalized = kept.map { it.normalized() }
        var clamped = kept.zip(normalized).count { (raw, fixed) ->
            abs(raw.gain - fixed.gain) > 0.05f || raw.freq != fixed.freq || abs(raw.q - fixed.q) > 0.005f
        }
        if (abs(preamp) > PeqLimits.GAIN_MAX) clamped++
        if (clamped > 0) notes += ImportNote.Clamped(clamped)

        // Leere Plätze mit neutralen Bändern auf noch freien Standardfrequenzen auffüllen.
        val filler = defaultBands().filter { iso -> normalized.none { it.freq == iso.freq } }
        val full = (normalized + filler).take(Utws5.EQ_BANDS)

        return ImportResult(listOf(PeqProfile(name = name, preamp = preamp, bands = full, source = source).normalized()), notes)
    }

    private fun parseGraphic(text: String, name: String, source: String?): ImportResult {
        val points = graphicRegex.find(text)!!.groupValues[1]
            .split(';')
            .mapNotNull { pair ->
                val parts = pair.trim().split(Regex("""\s+"""))
                if (parts.size != 2) return@mapNotNull null
                val f = parts[0].replace(',', '.').toDoubleOrNull()
                val g = parts[1].replace(',', '.').toDoubleOrNull()
                if (f != null && g != null && f > 0) f to g else null
            }
            .sortedBy { it.first }
        if (points.size < 2) throw ImportException(ImportException.Reason.NO_FILTERS)

        val (profile, error) = GraphicEqFitter.fit(points, name, source)
        return ImportResult(listOf(profile), listOf(ImportNote.FittedFromGraphicEq(error)))
    }
}

/**
 * Nähert eine GraphicEQ-Kurve mit den zehn Bändern des Geräts an: feste Oktav-Mittenfrequenzen,
 * Q 1,41, nur die Gains werden iterativ angepasst. Der Mittelwert der Kurve wandert in den Preamp.
 * Das ist bewusst simpel; ein ParametricEQ-Export derselben Quelle ist immer genauer.
 */
object GraphicEqFitter {
    fun fit(points: List<Pair<Double, Double>>, name: String, source: String?): Pair<PeqProfile, Float> {
        fun target(hz: Double): Double {
            if (hz <= points.first().first) return points.first().second
            if (hz >= points.last().first) return points.last().second
            val i = points.indexOfFirst { it.first >= hz }
            val (f0, g0) = points[i - 1]
            val (f1, g1) = points[i]
            val t = ln(hz / f0) / ln(f1 / f0)
            return g0 + (g1 - g0) * t
        }

        val grid = Biquad.logFrequencies(96)
        val offset = grid.map(::target).average().coerceIn(-PeqLimits.GAIN_MAX.toDouble(), PeqLimits.GAIN_MAX.toDouble())
        val bands = defaultBands().toMutableList()

        repeat(40) {
            for (i in bands.indices) {
                val hz = bands[i].freq.toDouble()
                val error = (target(hz) - offset) - Biquad.gainAt(bands, hz)
                bands[i] = bands[i].copy(gain = (bands[i].gain + 0.6 * error).toFloat().coerceIn(-PeqLimits.GAIN_MAX, PeqLimits.GAIN_MAX))
            }
        }
        val profile = PeqProfile(name = name, preamp = offset.toFloat(), bands = bands, source = source).normalized()
        val maxError = grid.maxOf { abs(target(it) - profile.preamp - Biquad.gainAt(profile.bands, it)) }
        return profile to maxError.toFloat()
    }
}
