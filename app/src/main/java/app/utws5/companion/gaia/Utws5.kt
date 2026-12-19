package app.utws5.companion.gaia

import java.util.UUID

/**
 * Protokoll-Konstanten des FiiO UTWS5 (siehe docs/PROTOCOL.md).
 *
 * Request = 0xCC<id>, Response = 0xCD<id>, Fehler = 0xCD<id | 0x80>.
 * SET-Befehle haben gerade IDs, das passende GET ist meist ID + 1.
 */
object Utws5 {
    val SPP_UUID: UUID = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")

    const val VENDOR_QTIL = 0x000A
    const val VENDOR_FIIO = 0x001D

    const val REQUEST = 0xCC00
    const val RESPONSE = 0xCD00
    const val ERROR_BIT = 0x0080

    const val SET_DAC_FILTER = 0x01
    const val GET_DAC_FILTER = 0x02
    const val GET_BATTERY = 0x05
    const val RESET_PAIRING = 0x07
    const val SHUTDOWN = 0x09
    const val SET_BALANCE = 0x0A
    const val GET_BALANCE = 0x0B
    const val SET_MEDIA_VOLUME = 0x0C
    const val GET_MEDIA_VOLUME = 0x0D
    const val SET_TONE_VOLUME = 0x0E
    const val GET_TONE_VOLUME = 0x0F
    const val SET_CALL_VOLUME = 0x10
    const val GET_CALL_VOLUME = 0x11
    const val SET_IDLE_OFF = 0x12
    const val GET_IDLE_OFF = 0x13
    const val GET_BUTTON_SCHEME = 0x15
    const val SET_EQ_ENABLED = 0x16
    const val GET_EQ_ENABLED = 0x17
    const val SET_EQ_BAND = 0x18
    const val GET_EQ_BAND = 0x19
    const val SET_EQ_PRESET = 0x1A
    const val GET_EQ_PRESET = 0x1B
    const val SET_PROMPT_LANGUAGE = 0x1C
    const val GET_PROMPT_LANGUAGE = 0x1D
    const val SET_LEDS = 0x1E
    const val GET_LEDS = 0x1F
    const val GET_NAME = 0x21
    const val SET_AMBIENT = 0x24
    const val GET_AMBIENT = 0x25
    const val SET_CODECS = 0x28
    const val GET_CODECS = 0x29
    const val GET_ACTIVE_CODEC = 0x2A
    const val SET_EQ_MASTER_GAIN = 0x2B
    const val GET_EQ_MASTER_GAIN = 0x2C
    const val GET_SUPPORTED_CODECS = 0x2E
    const val GET_EQ_PRESET_NAME = 0x2F
    const val SET_EQ_PRESET_NAME = 0x30

    const val AMBIENT_MAX = 16

    /** Pegel, den der Hardware-Knopf (links 3×) setzt und auf den das Gerät nach dem Einschalten fällt. */
    const val AMBIENT_BUTTON_LEVEL = 8

    /** Obergrenze der drei Lautstärkeregler. Aus den Mitschnitten nicht gesichert (höchster gesehener Wert: 0x14). */
    const val VOLUME_MAX = 32

    const val IDLE_OFF_MAX_MINUTES = 30

    const val EQ_BANDS = 10

    /** User-Slots, die als Presets dienen: Slot-Byte 0 = UserEq1, 1 = UserEq2. */
    const val EQ_SLOTS = 2

    /** UserEq3 (Slot-Byte 2) ist kein Preset mehr, sondern der Speicher für lange Namen. */
    const val NAME_STORE_SLOT = 2

    /** Feste Presets der Firmware belegen cc1a/cc1b 0..6; ihre Kurven sind nicht lesbar. */
    const val STOCK_PRESETS = 7

    /** Preset-Nummer (cc1a/cc1b) von UserEq1; UserEq2 ist eins höher. */
    const val FIRST_USER_PRESET = 7

    /** Preset-Nummer von UserEq3. Wird nie aktiviert. */
    const val NAME_STORE_PRESET = 9

    const val PRESET_NAME_BYTES = 8

    const val DAC_FILTERS = 4
    const val BALANCE_MAX = 12
    const val PROMPT_ENGLISH = 1
    const val PROMPT_CHINESE = 2

    const val CODEC_APTX_ADAPTIVE = 0x01
    const val CODEC_AAC = 0x02
    const val CODEC_LDAC = 0x04
    const val CODEC_APTX = 0x08
    const val CODEC_LHDC = 0x40

    /** Alle Bits, die cc28 setzen darf. Die Bits 4, 5 und 7 sind unbenutzt und bleiben 0; SBC ist immer an. */
    const val CODEC_MASK = 0x4F

