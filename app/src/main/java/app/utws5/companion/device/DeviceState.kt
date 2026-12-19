package app.utws5.companion.device

import app.utws5.companion.eq.PeqBand
import app.utws5.companion.eq.PeqProfile
import app.utws5.companion.gaia.LinkError
import app.utws5.companion.gaia.Utws5

enum class ConnectionState { DISCONNECTED, CONNECTING, CONNECTED }

/** Ein User-Slot im Hörer (UserEq1 oder UserEq2), vollständig gelesen. */
data class EqSlot(
    /** Voller Name, bei langen Namen bereits entpackt. */
    val name: String,
    val nameKind: NameKind,
    val bands: List<PeqBand>,
    val masterGain: Float,
) {
    /** Nichts eingestellt: alle Bänder und der Master-Gain stehen auf 0 dB. */
    val isNeutral: Boolean get() = masterGain == 0f && bands.all { it.gain == 0f }

    /** Gleicher Inhalt wie das Profil? Bänder und Master-Gain zählen, der Name nicht. */
    fun matches(profile: PeqProfile): Boolean {
        val wanted = profile.normalized()
        return bands.map { it.normalized() } == wanted.bands && masterGain == wanted.preamp
    }
}

/** Was die App vom Gerät weiß. `null` heißt: noch nicht gelesen oder vom Gerät nicht beantwortet. */
data class DeviceState(
    val connection: ConnectionState = ConnectionState.DISCONNECTED,
    /** Grund des letzten gescheiterten oder abgebrochenen Verbindungsversuchs. */
    val error: LinkError? = null,
    val name: String? = null,
    val batteryLeft: Int? = null,
    val batteryRight: Int? = null,
    /** 0 = aus, 1..16 = Durchhörpegel. */
    val ambientLevel: Int? = null,
    val mediaVolume: Int? = null,
    val toneVolume: Int? = null,
    val callVolume: Int? = null,
    /** −12..+12 dB; negativ = links lauter. Das Gerät hebt die eine Seite an, statt die andere zu senken. */
    val balance: Int? = null,
    val eqEnabled: Boolean? = null,
    /** Aktives Preset: 0..6 fest, 7 = UserEq1, 8 = UserEq2, 9 = UserEq3 (Namensspeicher, sollte nie aktiv sein). */
    val eqPreset: Int? = null,
    val ledsEnabled: Boolean? = null,
    /** 0 = nie. */
    val idleOffMinutes: Int? = null,
    val buttonScheme: Int? = null,
    /** 0..3, siehe Datenblatt des AK4332. */
    val dacFilter: Int? = null,
    /** 1 = Englisch, 2 = Chinesisch. */
    val promptLanguage: Int? = null,
    /** Bitmasken nach [Utws5.CODEC_MASK]. */
    val codecsSupported: Int? = null,
    val codecsEnabled: Int? = null,
    /** Zweites Byte von cd29; Bedeutung unbekannt, nur zur Diagnose. */
    val codecsExtra: Int? = null,
    /** Gerade ausgehandelter A2DP-Codec ([Utws5.ACTIVE_SBC] …), 0 = kein Stream. */
    val activeCodec: Int? = null,
    /** 0 = kein Namensspeicher, 1 = altes NameExt1, 2 = NameExt2. */
    val namesScheme: Int? = null,
    /** UserEq1 und UserEq2; null, solange der jeweilige Slot nicht gelesen ist. */
    val slots: List<EqSlot?> = listOf(null, null),
    /** Der Hörer startet nach einer Codec-Änderung neu; die App verbindet von selbst wieder. */
    val restarting: Boolean = false,
    /** Noch nicht gesendete Schreibbefehle. */
    val pendingWrites: Int = 0,
) {
    val isConnected: Boolean get() = connection == ConnectionState.CONNECTED

    /** User-Slot, den das aktive Preset meint, oder null bei festem Preset. */
    val activeSlot: Int?
        get() = eqPreset?.minus(Utws5.FIRST_USER_PRESET)?.takeIf { it in 0 until Utws5.EQ_SLOTS }
}

/** Einmalige Meldungen des Controllers an die Oberfläche. */
sealed interface DeviceEvent {
    /** Nach dem Zurücklesen stand im Hörer etwas anderes als geschrieben; der Gerätewert gilt. */
    data object ReadbackMismatch : DeviceEvent

    /** Ein Befehl kam wegen der EQ-Sperre gar nicht erst raus. */
    data object EqLocked : DeviceEvent

    data class SlotLoaded(val slot: Int, val profileId: String, val ok: Boolean) : DeviceEvent
    data class SlotRenamed(val slot: Int, val ok: Boolean, val stored: String?) : DeviceEvent
    data class NameStoreReady(val ok: Boolean) : DeviceEvent

    /** Nach dem Neustart zurückgelesen: stimmt die Codec-Auswahl mit dem Wunsch überein? */
    data class CodecsApplied(val ok: Boolean) : DeviceEvent
    data object ShutdownSent : DeviceEvent
    data object PairingResetSent : DeviceEvent
    data class ActionFailed(val commandId: Int) : DeviceEvent
}
