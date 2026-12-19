package app.utws5.companion.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.LayoutDirection
import app.utws5.companion.R
import java.util.Locale
import kotlin.math.roundToInt

/**
 * Zahlen folgen der Sprache der App (Dezimalkomma auf Deutsch, Spanisch, Französisch,
 * Portugiesisch), aber immer mit westlichen Ziffern – dafür sorgt [AppLocale.wrap].
 */
private fun numberLocale(): Locale = Locale.getDefault()

/** Zahl ohne Einheit für Eingabefelder und Anzeigen, im Format der App-Sprache. */
fun formatDecimal(value: Float, digits: Int = 1): String = String.format(numberLocale(), "%.${digits}f", if (value == 0f) 0f else value)

fun formatSigned(value: Float, digits: Int = 1): String = String.format(numberLocale(), "%+.${digits}f", if (value == 0f) 0f else value)

fun formatQ(q: Float): String = formatDecimal(q, 2)

@Composable
@ReadOnlyComposable
fun formatGain(db: Float): String = leftToRight(stringResource(R.string.value_db, formatSigned(db)))

/** Hält ein Vorzeichen auch in arabischem Text vor der Zahl – sonst stünde dort „3.0+“. */
private fun leftToRight(text: String): String = if (numberLocale().language == "ar") "\u2066$text\u2069" else text

/**
 * Bleibt auch bei Schrift von rechts nach links ungespiegelt: alles, was die linke und rechte Seite
 * des Verstärkers oder die Frequenzachse abbildet.
 */
@Composable
fun KeepLeftToRight(content: @Composable () -> Unit) =
    CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr, content = content)

@Composable
@ReadOnlyComposable
fun formatFrequency(hz: Int): String =
    if (hz >= 1000) {
        stringResource(R.string.value_khz, formatDecimal(hz / 1000f, if (hz % 1000 == 0) 0 else if (hz % 100 == 0) 1 else 2))
    } else {
        stringResource(R.string.value_hz, hz.toString())
    }

/** Zahl aus einem Eingabefeld, mit Komma oder Punkt. */
fun parseNumber(text: String): Float? = text.filterNot { it in "\u200E\u200F\u061C" }.trim().replace(',', '.').replace('−', '-').toFloatOrNull()

/** Frequenzen beim Ziehen auf griffige Werte runden: 1 Hz unter 100, dann 5, 50, 100. */
fun snapFrequency(hz: Float): Int {
    val step = frequencyStep(hz.roundToInt())
    return ((hz / step).roundToInt() * step)
}

fun frequencyStep(hz: Int): Int = when {
    hz < 100 -> 1
    hz < 1000 -> 5
    hz < 10000 -> 50
    else -> 100
}
