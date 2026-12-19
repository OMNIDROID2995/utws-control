package app.utws5.companion.eq

import kotlinx.serialization.json.Json
import java.util.Locale

object EqExport {
    private val json = Json { prettyPrint = true; encodeDefaults = true }

    /** Equalizer-APO-Text, lesbar von AutoEq-kompatiblen Tools, Peace, Wavelet-Konvertern usw. */
    fun toParametricText(profile: PeqProfile): String = buildString {
        append(String.format(Locale.ROOT, "Preamp: %.1f dB\n", profile.preamp))
        profile.bands.forEachIndexed { index, band ->
            val type = when (band.type) {
                FilterType.PEAK -> "PK"
                FilterType.LOW_SHELF -> "LSC"
                FilterType.HIGH_SHELF -> "HSC"
            }
            append(String.format(Locale.ROOT, "Filter %d: ON %s Fc %d Hz Gain %.1f dB Q %.2f\n", index + 1, type, band.freq, band.gain, band.q))
        }
    }

    fun toJson(profiles: List<PeqProfile>): String = json.encodeToString(ProfileFile.serializer(), ProfileFile(profiles = profiles))

    /** Dateiname ohne Zeichen, die Dateisysteme oder Share-Ziele nicht mögen. */
    fun fileName(name: String, extension: String): String =
        name.replace(Regex("""[\\/:*?"<>|]"""), "_").trim().ifEmpty { "profil" } + "." + extension
}
