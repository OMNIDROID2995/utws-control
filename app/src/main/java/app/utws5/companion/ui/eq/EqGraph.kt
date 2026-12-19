package app.utws5.companion.ui.eq

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.drag
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import app.utws5.companion.eq.Biquad
import app.utws5.companion.eq.PeqBand
import app.utws5.companion.eq.PeqLimits
import app.utws5.companion.ui.snapFrequency
import kotlin.math.log10
import kotlin.math.pow
import kotlin.math.roundToInt

private const val DB_RANGE = 15f
private const val LOG_MIN = 1.30103f // log10(20)
private const val LOG_SPAN = 3f // 20 Hz … 20 kHz
private const val POINTS = 160

private fun freqToX(hz: Float, plot: Rect) = plot.left + (log10(hz) - LOG_MIN) / LOG_SPAN * plot.width
private fun xToFreq(x: Float, plot: Rect) = 10f.pow(LOG_MIN + ((x - plot.left) / plot.width).coerceIn(0f, 1f) * LOG_SPAN)
private fun gainToY(db: Float, plot: Rect) = plot.top + (DB_RANGE - db) / (2 * DB_RANGE) * plot.height
private fun yToGain(y: Float, plot: Rect) = DB_RANGE - (y - plot.top) / plot.height * 2 * DB_RANGE
private fun handle(band: PeqBand, plot: Rect) = Offset(freqToX(band.freq.toFloat(), plot), gainToY(band.gain, plot))

/**
 * Frequenzgang des Profils (ohne Preamp). Im interaktiven Modus hat jedes Band einen Griff:
 * antippen wählt es aus, ziehen ändert Frequenz (waagerecht) und Gain (senkrecht, 0,5-dB-Raster).
 * Berührungen neben den Griffen bleiben unangetastet, damit die Seite darüber scrollbar bleibt.
 */
@Composable
fun EqGraph(
    bands: List<PeqBand>,
    modifier: Modifier = Modifier,
    selected: Int = -1,
    interactive: Boolean = false,
    /** Griffe lassen sich ziehen. Aus heißt: nur ansehen und Bänder antippen. */
    editable: Boolean = interactive,
    onSelect: (Int) -> Unit = {},
    onBandChange: (Int, PeqBand) -> Unit = { _, _ -> },
) {
    val colors = MaterialTheme.colorScheme
    val measurer = rememberTextMeasurer()
    val labelStyle = MaterialTheme.typography.labelSmall.copy(color = colors.onSurfaceVariant)
    val handleStyle = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Bold)

    val frequencies = remember { Biquad.logFrequencies(POINTS) }
    val curve = remember(bands) { FloatArray(POINTS) { Biquad.gainAt(bands, frequencies[it]).toFloat() } }

    val currentBands by rememberUpdatedState(bands)
    val currentSelect by rememberUpdatedState(onSelect)
    val currentChange by rememberUpdatedState(onBandChange)

    val gestures = if (!interactive) Modifier else Modifier.pointerInput(editable) {
        val reach = 30.dp.toPx()
        val insets = plotInsets(density)
        awaitEachGesture {
            val down = awaitFirstDown(requireUnconsumed = false)
            val plot = plotRect(size.width.toFloat(), size.height.toFloat(), insets)
            val index = currentBands.indices.minByOrNull { (handle(currentBands[it], plot) - down.position).getDistance() }
                ?: return@awaitEachGesture
            if ((handle(currentBands[index], plot) - down.position).getDistance() > reach) return@awaitEachGesture

            currentSelect(index)
            if (!editable) return@awaitEachGesture
            down.consume()
            drag(down.id) { change ->
                change.consume()
                val gain = (yToGain(change.position.y, plot) * 2).roundToInt() / 2f
                currentChange(
                    index,
                    currentBands[index].copy(
                        freq = snapFrequency(xToFreq(change.position.x, plot)).coerceIn(PeqLimits.FREQ_MIN, PeqLimits.FREQ_MAX),
                        gain = gain.coerceIn(-PeqLimits.GAIN_MAX, PeqLimits.GAIN_MAX),
                    ),
                )
            }
        }
    }

    Canvas(modifier.then(gestures)) {
        val plot = plotRect(size.width, size.height, if (interactive) plotInsets(density) else PlotInsets(0f, 0f, 0f, 0f))
        val grid = colors.outlineVariant

        for (db in listOf(-12, -6, 0, 6, 12)) {
            val y = gainToY(db.toFloat(), plot)
            drawLine(if (db == 0) colors.outline else grid, Offset(plot.left, y), Offset(plot.right, y), strokeWidth = if (db == 0) 1.5.dp.toPx() else 1.dp.toPx())
            if (interactive) {
                val label = measurer.measure(if (db > 0) "+$db" else db.toString(), labelStyle)
                drawText(label, topLeft = Offset(plot.left - label.size.width - 6.dp.toPx(), y - label.size.height / 2f))
            }
        }
        for (hz in listOf(50, 100, 200, 500, 1000, 2000, 5000, 10000)) {
            val x = freqToX(hz.toFloat(), plot)
            drawLine(grid, Offset(x, plot.top), Offset(x, plot.bottom), strokeWidth = 1.dp.toPx())
        }
        if (interactive) {
            for ((hz, text) in listOf(20 to "20", 100 to "100", 1000 to "1k", 10000 to "10k", 20000 to "20k")) {
                val label = measurer.measure(text, labelStyle)
                val x = (freqToX(hz.toFloat(), plot) - label.size.width / 2f).coerceIn(plot.left, plot.right - label.size.width)
                drawText(label, topLeft = Offset(x, plot.bottom + 4.dp.toPx()))
            }
        }

        val line = Path()
        for (i in 0 until POINTS) {
            val x = plot.left + plot.width * i / (POINTS - 1)
            val y = gainToY(curve[i], plot)
            if (i == 0) line.moveTo(x, y) else line.lineTo(x, y)
        }
        val area = Path().apply {
            addPath(line)
            lineTo(plot.right, gainToY(0f, plot))
            lineTo(plot.left, gainToY(0f, plot))
            close()
        }
        // Gesperrt (EQ aus) wird die Kurve neutral gezeichnet: sie wirkt gerade nicht.
        val accent = if (editable || !interactive) colors.primary else colors.outline
        clipRect(plot.left, plot.top, plot.right, plot.bottom) {
            drawPath(area, accent.copy(alpha = 0.16f))
            drawPath(line, accent, style = Stroke(width = 3.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
        }

        if (interactive) {
            // Das gewählte Band zuletzt, damit es über den anderen liegt.
            for (index in bands.indices.sortedBy { it == selected }) {
                val center = handle(bands[index], plot)
                val active = index == selected
                val radius = (if (active) 13 else 10).dp.toPx()
                drawCircle(if (active) accent else colors.surfaceBright, radius, center)
                drawCircle(accent, radius, center, style = Stroke(2.dp.toPx()))
                val number = measurer.measure((index + 1).toString(), handleStyle.copy(color = if (active) colors.surfaceBright else accent))
                drawText(number, topLeft = center - Offset(number.size.width / 2f, number.size.height / 2f))
            }
        }
    }
}

private data class PlotInsets(val left: Float, val top: Float, val right: Float, val bottom: Float)

private fun plotInsets(density: Float) = PlotInsets(left = 34 * density, top = 14 * density, right = 14 * density, bottom = 24 * density)

private fun plotRect(width: Float, height: Float, insets: PlotInsets) =
    Rect(insets.left, insets.top, width - insets.right, height - insets.bottom)
