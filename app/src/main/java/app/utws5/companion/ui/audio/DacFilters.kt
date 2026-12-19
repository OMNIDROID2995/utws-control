package app.utws5.companion.ui.audio

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.RadioButtonUnchecked
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import app.utws5.companion.R
import app.utws5.companion.ui.components.Footnote
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** Impulsantworten der vier Filter aus `assets/dac_filters.json`; schematisch, Spitze auf 1 normiert. */
@Serializable
private data class FilterCurves(val span: Int = 70, val curves: List<List<Float>> = emptyList())

private class FilterText(val name: Int, val description: Int, val codec: Int, val music: Int)

private val FILTERS = listOf(
    FilterText(R.string.dac_filter_0_name, R.string.dac_filter_0_text, R.string.dac_filter_0_codec, R.string.dac_filter_0_music),
    FilterText(R.string.dac_filter_1_name, R.string.dac_filter_1_text, R.string.dac_filter_1_codec, R.string.dac_filter_1_music),
    FilterText(R.string.dac_filter_2_name, R.string.dac_filter_2_text, R.string.dac_filter_2_codec, R.string.dac_filter_2_music),
    FilterText(R.string.dac_filter_3_name, R.string.dac_filter_3_text, R.string.dac_filter_3_codec, R.string.dac_filter_3_music),
)

private val lenientJson = Json { ignoreUnknownKeys = true }

/** Vier Karten, eine je Tiefpassfilter des AK4332. Antippen setzt den Filter sofort. */
@Composable
fun DacFilterSection(active: Int?, enabled: Boolean, onSelect: (Int) -> Unit) {
    val context = LocalContext.current
    val data by produceState<FilterCurves?>(null) {
        value = withContext(Dispatchers.IO) {
            runCatching {
                context.assets.open("dac_filters.json").use { lenientJson.decodeFromString(FilterCurves.serializer(), it.readBytes().decodeToString()) }
            }.getOrNull()
        }
    }

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(
            stringResource(R.string.dac_title),
            style = MaterialTheme.typography.titleSmall,
            color = MaterialTheme.colorScheme.primary,
            modifier = Modifier.padding(start = 16.dp, top = 4.dp),
        )
        FILTERS.forEachIndexed { index, text ->
            FilterCard(
                text = text,
                curve = data?.curves?.getOrNull(index),
                span = data?.span ?: 70,
                selected = active == index,
                enabled = enabled && active != null,
                onClick = { onSelect(index) },
            )
        }
        Footnote(stringResource(R.string.dac_footnote), Modifier.padding(top = 4.dp))
    }
}

@Composable
private fun FilterCard(text: FilterText, curve: List<Float>?, span: Int, selected: Boolean, enabled: Boolean, onClick: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    Surface(
        selected = selected,
        onClick = onClick,
        enabled = enabled,
        shape = RoundedCornerShape(28.dp),
        color = if (selected) colors.primaryContainer else colors.surfaceBright,
        contentColor = if (selected) colors.onPrimaryContainer else colors.onSurface,
        border = if (selected) BorderStroke(2.dp, colors.primary) else null,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Icon(
                    if (selected) Icons.Rounded.CheckCircle else Icons.Rounded.RadioButtonUnchecked,
                    contentDescription = null,
                    tint = if (selected) colors.primary else colors.onSurfaceVariant,
                )
                Text(stringResource(text.name), style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            }
            if (curve != null) {
                ImpulseGraph(curve, span, Modifier.fillMaxWidth().height(132.dp))
            }
            Text(stringResource(text.description), style = MaterialTheme.typography.bodyMedium)
            Hint(stringResource(R.string.dac_label_codec), stringResource(text.codec))
            Hint(stringResource(R.string.dac_label_music), stringResource(text.music))
        }
    }
}

@Composable
private fun Hint(label: String, text: String) {
    Column {
        Text(label, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.primary)
        Text(text, style = MaterialTheme.typography.bodyMedium)
    }
}

/**
 * Impulsantwort im Stil des EQ-Graphen: Kurve in der Akzentfarbe, Nulllinie, dezentes Raster,
 * x-Achse in Abtastwerten.
 */
@Composable
private fun ImpulseGraph(curve: List<Float>, span: Int, modifier: Modifier = Modifier) {
    val colors = MaterialTheme.colorScheme
    val measurer = rememberTextMeasurer()
    val labelStyle = MaterialTheme.typography.labelSmall.copy(color = colors.onSurfaceVariant)
    val axis = stringResource(R.string.dac_axis_samples)

    Canvas(modifier.clearAndSetSemantics { }) {
        val caption = measurer.measure(axis, labelStyle)
        val bottom = size.height - caption.size.height - 4.dp.toPx()
        val top = 4.dp.toPx()
        val left = 0f
        val right = size.width
        val low = -0.6f
        val high = 1.1f
        fun x(sample: Float) = left + sample / span * (right - left)
        fun y(value: Float) = top + (high - value) / (high - low) * (bottom - top)

        for (sample in 0..span step 10) {
            drawLine(colors.outlineVariant, Offset(x(sample.toFloat()), top), Offset(x(sample.toFloat()), bottom), strokeWidth = 1.dp.toPx())
        }
        for (level in listOf(-0.5f, 0.5f, 1f)) {
            drawLine(colors.outlineVariant, Offset(left, y(level)), Offset(right, y(level)), strokeWidth = 1.dp.toPx())
        }
        drawLine(colors.outline, Offset(left, y(0f)), Offset(right, y(0f)), strokeWidth = 1.5.dp.toPx())

        if (curve.size > 1) {
            val path = Path()
            curve.forEachIndexed { i, value ->
                val px = x(i.toFloat() / (curve.size - 1) * span)
                val py = y(value.coerceIn(low, high))
                if (i == 0) path.moveTo(px, py) else path.lineTo(px, py)
            }
            drawPath(path, colors.primary, style = Stroke(width = 2.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
        }

        for (sample in 0..span step 20) {
            val label = measurer.measure(sample.toString(), labelStyle)
            val px = (x(sample.toFloat()) - label.size.width / 2f).coerceIn(left, right - label.size.width)
            drawText(label, topLeft = Offset(px, size.height - label.size.height))
        }
        // Oben rechts ist bei allen vier Kurven frei.
        drawText(caption, topLeft = Offset(right - caption.size.width - 6.dp.toPx(), top + 2.dp.toPx()))
    }
}
