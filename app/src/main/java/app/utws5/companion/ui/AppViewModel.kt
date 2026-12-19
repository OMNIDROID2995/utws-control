package app.utws5.companion.ui

import android.annotation.SuppressLint
import android.app.Application
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.IntentSender
import android.net.Uri
import android.provider.OpenableColumns
import androidx.annotation.StringRes
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import app.utws5.companion.CompanionApp
import app.utws5.companion.R
import app.utws5.companion.data.ProfileLibrary
import app.utws5.companion.data.Settings
import app.utws5.companion.device.ConnectionState
import app.utws5.companion.device.DeviceEvent
import app.utws5.companion.device.DeviceState
import app.utws5.companion.device.EqSlot
import app.utws5.companion.eq.AutoEqEntry
import app.utws5.companion.eq.Biquad
import app.utws5.companion.eq.EqExport
import app.utws5.companion.eq.EqImport
import app.utws5.companion.eq.ImportException
import app.utws5.companion.eq.ImportResult
import app.utws5.companion.eq.PeqBand
import app.utws5.companion.eq.PeqProfile
import app.utws5.companion.eq.defaultBands
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.phone.PhoneCodecConfig
import app.utws5.companion.phone.PhoneCodecState
import app.utws5.companion.phone.sameChoice
import app.utws5.companion.service.ConnectionService
import app.utws5.companion.sync.SyncProtocol
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.URLDecoder
import java.util.UUID
import kotlin.math.ceil

data class UiMessage(@StringRes val text: Int, val args: List<Any> = emptyList())

data class BondedDevice(val name: String, val address: String)

/** Geparster, aber noch nicht übernommener Import – die Vorschau vor dem Speichern. */
data class PendingImport(val result: ImportResult, val suggestedName: String)

data class AutoEqState(
    val query: String = "",
    val loading: Boolean = false,
    val results: List<AutoEqEntry> = emptyList(),
    val failed: Boolean = false,
)

/** Was der Equalizer gerade zeigt. */
sealed interface EqTarget {
    /** Nichts: nicht verbunden und keine Profile. */
    data object None : EqTarget

    /** Festes Preset der Firmware (0..6); die Kurve ist nicht lesbar. */
    data class Fixed(val preset: Int) : EqTarget

    /** UserEq1 (0) oder UserEq2 (1) im Hörer; der Editor arbeitet direkt auf dem Slot. */
    data class Slot(val slot: Int) : EqTarget

    /** UserEq3 ist aktiv – das sollte nie so sein, der Platz ist der Namensspeicher. */
    data object NameStore : EqTarget

    /** Profil aus der Bibliothek der App. */
    data class Library(val id: String) : EqTarget
}

/** Wie ein Slot zu seinem Bibliotheksprofil steht. */
enum class SlotLink { UNLINKED, SYNCED, DIFFERENT }

fun slotLink(slot: EqSlot?, profile: PeqProfile?): SlotLink = when {
    slot == null || profile == null -> SlotLink.UNLINKED
    slot.matches(profile) -> SlotLink.SYNCED
    else -> SlotLink.DIFFERENT
}

/**
 * Stille Verknüpfung: Ein gelesener Slot ohne (gültige) Verknüpfung hängt sich an ein
 * Bibliotheksprofil mit gleichem Inhalt. Neutrale Slots (alles 0 dB) nie – sonst hinge jedes neu
 * angelegte Profil sofort an einem leeren Slot –, und ein Profil nie an beide Slots.
 */
fun quietlyLinked(settings: Settings, slots: List<EqSlot?>, library: ProfileLibrary): Settings {
    var result = settings
    for (slot in 0 until Utws5.EQ_SLOTS) {
        val content = slots.getOrNull(slot) ?: continue
        val linked = result.slotProfileId(slot)
        if (linked != null && library.find(linked) != null) continue
        val other = result.slotProfileId(1 - slot)
        val match = if (content.isNeutral) null else library.profiles.firstOrNull { it.id != other && content.matches(it) }
        if (match?.id != linked) result = result.withSlotProfile(slot, match?.id)
    }
    return result
}

class AppViewModel(app: Application) : AndroidViewModel(app) {
    private val container = (app as CompanionApp).container
    private val controller = container.controller
    private val settingsStore = container.settings
    private val profileStore = container.profiles
    private val phoneCodecs = container.phoneCodecs

