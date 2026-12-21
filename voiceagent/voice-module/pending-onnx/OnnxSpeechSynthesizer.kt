package com.voice

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack

/**
 * The Coqui Telugu voice, behind the same seam as the phone's engine.
 *
 * It synthesises the whole utterance before playing any of it - a VITS model
 * cannot stream - so time to first audio equals synthesis time. That is the
 * price of a voice that is ours, and the benchmark measures it rather than
 * hiding it.
 *
 * The vocabulary is Telugu script only: characters it cannot say are reported
 * in [lastDropped] so the app can tell the person instead of going quiet.
 */
class OnnxSpeechSynthesizer(
    private val tts: OnnxVitsTts,
    private val language: String = "te",
) : SpeechSynthesizer {

    override val id: String = "onnx-coqui"

    @Volatile
    var lastDropped: List<Char> = emptyList()
        private set

    @Volatile
    var lastSynthMs: Long = 0L
        private set

    private var track: AudioTrack? = null
    private var ready = false

    override fun prepare(onReady: (Boolean) -> Unit) {
        ready = runCatching { tts.inputNames.isNotEmpty() }.getOrElse { false }
        onReady(ready)
    }

    override fun availableLanguages(): List<String> = if (ready) listOf(language) else emptyList()

    override fun speak(text: String, language: String): Boolean {
        if (!ready) return false
        val speech = runCatching { tts.speak(text) }.getOrNull() ?: return false
        lastDropped = speech.droppedCharacters
        lastSynthMs = speech.synthMs
        return play(speech)
    }

    private fun play(speech: OnnxVitsTts.Speech): Boolean {
        val pcm = OnnxVitsTts.toPcm16(speech.samples)
        val bytes = pcm.size * 2
        val bufferSize = maxOf(bytes, AudioTrack.getMinBufferSize(
            speech.sampleRate,
            AudioFormat.CHANNEL_OUT_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        ))
        stop()
        val created = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ASSISTANT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(speech.sampleRate)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
            )
            .setBufferSizeInBytes(bufferSize)
            .setTransferMode(AudioTrack.MODE_STATIC)
            .build()
        track = created
        created.write(pcm, 0, pcm.size)
        created.play()
        return true
    }

    override fun stop() {
        track?.let {
            runCatching { it.stop() }
            it.release()
        }
        track = null
    }

    override fun release() {
        stop()
        tts.close()
        ready = false
    }
}
