package app.utws5.companion.sync

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.util.Log
import app.utws5.companion.BuildConfig
import app.utws5.companion.data.JsonStore
import app.utws5.companion.data.ProfileLibrary
import app.utws5.companion.data.Settings
import app.utws5.companion.data.SyncRecord
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.io.IOException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import kotlin.coroutines.resume
import kotlin.random.Random

/**
 * Server, Erkennung (DNS-SD über [NsdManager]) und Abgleich der Profil-Bibliothek.
 *
 * Läuft, solange die App sichtbar ist und der Sync eingeschaltet ist. Auslöser: ein Partner wird
 * entdeckt, die Bibliothek ändert sich (1,5 s entprellt), oder der Nutzer tippt „Jetzt
 * synchronisieren“. Mit demselben Partner läuft nie mehr als eine Sitzung.
 *
 * Alle Zustandsänderungen passieren im [scope] (Main-Thread); Netzwerk auf [Dispatchers.IO].
 */
class SyncManager(
    private val context: Context,
    private val scope: CoroutineScope,
    private val settings: JsonStore<Settings>,
    private val profiles: JsonStore<ProfileLibrary>,
) {
    data class Peer(
        val id: String,
        val name: String,
        /** Gerade per DNS-SD sichtbar. */
        val present: Boolean,
        /** Letzter erfolgreicher Abgleich in ms seit Epoche, null = noch nie. */
        val lastSync: Long?,
        /** [SyncException.AUTH], VERSION, FORMAT, NETWORK – oder null. */
        val problem: String? = null,
        val busy: Boolean = false,
    )

    data class Status(
        val running: Boolean = false,
        val peers: List<Peer> = emptyList(),
        /** Geräte mit anderem Sync-Code in der Nähe. */
        val foreign: Int = 0,
        /** Der Dienst ließ sich nicht anmelden oder die Suche nicht starten. */
        val discoveryFailed: Boolean = false,
    )

    private class Address(val host: InetAddress, val port: Int)

    private class Run(val endpoint: SyncEndpoint, val tag: String, val server: ServerSocket) {
        var lock: WifiManager.MulticastLock? = null
        var registration: NsdManager.RegistrationListener? = null
        var discovery: NsdManager.DiscoveryListener? = null
        var resolver: Job? = null
        val resolveQueue = Channel<NsdServiceInfo>(Channel.UNLIMITED)

        /** Instanzname → Kennung des Partners; leer bei fremdem Code. */
        val instances = HashMap<String, String>()
        val addresses = HashMap<String, Address>()
        val busy = HashSet<String>()
        val problems = HashMap<String, String>()

        /** Stand, den der Partner nach dem letzten Abgleich hat – spart Sitzungen ohne Neuigkeit. */
        val known = HashMap<String, String>()
        var failed = false
    }

    private val _status = MutableStateFlow(Status())
    val status: StateFlow<Status> = _status.asStateFlow()

    private val nsd: NsdManager? = context.getSystemService(NsdManager::class.java)
    private var active = false
    private var run: Run? = null
    private var starter: Job? = null

    init {
        // Einschalten, Ausschalten oder ein neuer Code: Dienst neu aufsetzen.
        scope.launch {
            settings.state.map { Triple(it.syncEnabled, it.syncCode, it.clientId) }.distinctUntilChanged().drop(1).collect { restart() }
        }
        // Lokale Änderung: kurz warten (Regler werden gezogen), dann an alle Partner, die sie noch nicht haben.
        scope.launch {
            profiles.state.drop(1).collectLatest {
                delay(CHANGE_DELAY_MS)
                syncAll(onlyIfNews = true)
            }
        }
    }

    /** Die Oberfläche ist sichtbar bzw. verdeckt; im Hintergrund wird nicht gesucht und nicht gelauscht. */
    fun setActive(visible: Boolean) {
        if (active == visible) return
        active = visible
        restart()
    }

    /** Knopf „Jetzt synchronisieren“. */
    fun syncNow() = syncAll(onlyIfNews = false)

    /** Neu aufsetzen, etwa nachdem die Berechtigung fürs lokale Netz erteilt wurde. */
    fun retry() = restart()

    private fun restart() {
        starter?.cancel()
        stop()
        val config = settings.value
        val code = SyncProtocol.normalizeCode(config.syncCode)
        if (!active || !config.syncEnabled || code == null || config.clientId.isEmpty()) return
        starter = scope.launch { start(code, config.clientId) }
    }

    private suspend fun start(code: String, clientId: String) {
        val key = withContext(Dispatchers.Default) { SyncProtocol.deriveKey(code) }
        val server = withContext(Dispatchers.IO) {
            try {
                ServerSocket(0) // alle Adressen, IPv4 und IPv6
            } catch (e: IOException) {
                null
            }
        } ?: return
        val endpoint = SyncEndpoint(
            id = clientId,
            name = displayName(),
            key = key,
            read = { profiles.value },
            apply = { transform ->
                profiles.update(transform)
                profiles.value
            },
        )
        val current = Run(endpoint, SyncProtocol.groupTag(key), server)
        run = current
        if (BuildConfig.DEBUG) Log.d(TAG, "port=${server.localPort}")

        scope.launch(Dispatchers.IO) {
            while (true) {
                val socket = try {
                    server.accept()
                } catch (e: IOException) {
                    break
                }
                launch {
                    val served = endpoint.serve(socket)
                    withContext(Dispatchers.Main) { onServed(current, served) }
                }
            }
        }
        current.resolver = scope.launch { for (info in current.resolveQueue) resolve(current, info) }
        // Bis Android 13 kommen mDNS-Pakete im WLAN nur an, solange die App eine Multicast-Sperre hält.
        if (Build.VERSION.SDK_INT <= 33) {
            current.lock = try {
                context.applicationContext.getSystemService(WifiManager::class.java)?.createMulticastLock(TAG)?.apply {
                    setReferenceCounted(false)
                    acquire()
                }
            } catch (e: RuntimeException) {
                null
            }
        }
        announce(current)
        publish()
    }

    private fun stop() {
        val current = run ?: return
        run = null
        current.resolver?.cancel()
        try {
            current.server.close()
        } catch (e: IOException) {
        }
        current.lock?.let { runCatching { it.release() } }
        current.registration?.let { runCatching { nsd?.unregisterService(it) } }
        current.discovery?.let { runCatching { nsd?.stopServiceDiscovery(it) } }
        publish()
    }

    private fun displayName(): String {
        val model = Build.MODEL?.takeIf { it.isNotBlank() } ?: "Android"
        // Im TXT-Eintrag sind höchstens 40 Byte vorgesehen.
        var name = model
        while (name.toByteArray(Charsets.UTF_8).size > 40) name = name.dropLast(1)
        return name
    }

    // ------------------------------------------------------------------ Erkennung

    private fun announce(current: Run) {
        val manager = nsd
        if (manager == null) {
            current.failed = true
            return
        }
        val info = NsdServiceInfo().apply {
            serviceName = "fc-" + current.endpoint.id.take(8)
            serviceType = SyncProtocol.SERVICE_TYPE
            port = current.server.localPort
            setAttribute("v", SyncProtocol.VERSION.toString())
            setAttribute("id", current.endpoint.id)
            setAttribute("g", current.tag)
            setAttribute("n", current.endpoint.name)
        }
        val registration = object : NsdManager.RegistrationListener {
            override fun onServiceRegistered(info: NsdServiceInfo) = Unit
            override fun onServiceUnregistered(info: NsdServiceInfo) = Unit
            override fun onUnregistrationFailed(info: NsdServiceInfo, errorCode: Int) = Unit
            override fun onRegistrationFailed(info: NsdServiceInfo, errorCode: Int) = failed(current)
        }
        val discovery = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(serviceType: String) = Unit
            override fun onDiscoveryStopped(serviceType: String) = Unit
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) = Unit
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) = failed(current)
            override fun onServiceFound(info: NsdServiceInfo) {
                current.resolveQueue.trySend(info)
            }

            override fun onServiceLost(info: NsdServiceInfo) {
                scope.launch { onLost(current, info.serviceName) }
            }
        }
        try {
            manager.registerService(info, NsdManager.PROTOCOL_DNS_SD, registration)
            current.registration = registration
            manager.discoverServices(SyncProtocol.SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, discovery)
            current.discovery = discovery
        } catch (e: RuntimeException) {
            // Fehlende Berechtigung fürs lokale Netz (ab Android 17) oder kein mDNS auf diesem Gerät.
            current.failed = true
        }
    }

    private fun failed(current: Run) {
        scope.launch {
            current.failed = true
            publish()
        }
    }

    /** Vor Android 14 löst das System nur einen Dienst zur selben Zeit auf; deshalb der Reihe nach. */
    @Suppress("DEPRECATION")
    private suspend fun resolve(current: Run, info: NsdServiceInfo) {
        val manager = nsd ?: return
        val resolved = withTimeoutOrNull(RESOLVE_TIMEOUT_MS) {
            suspendCancellableCoroutine<NsdServiceInfo?> { continuation ->
                val listener = object : NsdManager.ResolveListener {
                    override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) {
                        if (continuation.isActive) continuation.resume(null)
                    }

                    override fun onServiceResolved(info: NsdServiceInfo) {
                        if (continuation.isActive) continuation.resume(info)
                    }
                }
                try {
                    manager.resolveService(info, listener)
                } catch (e: RuntimeException) {
                    if (continuation.isActive) continuation.resume(null)
                }
            }
        } ?: return
        if (run !== current) return
        val txt = resolved.attributes.mapValues { (_, value) -> value?.toString(Charsets.UTF_8).orEmpty() }
        val host = resolved.host ?: return
        onFound(current, resolved.serviceName, txt, host, resolved.port)
    }

    private fun onFound(current: Run, instance: String, txt: Map<String, String>, host: InetAddress, port: Int) {
        val peerId = txt["id"].orEmpty()
        if (peerId.isEmpty() || peerId == current.endpoint.id || txt["v"] != SyncProtocol.VERSION.toString()) return
        if (txt["g"] != current.tag) {
            current.instances[instance] = ""
            publish()
            return
        }
        current.instances[instance] = peerId
        current.addresses[peerId] = Address(host, port)
        remember(peerId, txt["n"].orEmpty().ifEmpty { peerId.take(8) }, synced = false)
        publish()
        // Kleine Zufallspause, damit zwei Geräte, die sich gleichzeitig sehen, nicht zugleich anfangen.
        scope.launch {
            delay(Random.nextLong(200, 1000))
            syncWith(peerId)
        }
    }

    private fun onLost(current: Run, instance: String) {
        val peerId = current.instances.remove(instance) ?: return
        if (peerId.isNotEmpty() && peerId !in current.instances.values) current.addresses.remove(peerId)
        publish()
    }

    // -------------------------------------------------------------------- Abgleich

    private fun syncAll(onlyIfNews: Boolean) {
        val current = run ?: return
        val digest = SyncProtocol.digest(SyncProtocol.stateText(profiles.value))
        for (peerId in current.addresses.keys.toList()) {
            if (onlyIfNews && current.known[peerId] == digest) continue
            scope.launch { syncWith(peerId) }
        }
    }

    /** Eine Sitzung als Client. */
    private suspend fun syncWith(peerId: String) {
        val current = run ?: return
        val address = current.addresses[peerId] ?: return
        if (!current.busy.add(peerId)) return
        publish()
        val problem = withContext(Dispatchers.IO) {
            try {
                Socket().use { socket ->
                    socket.connect(InetSocketAddress(address.host, address.port), SyncProtocol.TIMEOUT_MS)
                    current.endpoint.runClient(socket)
                }
                null
            } catch (e: SyncException) {
                e.reason
            } catch (e: IOException) {
                SyncException.NETWORK
            } catch (e: SecurityException) {
                SyncException.NETWORK
            }
        }
        current.busy.remove(peerId)
        finished(current, peerId, null, problem)
    }

    private fun onServed(current: Run, served: SyncEndpoint.Served) {
        val partner = served.partner ?: return
        // Unbekannte, die sich nicht ausweisen konnten, tauchen nicht in der Geräteliste auf.
        if (served.problem != null && partner.id !in current.addresses) return
        finished(current, partner.id, partner.name, served.problem)
    }

    private fun finished(current: Run, peerId: String, name: String?, problem: String?) {
        if (run !== current) return
        if (problem == null) {
            current.problems.remove(peerId)
            current.endpoint.lastDigest?.let { current.known[peerId] = it }
            remember(peerId, name, synced = true)
        } else {
            current.problems[peerId] = problem
        }
        publish()
    }

    /** Hält Namen und Zeitpunkt des letzten Abgleichs fest, damit die Liste auch später etwas zeigt. */
    private fun remember(peerId: String, name: String?, synced: Boolean) {
        settings.update { s ->
            val old = s.syncHistory[peerId]
            val record = SyncRecord(
                name = name?.takeIf { it.isNotEmpty() } ?: old?.name ?: peerId.take(8),
                lastSync = if (synced) System.currentTimeMillis() else old?.lastSync ?: 0,
            )
            if (record == old) return@update s
            val history = (s.syncHistory + (peerId to record)).entries.sortedByDescending { it.value.lastSync }.take(MAX_HISTORY)
            s.copy(syncHistory = history.associate { it.key to it.value })
        }
    }

    private fun publish() {
        val current = run
        val history = settings.value.syncHistory
        if (current == null) {
            _status.update { Status(peers = history.map { (id, record) -> Peer(id, record.name, false, record.lastSync.takeIf { it > 0 }) }.sorted()) }
            return
        }
        val ids = history.keys + current.addresses.keys
        _status.value = Status(
            running = true,
            peers = ids.map { id ->
                val record = history[id]
                Peer(
                    id = id,
                    name = record?.name ?: id.take(8),
                    present = id in current.addresses,
                    lastSync = record?.lastSync?.takeIf { it > 0 },
                    problem = current.problems[id],
                    busy = id in current.busy,
                )
            }.sorted(),
            foreign = current.instances.values.count { it.isEmpty() },
            discoveryFailed = current.failed,
        )
    }

    private fun List<Peer>.sorted() = sortedWith(compareByDescending<Peer> { it.present }.thenBy { it.name.lowercase() })

    private companion object {
        const val TAG = "FiiOSync"
        const val CHANGE_DELAY_MS = 1500L
        const val RESOLVE_TIMEOUT_MS = 5000L
        const val MAX_HISTORY = 20
    }
}
