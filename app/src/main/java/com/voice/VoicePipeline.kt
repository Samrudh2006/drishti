package com.voice

import android.content.Context
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Microphone -> voice activity detection -> recogniser -> callback.
 *
 * The model is loaded once in [prepare] and stays warm; a recognition therefore
 * costs only the decode. Every utterance carries measured stage timings so a
 * slow link can be identified instead of guessed at.
 */
class VoicePipeline(
    private val context: Context,
    private val config: VoiceConfig,
) {
    data class Timings(
        /** Speech end (voice activity detector closed the segment) to transcript. */
        val speechEndToTranscriptMs: Long,
        val decodeMs: Long,
        val audioMs: Long,
    )

    data class Utterance(
        val text: String,
        val language: String,
        val engineId: String,
        val timings: Timings,
    )

    interface Listener {
        fun onSpeechStart()
        fun onUtterance(utterance: Utterance)
        fun onError(code: String)
    }

    private val store = ModelStore(context)
    private val engines = HashMap<String, AsrEngine>()
    private val audio = AudioSource(config.sampleRate, 320)
    private val running = AtomicBoolean(false)
    private var gate: VadGate? = null
    private var worker: Thread? = null
    private var language: String = config.routing.keys.firstOrNull() ?: "en"

    fun install(): InstallReport = store.ensure(config)

    /** True when the language can run right now without a download. */
    fun isReady(language: String): Boolean {
        val spec = config.engineFor(language) ?: return false
        return store.isInstalled(spec)
    }

    /** Bytes the language would cost to fetch, for the consent screen. */
    fun downloadBytes(language: String): Long =
        config.engineFor(language)?.takeIf { !it.bundled }?.downloadBytes ?: 0L

    /** Fetch a language's model after the person agreed. Blocks; call off the main thread. */
    fun download(language: String, onProgress: (ModelDownload.Progress) -> Unit = {}): Long {
        val spec = config.engineFor(language)
            ?: throw IllegalStateException("no engine configured for language '$language'")
        if (spec.bundled) return 0L
        return store.installEngine(spec, onProgress)
    }

    fun store(): ModelStore = store

    /** Load the engine for a language and keep it warm. Returns measured load cost. */
    fun prepare(language: String): LoadStats {
        this.language = language
        val spec = config.engineFor(language)
            ?: throw IllegalStateException("no engine configured for language '$language'")
        if (!store.isInstalled(spec)) throw ModelMissing(language, spec.id, spec.downloadBytes)
        val engine = engines.getOrPut(spec.id) { EngineFactory.createAsr(spec, store) }
        return engine.load()
    }

    fun setLanguage(language: String) {
        this.language = language
    }

    fun start(listener: Listener) {
        if (running.get()) return
        val spec = config.engineFor(language) ?: run {
            listener.onError("no_engine_for_language")
            return
        }
        if (!store.isInstalled(spec)) {
            listener.onError("model_missing:" + language)
            return
        }
        if (!engines.containsKey(spec.id)) prepare(language)
        if (gate == null) {
            gate = VadGate(
                config.vad,
                store.vadPath(config.vad.model),
                config.sampleRate,
                store.vadAssetManager(),
            )
        }
        running.set(true)
        worker = Thread({ loop(listener) }, "voice-pipeline").also { it.start() }
    }

    private fun loop(listener: Listener) {
        val vad = gate
        if (vad == null) {
            listener.onError("vad_missing")
            return
        }
        if (!audio.start()) {
            listener.onError("mic_unavailable")
            running.set(false)
            return
        }
        var speaking = false
        try {
            while (running.get()) {
                val frame = audio.readFrame()
                if (frame == null) {
                    if (running.get()) listener.onError("mic_stopped")
                    break
                }
                vad.accept(frame)
                if (!speaking && vad.isSpeech()) {
                    speaking = true
                    listener.onSpeechStart()
                }
                for (segment in vad.take()) {
                    val closedAt = System.nanoTime()
                    speaking = false
                    val engine = engines[config.engineFor(language)?.id ?: ""]
                    if (engine == null) {
                        listener.onError("engine_not_loaded")
                        continue
                    }
                    val result = engine.transcribe(segment, config.sampleRate, language)
                    val finishedAt = System.nanoTime()
                    listener.onUtterance(
                        Utterance(
                            text = result.text,
                            language = language,
                            engineId = result.engineId,
                            timings = Timings(
                                speechEndToTranscriptMs = (finishedAt - closedAt) / 1_000_000L,
                                decodeMs = result.decodeMs,
                                audioMs = result.audioMs,
                            ),
                        )
                    )
                }
            }
        } finally {
            audio.stop()
        }
    }

    fun stop() {
        running.set(false)
        audio.stop()
        worker?.join(1000)
        worker = null
    }

    fun release() {
        stop()
        gate?.release()
        gate = null
        for (e in engines.values) e.release()
        engines.clear()
    }
}
