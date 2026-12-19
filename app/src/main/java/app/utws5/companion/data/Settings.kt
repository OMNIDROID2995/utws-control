package app.utws5.companion.data

import app.utws5.companion.eq.PeqProfile
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.phone.PhoneCodecConfig
import kotlinx.serialization.Serializable

@Serializable
data class Settings(
    val deviceAddress: String? = null,
    val deviceName: String? = null,

    /** Wunschpegel 1..16; "aus" steckt in [ambientEnabled]. */
    val ambientLevel: Int = Utws5.AMBIENT_BUTTON_LEVEL,
    val ambientEnabled: Boolean = true,
    /** Erst wenn der Nutzer Ambient einmal in der App angefasst hat, überschreibt die App den Gerätezustand. */
    val ambientConfigured: Boolean = false,
    /** Das Gerät vergisst den Pegel beim Ausschalten; nach jedem Verbinden neu setzen. */
    val autoReapply: Boolean = true,
    /** Setzt der Hardware-Knopf den Standardpegel 8, auf den Wunschpegel nachschreiben. */
    val buttonRemap: Boolean = false,

    /** GAIA-Verbindung per Vordergrunddienst halten, auch wenn die App zu ist. */
    val keepConnected: Boolean = false,
    /** „Sprachoptimiertes Profil halten“: leiser Dauer-Stream, damit die Wiedergabekette des Hörers aktiv bleibt. */
    val keepAlive: Boolean = false,

    /** Bis 0.1.x: das eine aktive Profil. Es lag in „Preset 1“ = Slot-Byte 1 = UserEq2; siehe [migrated]. */
    val activeProfileId: String? = null,
    /** Bibliotheksprofil, das mit UserEq1 (Slot-Byte 0) verknüpft ist. */
    val slot0ProfileId: String? = null,
    /** Bibliotheksprofil, das mit UserEq2 (Slot-Byte 1) verknüpft ist. */
    val slot1ProfileId: String? = null,
    /** Zuletzt im Equalizer geöffnetes Bibliotheksprofil. */
    val selectedProfileId: String? = null,

    /** Sprache der App als BCP-47-Kürzel; null = Systemsprache. Ab Android 13 führt das System die Wahl. */
    val language: String? = null,

    /** Codec-Wahl des Telefons merken und nach jedem Verbinden wieder einstellen. */
    val restorePhoneCodec: Boolean = true,
    val phoneCodecSaved: PhoneCodecConfig? = null,
    /** Zuletzt gelesener Stand der laufenden Verbindung; siehe `CodecMemory`. */
    val phoneCodecSeen: PhoneCodecConfig? = null,

    val syncEnabled: Boolean = false,
    /** Gemeinsamer Code aller eigenen Geräte, normalisiert (zehn Zeichen). */
    val syncCode: String? = null,
    /** Kennung dieser Installation im Netzwerk-Sync. */
    val clientId: String = "",
    /** Wann zuletzt mit welchem Partner synchronisiert wurde (Kennung → Zeit in ms). */
    val syncHistory: Map<String, SyncRecord> = emptyMap(),
) {
    fun slotProfileId(slot: Int): String? = if (slot == 0) slot0ProfileId else slot1ProfileId

    fun withSlotProfile(slot: Int, id: String?): Settings = if (slot == 0) copy(slot0ProfileId = id) else copy(slot1ProfileId = id)

    /** Slot, mit dem das Profil verknüpft ist, oder null. */
    fun slotOf(profileId: String): Int? = when (profileId) {
        slot0ProfileId -> 0
        slot1ProfileId -> 1
        else -> null
    }

    /** Übernimmt Einstellungen aus 0.1.x: Das aktive Profil gehört zum zweiten User-Slot. */
    fun migrated(newClientId: () -> String): Settings {
        var result = this
        if (activeProfileId != null) {
            result = result.copy(activeProfileId = null, slot1ProfileId = slot1ProfileId ?: activeProfileId)
        }
        if (clientId.isEmpty()) result = result.copy(clientId = newClientId())
        return result
    }
}

@Serializable
data class SyncRecord(val name: String, val lastSync: Long)

@Serializable
data class ProfileLibrary(
    val profiles: List<PeqProfile> = emptyList(),
    /** Grabsteine gelöschter Profile (Kennung → Zeit in ms), damit der Sync sie nicht wiederbelebt. */
    val deleted: Map<String, Long> = emptyMap(),
) {
    fun find(id: String?): PeqProfile? = if (id == null) null else profiles.find { it.id == id }

    fun added(new: List<PeqProfile>, now: Long): ProfileLibrary =
        copy(profiles = profiles + new.map { it.normalized().touched(now) }, deleted = deleted - new.map { it.id }.toSet())

    /** Ändert ein Profil; der Zeitstempel dreht nur weiter, wenn sich wirklich etwas geändert hat. */
    fun updated(id: String, now: Long, transform: (PeqProfile) -> PeqProfile): ProfileLibrary = copy(
        profiles = profiles.map { old ->
            if (old.id != id) return@map old
            val new = transform(old).normalized().copy(modified = old.modified)
            if (new == old) old else new.touched(now)
        },
    )

    fun removed(id: String, now: Long): ProfileLibrary =
        if (profiles.none { it.id == id }) this else copy(profiles = profiles.filterNot { it.id == id }, deleted = deleted + (id to now))

    /** Alte Grabsteine verwerfen. */
    fun pruned(now: Long): ProfileLibrary {
        val limit = now - TOMBSTONE_MS
        return if (deleted.values.none { it < limit }) this else copy(deleted = deleted.filterValues { it >= limit })
    }

    companion object {
        const val TOMBSTONE_MS = 180L * 24 * 60 * 60 * 1000
    }
}
