package app.utws5.companion.device

import app.utws5.companion.gaia.Utws5
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.math.BigInteger
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction

/** Wie ein Slot-Name im Hörer steht. */
enum class NameKind {
    /** Klartext im Namensfeld (bis acht Byte). */
    PLAIN,

    /** Mit dem Wörterbuch gepackt, Fortsetzung in UserEq3. */
    LONG,

    /** Als langer Name markiert, aber nicht entschlüsselbar. */
    UNREADABLE,
}

data class SlotName(val text: String, val kind: NameKind = NameKind.PLAIN)

/** Zugriff auf den Hörer für [NameExt]; die Methoden liefern null bzw. false, wenn er nicht antwortet. */
interface NameIo {
    /** Namensfeld eines Slots ohne Slot-Byte, am ersten Nullbyte abgeschnitten. */
    suspend fun readName(slot: Int): ByteArray?
    suspend fun readBand(slot: Int, band: Int): RawBand?
    suspend fun writeName(slot: Int, field: ByteArray): Boolean
    suspend fun writeBand(slot: Int, band: Int, values: RawBand): Boolean
}

/**
 * Lange Preset-Namen im Hörer („NameExt2“, Abschnitt 14 des Reverse-Engineering-Dokuments).
 *
 * Das Namensfeld eines User-Presets fasst acht Byte. Für längere Namen dient UserEq3 (Slot 2) als
 * Speicher: Sein Name ist die Kennung `NameExt2`, seine Bänder 0–4 verlängern den Namen von Slot 0,
 * die Bänder 5–9 den von Slot 1. Der Text wird dafür mit einem festen Wörterbuch auf höchstens
 * 26 Byte gepackt; die Bandwerte, in denen die Bytes stecken, sind gültige EQ-Werte ohne Anhebung.
 *
 * Bindend für alle Clients sind Wörterbuch, Decoder und Layout – siehe docs/PROTOCOL.md, Abschnitt 14.
 */
object NameExt {
    val MAGIC = "NameExt2".toByteArray(Charsets.US_ASCII)
    val MAGIC_OLD = "NameExt1".toByteArray(Charsets.US_ASCII)
    const val MARK = 0x7F
    const val HEAD = 7
    const val BODY = 19
    const val CAPACITY = HEAD + BODY
    const val FIELD = Utws5.PRESET_NAME_BYTES
    private const val FIRST_PAIR = 112
    val EMPTY_BAND = RawBand(gain = 0, freq = 20, q = 25, filter = 0)

    /** Woher das eingefrorene Wörterbuch (11 077 Einträge) kommt: in der App aus den Assets. */
    @Volatile
    var dictionarySource: (() -> List<String>)? = null

    private class Dictionary(val words: List<String>) {
        val index: Map<String, Int> = HashMap<String, Int>(words.size * 2).also { map -> words.forEachIndexed { i, w -> map[w] = i } }

        /** Längster Eintrag in Codepunkten. */
        val longest: Int = words.maxOf { it.codePointCount(0, it.length) }
    }

    /** Wird erst beim ersten langen Namen geladen. */
    private val dictionary: Dictionary by lazy {
        Dictionary(checkNotNull(dictionarySource) { "Wörterbuch für lange Namen ist nicht eingerichtet" }())
    }

    /** Lädt das Wörterbuch abseits des Aufrufers, damit die Oberfläche beim ersten langen Namen nicht stockt. */
    suspend fun ensureDictionary() {
        withContext(Dispatchers.Default) { dictionary }
    }

    class InvalidStream(message: String) : Exception(message)

    // -------------------------------------------------------------------------- Text-Codec

