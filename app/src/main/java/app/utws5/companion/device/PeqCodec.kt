package app.utws5.companion.device

import app.utws5.companion.eq.FilterType
import app.utws5.companion.eq.PeqBand
import kotlin.math.roundToInt

/** Ein Band in Geräteeinheiten: Gain in 0,1 dB, Frequenz in Hz, Q × 100, Filter-Byte. */
data class RawBand(val gain: Int, val freq: Int, val q: Int, val filter: Int)

/**
 * Band-Payload von cc18 (SET) und cd19 (GET-Antwort), 9 Byte:
 * `<slot> <band> <gain:int16 BE, 0,1 dB> <freq:uint16 BE, Hz> <q:uint16 BE, ×100> <filter>`
 */
object PeqCodec {
    fun encodeBand(slot: Int, index: Int, band: PeqBand): ByteArray {
        val b = band.normalized()
        val gain = (b.gain * 10).roundToInt()
        val q = (b.q * 100).roundToInt()
        return byteArrayOf(
            slot.toByte(), index.toByte(),
            (gain shr 8).toByte(), gain.toByte(),
            (b.freq shr 8).toByte(), b.freq.toByte(),
            (q shr 8).toByte(), q.toByte(),
            b.type.ordinal.toByte(),
        )
    }

    /** @return Bandindex und Band, oder null bei unerwartetem Format. */
    fun decodeBand(payload: ByteArray): Pair<Int, PeqBand>? {
        if (payload.size < 9) return null
        val type = FilterType.entries.getOrNull(payload[8].toInt() and 0xFF) ?: return null
        val band = PeqBand(
            type = type,
            gain = int16(payload, 2) / 10f,
            freq = uint16(payload, 4),
            q = uint16(payload, 6) / 100f,
        )
        return (payload[1].toInt() and 0xFF) to band
    }

    /** Rohwerte eines Bandes, so wie cc18/cc19 sie führen – für den Namensspeicher in UserEq3. */
    fun encodeRawBand(slot: Int, index: Int, band: RawBand): ByteArray = byteArrayOf(
        slot.toByte(), index.toByte(),
        (band.gain shr 8).toByte(), band.gain.toByte(),
        (band.freq shr 8).toByte(), band.freq.toByte(),
        (band.q shr 8).toByte(), band.q.toByte(),
        band.filter.toByte(),
    )

    fun decodeRawBand(payload: ByteArray): RawBand? {
        if (payload.size < 9) return null
        return RawBand(gain = int16(payload, 2), freq = uint16(payload, 4), q = uint16(payload, 6), filter = payload[8].toInt() and 0xFF)
    }

    /** Master-Gain für cc2b: `<slot> <int16 BE, 0,1 dB>`. */
    fun encodeMasterGain(slot: Int, db: Float): ByteArray {
        val value = (db * 10).roundToInt()
        return byteArrayOf(slot.toByte(), (value shr 8).toByte(), value.toByte())
    }

    /** Antwort auf cc2c; je nach Firmware mit oder ohne vorangestelltes Slot-Byte. */
    fun decodeMasterGain(payload: ByteArray): Float? = when {
        payload.size >= 3 -> int16(payload, 1) / 10f
        payload.size == 2 -> int16(payload, 0) / 10f
        else -> null
    }

    private fun uint16(p: ByteArray, at: Int) = ((p[at].toInt() and 0xFF) shl 8) or (p[at + 1].toInt() and 0xFF)
    private fun int16(p: ByteArray, at: Int) = uint16(p, at).toShort().toInt()
}
