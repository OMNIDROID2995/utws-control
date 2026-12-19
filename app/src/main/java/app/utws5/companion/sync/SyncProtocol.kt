package app.utws5.companion.sync

import app.utws5.companion.data.ProfileLibrary
import app.utws5.companion.eq.PeqProfile
import kotlinx.serialization.SerializationException
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec
import kotlin.math.roundToInt

/** Der Partner hat etwas geschickt, das nicht zum Protokoll passt, oder der Code stimmt nicht. */
class SyncException(val reason: String) : Exception(reason) {
    companion object {
        const val AUTH = "auth"
        const val VERSION = "version"
        const val FORMAT = "format"
        const val NETWORK = "network"
    }
}

/**
 * Abgleich der Profil-Bibliothek mit anderen UTWS-Control-Apps im lokalen Netz: Code, Schlüssel,
 * Zustandsformat und das Zusammenführen. Auf Android und am Desktop gleich gerechnet.
 *
 * Geräte mit demselben Sync-Code tauschen ihre ganze Bibliothek aus; je Profil gilt die jüngste
 * Fassung, Löschungen werden als Vermerk mitgeführt. Jede Nachricht ist mit einem aus dem Code
 * abgeleiteten Schlüssel signiert (HMAC-SHA256 über frische Zufallswerte beider Seiten) – ein
 * Gerät ohne den Code kann weder Profile einschleusen noch löschen. Verschlüsselt wird nicht.
 */
object SyncProtocol {
    const val SERVICE_TYPE = "_fiioctl-sync._tcp"
    const val VERSION = 1
    const val FORMAT = "utws5-peq-sync"
    const val ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    const val CODE_LENGTH = 10
    const val MAX_LINE = 2 * 1024 * 1024
    const val MAX_PROFILES = 500
    const val MAX_NAME = 80
    const val TIMEOUT_MS = 10_000

    /** Zeitstempel aus der Zukunft (falsch gehende Uhr) würden sonst jede spätere Änderung überstimmen. */
    const val MAX_SKEW_MS = 5L * 60 * 1000

