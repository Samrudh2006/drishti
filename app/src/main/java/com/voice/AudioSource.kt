package com.voice

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder

/**
 * 16 kHz mono microphone capture in fixed frames. The caller owns the
 * RECORD_AUDIO permission; this class does not ask for it.
 */
class AudioSource(
    private val sampleRate: Int = 16000,
    private val frameSamples: Int = 320,
) {
    private var record: AudioRecord? = null
    private val frame = ShortArray(frameSamples)

    @SuppressLint("MissingPermission")
    fun start(): Boolean {
        val min = AudioRecord.getMinBufferSize(
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        if (min <= 0) return false
        val size = maxOf(min, frameSamples * 2 * 8)
        val r = AudioRecord(
            MediaRecorder.AudioSource.VOICE_RECOGNITION,
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
            size,
        )
        if (r.state != AudioRecord.STATE_INITIALIZED) {
            r.release()
            return false
        }
        record = r
        r.startRecording()
        return true
    }

    /** Blocking read of one frame, or null when capture stopped. */
    fun readFrame(): FloatArray? {
        val r = record ?: return null
        var offset = 0
        while (offset < frameSamples) {
            val n = r.read(frame, offset, frameSamples - offset)
            if (n <= 0) return null
            offset += n
        }
        val out = FloatArray(frameSamples)
        for (i in 0 until frameSamples) out[i] = frame[i] / 32768f
        return out
    }

    fun stop() {
        val r = record
        record = null
        if (r != null) {
            try {
                r.stop()
            } catch (_: IllegalStateException) {
            }
            r.release()
        }
    }
}
