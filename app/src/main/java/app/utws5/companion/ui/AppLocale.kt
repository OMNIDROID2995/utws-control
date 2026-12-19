package app.utws5.companion.ui

import android.app.LocaleManager
import android.content.Context
import android.content.res.Configuration
import android.os.Build
import android.os.LocaleList
import java.util.IllformedLocaleException
import java.util.Locale

/**
 * Sprache der App. Vorgabe ist die Systemsprache; gibt es dafür keine Übersetzung, greifen die
 * englischen Texte. Ab Android 13 führt das System die Wahl (sie steht dann auch in den
 * App-Einstellungen des Systems), davor merkt sich die App die Sprache selbst.
 */
object AppLocale {
    /** Sprachen mit fertiger Übersetzung, Name jeweils in der eigenen Sprache. Neue auch in locales_config.xml eintragen. */
    val LANGUAGES = listOf(
        "de" to "Deutsch",
        "en" to "English",
        "zh" to "简体中文",
        "hi" to "हिन्दी",
        "es" to "Español",
        "fr" to "Français",
        "ar" to "العربية",
        "bn" to "বাংলা",
        "pt" to "Português",
    )

    /** Gewählte Sprache als Kürzel, null = Systemsprache. */
    fun chosen(context: Context, stored: String?): String? =
        if (Build.VERSION.SDK_INT >= 33) {
            val locales = context.getSystemService(LocaleManager::class.java)?.applicationLocales
            if (locales == null || locales.isEmpty) null else locales[0].language
        } else {
            stored
        }

    /** Ab Android 13: Wahl ans System geben; es baut die Oberfläche selbst neu auf. */
    fun applyToSystem(context: Context, tag: String?) {
        if (Build.VERSION.SDK_INT < 33) return
        context.getSystemService(LocaleManager::class.java)?.applicationLocales =
            if (tag == null) LocaleList.getEmptyLocaleList() else LocaleList.forLanguageTags(tag)
    }

    /**
     * Kontext in der Sprache der App. Zahlen bekommen immer westliche Ziffern (auch auf Arabisch
     * und Bengalisch), das Dezimaltrennzeichen folgt der Sprache.
     */
    fun wrap(base: Context, stored: String?): Context {
        val current = base.resources.configuration.locales[0]
        val locale = if (Build.VERSION.SDK_INT >= 33) current else stored?.let(Locale::forLanguageTag) ?: current
        val western = try {
            Locale.Builder().setLocale(locale).setUnicodeLocaleKeyword("nu", "latn").build()
        } catch (e: IllformedLocaleException) {
            locale
        }
        Locale.setDefault(western)
        val configuration = Configuration(base.resources.configuration)
        configuration.setLocale(western)
        return base.createConfigurationContext(configuration)
    }
}
