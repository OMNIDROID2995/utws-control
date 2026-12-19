package app.utws5.companion.ui

import android.content.Context
import androidx.annotation.StringRes
import app.utws5.companion.R
import app.utws5.companion.gaia.Utws5

/** Anzeigename des gerade ausgehandelten A2DP-Codecs (cd2a). */
fun activeCodecLabel(context: Context, code: Int?): String = when (code) {
    null -> context.getString(R.string.value_unknown)
    Utws5.ACTIVE_NONE -> context.getString(R.string.codec_none)
    Utws5.ACTIVE_SBC -> context.getString(R.string.codec_sbc)
    Utws5.ACTIVE_AAC -> context.getString(R.string.codec_aac)
    Utws5.ACTIVE_APTX -> context.getString(R.string.codec_aptx)
    Utws5.ACTIVE_LDAC -> context.getString(R.string.codec_ldac)
    else -> context.getString(R.string.codec_unknown, "0x%02x".format(code))
}

/** Name zu einem Bit der Codec-Auswahl des Hörers (cc28/cc29/cc2e). */
@StringRes
fun codecBitLabel(bit: Int): Int = when (bit) {
    Utws5.CODEC_LDAC -> R.string.codec_ldac
    Utws5.CODEC_LHDC -> R.string.codec_lhdc
    Utws5.CODEC_APTX_ADAPTIVE -> R.string.codec_aptx_adaptive
    Utws5.CODEC_APTX -> R.string.codec_aptx
    else -> R.string.codec_aac
}

/** Namen der festen Presets in der Reihenfolge von cc1a/cc1b 0..6. */
val STOCK_PRESET_LABELS = listOf(
    R.string.preset_jazz, R.string.preset_pop, R.string.preset_rock, R.string.preset_dance,
    R.string.preset_rnb, R.string.preset_classic, R.string.preset_hiphop,
)
