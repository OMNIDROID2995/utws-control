package app.utws5.companion

import app.utws5.companion.phone.CodecMemory
import app.utws5.companion.phone.PhoneCodecConfig
import app.utws5.companion.phone.PhoneCodecState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CodecMemoryTest {
    private val ldac = PhoneCodecConfig(4, 0x08, 0x04, 0x02, 1000)
    private val aac = PhoneCodecConfig(1, 0x01, 0x01, 0x02, 0)
    private val able = listOf(PhoneCodecConfig(4, 0x0F, 0x07, 0x03, 0), PhoneCodecConfig(1, 0x01, 0x01, 0x02, 0))

    @Test
    fun `erster Stand wird gemerkt`() = assertEquals(CodecMemory(aac, aac), CodecMemory(null, null).observed(aac))

    @Test
    fun `was Android beim Verbinden aushandelt, ersetzt die Wahl nicht`() =
        assertEquals(CodecMemory(ldac, aac), CodecMemory(ldac, null).observed(aac))

    @Test
    fun `eine Änderung während der Verbindung ist eine Wahl`() {
        assertEquals(CodecMemory(ldac, ldac), CodecMemory(aac, aac).observed(ldac))
        val stable = CodecMemory(ldac, aac)
        assertEquals(stable, stable.observed(aac))
    }

    @Test
    fun `wiederhergestellt wird nur, was nötig und möglich ist`() {
        val memory = CodecMemory(ldac, null)
        assertEquals(ldac, memory.toRestore(PhoneCodecState.Ready(aac, able)))
        assertNull(memory.toRestore(PhoneCodecState.Ready(ldac, able)))
        assertNull(memory.toRestore(PhoneCodecState.Ready(aac, able.drop(1))))
        assertNull(CodecMemory(null, null).toRestore(PhoneCodecState.Ready(aac, able)))
    }

    @Test
    fun `nicht mehr unterstützte Abtastrate bleibt offen`() {
        val limited = listOf(able[0].copy(sampleRate = 0x03))
        assertEquals(ldac.copy(sampleRate = 0), CodecMemory(ldac, null).toRestore(PhoneCodecState.Ready(aac, limited)))
    }
}
