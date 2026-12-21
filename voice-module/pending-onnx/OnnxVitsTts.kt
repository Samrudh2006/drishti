package com.voice

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import java.nio.FloatBuffer
import java.nio.LongBuffer

/**
 * A Telugu voice that is ours, running on ONNX Runtime directly.
 *
 * sherpa-onnx cannot drive this model: it has no frontend for a Coqui VITS and
 * its token reader rejects multi-character symbols, so the tokenisation is done
 * here and the ids are handed to the graph as-is. That is the whole reason this
 * class exists next to the sherpa-based recogniser.
 *
 * The model takes one input, `tokens` (int64, [1, n]) and returns `waveform`
 * (float32, [1, 1, samples]) at 22,050 Hz.
 */
class OnnxVitsTts(
    private val modelPath: String,
    private val tokenizer: CoquiTeluguTokenizer,
    private val sampleRate: Int = 22050,
    private val numThreads: Int = 2,
) : AutoCloseable {

    data class Speech(val samples: FloatArray, val sampleRate: Int, val synthMs: Long, val droppedCharacters: List<Char>) {
        val durationMs: Long get() = samples.size.toLong() * 1000L / sampleRate
        val realTimeFactor: Double get() = if (durationMs == 0L) 0.0 else synthMs.toDouble() / durationMs.toDouble()
    }

    private val env: OrtEnvironment = OrtEnvironment.getEnvironment()
    private val session: OrtSession

    init {
        val options = OrtSession.SessionOptions().apply {
            setIntraOpNumThreads(numThreads)
            setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT)
        }
        session = env.createSession(modelPath, options)
    }

    val inputNames: List<String> get() = session.inputNames.toList()

    fun speak(text: String): Speech {
        val encoded = tokenizer.encode(text)
        val ids = LongArray(encoded.ids.size) { encoded.ids[it].toLong() }
        val shape = longArrayOf(1, ids.size.toLong())
        val started = System.nanoTime()
        val output = OnnxTensor.createTensor(env, LongBuffer.wrap(ids), shape).use { tensor ->
            session.run(mapOf(inputName() to tensor)).use { result ->
                val value = result.get(0) as OnnxTensor
                val buffer = value.floatBuffer
                val samples = FloatArray(buffer.remaining())
                buffer.get(samples)
                samples
            }
        }
        val synthMs = (System.nanoTime() - started) / 1_000_000L
        return Speech(output, sampleRate, synthMs, encoded.dropped)
    }

    private fun inputName(): String = session.inputNames.firstOrNull() ?: "tokens"

    override fun close() {
        session.close()
    }

    companion object {
        /** 16-bit PCM little-endian mono, the shape a WAV header wants. */
        fun toPcm16(samples: FloatArray): ShortArray =
            ShortArray(samples.size) { i -> (samples[i].coerceIn(-1f, 1f) * 32767f).toInt().toShort() }
    }
}