    /** Bytestrom → Text. */
    @Throws(InvalidStream::class)
    fun decode(stream: ByteArray): String {
        val words = dictionary.words
        val out = StringBuilder()
        var i = 0
        while (i < stream.size) {
            val b = stream[i].toInt() and 0xFF
            when {
                b in 0x20..0x7E -> {
                    out.append(b.toChar())
                    i += 1
                }
                b in 1..4 -> {
                    if (i + 1 + b > stream.size) throw InvalidStream("abgeschnittenes Zeichen")
                    out.append(strictUtf8(stream, i + 1, b) ?: throw InvalidStream("ungültiges UTF-8"))
                    i += 1 + b
                }
                b in 0x80..0xEF -> {
                    out.append(words[b - 0x80])
                    i += 1
                }
                b >= 0xF0 || b in 0x05..0x1F -> {
                    val prefix = if (b >= 0xF0) b - 0xF0 else 16 + b - 0x05
                    if (i + 1 >= stream.size) throw InvalidStream("abgeschnittenes Token")
                    val x = stream[i + 1].toInt() and 0xFF
                    if (x == 0) throw InvalidStream("ungültiges Token")
                    out.append(words.getOrNull(FIRST_PAIR + prefix * 255 + (x - 1)) ?: throw InvalidStream("Token außerhalb des Wörterbuchs"))
                    i += 2
                }
                else -> throw InvalidStream("ungültiges Byte %02x".format(b))
            }
        }
        return out.toString()
    }