    val device = controller.state
    val settings = settingsStore.state
    val library = profileStore.state
    val log = controller.log
    val sync = container.sync.status

    /** Ausdrückliche Wahl im Equalizer; null = dem aktiven Preset des Hörers folgen. */
    private val explicitTarget = MutableStateFlow<EqTarget?>(null)

    val target: StateFlow<EqTarget> =
        combine(device, library, settings, explicitTarget) { d, lib, s, explicit -> resolveTarget(d, lib, s, explicit) }
            .stateIn(viewModelScope, SharingStarted.Eagerly, resolveTarget(device.value, library.value, settings.value, null))

    private val _messages = Channel<UiMessage>(Channel.BUFFERED)
    val messages = _messages.receiveAsFlow()

    private val _pendingImport = MutableStateFlow<PendingImport?>(null)
    val pendingImport = _pendingImport.asStateFlow()

    private val _autoEq = MutableStateFlow(AutoEqState())
    val autoEq = _autoEq.asStateFlow()
    private var searchJob: Job? = null

    private val _phoneCodec = MutableStateFlow<PhoneCodecState>(PhoneCodecState.Unknown)
    val phoneCodec = _phoneCodec.asStateFlow()

    init {
        viewModelScope.launch { controller.events.collect(::onDeviceEvent) }
        // Neue Verbindung oder ein anderes aktives Preset: Die Ansicht folgt wieder dem Hörer.
        viewModelScope.launch {
            device.map { it.connection to it.eqPreset }.distinctUntilChanged().collect {
                if (explicitTarget.value is EqTarget.Slot) explicitTarget.value = null
            }
        }
        // Slots ohne Verknüpfung still mit einem inhaltsgleichen Bibliotheksprofil verbinden.
        viewModelScope.launch {
            combine(device.map { it.slots }.distinctUntilChanged(), library) { slots, lib -> slots to lib }.collect { (slots, lib) -> relink(slots, lib) }
        }
        // Wechselt der Codec, hat sich auch die Einstellung des Telefons geändert.
        viewModelScope.launch {
            device.map { it.isConnected to it.activeCodec }.distinctUntilChanged().collect { refreshPhoneCodec() }
        }
        // Ebenso, wenn sie sich in den Entwickleroptionen geändert hat oder wiederhergestellt wurde.
        viewModelScope.launch {
            settingsStore.state.map { it.phoneCodecSeen }.distinctUntilChanged().drop(1).collect { if (it != null) refreshPhoneCodec() }
        }
    }

    private fun resolveTarget(d: DeviceState, lib: ProfileLibrary, s: Settings, explicit: EqTarget?): EqTarget {
        if (explicit is EqTarget.Library && lib.find(explicit.id) != null) return explicit
        if (d.isConnected) {
            if (explicit is EqTarget.Slot) return explicit
            val preset = d.eqPreset
            when {
                preset == null -> Unit
                preset < Utws5.STOCK_PRESETS -> return EqTarget.Fixed(preset)
                preset - Utws5.FIRST_USER_PRESET < Utws5.EQ_SLOTS -> return EqTarget.Slot(preset - Utws5.FIRST_USER_PRESET)
                else -> return EqTarget.NameStore
            }
        }
        val profile = lib.find(s.selectedProfileId) ?: lib.profiles.firstOrNull()
        return if (profile != null) EqTarget.Library(profile.id) else EqTarget.None
    }

    private fun relink(slots: List<EqSlot?>, lib: ProfileLibrary) {
        val linked = quietlyLinked(settingsStore.value, slots, lib)
        if (linked != settingsStore.value) settingsStore.update { quietlyLinked(it, slots, lib) }
    }

    private fun say(@StringRes text: Int, vararg args: Any) {
        _messages.trySend(UiMessage(text, args.toList()))
    }

    private fun now() = System.currentTimeMillis()

