package com.voice

import android.content.Context
import android.os.Build
import com.k2fsa.sherpa.onnx.WaveReader
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Measures the voice chain on the device it runs on and returns one JSON line.
 *
 * Every number in it is produced here: install cost, model bytes, load time,
 * decode time, real time factor, character error rate against the bundled
 * reference transcripts, resident memory, and text to speech first-audio time.
 * Nothing is estimated.
 */
class VoiceBenchmark(
    private val context: Context,
    private val config: VoiceConfig,
) {

    fun run(ttsTimeoutMs: Long = 8000L): JSONObject {
        val root = JSONObject()
        root.put("abi", Build.SUPPORTED_ABIS.joinToString(","))
        root.put("model", Build.MODEL)
        root.put("sdk", Build.VERSION.SDK_INT)
        root.put("cpuThreads", Runtime.getRuntime().availableProcessors())
        root.put("rssKbAtStart", rssKb())

        val store = ModelStore(context)
        val install = store.ensure(config)
        root.put(
            "install",
            JSONObject()
                .put("copiedFiles", install.copiedFiles)
                .put("copiedBytes", install.copiedBytes)
                .put("copyMs", install.copyMs)
                .put("totalBytes", install.totalBytes)
                .put("reused", install.reused)
        )
        root.put("rssKbAfterInstall", rssKb())

        val clips = loadClips()
        val asr = JSONArray()
        for (spec in config.engines) {
            if (!store.isInstalled(spec)) {
                asr.put(JSONObject().put("engine", spec.id).put("installed", false).put("downloadBytes", spec.downloadBytes))
                continue
            }
            val engine = EngineFactory.createAsr(spec, store)
            val load = engine.load()
            val perClip = JSONArray()
            var cerSum = 0.0
            var cerCount = 0
            var audioTotal = 0L
            var decodeTotal = 0L
            for (clip in clips) {
                if (config.engineFor(clip.language)?.id != spec.id) continue
                val wave = WaveReader.readWave(context.assets, clip.asset)
                val result = engine.transcribe(wave.samples, wave.sampleRate, clip.language)
                val cer = Cer.score(clip.text, result.text)
                audioTotal += result.audioMs
                decodeTotal += result.decodeMs
                if (cer != null) {
                    cerSum += cer
                    cerCount++
                }
                perClip.put(
                    JSONObject()
                        .put("asset", clip.asset)
                        .put("language", clip.language)
                        .put("audioMs", result.audioMs)
                        .put("decodeMs", result.decodeMs)
                        .put("cer", cer ?: JSONObject.NULL)
                        .put("text", result.text)
                        .put("reference", clip.text)
                )
            }
            asr.put(
                JSONObject()
                    .put("engine", spec.id)
                    .put("family", spec.family)
                    .put("loadMs", load.loadMs)
                    .put("modelBytes", load.modelBytes)
                    .put("cerMean", if (cerCount == 0) JSONObject.NULL else cerSum / cerCount)
                    .put(
                        "rtf",
                        if (audioTotal == 0L) JSONObject.NULL
                        else decodeTotal.toDouble() / audioTotal.toDouble()
                    )
                    .put("clips", perClip)
            )
            root.put("rssKbAfterEngine_" + spec.id, rssKb())
            engine.release()
        }
        root.put("asr", asr)

        root.put("tts", measureTts(ttsTimeoutMs))
        root.put("rssKbAtEnd", rssKb())
        return root
    }

    private data class Clip(val asset: String, val language: String, val text: String)

    private fun loadClips(): List<Clip> {
        val text = context.assets.open("voice/selftest.json").bufferedReader().use { it.readText() }
        val arr = JSONObject(text).getJSONArray("clips")
        val out = ArrayList<Clip>()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            out.add(Clip(o.getString("asset"), o.getString("language"), o.getString("text")))
        }
        return out
    }

    private fun measureTts(timeoutMs: Long): JSONArray {
        val out = JSONArray()
        val tts = TtsEngine(context, config.tts)
        val ready = java.util.concurrent.CountDownLatch(1)
        var initialised = false
        tts.init {
            initialised = it
            ready.countDown()
        }
        ready.await(timeoutMs, java.util.concurrent.TimeUnit.MILLISECONDS)
        val available = if (initialised) tts.availableLanguages() else emptyList()
        val phrases = JSONObject(
            context.assets.open("voice/selftest.json").bufferedReader().use { it.readText() }
        ).optJSONArray("tts")
        if (phrases != null) {
            for (i in 0 until phrases.length()) {
                val o = phrases.getJSONObject(i)
                val language = o.getString("language")
                val entry = JSONObject()
                    .put("language", language)
                    .put("available", available.contains(language))
                if (available.contains(language)) {
                    val id = tts.speak(o.getString("text"), language)
                    val timing = if (id != null) tts.await(id, timeoutMs) else null
                    entry.put("requestToStartMs", timing?.requestToStartMs ?: JSONObject.NULL)
                    entry.put("requestToDoneMs", timing?.requestToDoneMs ?: JSONObject.NULL)
                    entry.put("completed", timing?.completed ?: false)
                    // Keep the audio so a person can judge the voice by ear.
                    val sample = File(context.filesDir, "voice-samples/tts-" + language + ".wav")
                    val saved = tts.synthesizeToFile(o.getString("text"), language, sample)
                    entry.put("sampleFile", if (saved) sample.absolutePath else JSONObject.NULL)
                    entry.put("sampleBytes", if (saved) sample.length() else 0)
                }
                out.put(entry)
            }
        }
        tts.release()
        return out
    }

    /** Resident set size of this process in kB, read from the kernel. */
    private fun rssKb(): Long = try {
        val fields = File("/proc/self/statm").readText().trim().split(" ")
        fields[1].toLong() * 4L
    } catch (_: Exception) {
        -1L
    }
}
