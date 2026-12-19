package app.utws5.companion.ui

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.util.lerp
import app.utws5.companion.ui.StartEasing.out
import app.utws5.companion.ui.StartEasing.seg
import app.utws5.companion.ui.StartEasing.spring
import kotlin.math.min

private const val SLIDER_Y = 290f
private val Gold = Color(0xFFE9C46A)
private val Sliders = listOf(Offset(396.4f, 310.4f), Offset(512f, 262.8f), Offset(627.6f, 324f))

/** Das Zeichen über den Ohrbügeln in der Startanimation: die drei goldenen Regler des Icons (Koordinaten von artwork/icon.svg). */
internal fun DrawScope.startEmblem(t: Float) {
    Sliders.forEachIndexed { i, knob ->
        val start = 1.3f + i * 0.08f
        if (t <= start) return@forEachIndexed
        val half = 59.5f * out(seg(t, start, start + 0.3f), 5)
        drawLine(Gold, Offset(knob.x, SLIDER_Y - half), Offset(knob.x, SLIDER_Y + half), 17f, StrokeCap.Round)
        val k = seg(t, start, start + 0.6f)
        drawCircle(Gold, 28.9f * min(1f, 3 * k), Offset(knob.x, lerp(SLIDER_Y, knob.y, spring(k, 1.6f, 5f))))
    }
}