    private fun onDeviceEvent(event: DeviceEvent) {
        when (event) {
            DeviceEvent.ReadbackMismatch -> say(R.string.eq_readback_mismatch)
            DeviceEvent.EqLocked -> say(R.string.eq_locked_message)
            is DeviceEvent.SlotLoaded -> if (event.ok) {
                settingsStore.update { s ->
                    // Ein Profil hängt immer nur an einem Slot.
                    val cleared = if (s.slotProfileId(1 - event.slot) == event.profileId) s.withSlotProfile(1 - event.slot, null) else s
                    cleared.withSlotProfile(event.slot, event.profileId)
                }
                explicitTarget.value = null
                say(R.string.eq_slot_loaded, event.slot + 1)
            } else {
                say(R.string.eq_slot_load_failed, event.slot + 1)
            }
            is DeviceEvent.SlotRenamed -> when {
                !event.ok -> say(R.string.eq_name_failed)
                event.stored != null -> say(R.string.eq_name_stored, event.stored)
            }
            is DeviceEvent.NameStoreReady -> say(if (event.ok) R.string.names_setup_done else R.string.names_setup_failed)
            is DeviceEvent.CodecsApplied -> say(if (event.ok) R.string.codecs_applied else R.string.codecs_mismatch)
            DeviceEvent.ShutdownSent -> say(R.string.device_shutdown_done)
            DeviceEvent.PairingResetSent -> say(R.string.device_reset_pairing_done)
            is DeviceEvent.ActionFailed -> say(R.string.action_failed)
        }
    }

    // ------------------------------------------------------------------ Verbindung

    val hasBluetoothPermission: Boolean get() = ConnectionService.hasBluetoothPermission(getApplication())

    fun onUiVisible(visible: Boolean) {
        controller.setUiVisible(visible)
        container.sync.setActive(visible)
        if (visible) connect(auto = true)
    }

    /** @param auto false, wenn der Nutzer selbst auf „Verbinden“ getippt hat */
    fun connect(auto: Boolean = false) {
        val config = settingsStore.value
        if (config.deviceAddress == null || !hasBluetoothPermission) return
        // Nach Ausschalten oder Kopplungs-Reset verbindet erst wieder ein ausdrücklicher Wunsch.
        if (!auto) controller.allowAutoConnect() else if (controller.autoConnectBlocked) return
        if (config.keepConnected || config.keepAlive) ConnectionService.start(getApplication()) else controller.connect(auto = auto)
    }

    fun disconnect() = controller.disconnect()

    fun refresh() = controller.refresh()

    @SuppressLint("MissingPermission")
    fun bondedDevices(): List<BondedDevice> {
        if (!hasBluetoothPermission) return emptyList()
        val adapter = getApplication<Application>().getSystemService(BluetoothManager::class.java)?.adapter ?: return emptyList()
        return try {
            adapter.bondedDevices.orEmpty()
                .map { BondedDevice(it.name ?: it.address, it.address) }
                .sortedWith(compareByDescending<BondedDevice> { "UTWS" in it.name.uppercase() }.thenBy { it.name })
        } catch (e: SecurityException) {
            emptyList()
        }
    }

    fun selectDevice(device: BondedDevice) {
        controller.disconnect()
        settingsStore.update {
            // Die Verknüpfungen der Slots gelten für das bisherige Gerät.
            val other = !device.address.equals(it.deviceAddress, ignoreCase = true)
            it.copy(
                deviceAddress = device.address,
                deviceName = device.name,
                slot0ProfileId = if (other) null else it.slot0ProfileId,
                slot1ProfileId = if (other) null else it.slot1ProfileId,
            )
        }
        connect()
    }

    fun clearLog() = controller.clearLog()

    // ------------------------------------------------------------------ Gerät

    fun setAmbientEnabled(enabled: Boolean) = controller.setAmbientEnabled(enabled)
    fun setAmbientLevel(level: Int) = controller.setAmbientLevel(level)
    fun setMediaVolume(value: Int) = controller.setMediaVolume(value)
    fun setToneVolume(value: Int) = controller.setToneVolume(value)
    fun setCallVolume(value: Int) = controller.setCallVolume(value)
    fun setBalance(value: Int) = controller.setBalance(value)
    fun setEqEnabled(enabled: Boolean) = controller.setEqEnabled(enabled)
    fun setLedsEnabled(enabled: Boolean) = controller.setLedsEnabled(enabled)
    fun setIdleOffMinutes(minutes: Int) = controller.setIdleOffMinutes(minutes)
    fun setDacFilter(filter: Int) = controller.setDacFilter(filter)
    fun setPromptLanguage(language: Int) = controller.setPromptLanguage(language)

