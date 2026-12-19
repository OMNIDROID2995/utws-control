package app.utws5.companion.ui

import android.animation.ValueAnimator
import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableFloatState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.ClipOp
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.util.lerp
import androidx.core.view.WindowCompat
import app.utws5.companion.R
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin

/*
 * Startanimation „Klangwelle“: Eine blau-rote Welle rollt sich zu den beiden Ohrbügeln des Icons auf.
 * Zeiten und Maße stimmen mit `intro.py` der Desktop-App überein.
 */

private const val REVEAL_START = 1.95f
private const val DURATION = 2.55f

/** Stockt der Start kurz, läuft die Animation langsamer weiter, statt zu springen. */
private const val MAX_STEP = 1 / 25f

private val Blue = Color(0xFF2F8FF0)
private val Red = Color(0xFFD9251B)
private val Gold = Color(0xFFE9C46A)
private val NameColor = Color(0xFFEDE8F5)

/** Farbe des Systemstartbilds (`start_stage` in colors.xml); daraus blendet der Verlauf auf. */
private val StageFlat = Color(0xFF1C1A1F)
private val StageTop = Color(0xFF26242A)
private val StageBottom = Color(0xFF121115)

// Das Motiv in den Koordinaten von artwork/icon.svg (1024 × 1024).
private const val POINTS = 120
private const val WAVE_Y = 560f
private const val SLIDER_Y = 290f
private val Center = Offset(512f, 516f)
private val Sliders = listOf(Offset(396.4f, 310.4f), Offset(512f, 262.8f), Offset(627.6f, 324f))

private fun seg(t: Float, start: Float, end: Float) = ((t - start) / (end - start)).coerceIn(0f, 1f)
private fun out(x: Float, power: Int = 3) = 1 - (1 - x).pow(power)
private fun inOut(x: Float) = if (x < 0.5f) 4 * x * x * x else 1 - (2 - 2 * x).pow(3) / 2
private fun spring(x: Float, frequency: Float = 2.2f, damping: Float = 5.5f) = when {
    x <= 0f -> 0f
    x >= 1f -> 1f
    else -> 1 - exp(-damping * x) * cos(frequency * 2 * PI.toFloat() * x)
}

private fun icon(x: Float, y: Float) = Offset(277.4f + 1.7f * x, 412 + 1.7f * y)

private val Tip = icon(36f, 94f)
private val BodyStart = icon(96f, 156f)
private val BodyEnd = icon(44f, 212f)

/** Der linke Bügel als gleichmäßig verteilte Punkte, vom Gehäuse bis zur Spitze. */
private val Hook: List<Offset> by lazy {
    val raw = mutableListOf(Offset(106f, 146f))
    listOf(
        listOf(Offset(128f, 114f), Offset(133f, 80f), Offset(122f, 52f)),
        listOf(Offset(111f, 23f), Offset(90f, 8f), Offset(67f, 8f)),
        listOf(Offset(33f, 8f), Offset(6f, 32f), Offset(8f, 63f)),
        listOf(Offset(9f, 79f), Offset(20f, 89f), Offset(36f, 94f)),
    ).forEach { (c1, c2, end) ->
        val start = raw.last()
        for (i in 1..40) {
            val t = i / 40f
            val u = 1 - t
            raw += start * (u * u * u) + c1 * (3 * u * u * t) + c2 * (3 * u * t * t) + end * (t * t * t)
        }
    }
    val lengths = raw.zipWithNext { a, b -> (b - a).getDistance() }.runningFold(0f, Float::plus)
    var j = 0
    List(POINTS) { i ->
        val s = lengths.last() * i / (POINTS - 1)
        while (j < lengths.size - 2 && lengths[j + 1] < s) j++
        val f = (s - lengths[j]) / (lengths[j + 1] - lengths[j])
        val p = raw[j] + (raw[j + 1] - raw[j]) * f
        icon(p.x, p.y)
    }
}

/**
 * Zeigt [content] und beim echten Neustart ([play]) darüber die Animation. Die Oberfläche darunter baut sich
 * währenddessen auf und verbindet schon; Antippen springt zum Ende. Sind Animationen im System
 * abgeschaltet, entfällt sie.
 */
@Composable
fun StartAnimation(play: Boolean, content: @Composable () -> Unit) {
    var running by remember { mutableStateOf(play && ValueAnimator.areAnimatorsEnabled()) }
    val time = remember { mutableFloatStateOf(0f) }
    val reveal = { if (running) seg(time.floatValue, REVEAL_START, DURATION) else 1f }

    Box(Modifier.fillMaxSize()) {
        Box(
            Modifier.graphicsLayer {
                val zoom = lerp(1.08f, 1f, out(reveal()))
                scaleX = zoom
                scaleY = zoom
            },
        ) { content() }
        if (running) {
            Stage(time)
            LaunchedEffect(Unit) {
                var last = withFrameNanos { it }
                while (time.floatValue < DURATION) {
                    val now = withFrameNanos { it }
                    time.floatValue += min((now - last) / 1e9f, MAX_STEP)
                    last = now
                }
                running = false
            }
        }
    }
}

