package app.utws5.companion.ui.eq

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ButtonGroupDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.ToggleButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import app.utws5.companion.R
import app.utws5.companion.device.NameExt
import app.utws5.companion.eq.FilterType
import app.utws5.companion.ui.KeepLeftToRight
import app.utws5.companion.ui.components.ValueSlider
import app.utws5.companion.eq.PeqBand
import app.utws5.companion.eq.PeqLimits
import app.utws5.companion.ui.formatDecimal
import app.utws5.companion.ui.formatFrequency
import app.utws5.companion.ui.formatGain
import app.utws5.companion.ui.formatQ
import app.utws5.companion.ui.frequencyStep
import app.utws5.companion.ui.parseNumber
import app.utws5.companion.ui.snapFrequency
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.ln
import kotlin.math.pow
import kotlin.math.roundToInt

private enum class Field { FREQ, GAIN, Q }

private val FREQ_RATIO = PeqLimits.FREQ_MAX.toFloat() / PeqLimits.FREQ_MIN
private const val Q_RATIO = PeqLimits.Q_MAX / PeqLimits.Q_MIN

/**
 * Die drei Werte eines Bandes. Jeder hat einen Regler für grobe Züge, −/+ für den Feinschritt
 * und lässt sich durch Antippen des Werts exakt eintippen. Frequenz und Q laufen logarithmisch.
 */
@Composable
fun BandEditor(index: Int, band: PeqBand, onChange: (PeqBand) -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true) {
    var editing by remember { mutableStateOf<Field?>(null) }

    Column(modifier, verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(stringResource(R.string.eq_band, index + 1), style = MaterialTheme.typography.titleMedium)

        Row(
            Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(ButtonGroupDefaults.ConnectedSpaceBetween),
        ) {
            FilterType.entries.forEachIndexed { i, type ->
                ToggleButton(
                    checked = band.type == type,
                    onCheckedChange = { onChange(band.copy(type = type)) },
                    enabled = enabled,
                    modifier = Modifier.weight(1f),
                    shapes = when (i) {
                        0 -> ButtonGroupDefaults.connectedLeadingButtonShapes()
                        FilterType.entries.lastIndex -> ButtonGroupDefaults.connectedTrailingButtonShapes()
                        else -> ButtonGroupDefaults.connectedMiddleButtonShapes()
                    },
                ) { Text(stringResource(filterLabel(type)), maxLines = 1) }
            }
        }

        Parameter(
            label = stringResource(R.string.eq_frequency),
            enabled = enabled,
            value = formatFrequency(band.freq),
            position = ln(band.freq.toFloat() / PeqLimits.FREQ_MIN) / ln(FREQ_RATIO),
            onPositionChange = { onChange(band.copy(freq = snapFrequency(PeqLimits.FREQ_MIN * FREQ_RATIO.pow(it)))) },
            onStep = { direction ->
                // Abwärts gilt die Schrittweite des Bereichs darunter, sonst hängt man an 100 und 1000 fest.
                val step = frequencyStep(if (direction < 0) band.freq - 1 else band.freq)
                onChange(band.copy(freq = (band.freq + direction * step).coerceIn(PeqLimits.FREQ_MIN, PeqLimits.FREQ_MAX)))
            },
            onEdit = { editing = Field.FREQ },
        )
        Parameter(
            label = stringResource(R.string.eq_gain),
            enabled = enabled,
            value = formatGain(band.gain),
            position = (band.gain + PeqLimits.GAIN_MAX) / (2 * PeqLimits.GAIN_MAX),
            onPositionChange = { onChange(band.copy(gain = ((it * 2 - 1) * PeqLimits.GAIN_MAX * 10).roundToInt() / 10f)) },
            onStep = { onChange(band.copy(gain = ((band.gain * 10).roundToInt() + it) / 10f)) },
            onEdit = { editing = Field.GAIN },
        )
        Parameter(
            label = stringResource(R.string.eq_q),
            enabled = enabled,
            value = formatQ(band.q),
            position = ln(band.q / PeqLimits.Q_MIN) / ln(Q_RATIO),
            onPositionChange = { onChange(band.copy(q = (PeqLimits.Q_MIN * Q_RATIO.pow(it) * 100).roundToInt() / 100f)) },
            onStep = { onChange(band.copy(q = ((band.q * 100).roundToInt() + it * 5) / 100f)) },
            onEdit = { editing = Field.Q },
        )
    }

    when (editing) {
        Field.FREQ -> NumberDialog(stringResource(R.string.eq_frequency), band.freq.toString(), stringResource(R.string.unit_hz), { editing = null }) {
            onChange(band.copy(freq = it.roundToInt()))
        }
        Field.GAIN -> NumberDialog(stringResource(R.string.eq_gain), formatDecimal(band.gain), stringResource(R.string.unit_db), { editing = null }) {
            onChange(band.copy(gain = it))
        }
        Field.Q -> NumberDialog(stringResource(R.string.eq_q), formatQ(band.q), null, { editing = null }) {
            onChange(band.copy(q = it))
        }
        null -> Unit
    }
}