    /** Codec-Auswahl des Hörers. Der Aufrufer hat vorher nachgefragt: Der Hörer startet neu. */
    fun setCodecs(mask: Int) {
        if (!controller.setCodecs(mask)) say(R.string.action_failed)
    }

    /** Hörer ausschalten. Der Aufrufer hat vorher nachgefragt. */
    fun shutdownDevice() {
        if (!controller.shutdown()) say(R.string.action_failed)
    }

    /** Kopplungsliste des Hörers löschen. Der Aufrufer hat vorher ausdrücklich nachgefragt. */
    fun resetPairing() {
        if (!controller.resetPairing()) say(R.string.action_failed)
    }

    fun updateSettings(transform: (Settings) -> Settings) {
        val before = settingsStore.value
        settingsStore.update(transform)
        val after = settingsStore.value
        // Der Hintergrunddienst hängt an diesen beiden Schaltern; beim Einschalten sofort starten.
        val needsService = after.keepConnected || after.keepAlive
        if (needsService && !(before.keepConnected || before.keepAlive)) ConnectionService.start(getApplication())
    }

    /** Sprache der App; null = Systemsprache. Ab Android 13 baut das System die Oberfläche selbst neu auf. */
    fun setLanguage(context: Context, tag: String?) {
        settingsStore.update { it.copy(language = tag) }
        AppLocale.applyToSystem(context, tag)
    }

    // ------------------------------------------------------------------ Equalizer

    /**
     * Der EQ ist am verbundenen Gerät ausgeschaltet. Dann geht nichts EQ-bezogenes raus: kein
     * Presetwechsel, kein Laden in Slots, kein Umbenennen; Slots und mit ihnen verknüpfte Profile
     * sind schreibgeschützt. Anlegen, Importieren und Bearbeiten unverknüpfter Profile geht
     * weiter. Ohne Verbindung gibt es keine Sperre.
     */
    val eqLocked: Boolean get() = device.value.let { it.isConnected && it.eqEnabled == false }

    private fun profile(id: String?): PeqProfile? = profileStore.value.find(id)

    private fun linkedProfile(slot: Int): PeqProfile? = profile(settingsStore.value.slotProfileId(slot))

    /** Slot und Profil sind verknüpft und haben denselben Inhalt: Änderungen gelten für beide. */
    private fun inSync(slot: Int): Boolean = slotLink(device.value.slots.getOrNull(slot), linkedProfile(slot)) == SlotLink.SYNCED

    /** Festes Preset oder Slot antippen: anzeigen und – verbunden und EQ an – aktivieren. */
    fun selectPreset(preset: Int) {
        if (!device.value.isConnected) return
        val slot = preset - Utws5.FIRST_USER_PRESET
        if (eqLocked) {
            // Ansehen geht, umschalten nicht.
            if (slot in 0 until Utws5.EQ_SLOTS) explicitTarget.value = EqTarget.Slot(slot)
            if (device.value.eqPreset != preset) say(R.string.eq_locked_message)
            return
        }
        explicitTarget.value = null
        controller.selectPreset(preset)
    }

    /** Profil aus der Bibliothek öffnen. Hängt es synchron an einem Slot, öffnet sich dessen Ansicht. */
    fun selectProfile(id: String) {
        val slot = settingsStore.value.slotOf(id)
        settingsStore.update { it.copy(selectedProfileId = id) }
        explicitTarget.value = if (slot != null && device.value.isConnected && inSync(slot)) EqTarget.Slot(slot) else EqTarget.Library(id)
    }

    private fun editProfile(id: String, transform: (PeqProfile) -> PeqProfile) {
        profileStore.update { it.updated(id, now(), transform) }
    }

    /** Ob das Ziel gerade bearbeitet werden darf. */
    fun editable(target: EqTarget): Boolean = when (target) {
        is EqTarget.Slot -> !eqLocked && device.value.slots.getOrNull(target.slot) != null
        is EqTarget.Library -> !(eqLocked && settingsStore.value.slotOf(target.id) != null)
        else -> false
    }

