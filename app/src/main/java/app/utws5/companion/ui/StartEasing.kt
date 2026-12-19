package app.utws5.companion.ui

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.pow

/** Zeitkurven der Startanimation: alle bilden 0…1 auf 0…1 ab ([spring] schwingt dabei über). */
internal object StartEasing {
    fun seg(t: Float, start: Float, end: Float) = ((t - start) / (end - start)).coerceIn(0f, 1f)
    fun out(x: Float, power: Int = 3) = 1 - (1 - x).pow(power)
    fun inOut(x: Float) = if (x < 0.5f) 4 * x * x * x else 1 - (2 - 2 * x).pow(3) / 2
    fun spring(x: Float, frequency: Float = 2.2f, damping: Float = 5.5f) = when {
        x <= 0f -> 0f
        x >= 1f -> 1f
        else -> 1 - exp(-damping * x) * cos(frequency * 2 * PI.toFloat() * x)
    }
}
