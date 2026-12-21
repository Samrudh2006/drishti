package app.voiceagent.voiceid

import com.voice.AudioSource

/** Records a fixed-length clip from the microphone for enrolment or a check. */
object MicrophoneClips {

    fun record(seconds: Int = 3, sampleRate: Int = 16_000): FloatArray? {
        val frame = 320
        val source = AudioSource(sampleRate, frame)
        if (!source.start()) return null
        val needed = sampleRate * seconds / frame
        val out = FloatArray(needed * frame)
        var read = 0
        try {
            while (read < needed) {
                val samples = source.readFrame() ?: break
                System.arraycopy(samples, 0, out, read * frame, minOf(frame, samples.size))
                read++
            }
        } finally {
            source.stop()
        }
        if (read == 0) return null
        return out.copyOf(read * frame)
    }
}