    /** Ändert die Kurve des gezeigten Ziels; bei synchroner Verknüpfung in Slot und Profil zugleich. */
    private fun edit(transform: (PeqProfile) -> PeqProfile) {
        when (val current = target.value) {
            is EqTarget.Slot -> {
                val content = device.value.slots.getOrNull(current.slot) ?: return
                if (eqLocked) return say(R.string.eq_locked_message)
                val synced = inSync(current.slot)
                val changed = transform(PeqProfile(name = content.name, preamp = content.masterGain, bands = content.bands)).normalized()
                controller.writeProfile(current.slot, changed)
                if (synced) settingsStore.value.slotProfileId(current.slot)?.let { id ->
                    editProfile(id) { it.copy(preamp = changed.preamp, bands = changed.bands) }
                }
            }
            is EqTarget.Library -> {
                val slot = settingsStore.value.slotOf(current.id)
                if (slot != null && eqLocked) return say(R.string.eq_locked_message)
                val synced = slot != null && device.value.isConnected && inSync(slot)
                editProfile(current.id, transform)
                if (synced) profile(current.id)?.let { controller.writeProfile(slot!!, it) }
            }
            else -> Unit
        }
    }

    fun updateBand(index: Int, band: PeqBand) {
        val normalized = band.normalized()
        edit { p -> p.copy(bands = p.normalized().bands.toMutableList().also { it[index] = normalized }) }
    }

    fun setPreamp(db: Float) = edit { it.copy(preamp = db) }

    /** Preamp so weit absenken, dass die Kurve nirgends über 0 dB liegt (kein Clipping). */
    fun autoPreamp() = edit { p ->
        val peak = Biquad.logFrequencies(200).maxOf { Biquad.gainAt(p.bands, it) }
        p.copy(preamp = -(ceil(maxOf(peak, 0.0) * 10) / 10).toFloat())
    }

    fun resetToFlat() = edit { it.copy(preamp = 0f, bands = it.bands.map { b -> b.copy(gain = 0f) }) }

    private fun addProfiles(profiles: List<PeqProfile>) {
        if (profiles.isEmpty()) return
        profileStore.update { it.added(profiles, now()) }
        selectProfile(profiles.first().id)
    }

    fun createProfile(name: String) = addProfiles(listOf(PeqProfile(name = name, bands = defaultBands())))

    fun duplicateProfile(id: String, name: String) {
        val original = profile(id) ?: return
        addProfiles(listOf(original.copy(id = UUID.randomUUID().toString(), name = name)))
    }

    /** Umbenennen wirkt bei synchroner Verknüpfung auf Profil und Slot. */
    fun renameProfile(id: String, name: String) {
        val slot = settingsStore.value.slotOf(id)
        if (slot != null && device.value.isConnected) {
            if (eqLocked) return say(R.string.eq_locked_message)
            if (inSync(slot)) controller.renameSlot(slot, name)
        }
        editProfile(id) { it.copy(name = name) }
    }

    fun renameSlot(slot: Int, name: String) {
        if (eqLocked) return say(R.string.eq_locked_message)
        val synced = inSync(slot)
        if (!controller.renameSlot(slot, name)) return
        if (synced) settingsStore.value.slotProfileId(slot)?.let { id -> editProfile(id) { it.copy(name = name) } }
    }

    fun deleteProfile(id: String) {
        if (settingsStore.value.slotOf(id) != null && eqLocked) return say(R.string.eq_locked_message)
        profileStore.update { it.removed(id, now()) }
        settingsStore.update { s ->
            s.copy(
                slot0ProfileId = s.slot0ProfileId.takeIf { it != id },
                slot1ProfileId = s.slot1ProfileId.takeIf { it != id },
                selectedProfileId = s.selectedProfileId.takeIf { it != id },
            )
        }
        if ((explicitTarget.value as? EqTarget.Library)?.id == id) explicitTarget.value = null
    }

    /** „In Slot laden“: Master-Gain, Bänder und Name schreiben, zurücklesen, aktivieren, Verknüpfung merken. */
    fun loadIntoSlot(profileId: String, slot: Int) {
        val wanted = profile(profileId) ?: return
        if (!device.value.isConnected) return say(R.string.eq_needs_connection)
        if (eqLocked) return say(R.string.eq_locked_message)
        controller.loadProfile(slot, wanted)
    }

    /** „Profil senden“ bei abweichender Verknüpfung. */
    fun pushProfileToSlot(slot: Int) {
        settingsStore.value.slotProfileId(slot)?.let { loadIntoSlot(it, slot) }
    }

