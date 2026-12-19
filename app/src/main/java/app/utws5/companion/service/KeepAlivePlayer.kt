package app.utws5.companion.service

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import kotlin.concurrent.thread
import kotlin.random.Random

/**
 * Hält die Audiokette des UTWS5 wach: Bei pausierter Wiedergabe suspendiert A2DP, die Firmware
 * geht in den Sparmodus und das Durchhören wird dumpf und leise. Ein unhörbar leises Rauschen
 * (±2 LSB bei 16 Bit, etwa −84 dBFS) verhindert das. Echte Stille reicht nicht, die wird erkannt.
 */
class KeepAlivePlayer {
    @Volatile
    private var running = false
    private var worker: Thread? = null

    fun setEnabled(enabled: Boolean) {
        if (enabled == running) return
        running = enabled
        if (!enabled) {
            worker = null
            return
        }
        worker = thread(name = "keep-alive", isDaemon = true) {
            val sampleRate = 44100
            val bufferSize = AudioTrack.getMinBufferSize(sampleRate, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT)
            val track = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build(),
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setSampleRate(sampleRate)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                        .build(),
                )
                .setBufferSizeInBytes(bufferSize)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build()
            val noise = ShortArray(bufferSize / 2)
            try {
                track.play()
                while (running) {
                    for (i in noise.indices) noise[i] = Random.nextInt(-2, 3).toShort()
                    if (track.write(noise, 0, noise.size) < 0) break
                }
            } finally {
                try {
                    track.stop()
                } catch (_: IllegalStateException) {
                    // Track wurde nie gestartet.
                }
                track.release()
            }
        }
    }
}