    private val random = SecureRandom()
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true; isLenient = true }

    // ------------------------------------------------------------------ Code, Schlüssel

    /** Großbuchstaben, alles außerhalb des Alphabets entfernt; null, wenn es nicht genau zehn Zeichen sind. */
    fun normalizeCode(code: String?): String? {
        val cleaned = code.orEmpty().uppercase().filter { it in ALPHABET }
        return cleaned.takeIf { it.length == CODE_LENGTH }
    }

    fun generateCode(): String = buildString { repeat(CODE_LENGTH) { append(ALPHABET[random.nextInt(ALPHABET.length)]) } }

    /** Anzeigeform `XXXXX-XXXXX`; leer bei ungültigem Code. */
    fun formatCode(code: String?): String = normalizeCode(code)?.let { it.substring(0, 5) + "-" + it.substring(5) }.orEmpty()

    fun deriveKey(code: String): ByteArray {
        val cleaned = requireNotNull(normalizeCode(code)) { "ungültiger Sync-Code" }
        val spec = PBEKeySpec(cleaned.toCharArray(), "fiio-control-sync-v1".toByteArray(Charsets.US_ASCII), 120_000, 256)
        return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
    }

    private fun hmac(key: ByteArray, text: String): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(key, "HmacSHA256"))
        return mac.doFinal(text.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
    }

    /** Öffentliche Kennung der Gruppe: Geräte mit anderem Code werden gar nicht erst angesprochen. */
    fun groupTag(key: ByteArray): String = hmac(key, "group").substring(0, 12)

    /** @param role "c" für die Nachricht des Clients, "s" für die Antwort des Servers */
    fun sign(key: ByteArray, role: String, nonceC: String, nonceS: String, body: String): String = hmac(key, "$role|$nonceC|$nonceS|$body")

    /** Vergleich in konstanter Zeit. */
    fun macEquals(a: String, b: String): Boolean = MessageDigest.isEqual(a.toByteArray(Charsets.UTF_8), b.toByteArray(Charsets.UTF_8))

    fun nonce(): String = ByteArray(16).also(random::nextBytes).joinToString("") { "%02x".format(it) }

    fun digest(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }

    // -------------------------------------------------------------------- Zustand

    @Serializable
    private data class State(
        val format: String = "",
        val version: Int = 0,
        val profiles: List<PeqProfile> = emptyList(),
        val deleted: Map<String, Long> = emptyMap(),
    )

    fun stateText(library: ProfileLibrary): String =
        json.encodeToString(State.serializer(), State(FORMAT, VERSION, library.profiles, library.deleted))

    /** Prüft und begrenzt, was der Partner geschickt hat. */
    @Throws(SyncException::class)
    fun parseState(body: String, now: Long): ProfileLibrary {
        val state = try {
            json.decodeFromString(State.serializer(), body)
        } catch (e: SerializationException) {
            throw SyncException(SyncException.FORMAT)
        } catch (e: IllegalArgumentException) {
            throw SyncException(SyncException.FORMAT)
        }
        if (state.format != FORMAT || state.version != VERSION) throw SyncException(SyncException.FORMAT)
        if (state.profiles.size > MAX_PROFILES || state.deleted.size > 10 * MAX_PROFILES) throw SyncException(SyncException.FORMAT)
        val limit = now + MAX_SKEW_MS
        val seen = HashSet<String>()
        val profiles = state.profiles.mapNotNull { raw ->
            if (raw.id.isEmpty() || raw.id.length > 100 || !seen.add(raw.id)) return@mapNotNull null
            val profile = raw.normalized()
            profile.copy(
                name = cleanName(profile.name).ifEmpty { "Profil" },
                source = profile.source?.let { cut(it, MAX_NAME) },
                modified = profile.modified.coerceIn(0, limit),
            )
        }
        val deleted = state.deleted.entries.associate { (id, time) -> id.take(100) to time.coerceIn(0, limit) }
        return ProfileLibrary(profiles, deleted)
    }

    private fun cleanName(name: String): String = cut(name.split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" "), MAX_NAME)

    /** Auf höchstens [max] Zeichen (Codepunkte) kürzen. */
    private fun cut(text: String, max: Int): String =
        if (text.codePointCount(0, text.length) <= max) text else text.substring(0, text.offsetByCodePoints(0, max))

    // ------------------------------------------------------------ Zusammenführen

    /** Entscheidet bei gleichem Zeitstempel – auf allen Plattformen gleich berechnet. */
    internal fun tieKey(profile: PeqProfile): List<Int> = buildList {
        add((profile.preamp * 10).roundToInt())
        for (band in profile.bands) {
            add(band.type.ordinal)
            add(band.freq)
            add((band.gain * 10).roundToInt())
            add((band.q * 100).roundToInt())
        }
    }

    private fun compareLists(a: List<Int>, b: List<Int>): Int {
        for (i in 0 until minOf(a.size, b.size)) {
            if (a[i] != b[i]) return a[i].compareTo(b[i])
        }
        return a.size.compareTo(b.size)
    }

    private fun compareBytes(a: ByteArray, b: ByteArray): Int {
        for (i in 0 until minOf(a.size, b.size)) {
            val x = a[i].toInt() and 0xFF
            val y = b[i].toInt() and 0xFF
            if (x != y) return x.compareTo(y)
        }
        return a.size.compareTo(b.size)
    }

    /** Das neuere der beiden; bei gleichem Zeitstempel das mit dem größeren Vergleichsschlüssel, sonst [a]. */
    internal fun newer(a: PeqProfile, b: PeqProfile): PeqProfile {
        if (a.modified != b.modified) return if (a.modified > b.modified) a else b
        val numbers = compareLists(tieKey(a), tieKey(b))
        if (numbers != 0) return if (numbers > 0) a else b
        return if (compareBytes(a.name.toByteArray(Charsets.UTF_8), b.name.toByteArray(Charsets.UTF_8)) >= 0) a else b
    }

    /** Je ID gilt das jüngste Profil, es sei denn, es wurde danach (oder gleichzeitig) gelöscht. */
    fun merge(local: ProfileLibrary, remote: ProfileLibrary, now: Long): ProfileLibrary {
        val theirs = LinkedHashMap<String, PeqProfile>().also { map -> remote.profiles.forEach { map[it.id] = it } }
        val deleted = HashMap<String, Long>()
        for ((id, time) in local.deleted.entries + remote.deleted.entries) deleted[id] = maxOf(time, deleted[id] ?: -1)

        val result = ArrayList<PeqProfile>()
        fun keep(winner: PeqProfile) {
            if ((deleted[winner.id] ?: -1) >= winner.modified) return
            deleted.remove(winner.id)
            result += winner
        }
        for (mine in local.profiles) {
            val other = theirs.remove(mine.id)
            keep(if (other != null) newer(mine, other) else mine)
        }
        theirs.values.sortedWith(compareBy<PeqProfile> { it.modified }.thenBy { it.id }).forEach(::keep)
        val limit = now - ProfileLibrary.TOMBSTONE_MS
        return ProfileLibrary(result.take(MAX_PROFILES), deleted.filterValues { it >= limit }.toSortedMap())
    }
}