    /** „Vom Hörer übernehmen“ bei abweichender Verknüpfung: Das Profil bekommt die Kurve des Slots. */
    fun adoptSlotIntoProfile(slot: Int) {
        val content = device.value.slots.getOrNull(slot) ?: return
        val id = settingsStore.value.slotProfileId(slot) ?: return
        if (eqLocked) return say(R.string.eq_locked_message)
        editProfile(id) { it.copy(preamp = content.masterGain, bands = content.bands) }
    }

    /** „In Bibliothek sichern“: Der Slot wird ein neues Profil und ist damit verknüpft. */
    fun saveSlotToLibrary(slot: Int, fallbackName: String) {
        val state = device.value
        val content = state.slots.getOrNull(slot) ?: return
        val created = PeqProfile(
            name = content.name.ifBlank { fallbackName },
            preamp = content.masterGain,
            bands = content.bands,
            source = state.name,
        )
        profileStore.update { it.added(listOf(created), now()) }
        settingsStore.update { it.withSlotProfile(slot, created.id) }
    }

    /** Richtet UserEq3 als Speicher für lange Namen ein. Der Aufrufer hat vorher nachgefragt. */
    fun setupNameStore() {
        if (!controller.setupNameStore() && !eqLocked) say(R.string.names_setup_failed)
    }

    // ------------------------------------------------------------------ Netzwerk-Sync

    fun setSyncEnabled(enabled: Boolean) {
        settingsStore.update {
            it.copy(syncEnabled = enabled, syncCode = SyncProtocol.normalizeCode(it.syncCode) ?: if (enabled) SyncProtocol.generateCode() else null)
        }
    }

    /** @return false, wenn der eingegebene Code nicht aus genau zehn gültigen Zeichen besteht */
    fun setSyncCode(text: String): Boolean {
        val code = SyncProtocol.normalizeCode(text) ?: return false
        settingsStore.update { it.copy(syncCode = code) }
        return true
    }

    fun regenerateSyncCode() = settingsStore.update { it.copy(syncCode = SyncProtocol.generateCode()) }

    fun syncNow() = container.sync.syncNow()

    /** Dienst und Suche neu starten, etwa nachdem die Berechtigung fürs lokale Netz erteilt wurde. */
    fun restartSync() = container.sync.retry()

    // ------------------------------------------------------------------ Codec-Einstellungen des Telefons

    val developerOptionsEnabled: Boolean get() = phoneCodecs.developerOptionsEnabled()
    val developerOptions = phoneCodecs.developerOptions()

    fun refreshPhoneCodec() {
        viewModelScope.launch {
            _phoneCodec.value = if (hasBluetoothPermission) container.phoneCodecKeeper.read() else PhoneCodecState.NotConnected
        }
    }

    fun applyPhoneCodec(config: PhoneCodecConfig) {
        viewModelScope.launch {
            val state = container.phoneCodecKeeper.choose(config)
            if (state == null) say(R.string.phone_codec_refused)
            _phoneCodec.value = state ?: container.phoneCodecKeeper.read()
            if (state is PhoneCodecState.Ready && !state.current.sameChoice(config)) say(R.string.phone_codec_not_taken)
        }
    }

    fun setRestorePhoneCodec(on: Boolean) = settingsStore.update { it.copy(restorePhoneCodec = on) }

    /** Bittet das System um die Verknüpfung als Begleitgerät; [onPrompt] öffnet dessen Rückfrage. */
    fun associatePhone(onPrompt: (IntentSender) -> Unit) {
        val address = settingsStore.value.deviceAddress ?: return
        phoneCodecs.associate(address, onPrompt) { say(R.string.phone_codec_associate_failed) }
    }

    // ------------------------------------------------------------------ Import / Export

    fun importText(text: String, fallbackName: String, source: String? = null) {
        try {
            _pendingImport.value = PendingImport(EqImport.parse(text, fallbackName, source), fallbackName)
        } catch (e: ImportException) {
            say(
                when (e.reason) {
                    ImportException.Reason.EMPTY -> R.string.import_error_empty
                    ImportException.Reason.NO_FILTERS -> R.string.import_error_no_filters
                    ImportException.Reason.BAD_JSON -> R.string.import_error_json
                },
            )
        }
    }