@Composable
private fun Stage(time: MutableFloatState) {
    val name = stringResource(R.string.app_name)
    val measurer = rememberTextMeasurer()
    val wave = remember { Path() }
    val hole = remember { Path() }

    // Auf der dunklen Bühne helle Symbole in der Statusleiste; sobald die App darunter liegt, wieder passend zum Design.
    val window = LocalActivity.current?.window
    val lightBars = !isSystemInDarkTheme()
    val opened by remember { derivedStateOf { time.floatValue > (REVEAL_START + DURATION) / 2 } }
    if (window != null && lightBars) {
        val bars = remember(window) { WindowCompat.getInsetsController(window, window.decorView) }
        DisposableEffect(opened) {
            bars.isAppearanceLightStatusBars = opened
            bars.isAppearanceLightNavigationBars = opened
            onDispose {
                bars.isAppearanceLightStatusBars = true
                bars.isAppearanceLightNavigationBars = true
            }
        }
    }

    Canvas(
        Modifier
            .fillMaxSize()
            .pointerInput(Unit) { detectTapGestures(onPress = { time.floatValue = max(time.floatValue, REVEAL_START) }) },
    ) {
        val t = time.floatValue
        val reveal = seg(t, REVEAL_START, DURATION)
        val center = Offset(size.width / 2, size.height * 0.46f)
        hole.rewind()
        if (reveal > 0) {
            val radius = hypot(center.x, max(center.y, size.height - center.y)) * inOut(reveal)
            hole.addOval(Rect(center, radius))
        }
        clipPath(hole, ClipOp.Difference) {
            val fade = seg(t, 0f, 0.4f)
            drawRect(Brush.verticalGradient(listOf(lerp(StageFlat, StageTop, fade), lerp(StageFlat, StageBottom, fade))))

            val motif = minOf(size.width * 0.74f, size.height * 0.55f, 400.dp.toPx())
            val scale = motif / 620
            withTransform({
                translate(center.x, center.y)
                val zoom = scale * lerp(1f, 1.12f, reveal * reveal * reveal)
                scale(zoom, zoom, Offset.Zero)
                translate(-Center.x, -Center.y)
            }) { motif(t, size.width / scale / 2 + 60, wave) }
            name(measurer, name, t, Offset(center.x, center.y + scale * 300), motif / 400, 1 - reveal)
        }
    }
}

private fun DrawScope.motif(t: Float, span: Float, path: Path) {
    val morph = inOut(seg(t, 0.85f, 1.5f))
    val amplitude = if (t > 0 && t < 1.5f) 135 * sin(PI.toFloat() * t / 1.5f).pow(0.8f) else 0f
    val count = max(2, (POINTS * out(seg(t, 0f, 0.6f))).roundToInt())
    val width = lerp(9f, 27.2f, morph)
    val glow = 1 - seg(t, 1.2f, 1.8f)
    val body = spring(seg(t, 1.25f, 1.85f), 1.5f)
    val tip = spring(seg(t, 1.35f, 1.9f))

    for (right in listOf(false, true)) {
        val color = if (right) Red else Blue
        fun side(x: Float) = if (right) 1024 - x else x
        path.rewind()
        for (i in 0 until count) {
            val f = i / (POINTS - 1f)
            val waveX = 512 - span * f
            val waveY = WAVE_Y + amplitude * exp(-(f * 1.9f) * (f * 1.9f)) * sin(t * 13 - f * 17)
            val part = inOut((morph * 1.35f - 0.35f * (1 - f)).coerceIn(0f, 1f))
            val x = side(lerp(waveX, Hook[i].x, part))
            val y = lerp(waveY, Hook[i].y, part)
            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        if (glow > 0.01f) {
            for (k in 6 downTo 1) drawPath(path, color, glow * 0.05f, Stroke(width + k * 13, cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
        drawPath(path, color, style = Stroke(width, cap = StrokeCap.Round, join = StrokeJoin.Round))
        if (body > 0) {
            val end = BodyStart + (BodyEnd - BodyStart) * body
            drawLine(color, Offset(side(BodyStart.x), BodyStart.y), Offset(side(end.x - 0.01f), end.y), 81.6f * min(1f, body * 2.5f), StrokeCap.Round)
        }
        if (tip > 0) drawCircle(color, 23 * tip, Offset(side(Tip.x), Tip.y))
    }

    if (morph < 1) {
        val spot = Offset(512f, WAVE_Y + (1 - morph) * amplitude * sin(t * 13))
        val radius = 14 * (1 - morph) * out(seg(t, 0f, 0.2f))
        for (k in 5 downTo 1) drawCircle(Color.White, radius * (1 + k * 0.6f), spot, 0.09f * (1 - morph))
        drawCircle(Color.White, radius, spot, 1 - morph)
    }

    Sliders.forEachIndexed { i, knob ->
        val start = 1.3f + i * 0.08f
        if (t <= start) return@forEachIndexed
        val half = 59.5f * out(seg(t, start, start + 0.3f), 5)
        drawLine(Gold, Offset(knob.x, SLIDER_Y - half), Offset(knob.x, SLIDER_Y + half), 17f, StrokeCap.Round)
        val k = seg(t, start, start + 0.6f)
        drawCircle(Gold, 28.9f * min(1f, 3 * k), Offset(knob.x, lerp(SLIDER_Y, knob.y, spring(k, 1.6f, 5f))))
    }
}

private fun DrawScope.name(measurer: TextMeasurer, name: String, t: Float, top: Offset, unit: Float, fade: Float) {
    val alpha = out(seg(t, 1.45f, 1.85f)) * fade
    if (alpha <= 0) return
    val spacing = (1.5f + 10 * (1 - out(seg(t, 1.45f, 1.95f), 5))) * unit
    val layout = measurer.measure(name, TextStyle(fontSize = (30 * unit).toSp(), letterSpacing = spacing.toSp()), maxLines = 1, softWrap = false)
    drawText(layout, NameColor, Offset(top.x - (layout.size.width - spacing) / 2, top.y + 40 * unit), alpha)
}
