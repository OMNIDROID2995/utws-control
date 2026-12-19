package app.utws5.companion

import app.utws5.companion.data.JsonStore
import app.utws5.companion.data.Settings
import app.utws5.companion.device.FakeUtws5
import app.utws5.companion.device.Utws5Controller
import app.utws5.companion.eq.PeqBand
import app.utws5.companion.eq.PeqProfile
import app.utws5.companion.eq.defaultBands
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.util.concurrent.Executors

/**
 * Am echten UTWS5 schaltet ein geschriebenes EQ-Band den EQ von selbst ein (das simulierte Gerät
 * macht das nach). Ein ausgeschalteter EQ muss deshalb aus bleiben, egal was die App aufruft.
 */
class EqLockTest {
    @Test
    fun `nothing eq-related is sent while the equalizer is off`() = runBlocking {
        val executor = Executors.newSingleThreadExecutor()
        val main = executor.asCoroutineDispatcher() // steht für den Main-Thread der App
        val scope = CoroutineScope(SupervisorJob() + main)
        val dir = Files.createTempDirectory("utws5").toFile()
        val settings = JsonStore(File(dir, "settings.json"), Settings.serializer(), Settings(deviceAddress = "00:11:22:33:44:55"), scope)
        val device = FakeUtws5()
        val controller = Utws5Controller(settings, scope, { device })

        fun sent(command: Int) = synchronized(device.received) { device.received.count { it.command == command } }
        suspend fun until(condition: () -> Boolean) = withTimeout(5000) { while (!condition()) delay(10) }

        try {
            withContext(main) { controller.connect() }
            withTimeout(5000) { controller.state.first { it.isConnected } }
            assertEquals(true, controller.state.value.eqEnabled)

            withContext(main) { controller.setEqEnabled(false) }
            until { sent(0xCC16) == 1 }

            withContext(main) {
                controller.writeBand(1, 0, PeqBand(gain = 6f))
                controller.writeMasterGain(1, -3f)
                controller.writeProfile(1, PeqProfile(name = "x", preamp = -2f, bands = defaultBands().map { it.copy(gain = 1f) }))
                controller.selectPreset(7)
                controller.loadProfile(0, PeqProfile(name = "y", bands = defaultBands()))
                controller.renameSlot(1, "Neu")
                controller.setupNameStore()
            }
            delay(800) // länger als Schreibabstand und Status-Nachlesen zusammen
            assertEquals("Band-Schreibbefehle trotz ausgeschaltetem EQ", 0, sent(0xCC18))
            assertEquals("Master-Gain trotz ausgeschaltetem EQ", 0, sent(0xCC2B))
            assertEquals("Presetwechsel trotz ausgeschaltetem EQ", 0, sent(0xCC1A))
            assertEquals("Umbenennen trotz ausgeschaltetem EQ", 0, sent(0xCC30))

            // Das Gerät selbst ist auch wirklich noch aus, und der Zustand der App unverändert.
            withContext(main) { controller.refresh() }
            until { sent(0xCC17) >= 2 }
            until { controller.state.value.pendingWrites == 0 }
            assertEquals(false, controller.state.value.eqEnabled)
            assertEquals(defaultBands(), controller.state.value.slots[1]!!.bands)

            // Eingeschaltet geht es wieder, und der Status wird danach nachgelesen.
            withContext(main) { controller.setEqEnabled(true) }
            until { sent(0xCC16) == 2 }
            val statusReads = sent(0xCC17)
            withContext(main) { controller.writeBand(1, 0, PeqBand(freq = 31, gain = 6f)) }
            until { sent(0xCC18) == 1 }
            until { sent(0xCC17) > statusReads }
            assertEquals(6f, controller.state.value.slots[1]!!.bands[0].gain)
            assertEquals(true, controller.state.value.eqEnabled)
        } finally {
            controller.disconnect()
            scope.cancel()
            executor.shutdown()
            dir.deleteRecursively()
        }
    }
}
