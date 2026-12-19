package app.utws5.companion.gaia

import android.annotation.SuppressLint
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothSocket
import android.content.Context
import java.io.IOException

/**
 * GAIA über Bluetooth Classic / SPP. Android findet den RFCOMM-Kanal per SDP über die SPP-UUID.
 * Der Kanal ist Single-Client: solange eine andere App verbunden ist (auch auf einem anderen Gerät), schlägt der Aufbau fehl.
 */
@SuppressLint("MissingPermission") // BLUETOOTH_CONNECT wird vor jedem Verbindungsversuch geprüft
class RfcommTransport(context: Context, private val address: String) : GaiaTransport {
    private val adapter = context.getSystemService(BluetoothManager::class.java)?.adapter

    @Volatile
    private var socket: BluetoothSocket? = null

    @Volatile
    private var closed = false

    override fun open() {
        val adapter = adapter ?: throw LinkException(LinkError.NO_ADAPTER)
        try {
            if (!adapter.isEnabled) throw LinkException(LinkError.BLUETOOTH_OFF)
            val device = adapter.getRemoteDevice(address)
            try {
                connect(device.createRfcommSocketToServiceRecord(Utws5.SPP_UUID))
            } catch (e: IOException) {
                if (closed) throw e
                connect(device.createInsecureRfcommSocketToServiceRecord(Utws5.SPP_UUID))
            }
        } catch (e: SecurityException) {
            throw LinkException(LinkError.NO_PERMISSION, e)
        } catch (e: LinkException) {
            throw e
        } catch (e: IOException) {
            throw LinkException(LinkError.CONNECT_FAILED, e)
        } catch (e: IllegalArgumentException) {
            throw LinkException(LinkError.NO_DEVICE, e)
        }
    }

    /** Der Socket wird vor `connect()` abgelegt, damit [close] einen laufenden Aufbau abbrechen kann. */
    private fun connect(candidate: BluetoothSocket) {
        socket = candidate
        try {
            if (closed) throw IOException("abgebrochen")
            candidate.connect()
        } catch (e: IOException) {
            closeQuietly(candidate)
            throw e
        }
    }

    override fun read(buffer: ByteArray): Int = (socket ?: throw IOException("geschlossen")).inputStream.read(buffer)

    override fun write(bytes: ByteArray) {
        val out = (socket ?: throw IOException("geschlossen")).outputStream
        out.write(bytes)
        out.flush()
    }

    override fun close() {
        closed = true
        socket?.let(::closeQuietly)
    }

    private fun closeQuietly(target: BluetoothSocket) {
        try {
            target.close()
        } catch (_: IOException) {
        }
    }
}
