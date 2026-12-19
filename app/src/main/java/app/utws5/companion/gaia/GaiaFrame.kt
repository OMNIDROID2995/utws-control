package app.utws5.companion.gaia

/**
 * Ein GAIA-v3-Frame, wie ihn der UTWS5 über RFCOMM spricht:
 *
 * ```
 * 0      SOF 0xFF
 * 1      Version (3; der Init-Handshake nutzt 1)
 * 2      Flags (beobachtet immer 0, Bit 0 = Checksum-Byte am Ende)
 * 3      Payload-Länge
 * 4..5   Vendor-ID, Big-Endian
 * 6..7   Command-ID, Big-Endian
 * 8..    Payload
 * ```
 */
class GaiaFrame(
    val vendor: Int,
    val command: Int,
    val payload: ByteArray = EMPTY,
    val version: Int = 3,
    val flags: Int = 0,
) {
    fun encode(): ByteArray {
        require(payload.size <= 0xFF) { "Payload zu lang: ${payload.size}" }
        val out = ByteArray(HEADER_SIZE + payload.size)
        out[0] = SOF
        out[1] = version.toByte()
        out[2] = flags.toByte()
        out[3] = payload.size.toByte()
        out[4] = (vendor shr 8).toByte()
        out[5] = vendor.toByte()
        out[6] = (command shr 8).toByte()
        out[7] = command.toByte()
        payload.copyInto(out, HEADER_SIZE)
        return out
    }

    fun toHex(): String = encode().toHex()

    companion object {
        const val SOF: Byte = 0xFF.toByte()
        const val HEADER_SIZE = 8
        val EMPTY = ByteArray(0)
    }
}

fun ByteArray.toHex(): String = joinToString(" ") { "%02x".format(it) }

/**
 * Zerlegt den RFCOMM-Bytestrom in Frames. Ein Lesevorgang kann mehrere Frames oder nur einen
 * Teil eines Frames liefern; die Payload darf selbst 0xFF enthalten (z. B. der Gerätename),
 * deshalb wird strikt über das Längenfeld gegangen und nur zwischen Frames neu synchronisiert.
 */
class GaiaStreamParser {
    private var buffer = ByteArray(512)
    private var length = 0

    fun feed(data: ByteArray, count: Int = data.size): List<GaiaFrame> {
        if (length + count > buffer.size) buffer = buffer.copyOf(maxOf(buffer.size * 2, length + count))
        data.copyInto(buffer, length, 0, count)
        length += count

        val frames = ArrayList<GaiaFrame>(2)
        var pos = 0
        while (true) {
            while (pos < length && buffer[pos] != GaiaFrame.SOF) pos++
            if (length - pos < GaiaFrame.HEADER_SIZE) break

            val version = buffer[pos + 1].toInt() and 0xFF
            if (version != 1 && version != 3) {
                pos++
                continue
            }
            val flags = buffer[pos + 2].toInt() and 0xFF
            val payloadLength = buffer[pos + 3].toInt() and 0xFF
            val total = GaiaFrame.HEADER_SIZE + payloadLength + (flags and 1)
            if (length - pos < total) break

            frames += GaiaFrame(
                vendor = ((buffer[pos + 4].toInt() and 0xFF) shl 8) or (buffer[pos + 5].toInt() and 0xFF),
                command = ((buffer[pos + 6].toInt() and 0xFF) shl 8) or (buffer[pos + 7].toInt() and 0xFF),
                payload = buffer.copyOfRange(pos + GaiaFrame.HEADER_SIZE, pos + GaiaFrame.HEADER_SIZE + payloadLength),
                version = version,
                flags = flags,
            )
            pos += total
        }
        if (pos > 0) {
            buffer.copyInto(buffer, 0, pos, length)
            length -= pos
        }
        return frames
    }
}