    private fun strictUtf8(bytes: ByteArray, offset: Int, length: Int): String? = try {
        Charsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT)
            .decode(ByteBuffer.wrap(bytes, offset, length)).toString()
    } catch (e: CharacterCodingException) {
        null
    }

    /** Text → kürzester Bytestrom (dynamische Programmierung von hinten, zeichenweise in Codepunkten). */
    fun encode(text: String): ByteArray {
        val dict = dictionary
        val points = text.codePoints().toArray()
        val n = points.size
        val cost = IntArray(n + 1)
        val stepLength = IntArray(n + 1) { 1 }
        val stepToken = arrayOfNulls<ByteArray>(n + 1)
        for (i in n - 1 downTo 0) {
            val point = points[i]
            require(point != 0) { "Nullzeichen ist nicht erlaubt" }
            val raw = String(Character.toChars(point)).toByteArray(Charsets.UTF_8)
            val literal = if (point in 0x20..0x7E) raw else byteArrayOf(raw.size.toByte()) + raw
            cost[i] = literal.size + cost[i + 1]
            stepLength[i] = 1
            stepToken[i] = literal
            val piece = StringBuilder()
            for (length in 1..minOf(dict.longest, n - i)) {
                piece.appendCodePoint(points[i + length - 1])
                val j = dict.index[piece.toString()] ?: continue
                val token = if (j < FIRST_PAIR) {
                    byteArrayOf((0x80 + j).toByte())
                } else {
                    val prefix = (j - FIRST_PAIR) / 255
                    byteArrayOf((if (prefix < 16) 0xF0 + prefix else 0x05 + prefix - 16).toByte(), (1 + (j - FIRST_PAIR) % 255).toByte())
                }
                if (token.size + cost[i + length] < cost[i]) {
                    cost[i] = token.size + cost[i + length]
                    stepLength[i] = length
                    stepToken[i] = token
                }
            }
        }
        val out = ByteArrayOutputStream()
        var i = 0
        while (i < n) {
            out.write(stepToken[i]!!)
            i += stepLength[i]
        }
        return out.toByteArray()
    }

    /** Kürzt vom Ende her (der Messaufbau fällt zuerst), bis der Strom passt → (Strom, gespeicherter Text). */
    fun fit(text: String, capacity: Int = CAPACITY): Pair<ByteArray, String> {
        var current = text
        while (true) {
            val stream = encode(current)
            if (stream.size <= capacity) return stream to current
            current = current.substring(0, current.offsetByCodePoints(current.length, -1)).trimEnd(' ', '-')
        }
    }

    /** Passt der Name als Klartext ins eigene Namensfeld? */
    fun isPlain(text: String): Boolean {
        val raw = text.toByteArray(Charsets.UTF_8)
        return raw.isNotEmpty() && raw.size <= FIELD && (raw[0].toInt() and 0xFF) != MARK
    }

    /** Auf acht Byte UTF-8 kürzen, ohne ein Zeichen zu zerschneiden (für Geräte ohne Namensspeicher). */
    fun cutPlain(text: String): String {
        val out = StringBuilder()
        var size = 0
        var i = 0
        while (i < text.length) {
            val point = text.codePointAt(i)
            val char = String(Character.toChars(point))
            size += char.toByteArray(Charsets.UTF_8).size
            if (size > FIELD) break
            out.append(char)
            i += char.length
        }
        return out.toString().trimEnd().ifEmpty { out.toString() }
    }

    fun clean(text: String): String = text.replace('\u0000', ' ').split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")

    /** Was nach dem Speichern im Hörer steht – für die Vorschau beim Eintippen. */
    fun storedText(text: String, extended: Boolean): String {
        val cleaned = clean(text)
        return when {
            cleaned.isEmpty() -> ""
            isPlain(cleaned) -> cleaned
            !extended -> cutPlain(cleaned.trimStart('\u007f'))
            else -> fit(cleaned).second
        }
    }

    // ------------------------------------------------------------------ Bytes ↔ Bandwerte

    /** 19 Byte → fünf Bänder zu je 31 Bit. */
    fun pack(body: ByteArray): List<RawBand> {
        val x = BigInteger(1, body.copyOf(BODY))
        val mask = BigInteger.valueOf(0x7FFFFFFF)
        return (0 until 5).map { i ->
            val c = x.shiftRight(31 * (4 - i)).and(mask).toInt()
            val r = c and 0xFF
            RawBand(gain = -(r % 121), freq = 20 + (c shr 17), q = 25 + ((c shr 8) and 0x1FF), filter = r / 121)
        }
    }

    /** Fünf Bänder → Bytes bis zum ersten Nullbyte; null, wenn die Werte nicht ins Schema passen. */
    fun unpack(bands: List<RawBand>): ByteArray? {
        var x = BigInteger.ZERO
        for (band in bands) {
            val r = band.filter * 121 - band.gain
            val valid = band.freq in 20..20 + 0x3FFF && band.q in 25..25 + 0x1FF && band.filter in 0..2 && band.gain in -120..0 && r <= 0xFF
            if (!valid) return null
            val c = ((band.freq - 20).toLong() shl 17) or ((band.q - 25).toLong() shl 8) or r.toLong()
            x = x.shiftLeft(31).or(BigInteger.valueOf(c))
        }
        if (x.bitLength() > 8 * BODY) return null
        val raw = x.toByteArray() // big-endian, evtl. mit führendem Vorzeichenbyte oder zu kurz
        val body = ByteArray(BODY)
        val count = minOf(raw.size, BODY)
        System.arraycopy(raw, raw.size - count, body, BODY - count, count)
        return untilZero(body)
    }

    /** Namensfeld eines langen Namens: Marke 7F + die ersten sieben Byte des Stroms, mit 00 aufgefüllt. */
    fun nameField(stream: ByteArray): ByteArray = (byteArrayOf(MARK.toByte()) + stream.copyOf(minOf(stream.size, HEAD))).copyOf(FIELD)

    fun needsBands(stream: ByteArray): Boolean = stream.size >= HEAD

    private fun untilZero(bytes: ByteArray): ByteArray {
        val end = bytes.indexOf(0)
        return if (end < 0) bytes else bytes.copyOf(end)
    }

    internal fun crc8(data: ByteArray): Int {
        var crc = 0
        for (b in data) {
            crc = crc xor (b.toInt() and 0xFF)
            repeat(8) { crc = if (crc and 0x80 != 0) ((crc shl 1) xor 0x07) and 0xFF else (crc shl 1) and 0xFF }
        }
        return crc
    }

    /** NameExt1 (Vorgänger): nur noch lesen, für die Umstellung. */
    internal fun unpackOld(head: ByteArray, bands: List<RawBand>): String? {
        val raw = ByteArrayOutputStream()
        for (band in bands) {
            if (band.freq !in 20..20 + 0x3FFF || band.q !in 25..25 + 0x1FF || band.filter !in 0..1) return null
            val v = ((band.freq - 20) shl 10) or ((band.q - 25) shl 1) or band.filter
            raw.write(v shr 16)
            raw.write((v shr 8) and 0xFF)
            raw.write(v and 0xFF)
        }
        val bytes = raw.toByteArray()
        if (bytes.isEmpty() || (bytes[0].toInt() and 0xFF) != crc8(head)) return null
        return String(head + untilZero(bytes.copyOfRange(1, bytes.size)), Charsets.UTF_8)
    }

    // ----------------------------------------------------------------- Lesen und Schreiben

    /** 2 = NameExt2 eingerichtet, 1 = altes NameExt1, 0 = nicht eingerichtet, null = keine Antwort. */
    suspend fun scheme(io: NameIo): Int? {
        val head = io.readName(Utws5.NAME_STORE_SLOT) ?: return null
        return when {
            head.contentEquals(MAGIC) -> 2
            head.contentEquals(MAGIC_OLD) -> 1
            else -> 0
        }
    }

    private suspend fun extension(io: NameIo, slot: Int): List<RawBand>? {
        val bands = ArrayList<RawBand>(5)
        for (band in slot * 5 until slot * 5 + 5) bands += io.readBand(Utws5.NAME_STORE_SLOT, band) ?: return null
        return bands
    }

    /** Voller Name eines User-Slots (0 oder 1). */
    suspend fun read(io: NameIo, slot: Int, version: Int): SlotName? {
        val head = io.readName(slot) ?: return null
        val plain = String(head, Charsets.UTF_8)
        if (version == 2 && head.isNotEmpty() && (head[0].toInt() and 0xFF) == MARK) {
            var stream = head.copyOfRange(1, head.size)
            if (head.size == FIELD) {
                val body = extension(io, slot)?.let(::unpack) ?: return SlotName(plain, NameKind.UNREADABLE)
                stream += body
            }
            return try {
                SlotName(decode(stream), NameKind.LONG)
            } catch (e: InvalidStream) {
                SlotName(plain, NameKind.UNREADABLE)
            }
        }
        if (version == 1 && head.size == FIELD) {
            val text = extension(io, slot)?.let { unpackOld(head, it) }
            if (text != null) return SlotName(text, NameKind.LONG)
        }
        return SlotName(plain, NameKind.PLAIN)
    }

    /** Schreibt den Namen und liest ihn zurück. Liefert, was danach im Hörer steht – null bei Fehlschlag. */
    suspend fun write(io: NameIo, slot: Int, text: String, version: Int): SlotName? {
        val cleaned = clean(text)
        if (slot !in 0 until Utws5.EQ_SLOTS || cleaned.isEmpty()) return null
        val wanted: String
        if (isPlain(cleaned) || version != 2) {
            wanted = if (isPlain(cleaned)) cleaned else cutPlain(cleaned.trimStart('\u007f'))
            if (wanted.isEmpty() || !io.writeName(slot, wanted.toByteArray(Charsets.UTF_8).copyOf(FIELD))) return null
        } else {
            val (stream, stored) = fit(cleaned)
            wanted = stored
            if (!io.writeName(slot, nameField(stream))) return null
            if (needsBands(stream)) {
                pack(stream.copyOfRange(HEAD, stream.size)).forEachIndexed { i, values ->
                    if (!io.writeBand(Utws5.NAME_STORE_SLOT, slot * 5 + i, values)) return null
                }
            }
        }
        val stored = read(io, slot, version) ?: return null
        return stored.takeIf { it.text == wanted }
    }

    /**
     * Richtet UserEq3 als Namensspeicher ein (überschreibt Name und alle zehn Bänder).
     *
     * Stehen dort noch lange Namen im alten Format NameExt1, werden sie vorher gelesen und danach
     * im neuen Format geschrieben. Der Aufrufer stellt sicher, dass UserEq3 nicht das aktive Preset ist.
     */
    suspend fun initialize(io: NameIo): Boolean {
        val version = scheme(io) ?: return false
        if (version == 2) return true
        val keep = LinkedHashMap<Int, String>()
        if (version == 1) {
            for (slot in 0 until Utws5.EQ_SLOTS) {
                val name = read(io, slot, 1)
                if (name != null && name.kind == NameKind.LONG) keep[slot] = name.text
            }
        }
        for (band in 0 until Utws5.EQ_BANDS) {
            if (!io.writeBand(Utws5.NAME_STORE_SLOT, band, EMPTY_BAND)) return false
        }
        if (!io.writeName(Utws5.NAME_STORE_SLOT, MAGIC)) return false
        if (scheme(io) != 2) return false
        for (band in 0 until Utws5.EQ_BANDS) {
            if (io.readBand(Utws5.NAME_STORE_SLOT, band) != EMPTY_BAND) return false
        }
        return keep.all { (slot, text) -> write(io, slot, text, 2) != null }
    }
}