    /** Reihenfolge für die Anzeige: von der höchsten Datenrate abwärts. */
    val CODEC_BITS = listOf(CODEC_LDAC, CODEC_LHDC, CODEC_APTX_ADAPTIVE, CODEC_APTX, CODEC_AAC)

    const val ACTIVE_NONE = 0x00
    const val ACTIVE_SBC = 0x01
    const val ACTIVE_AAC = 0x03
    const val ACTIVE_APTX = 0x05
    const val ACTIVE_LDAC = 0x0A

    /** Nur mit diesem Schema funktioniert der Ambient-Knopf. Die App liest den Wert, schreibt ihn aber nie. */
    const val REQUIRED_BUTTON_SCHEME = 3

    private fun length(count: Int): (ByteArray) -> Boolean = { it.size == count }

    private fun byte(low: Int, high: Int): (ByteArray) -> Boolean = { it.size == 1 && (it[0].toInt() and 0xFF) in low..high }

    private fun ByteArray.u(index: Int) = this[index].toInt() and 0xFF

    /**
     * Whitelist: Befehls-ID → Prüfung der Payload. Alles andere lehnt [GaiaClient] ab.
     *
     * Das ist Absicht und kein Komfort-Feature: Leere Frames an unbekannte IDs sind am Gerät teils
     * Aktionen (cc07 ohne Payload = Kopplung zurücksetzen, cc01 = DAC-Filter setzen), das
     * Button-Schema (cc15) darf nie geschrieben werden, weil sonst der Hardware-Trigger fürs Ambient
     * wegfällt, und UserEq3 (cc1a 09) wird nie aktiviert. Neue Befehle erst hier eintragen, wenn sie
     * per Mitschnitt gesichert sind. Kein Scan über unbekannte IDs.
     */
    val ALLOWED: Map<Int, (ByteArray) -> Boolean> = mapOf(
        SET_DAC_FILTER to byte(0, DAC_FILTERS - 1), GET_DAC_FILTER to length(0),
        GET_BATTERY to length(0),
        SET_BALANCE to { it.size == 2 && it.u(0) in 0..1 && it.u(1) <= BALANCE_MAX }, GET_BALANCE to length(0),
        SET_MEDIA_VOLUME to length(1), GET_MEDIA_VOLUME to length(0),
        SET_TONE_VOLUME to length(1), GET_TONE_VOLUME to length(0),
        SET_CALL_VOLUME to length(1), GET_CALL_VOLUME to length(0),
        SET_IDLE_OFF to byte(0, IDLE_OFF_MAX_MINUTES), GET_IDLE_OFF to length(0),
        GET_BUTTON_SCHEME to length(0),
        SET_EQ_ENABLED to byte(0, 1), GET_EQ_ENABLED to length(0),
        SET_EQ_BAND to { it.size == 9 && it.u(0) <= NAME_STORE_SLOT && it.u(1) < EQ_BANDS },
        GET_EQ_BAND to { it.size == 2 && it.u(0) <= NAME_STORE_SLOT && it.u(1) < EQ_BANDS },
        SET_EQ_PRESET to byte(0, NAME_STORE_PRESET - 1), GET_EQ_PRESET to length(0),
        SET_PROMPT_LANGUAGE to byte(PROMPT_ENGLISH, PROMPT_CHINESE), GET_PROMPT_LANGUAGE to length(0),
        SET_LEDS to byte(0, 1), GET_LEDS to length(0),
        GET_NAME to length(0),
        SET_AMBIENT to byte(0, AMBIENT_MAX), GET_AMBIENT to length(0),
        SET_CODECS to { it.size == 1 && it.u(0) and CODEC_MASK.inv() == 0 }, GET_CODECS to length(0),
        GET_ACTIVE_CODEC to length(0), GET_SUPPORTED_CODECS to length(0),
        SET_EQ_MASTER_GAIN to { it.size == 3 && it.u(0) < EQ_SLOTS }, GET_EQ_MASTER_GAIN to byte(0, EQ_SLOTS - 1),
        GET_EQ_PRESET_NAME to byte(0, NAME_STORE_SLOT),
        SET_EQ_PRESET_NAME to { it.size == 1 + PRESET_NAME_BYTES && it.u(0) <= NAME_STORE_SLOT },
    )

    /**
     * Befehle, die den Hörer ausschalten oder alle Kopplungen löschen. Sie gehen nur mit genau
     * dieser Payload und nur über [GaiaClient.destructive] raus – nie über `request`, nie automatisch.
     */
    val DESTRUCTIVE: Map<Int, ByteArray> = mapOf(
        SHUTDOWN to byteArrayOf(0x03),
        RESET_PAIRING to ByteArray(0),
    )
}