fun filterLabel(type: FilterType): Int = when (type) {
    FilterType.PEAK -> R.string.filter_peak
    FilterType.LOW_SHELF -> R.string.filter_low_shelf
    FilterType.HIGH_SHELF -> R.string.filter_high_shelf
}

@Composable
fun Parameter(
    label: String,
    value: String,
    position: Float,
    onPositionChange: (Float) -> Unit,
    onStep: (Int) -> Unit,
    onEdit: () -> Unit,
    enabled: Boolean = true,
) {
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(label, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f).padding(start = 12.dp))
            TextButton(onClick = onEdit, enabled = enabled) { Text(value, style = MaterialTheme.typography.titleMedium) }
        }
        // Gleiche Richtung wie die Achsen im Graphen.
        KeepLeftToRight {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = { onStep(-1) }, enabled = enabled) {
                    Icon(Icons.Rounded.Remove, contentDescription = stringResource(R.string.action_decrease))
                }
                ValueSlider(value = position.coerceIn(0f, 1f), onValueChange = onPositionChange, modifier = Modifier.weight(1f), enabled = enabled)
                IconButton(onClick = { onStep(1) }, enabled = enabled) {
                    Icon(Icons.Rounded.Add, contentDescription = stringResource(R.string.action_increase))
                }
            }
        }
    }
}

/** Exakte Eingabe eines Zahlenwerts; Grenzen setzt der Aufrufer bzw. das Modell. */
@Composable
fun NumberDialog(title: String, initial: String, suffix: String?, onDismiss: () -> Unit, onConfirm: (Float) -> Unit) {
    var field by remember { mutableStateOf(TextFieldValue(initial, TextRange(0, initial.length))) }
    val focus = remember { FocusRequester() }
    val parsed = parseNumber(field.text)
    val submit = {
        if (parsed != null) {
            onConfirm(parsed)
            onDismiss()
        }
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            OutlinedTextField(
                value = field,
                onValueChange = { field = it },
                textStyle = LocalTextStyle.current.copy(textDirection = TextDirection.Ltr),
                singleLine = true,
                isError = parsed == null,
                suffix = suffix?.let { { Text(it) } },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { submit() }),
                modifier = Modifier.focusRequester(focus),
            )
        },
        confirmButton = { TextButton(onClick = submit, enabled = parsed != null) { Text(stringResource(R.string.action_ok)) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) } },
    )
    LaunchedEffect(Unit) { focus.requestFocus() }
}

/**
 * Namenseingabe. Mit [extendedNames] (nicht null) geht der Name auch in den Verstärker; dann steht
 * darunter, was dort wirklich gespeichert wird – acht Byte ohne, 26 Byte mit Namensspeicher.
 */
@Composable
fun NameDialog(
    title: String,
    initial: String,
    confirm: String,
    onDismiss: () -> Unit,
    extendedNames: Boolean? = null,
    onConfirm: (String) -> Unit,
) {
    var field by remember { mutableStateOf(TextFieldValue(initial, TextRange(0, initial.length))) }
    val focus = remember { FocusRequester() }
    val valid = field.text.isNotBlank()
    val submit = {
        if (valid) {
            onConfirm(field.text.trim())
            onDismiss()
        }
    }
    val stored by produceState<String?>(null, field.text, extendedNames) {
        value = if (extendedNames == null) {
            null
        } else {
            withContext(Dispatchers.Default) {
                if (extendedNames) NameExt.ensureDictionary()
                NameExt.storedText(field.text, extendedNames)
            }
        }
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(
                    value = field,
                    onValueChange = { field = it },
                    singleLine = true,
                    label = { Text(stringResource(R.string.profile_name)) },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { submit() }),
                    modifier = Modifier.focusRequester(focus),
                )
                val kept = stored
                if (kept != null && valid) {
                    val shortened = kept != NameExt.clean(field.text)
                    Text(
                        when {
                            !shortened -> stringResource(R.string.eq_name_fits)
                            extendedNames == true -> stringResource(R.string.eq_name_shortened, kept)
                            else -> stringResource(R.string.eq_name_shortened_plain, kept)
                        },
                        style = MaterialTheme.typography.bodySmall,
                        color = if (shortened) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        },
        confirmButton = { TextButton(onClick = submit, enabled = valid) { Text(confirm) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) } },
    )
    LaunchedEffect(Unit) { focus.requestFocus() }
}
