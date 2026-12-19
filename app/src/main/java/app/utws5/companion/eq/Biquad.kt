package app.utws5.companion.eq

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.log10
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Frequenzgang der Filter nach dem RBJ-Audio-EQ-Cookbook. Dient nur der Kurve in der App;
 * gerechnet wird im DSP des Geräts.
 */
object Biquad {
    private const val SAMPLE_RATE = 48000.0

    /** Verstärkung eines Bandes bei [hz] in dB. */
    fun gainAt(band: PeqBand, hz: Double): Double {
        if (band.gain == 0f) return 0.0
        val a = 10.0.pow(band.gain / 40.0)
        val w0 = 2 * PI * band.freq / SAMPLE_RATE
        val cosW0 = cos(w0)
        val alpha = sin(w0) / (2 * band.q)
        val sq = 2 * sqrt(a) * alpha

        val b0: Double; val b1: Double; val b2: Double
        val a0: Double; val a1: Double; val a2: Double
        when (band.type) {
            FilterType.PEAK -> {
                b0 = 1 + alpha * a; b1 = -2 * cosW0; b2 = 1 - alpha * a
                a0 = 1 + alpha / a; a1 = -2 * cosW0; a2 = 1 - alpha / a
            }
            FilterType.LOW_SHELF -> {
                b0 = a * ((a + 1) - (a - 1) * cosW0 + sq)
                b1 = 2 * a * ((a - 1) - (a + 1) * cosW0)
                b2 = a * ((a + 1) - (a - 1) * cosW0 - sq)
                a0 = (a + 1) + (a - 1) * cosW0 + sq
                a1 = -2 * ((a - 1) + (a + 1) * cosW0)
                a2 = (a + 1) + (a - 1) * cosW0 - sq
            }
            FilterType.HIGH_SHELF -> {
                b0 = a * ((a + 1) + (a - 1) * cosW0 + sq)
                b1 = -2 * a * ((a - 1) + (a + 1) * cosW0)
                b2 = a * ((a + 1) + (a - 1) * cosW0 - sq)
                a0 = (a + 1) - (a - 1) * cosW0 + sq
                a1 = 2 * ((a - 1) - (a + 1) * cosW0)
                a2 = (a + 1) - (a - 1) * cosW0 - sq
            }
        }
        val w = 2 * PI * hz / SAMPLE_RATE
        val c1 = cos(w)
        val c2 = cos(2 * w)
        val num = b0 * b0 + b1 * b1 + b2 * b2 + 2 * (b0 * b1 + b1 * b2) * c1 + 2 * b0 * b2 * c2
        val den = a0 * a0 + a1 * a1 + a2 * a2 + 2 * (a0 * a1 + a1 * a2) * c1 + 2 * a0 * a2 * c2
        return 10 * log10(num / den)
    }

    /** Summe aller Bänder bei [hz] in dB, ohne Preamp. */
    fun gainAt(bands: List<PeqBand>, hz: Double): Double = bands.sumOf { gainAt(it, hz) }

    /** [count] logarithmisch verteilte Frequenzen von 20 Hz bis 20 kHz. */
    fun logFrequencies(count: Int): DoubleArray =
        DoubleArray(count) { 20.0 * 1000.0.pow(it / (count - 1.0)) }
}
