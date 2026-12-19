package app.utws5.companion.device

import app.utws5.companion.data.JsonStore
import app.utws5.companion.data.Settings
import app.utws5.companion.eq.PeqBand
import app.utws5.companion.eq.PeqProfile
import app.utws5.companion.gaia.GaiaClient
import app.utws5.companion.gaia.GaiaCommandException
import app.utws5.companion.gaia.GaiaFrame
import app.utws5.companion.gaia.GaiaTransport
import app.utws5.companion.gaia.LinkError
import app.utws5.companion.gaia.LinkException
import app.utws5.companion.gaia.Utws5
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelChildren
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import kotlin.math.abs

/**
 * Die eine Stelle, die mit dem Gerät spricht. Hält die GAIA-Sitzung, spiegelt den Gerätezustand
 * in [state] und nimmt Änderungen entgegen.
 *
 * Schreibbefehle werden pro Parameter zusammengefasst: Zieht man einen Regler, geht immer nur
 * der jeweils neueste Wert raus, statt dass sich Zwischenwerte stauen. Die Oberfläche wird
 * sofort aktualisiert (optimistisch), das Gerät folgt.
 *
 * Alle Methoden werden vom Main-Thread aufgerufen; [scope] läuft ebenfalls dort.
 */
class Utws5Controller(
    private val settings: JsonStore<Settings>,
    private val scope: CoroutineScope,
    /** Liefert den Transport für eine neue Sitzung: RFCOMM zum gewählten Gerät (in Tests das simulierte). */
    private val transportFor: (Settings) -> GaiaTransport,
    private val timing: Timing = Timing(),
) {
    /** Wartezeiten; die Tests laufen mit kürzeren. */
    data class Timing(
        val retryDelayMs: Long = 1500,
        val readyTimeoutMs: Long = 1000,
        /** So lange wird nach einer Codec-Änderung still neu verbunden. */
        val restartWindowMs: Long = 45_000,
        /** Trennt der Hörer nach `cc28` nicht von selbst, gilt nach dieser Zeit: kein Neustart. */
        val restartGraceMs: Long = 8000,
        val eqVerifyDelayMs: Long = 400,
    )

    private class Restart(val wanted: Int, val deadline: Long)

    private val _state = MutableStateFlow(DeviceState())
    val state: StateFlow<DeviceState> = _state.asStateFlow()

    private val _events = MutableSharedFlow<DeviceEvent>(extraBufferCapacity = 16, onBufferOverflow = BufferOverflow.DROP_OLDEST)

    /** Einmalige Meldungen: Ergebnis von Aktionen, Abweichungen beim Zurücklesen. */
    val events: SharedFlow<DeviceEvent> = _events

    private val _log = MutableStateFlow<List<String>>(emptyList())

    /** Die letzten Frames in beiden Richtungen, als Hex – für die Protokollansicht. */
    val log: StateFlow<List<String>> = _log.asStateFlow()

    private var session: Job? = null

    private val writes = LinkedHashMap<Int, suspend (GaiaClient) -> Unit>()
    private val writeSignal = Channel<Unit>(Channel.CONFLATED)

    private var uiVisible = false
    private var serviceHold = false
    private var lingerJob: Job? = null

    /** Nach einer Codec-Änderung: die laufende Sitzung endet gleich, die nächste verbindet still neu. */
    private var pendingRestart: Restart? = null

    /** Nach Ausschalten oder Kopplungs-Reset verbindet nichts mehr von selbst, bis der Nutzer es verlangt. */
    var autoConnectBlocked = false
        private set

    /** Ein GET blieb ohne Antwort; vor dem nächsten Befehl wird der Ready-Check wiederholt. */
    @Volatile
    private var missedReply = false

    private var verifyJob: Job? = null
    private val dirtyBands = LinkedHashSet<Int>()
    private val dirtyGains = LinkedHashSet<Int>()
    private var dirtyPreset = false

    // ------------------------------------------------------------------ Verbindung

    /**
     * Startet eine Sitzung, falls keine läuft.
     * @param retries zusätzliche Versuche; direkt nach `ACL_CONNECTED` ist RFCOMM oft noch nicht bereit.
     * @param auto der Aufruf kommt nicht vom Nutzer (App geöffnet, Hintergrunddienst)
     * @return false, wenn kein Gerät gewählt ist oder gerade nicht von selbst verbunden werden soll
     */
    fun connect(retries: Int = 0, auto: Boolean = false): Boolean {
        if (session?.isActive == true) return true
        if (auto && autoConnectBlocked) return false
        autoConnectBlocked = false
        val config = settings.value
        if (config.deviceAddress == null) {
            _state.update { it.copy(error = LinkError.NO_DEVICE) }
            return false
        }
        startSession(config, retries, null)
        return true
    }

    private fun startSession(config: Settings, retries: Int, restart: Restart?) {
        _state.update { DeviceState(connection = ConnectionState.CONNECTING, name = config.deviceName, restarting = restart != null) }
        session = scope.launch(start = CoroutineStart.LAZY) { runSession(config, retries, restart) }.also { it.start() }
    }

    fun disconnect() {
        session?.cancel()
    }

    /** Der Hörer hat sich von selbst wieder gemeldet (eingeschaltet, neu gekoppelt): wieder automatisch verbinden. */
    fun allowAutoConnect() {
        autoConnectBlocked = false
    }

    /** Die Oberfläche ist sichtbar bzw. verdeckt. Ohne Hintergrunddienst wird kurz nach dem Verlassen getrennt. */
    fun setUiVisible(visible: Boolean) {
        uiVisible = visible
        updateLinger()
    }

    /** Der Vordergrunddienst hält die Verbindung (oder gibt sie wieder frei). */
    fun setServiceHold(hold: Boolean) {
        serviceHold = hold
        updateLinger()
    }

    private fun updateLinger() {
        lingerJob?.cancel()
        if (uiVisible || serviceHold) return
        lingerJob = scope.launch {
            // Kurzer App-Wechsel soll nicht jedes Mal einen neuen Verbindungsaufbau kosten.
            delay(LINGER_MS)
            disconnect()
        }
    }

    private suspend fun runSession(config: Settings, retries: Int, restart: Restart?) {
        val job = currentCoroutineContext().job
        var gaia: GaiaClient? = null
        var failure: LinkError? = null
        try {
            var attempt = 0
            lateinit var client: GaiaClient
            while (true) {
                client = GaiaClient(transportFor(config), ::trace)
                gaia = client
                try {
                    client.open(scope)
                    // Der Handshake allein sagt nicht, ob der FiiO-Teil der Firmware antwortet.
                    val battery = client.readyCheck(timeoutMs = timing.readyTimeoutMs) ?: throw LinkException(LinkError.NOT_RESPONDING)
                    absorb(Utws5.GET_BATTERY, battery)
                    break
                } catch (e: LinkException) {
                    client.close()
                    when {
                        // Während des Neustarts ist jeder Fehlschlag erwartbar – bis das Zeitfenster um ist.
                        restart != null -> if (clock() >= restart.deadline) throw e
                        // Antwortet der Hörer nicht, hilft nur die Ladeschale; kein weiterer Versuch.
                        e.reason == LinkError.NOT_RESPONDING || attempt++ >= retries -> throw e
                    }
                    delay(timing.retryDelayMs)
                }
            }
            readBasics(client)
            _state.update { it.copy(connection = ConnectionState.CONNECTED, error = null, restarting = false) }
            if (restart != null) _events.tryEmit(DeviceEvent.CodecsApplied(_state.value.codecsEnabled == restart.wanted))
            applyAmbientPreference(client)

            coroutineScope {
                launch { client.notifications.collect(::onNotification) }
                launch { writeLoop(client) }
                launch {
                    while (true) {
                        delay(BATTERY_POLL_MS)
                        post(Utws5.GET_BATTERY) { read(it, Utws5.GET_BATTERY) }
                    }
                }
                client.awaitClosed()
                failure = LinkError.LINK_LOST
                coroutineContext.cancelChildren()
            }
        } catch (e: LinkException) {
            failure = e.reason
        } finally {
            gaia?.close()
            // Wurde inzwischen schon neu verbunden, gehört der Zustand der neuen Sitzung.
            if (session === job) {
                synchronized(writes) { writes.clear() }
                verifyJob?.cancel()
                dirtyBands.clear()
                dirtyGains.clear()
                dirtyPreset = false
                val resume = pendingRestart
                pendingRestart = null
                if (resume != null && !job.isCancelled) {
                    startSession(config, 0, resume)
                } else {
                    _state.update { DeviceState(connection = ConnectionState.DISCONNECTED, error = failure, name = it.name) }
                }
            }
        }
    }

    /** Monotone Uhr in Millisekunden. */
    private fun clock(): Long = System.nanoTime() / 1_000_000

    /**
     * Grundwerte lesen. Bleibt dabei eine Antwort aus, entscheidet der Ready-Check: besteht er,
     * wird einmal alles neu gelesen; sonst endet die Sitzung, ohne dass noch etwas gesendet wird.
     */
    private suspend fun readBasics(gaia: GaiaClient) {
        missedReply = false
        readBasicsOnce(gaia)
        if (missedReply) recover(gaia, withEq = false)
    }

    private suspend fun readBasicsOnce(gaia: GaiaClient) {
        readName(gaia)
        for (id in BASIC_READS) read(gaia, id)
    }

    private suspend fun recover(gaia: GaiaClient, withEq: Boolean) {
        val battery = gaia.readyCheck(timeoutMs = timing.readyTimeoutMs) ?: throw LinkException(LinkError.NOT_RESPONDING)
        absorb(Utws5.GET_BATTERY, battery)
        missedReply = false
        readBasicsOnce(gaia)
        if (withEq) readEq(gaia)
        // Einmal neu lesen genügt; fehlt wieder etwas, bleibt der Wert offen, statt endlos zu wiederholen.
        missedReply = false
    }

    /**
     * Das Gerät fällt nach jedem Aus-/Einschalten auf Pegel 8 zurück. Beim ersten Kontakt wird der
     * Gerätezustand übernommen; sobald in der App etwas eingestellt wurde, gilt der Wunsch der App.
     */
    private suspend fun applyAmbientPreference(gaia: GaiaClient) {
        val config = settings.value
        val current = _state.value.ambientLevel ?: return
        if (!config.ambientConfigured) {
            settings.update {
                it.copy(
                    ambientEnabled = current > 0,
                    ambientLevel = if (current > 0) current else it.ambientLevel,
                    ambientConfigured = true,
                )
            }
            return
        }
        if (!config.autoReapply) return
        val wanted = if (config.ambientEnabled) config.ambientLevel else 0
        if (wanted != current && command(gaia, Utws5.SET_AMBIENT, byteArrayOf(wanted.toByte())) != null) {
            _state.update { it.copy(ambientLevel = wanted) }
        }
    }

    // ------------------------------------------------------------------ Lesen

    /** Führt einen Befehl aus; lehnt das Gerät ab oder antwortet nicht, gibt es null statt eines Abbruchs. */
    private suspend fun command(gaia: GaiaClient, id: Int, payload: ByteArray = GaiaFrame.EMPTY): ByteArray? = try {
        gaia.request(id, payload)
    } catch (e: GaiaCommandException) {
        trace("!!  ${e.message}")
        if (e.timeout && id in GETS) missedReply = true
        null
    }

    private suspend fun read(gaia: GaiaClient, id: Int) {
        command(gaia, id)?.let { absorb(id, it) }
    }

    private suspend fun readName(gaia: GaiaClient) {
        // Antwort: ff <länge> <name…> ff, vom Gerät auf mehrere Frames verteilt.
        val raw = try {
            gaia.request(Utws5.GET_NAME) { it.size >= 2 && it.size >= 2 + (it[1].toInt() and 0xFF) }
        } catch (e: GaiaCommandException) {
            if (e.timeout) missedReply = true
            return
        }
        val length = raw[1].toInt() and 0xFF
        val name = String(raw, 2, length, Charsets.UTF_8).trim()
        if (name.isNotEmpty()) {
            _state.update { it.copy(name = name) }
            settings.update { it.copy(deviceName = name) }
        }
    }

    /** Zugriff für [NameExt] auf Namensfelder und rohe Bandwerte. */
    private inner class Io(private val gaia: GaiaClient) : NameIo {
        override suspend fun readName(slot: Int): ByteArray? {
            val payload = command(gaia, Utws5.GET_EQ_PRESET_NAME, byteArrayOf(slot.toByte())) ?: return null
            if (payload.isEmpty()) return null
            val field = payload.copyOfRange(1, minOf(payload.size, 1 + Utws5.PRESET_NAME_BYTES))
            val end = field.indexOf(0)
            return if (end < 0) field else field.copyOf(end)
        }

        override suspend fun readBand(slot: Int, band: Int): RawBand? =
            command(gaia, Utws5.GET_EQ_BAND, byteArrayOf(slot.toByte(), band.toByte()))?.let(PeqCodec::decodeRawBand)

        override suspend fun writeName(slot: Int, field: ByteArray): Boolean =
            command(gaia, Utws5.SET_EQ_PRESET_NAME, byteArrayOf(slot.toByte()) + field.copyOf(Utws5.PRESET_NAME_BYTES)) != null

        override suspend fun writeBand(slot: Int, band: Int, values: RawBand): Boolean =
            command(gaia, Utws5.SET_EQ_BAND, PeqCodec.encodeRawBand(slot, band, values)) != null
    }

    /** Namen (inkl. langer Namen) und beide User-Slots lesen. UserEq3 wird nur als Namensspeicher angefasst. */
    private suspend fun readEq(gaia: GaiaClient) {
        val io = Io(gaia)
        val scheme = NameExt.scheme(io)
        _state.update { it.copy(namesScheme = scheme) }
        if (scheme == 2) NameExt.ensureDictionary()
        for (slot in 0 until Utws5.EQ_SLOTS) {
            val content = readSlot(gaia, io, slot, scheme ?: 0)
            setSlot(slot, content)
        }
    }

    private suspend fun readSlot(gaia: GaiaClient, io: NameIo, slot: Int, scheme: Int): EqSlot? {
        val name = NameExt.read(io, slot, scheme) ?: return null
        val bands = ArrayList<PeqBand>(Utws5.EQ_BANDS)
        for (index in 0 until Utws5.EQ_BANDS) {
            val payload = command(gaia, Utws5.GET_EQ_BAND, byteArrayOf(slot.toByte(), index.toByte())) ?: return null
            bands += PeqCodec.decodeBand(payload)?.second ?: return null
        }
        val gain = command(gaia, Utws5.GET_EQ_MASTER_GAIN, byteArrayOf(slot.toByte()))?.let(PeqCodec::decodeMasterGain) ?: return null
        return EqSlot(name.text, name.kind, bands, gain)
    }

    /** Überträgt eine GET-Antwort oder Notification in den Zustand. */
    private fun absorb(id: Int, payload: ByteArray) {
        val first = payload.firstOrNull()?.toInt()?.and(0xFF) ?: return
        val second = payload.getOrNull(1)?.toInt()?.and(0xFF)
        _state.update {
            when (id) {
                Utws5.GET_BATTERY -> if (second == null) it else it.copy(
                    batteryLeft = first.takeIf { v -> v <= 100 },
                    batteryRight = second.takeIf { v -> v <= 100 },
                )
                Utws5.GET_AMBIENT -> it.copy(ambientLevel = first.coerceAtMost(Utws5.AMBIENT_MAX))
                Utws5.GET_MEDIA_VOLUME -> it.copy(mediaVolume = first)
                Utws5.GET_TONE_VOLUME -> it.copy(toneVolume = first)
                Utws5.GET_CALL_VOLUME -> it.copy(callVolume = first)
                Utws5.GET_BALANCE -> if (second == null) it else {
                    val amount = second.coerceAtMost(Utws5.BALANCE_MAX)
                    it.copy(balance = if (first == 0) -amount else amount)
                }
                Utws5.GET_EQ_ENABLED -> it.copy(eqEnabled = first != 0)
                Utws5.GET_EQ_PRESET -> it.copy(eqPreset = first)
                Utws5.GET_LEDS -> it.copy(ledsEnabled = first != 0)
                Utws5.GET_IDLE_OFF -> it.copy(idleOffMinutes = first)
                Utws5.GET_BUTTON_SCHEME -> it.copy(buttonScheme = first)
                Utws5.GET_DAC_FILTER -> it.copy(dacFilter = first)
                Utws5.GET_PROMPT_LANGUAGE -> it.copy(promptLanguage = first)
                Utws5.GET_SUPPORTED_CODECS -> it.copy(codecsSupported = first)
                Utws5.GET_CODECS -> it.copy(codecsEnabled = first, codecsExtra = second)
                Utws5.GET_ACTIVE_CODEC -> it.copy(activeCodec = first)
                else -> it
            }
        }
    }

    private fun onNotification(frame: GaiaFrame) {
        if (frame.vendor != Utws5.VENDOR_FIIO || frame.command and 0xFF00 != Utws5.RESPONSE) return
        val id = frame.command and 0xFF
        // Unaufgefordert kommen nur Ambient (Knopf) und der aktive Codec; alles andere wäre eine verspätete Antwort.
        if (id != Utws5.GET_AMBIENT && id != Utws5.GET_ACTIVE_CODEC) return
        absorb(id, frame.payload)
        if (id == Utws5.GET_AMBIENT) frame.payload.firstOrNull()?.let { onAmbientChangedOnDevice(it.toInt() and 0xFF) }
    }

    /** Der Hardware-Knopf (links 3×) hat umgeschaltet: aus, oder an mit Standardpegel 8. */
    private fun onAmbientChangedOnDevice(level: Int) {
        val config = settings.value
        when {
            level == 0 -> settings.update { it.copy(ambientEnabled = false, ambientConfigured = true) }
            config.buttonRemap && level == Utws5.AMBIENT_BUTTON_LEVEL && config.ambientLevel != level -> {
                settings.update { it.copy(ambientEnabled = true, ambientConfigured = true) }
                sendAmbient(config.ambientLevel)
            }
            else -> settings.update { it.copy(ambientEnabled = true, ambientConfigured = true) }
        }
    }

    // ------------------------------------------------------------------ Schreiben

    private fun post(key: Int, operation: suspend (GaiaClient) -> Unit) {
        if (!_state.value.isConnected) return
        val count = synchronized(writes) {
            writes[key] = operation
            writes.size
        }
        _state.update { it.copy(pendingWrites = count) }
        writeSignal.trySend(Unit)
    }

    private fun set(id: Int, value: Int) = post(id) { command(it, id, byteArrayOf(value.toByte())) }

    private suspend fun writeLoop(gaia: GaiaClient) {
        // Erst jetzt, nach „verbunden“, der EQ: Namen und beide Slots. Bis dahin gelten sie als ungelesen.
        readEq(gaia)
        if (missedReply) recover(gaia, withEq = true)
        while (true) {
            while (true) {
                val operation = synchronized(writes) {
                    val iterator = writes.entries.iterator()
                    if (iterator.hasNext()) iterator.next().value.also { iterator.remove() } else null
                } ?: break
                operation(gaia)
                if (missedReply) recover(gaia, withEq = true)
                _state.update { it.copy(pendingWrites = synchronized(writes) { writes.size }) }
                // Ob die Firmware jeden Wert sofort in den Flash schreibt, ist unbekannt. Der kleine
                // Abstand begrenzt die Schreibrate beim Ziehen, ohne dass es träge wirkt.
                delay(WRITE_SPACING_MS)
            }
            writeSignal.receive()
        }
    }

    /** Wunschpegel 1..16 setzen; schaltet Ambient ein. */
    fun setAmbientLevel(level: Int) {
        val wanted = level.coerceIn(1, Utws5.AMBIENT_MAX)
        settings.update { it.copy(ambientLevel = wanted, ambientEnabled = true, ambientConfigured = true) }
        sendAmbient(wanted)
    }

    /** Ambient ein-/ausschalten. Aus ist Pegel 0, ein ist der gespeicherte Wunschpegel. */
    fun setAmbientEnabled(enabled: Boolean) {
        settings.update { it.copy(ambientEnabled = enabled, ambientConfigured = true) }
        sendAmbient(if (enabled) settings.value.ambientLevel else 0)
    }

    private fun sendAmbient(level: Int) {
        val wanted = level.coerceIn(0, Utws5.AMBIENT_MAX)
        if (_state.value.isConnected) _state.update { it.copy(ambientLevel = wanted) }
        set(Utws5.SET_AMBIENT, wanted)
    }

    fun setMediaVolume(value: Int) {
        val volume = value.coerceIn(0, Utws5.VOLUME_MAX)
        _state.update { it.copy(mediaVolume = volume) }
        set(Utws5.SET_MEDIA_VOLUME, volume)
    }

    fun setToneVolume(value: Int) {
        val volume = value.coerceIn(0, Utws5.VOLUME_MAX)
        _state.update { it.copy(toneVolume = volume) }
        set(Utws5.SET_TONE_VOLUME, volume)
    }

    fun setCallVolume(value: Int) {
        val volume = value.coerceIn(0, Utws5.VOLUME_MAX)
        _state.update { it.copy(callVolume = volume) }
        set(Utws5.SET_CALL_VOLUME, volume)
    }

    /** −12..+12 dB; negativ hebt links an, positiv rechts. Die Mitte geht als `00 00` raus. */
    fun setBalance(value: Int) {
        val balance = value.coerceIn(-Utws5.BALANCE_MAX, Utws5.BALANCE_MAX)
        _state.update { it.copy(balance = balance) }
        val payload = byteArrayOf(if (balance > 0) 1 else 0, abs(balance).toByte())
        post(Utws5.SET_BALANCE) { command(it, Utws5.SET_BALANCE, payload) }
    }

    fun setEqEnabled(enabled: Boolean) {
        _state.update { it.copy(eqEnabled = enabled) }
        set(Utws5.SET_EQ_ENABLED, if (enabled) 1 else 0)
    }

    fun setLedsEnabled(enabled: Boolean) {
        _state.update { it.copy(ledsEnabled = enabled) }
        set(Utws5.SET_LEDS, if (enabled) 1 else 0)
    }

    fun setIdleOffMinutes(minutes: Int) {
        val value = minutes.coerceIn(0, Utws5.IDLE_OFF_MAX_MINUTES)
        _state.update { it.copy(idleOffMinutes = value) }
        set(Utws5.SET_IDLE_OFF, value)
    }

    /** Tiefpassfilter des DAC, 0..3. `cc01` geht nie ohne Payload raus – dafür sorgt auch die Whitelist. */
    fun setDacFilter(filter: Int) {
        if (filter !in 0 until Utws5.DAC_FILTERS) return
        _state.update { it.copy(dacFilter = filter) }
        set(Utws5.SET_DAC_FILTER, filter)
    }

    fun setPromptLanguage(language: Int) {
        if (language != Utws5.PROMPT_ENGLISH && language != Utws5.PROMPT_CHINESE) return
        _state.update { it.copy(promptLanguage = language) }
        set(Utws5.SET_PROMPT_LANGUAGE, language)
    }

    // ------------------------------------------------------------------ Equalizer

    /**
     * Ist der EQ am Gerät aus, geht nichts EQ-bezogenes raus (kein cc18, cc2b, cc1a, cc30). Am
     * echten UTWS5 beobachtet: Die Firmware schaltet den EQ von selbst ein, sobald ein Band
     * geschrieben wird – ein ausgeschalteter EQ wäre nach der ersten Reglerbewegung also wieder
     * an, ohne dass es jemand wollte.
     */
    private val eqWritable: Boolean get() = _state.value.eqEnabled != false

    private fun setSlot(slot: Int, content: EqSlot?) {
        _state.update { s -> s.copy(slots = s.slots.toMutableList().also { it[slot] = content }) }
    }

    private fun updateSlot(slot: Int, transform: (EqSlot) -> EqSlot) {
        _state.update { s ->
            val current = s.slots.getOrNull(slot) ?: return@update s
            s.copy(slots = s.slots.toMutableList().also { it[slot] = transform(current) })
        }
    }

    private fun bandKey(slot: Int, index: Int) = BAND_KEY + slot * 16 + index

    fun writeBand(slot: Int, index: Int, band: PeqBand) {
        if (slot !in 0 until Utws5.EQ_SLOTS || index !in 0 until Utws5.EQ_BANDS || !eqWritable) return
        val current = _state.value.slots[slot] ?: return // noch nicht gelesen
        val normalized = band.normalized()
        if (current.bands[index] == normalized) return // steht schon so im Gerät
        updateSlot(slot) { s -> s.copy(bands = s.bands.toMutableList().also { it[index] = normalized }) }
        post(bandKey(slot, index)) { command(it, Utws5.SET_EQ_BAND, PeqCodec.encodeBand(slot, index, normalized)) }
        dirtyBands += slot * 16 + index
        scheduleVerify()
    }

    fun writeMasterGain(slot: Int, db: Float) {
        if (slot !in 0 until Utws5.EQ_SLOTS || !eqWritable) return
        val current = _state.value.slots[slot] ?: return
        val gain = PeqProfile(name = "", preamp = db, bands = emptyList()).normalized().preamp
        if (current.masterGain == gain) return
        updateSlot(slot) { it.copy(masterGain = gain) }
        post(GAIN_KEY + slot) { command(it, Utws5.SET_EQ_MASTER_GAIN, PeqCodec.encodeMasterGain(slot, gain)) }
        dirtyGains += slot
        scheduleVerify()
    }

    /** Schreibt Kurve und Preamp eines Profils in einen Slot. Erst der Master-Gain, damit beim Umschalten nichts übersteuert. */
    fun writeProfile(slot: Int, profile: PeqProfile) {
        val normalized = profile.normalized()
        writeMasterGain(slot, normalized.preamp)
        normalized.bands.forEachIndexed { index, band -> writeBand(slot, index, band) }
    }

    /** Preset 0..8 aktivieren. 9 (UserEq3) ist der Namensspeicher und wird nie aktiviert. */
    fun selectPreset(preset: Int): Boolean {
        if (preset !in 0 until Utws5.NAME_STORE_PRESET || !_state.value.isConnected) return false
        if (!eqWritable) {
            _events.tryEmit(DeviceEvent.EqLocked)
            return false
        }
        if (_state.value.eqPreset == preset) return true
        _state.update { it.copy(eqPreset = preset) }
        set(Utws5.SET_EQ_PRESET, preset)
        dirtyPreset = true
        scheduleVerify()
        return true
    }

    /**
     * 400 ms nach dem letzten EQ-Schreibbefehl zurücklesen, was wirklich gilt: Ein/Aus, aktives
     * Preset und die geschriebenen Bänder und Gains. Weicht etwas ab, zählt der Wert des Geräts.
     */
    private fun scheduleVerify() {
        verifyJob?.cancel()
        verifyJob = scope.launch {
            delay(timing.eqVerifyDelayMs)
            post(VERIFY_KEY, ::verifyEq)
        }
    }

    private suspend fun verifyEq(gaia: GaiaClient) {
        val busy = synchronized(writes) {
            writes.keys.any { it in BAND_KEY until BAND_KEY + 0x100 || it in GAIN_KEY until GAIN_KEY + 0x10 || it == Utws5.SET_EQ_PRESET }
        }
        if (busy) {
            scheduleVerify()
            return
        }
        read(gaia, Utws5.GET_EQ_ENABLED)
        var mismatch = false

        val wantedPreset = _state.value.eqPreset
        val preset = command(gaia, Utws5.GET_EQ_PRESET)?.firstOrNull()?.toInt()?.and(0xFF)
        if (preset != null && preset != wantedPreset) {
            _state.update { it.copy(eqPreset = preset) }
            mismatch = dirtyPreset
        }
        dirtyPreset = false

        for (key in dirtyBands.toList()) {
            val slot = key / 16
            val index = key % 16
            val band = command(gaia, Utws5.GET_EQ_BAND, byteArrayOf(slot.toByte(), index.toByte()))?.let(PeqCodec::decodeBand)?.second ?: continue
            if (_state.value.slots[slot]?.bands?.get(index) != band) {
                updateSlot(slot) { s -> s.copy(bands = s.bands.toMutableList().also { it[index] = band }) }
                mismatch = true
            }
        }
        dirtyBands.clear()
        for (slot in dirtyGains.toList()) {
            val gain = command(gaia, Utws5.GET_EQ_MASTER_GAIN, byteArrayOf(slot.toByte()))?.let(PeqCodec::decodeMasterGain) ?: continue
            if (_state.value.slots[slot]?.masterGain != gain) {
                updateSlot(slot) { it.copy(masterGain = gain) }
                mismatch = true
            }
        }
        dirtyGains.clear()
        if (mismatch) _events.tryEmit(DeviceEvent.ReadbackMismatch)
    }

    /**
     * Lädt ein Profil in einen Slot: Master-Gain, zehn Bänder und Name schreiben, alles
     * zurücklesen und – wenn es stimmt – den Slot aktivieren. Das Ergebnis kommt als
     * [DeviceEvent.SlotLoaded].
     */
    fun loadProfile(slot: Int, profile: PeqProfile): Boolean {
        if (slot !in 0 until Utws5.EQ_SLOTS || !_state.value.isConnected) return false
        if (!eqWritable) {
            _events.tryEmit(DeviceEvent.EqLocked)
            return false
        }
        val wanted = profile.normalized()
        post(LOAD_KEY + slot) { gaia ->
            // Zwischen Antippen und Ausführen kann der EQ ausgeschaltet worden sein.
            if (!eqWritable) {
                _events.tryEmit(DeviceEvent.EqLocked)
                return@post
            }
            command(gaia, Utws5.SET_EQ_MASTER_GAIN, PeqCodec.encodeMasterGain(slot, wanted.preamp))
            wanted.bands.forEachIndexed { index, band ->
                command(gaia, Utws5.SET_EQ_BAND, PeqCodec.encodeBand(slot, index, band))
            }
            val io = Io(gaia)
            val scheme = nameScheme()
            if (scheme == 2) NameExt.ensureDictionary()
            val named = NameExt.write(io, slot, wanted.name, scheme) != null

            val content = readSlot(gaia, io, slot, _state.value.namesScheme ?: 0)
            if (content != null) setSlot(slot, content)
            val ok = content != null && content.matches(wanted)
            if (ok) command(gaia, Utws5.SET_EQ_PRESET, byteArrayOf((Utws5.FIRST_USER_PRESET + slot).toByte()))
            read(gaia, Utws5.GET_EQ_PRESET)
            read(gaia, Utws5.GET_EQ_ENABLED)
            _events.tryEmit(DeviceEvent.SlotLoaded(slot, wanted.id, ok))
            if (ok && !named) _events.tryEmit(DeviceEvent.SlotRenamed(slot, false, content?.name))
        }
        return true
    }

    /**
     * Mit welchem Schema Namen geschrieben werden. Lange Namen liegen in den Bändern von UserEq3;
     * ist ausgerechnet das gerade das aktive Preset, werden sie nicht angefasst.
     */
    private fun nameScheme(): Int {
        val s = _state.value
        val scheme = s.namesScheme ?: 0
        return if (scheme == 2 && s.eqPreset == Utws5.NAME_STORE_PRESET) 0 else scheme
    }

    /** Benennt einen User-Slot um. UserEq3 lässt sich hierüber nicht ansprechen. */
    fun renameSlot(slot: Int, text: String): Boolean {
        if (slot !in 0 until Utws5.EQ_SLOTS || !_state.value.isConnected) return false
        if (!eqWritable) {
            _events.tryEmit(DeviceEvent.EqLocked)
            return false
        }
        post(NAME_KEY + slot) { gaia ->
            if (!eqWritable) {
                _events.tryEmit(DeviceEvent.EqLocked)
                return@post
            }
            val io = Io(gaia)
            val scheme = nameScheme()
            if (scheme == 2) NameExt.ensureDictionary()
            val written = NameExt.write(io, slot, text, scheme)
            // Bei einem Fehlschlag zählt, was jetzt wirklich im Hörer steht.
            val stored = written ?: NameExt.read(io, slot, _state.value.namesScheme ?: 0)
            if (stored != null) updateSlot(slot) { it.copy(name = stored.text, nameKind = stored.kind) }
            read(gaia, Utws5.GET_EQ_ENABLED)
            _events.tryEmit(DeviceEvent.SlotRenamed(slot, written != null, stored?.text))
        }
        return true
    }

    /**
     * Richtet UserEq3 als Speicher für lange Namen ein. Überschreibt dessen Namen und Bänder –
     * nur nach Rückfrage aufrufen, und nie, solange UserEq3 das aktive Preset ist.
     */
    fun setupNameStore(): Boolean {
        val s = _state.value
        if (!s.isConnected || s.eqPreset == null || s.eqPreset == Utws5.NAME_STORE_PRESET) return false
        if (!eqWritable) {
            _events.tryEmit(DeviceEvent.EqLocked)
            return false
        }
        post(NAME_STORE_KEY) { gaia ->
            read(gaia, Utws5.GET_EQ_ENABLED)
            read(gaia, Utws5.GET_EQ_PRESET)
            val now = _state.value
            if (now.eqEnabled != true || now.eqPreset == null || now.eqPreset == Utws5.NAME_STORE_PRESET) {
                _events.tryEmit(DeviceEvent.NameStoreReady(false))
                return@post
            }
            NameExt.ensureDictionary()
            val ok = NameExt.initialize(Io(gaia))
            readEq(gaia)
            read(gaia, Utws5.GET_EQ_ENABLED)
            _events.tryEmit(DeviceEvent.NameStoreReady(ok && _state.value.namesScheme == 2))
        }
        return true
    }

    // ------------------------------------------------------------------ Aktionen

    /**
     * Legt fest, welche Codecs der Hörer anbietet. Der Hörer startet danach neu; die App verbindet
     * still wieder und vergleicht das Ergebnis mit dem Wunsch ([DeviceEvent.CodecsApplied]).
     * Nur nach Rückfrage aufrufen.
     */
    fun setCodecs(mask: Int): Boolean {
        val s = _state.value
        val supported = s.codecsSupported ?: return false
        if (!s.isConnected || s.restarting) return false
        // Nie Bits setzen, die das Gerät nicht meldet oder die unbenutzt sind (4, 5, 7).
        val wanted = mask and Utws5.CODEC_MASK and supported
        if (wanted == s.codecsEnabled) return true
        post(Utws5.SET_CODECS) { gaia ->
            if (command(gaia, Utws5.SET_CODECS, byteArrayOf(wanted.toByte())) == null) {
                _events.tryEmit(DeviceEvent.ActionFailed(Utws5.SET_CODECS))
                return@post
            }
            pendingRestart = Restart(wanted, clock() + timing.restartWindowMs)
            _state.update { it.copy(restarting = true) }
            if (withTimeoutOrNull(timing.restartGraceMs) { gaia.awaitClosed() } == null) {
                // Die Verbindung steht noch: offenbar kein Neustart. Dann direkt vergleichen.
                pendingRestart = null
                read(gaia, Utws5.GET_CODECS)
                _state.update { it.copy(restarting = false) }
                _events.tryEmit(DeviceEvent.CodecsApplied(_state.value.codecsEnabled == wanted))
            }
        }
        return true
    }

    /** Schaltet den Hörer aus (`cc09 03`). Nur nach Rückfrage aufrufen. Danach wird nicht von selbst neu verbunden. */
    fun shutdown() = destructive(Utws5.SHUTDOWN, DeviceEvent.ShutdownSent)

    /**
     * Löscht die gesamte Kopplungsliste des Hörers (`cc07`). Alle Geräte – Telefon und Rechner –
     * müssen danach neu koppeln. Nur nach ausdrücklicher Rückfrage aufrufen, nie automatisch.
     */
    fun resetPairing() = destructive(Utws5.RESET_PAIRING, DeviceEvent.PairingResetSent)

    private fun destructive(commandId: Int, done: DeviceEvent): Boolean {
        if (!_state.value.isConnected) return false
        post(commandId) { gaia ->
            try {
                gaia.destructive(commandId)
            } catch (e: GaiaCommandException) {
                trace("!!  ${e.message}")
                _events.tryEmit(DeviceEvent.ActionFailed(commandId))
                return@post
            }
            autoConnectBlocked = true
            _events.tryEmit(done)
            // Der Hörer trennt kurz darauf selbst; die Sitzung endet hier ohne Fehlermeldung.
            disconnect()
        }
        return true
    }

    /** Liest alles neu vom Gerät. */
    fun refresh() = post(REFRESH_KEY) {
        readBasicsOnce(it)
        applyAmbientPreference(it)
        readEq(it)
    }

    private fun trace(line: String) {
        val stamped = LocalTime.now().format(TIME_FORMAT) + "  " + line
        _log.update { (it + stamped).takeLast(LOG_LINES) }
    }

    fun clearLog() {
        _log.value = emptyList()
    }

    private companion object {
        const val LINGER_MS = 20_000L
        const val WRITE_SPACING_MS = 30L
        const val BATTERY_POLL_MS = 60_000L
        const val LOG_LINES = 300
        const val BAND_KEY = 0x1800
        const val GAIN_KEY = 0x2B00
        const val LOAD_KEY = 0x3000
        const val NAME_KEY = 0x3010
        const val NAME_STORE_KEY = 0x3020
        const val VERIFY_KEY = 0xFFFE
        const val REFRESH_KEY = 0xFFFF
        val TIME_FORMAT: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm:ss.SSS")

        /** Grundwerte nach dem Ready-Check, in dieser Reihenfolge. */
        val BASIC_READS = listOf(
            Utws5.GET_AMBIENT,
            Utws5.GET_MEDIA_VOLUME, Utws5.GET_TONE_VOLUME, Utws5.GET_CALL_VOLUME, Utws5.GET_BALANCE,
            Utws5.GET_EQ_ENABLED, Utws5.GET_EQ_PRESET, Utws5.GET_LEDS, Utws5.GET_IDLE_OFF, Utws5.GET_BUTTON_SCHEME,
            Utws5.GET_DAC_FILTER, Utws5.GET_PROMPT_LANGUAGE,
            Utws5.GET_SUPPORTED_CODECS, Utws5.GET_CODECS, Utws5.GET_ACTIVE_CODEC,
        )

        /** Lesebefehle: Bleibt hier eine Antwort aus, wird der Ready-Check wiederholt. */
        val GETS = BASIC_READS.toSet() + setOf(
            Utws5.GET_BATTERY, Utws5.GET_EQ_BAND, Utws5.GET_EQ_MASTER_GAIN, Utws5.GET_EQ_PRESET_NAME,
        )
    }
}