    fun importUri(uri: Uri, fallbackName: String) {
        viewModelScope.launch {
            val app = getApplication<Application>()
            try {
                val (name, text) = withContext(Dispatchers.IO) {
                    val displayName = app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
                        if (it.moveToFirst()) it.getString(0) else null
                    }
                    val content = app.contentResolver.openInputStream(uri)?.use { stream ->
                        // EQ-Dateien sind wenige Kilobyte groß; alles darüber ist die falsche Datei.
                        val buffer = java.io.ByteArrayOutputStream()
                        val chunk = ByteArray(8192)
                        while (true) {
                            val count = stream.read(chunk)
                            if (count < 0) break
                            buffer.write(chunk, 0, count)
                            if (buffer.size() > MAX_IMPORT_BYTES) throw IOException("zu groß")
                        }
                        buffer.toString(Charsets.UTF_8.name())
                    } ?: throw IOException("nicht lesbar")
                    (displayName ?: "") to content
                }
                val cleaned = name.substringBeforeLast('.')
                    .removeSuffix(" ParametricEQ").removeSuffix(" FixedBandEQ").removeSuffix(" GraphicEQ")
                    .ifBlank { fallbackName }
                importText(text, cleaned, source = name.ifBlank { null })
            } catch (e: IOException) {
                say(R.string.import_error_read)
            } catch (e: SecurityException) {
                say(R.string.import_error_read)
            }
        }
    }

    fun confirmImport(name: String) {
        val pending = _pendingImport.value ?: return
        _pendingImport.value = null
        val profiles = pending.result.profiles
        // Kennungen aus fremden Dateien neu vergeben: Dieselbe Datei zweimal importiert ergibt zwei Profile.
        val fresh = profiles.map { it.copy(id = UUID.randomUUID().toString()) }
        addProfiles(if (fresh.size == 1) listOf(fresh.first().copy(name = name.ifBlank { pending.suggestedName })) else fresh)
        if (profiles.size == 1) say(R.string.import_done_one) else say(R.string.import_done_many, profiles.size)
    }

    fun cancelImport() {
        _pendingImport.value = null
    }

    fun searchAutoEq(query: String) {
        _autoEq.update { it.copy(query = query) }
        searchJob?.cancel()
        if (query.trim().length < 2) {
            _autoEq.update { it.copy(results = emptyList(), loading = false, failed = false) }
            return
        }
        searchJob = viewModelScope.launch {
            delay(250)
            _autoEq.update { it.copy(loading = true, failed = false) }
            try {
                val results = container.autoEq.search(query)
                _autoEq.update { it.copy(results = results, loading = false) }
            } catch (e: IOException) {
                _autoEq.update { it.copy(results = emptyList(), loading = false, failed = true) }
            }
        }
    }

    fun importAutoEq(entry: AutoEqEntry) {
        viewModelScope.launch {
            _autoEq.update { it.copy(loading = true) }
            try {
                val text = container.autoEq.download(entry)
                importText(text, autoEqName(entry), source = "AutoEq · ${entry.source}")
            } catch (e: IOException) {
                say(R.string.autoeq_error_download)
            } finally {
                _autoEq.update { it.copy(loading = false) }
            }
        }
    }

    /** „<Modell> - <Messaufbau>“; der Messaufbau ist der zweite Pfadteil des Eintrags, z. B. `711 in-ear`. */
    private fun autoEqName(entry: AutoEqEntry): String {
        val rig = entry.path.split('/').getOrNull(1)?.let {
            try {
                URLDecoder.decode(it.replace("+", "%2B"), "UTF-8")
            } catch (e: IllegalArgumentException) {
                it
            }
        }
        return if (rig.isNullOrBlank()) entry.name else "${entry.name} - $rig"
    }

    fun exportParametric(profile: PeqProfile): String = EqExport.toParametricText(profile)

    fun exportJson(profiles: List<PeqProfile>): String = EqExport.toJson(profiles)

    fun writeToUri(uri: Uri, content: String) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    getApplication<Application>().contentResolver.openOutputStream(uri, "wt")?.use { it.write(content.toByteArray()) }
                        ?: throw IOException("nicht schreibbar")
                }
                say(R.string.export_done)
            } catch (e: IOException) {
                say(R.string.export_error)
            } catch (e: SecurityException) {
                say(R.string.export_error)
            }
        }
    }

    override fun onCleared() {
        phoneCodecs.close()
    }

    private companion object {
        const val MAX_IMPORT_BYTES = 512 * 1024
    }
}
