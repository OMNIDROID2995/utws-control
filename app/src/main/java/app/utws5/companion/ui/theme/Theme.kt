package app.utws5.companion.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialExpressiveTheme
import androidx.compose.material3.MotionScheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.expressiveLightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext

/**
 * Material 3 Expressive. Ab Android 12 mit den dynamischen Systemfarben; Android 10 und 11 kennen
 * sie nicht und bekommen das feste violette Grundschema von Material 3.
 */
@Composable
fun CompanionTheme(content: @Composable () -> Unit) {
    val context = LocalContext.current
    val dark = isSystemInDarkTheme()
    val colors = when {
        Build.VERSION.SDK_INT >= 31 -> if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        dark -> darkColorScheme()
        else -> expressiveLightColorScheme()
    }
    MaterialExpressiveTheme(
        colorScheme = colors,
        motionScheme = MotionScheme.expressive(),
        content = content,
    )
}

/**
 * Bühne für das Produktfoto. Bewusst fest und in beiden Designs gleich: Das schwarze Gerät
 * braucht einen hellen Grund, auf dunklen oder kräftig getönten Flächen säuft es ab.
 */
object StageColors {
    val container = Color(0xFFEDE4FA)
    val onContainer = Color(0xFF1F1A2B)
    val onContainerVariant = Color(0xFF51496A)
    val track = Color(0xFFD5C8EC)
    val accent = Color(0xFF6A4FB3)
    val left = Color(0xFF1E78D6)
    val right = Color(0xFFD9251B)
}
