package app.utws5.companion.eq

import app.utws5.companion.gaia.Utws5
import kotlinx.serialization.Serializable
import java.util.UUID
import kotlin.math.roundToInt

/** Filtertypen, die der UTWS5 kennt. Die Reihenfolge entspricht dem Filter-Byte in cc18/cc19. */
@Serializable
enum class FilterType { PEAK, LOW_SHELF, HIGH_SHELF }

@Serializable
data class PeqBand(
    val type: FilterType = FilterType.PEAK,
    val freq: Int = 1000,
    val gain: Float = 0f,
    val q: Float = 1.41f,
) {
    /** Auf Geräteauflösung und -grenzen gebracht: 0,1 dB, 1 Hz, Q in Hundertsteln. */
    fun normalized() = copy(
        freq = freq.coerceIn(PeqLimits.FREQ_MIN, PeqLimits.FREQ_MAX),
        gain = ((gain.coerceIn(-PeqLimits.GAIN_MAX, PeqLimits.GAIN_MAX) * 10).roundToInt() / 10f),
        q = ((q.coerceIn(PeqLimits.Q_MIN, PeqLimits.Q_MAX) * 100).roundToInt() / 100f),
    )
}

object PeqLimits {
    const val GAIN_MAX = 12f
    const val FREQ_MIN = 20
    const val FREQ_MAX = 20000

    /** Untergrenze aus dem Mitschnitt (0,25); die Obergrenze ist die der FiiO-App und am UTWS5 noch nicht gegengeprüft. */
    const val Q_MIN = 0.25f
    const val Q_MAX = 8f
}

@Serializable
data class PeqProfile(
    val id: String = UUID.randomUUID().toString(),
    val name: String,
    /** Master-Gain des Geräts in dB (cc2b). */
    val preamp: Float = 0f,
    val bands: List<PeqBand> = defaultBands(),
    /** Herkunft, z. B. "AutoEq · oratory1990". Nur zur Anzeige. */
    val source: String? = null,
    /** Letzte inhaltliche Änderung in ms seit Epoche; 0 = unbekannt (Profile aus 0.1.x). Entscheidet beim Netzwerk-Sync. */
    val modified: Long = 0,
) {
    fun normalized() = copy(
        preamp = ((preamp.coerceIn(-PeqLimits.GAIN_MAX, PeqLimits.GAIN_MAX) * 10).roundToInt() / 10f),
        bands = (bands.map { it.normalized() } + defaultBands()).take(Utws5.EQ_BANDS),
    )

    val isFlat: Boolean get() = preamp == 0f && bands.all { it.gain == 0f }

    /** Gleiche Kurve? Bänder und Preamp in Geräteauflösung; Name, Herkunft und Zeit zählen nicht. */
    fun sameContent(other: PeqProfile): Boolean {
        val a = normalized()
        val b = other.normalized()
        return a.bands == b.bands && a.preamp == b.preamp
    }

    /** Nach einer inhaltlichen Änderung: Zeitstempel streng monoton weiterdrehen. */
    fun touched(now: Long): PeqProfile = copy(modified = maxOf(now, modified + 1))
}

val ISO_FREQUENCIES = listOf(31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)

fun defaultBands(): List<PeqBand> = ISO_FREQUENCIES.map { PeqBand(freq = it) }
