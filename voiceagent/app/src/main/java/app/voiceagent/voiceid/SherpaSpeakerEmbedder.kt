package app.voiceagent.voiceid

import com.k2fsa.sherpa.onnx.SpeakerEmbeddingExtractor
import com.k2fsa.sherpa.onnx.SpeakerEmbeddingExtractorConfig
import java.io.File

/**
 * The speaker model through sherpa-onnx. The model file is fetched and hash-checked before this is
 * constructed; the native library comes from jniLibs. Neither is bundled in the APK.
 */
class SherpaSpeakerEmbedder(modelPath: String, threads: Int = 2) : SpeakerEmbedder {

    private val extractor: SpeakerEmbeddingExtractor? = try {
        if (File(modelPath).isFile) {
            SpeakerEmbeddingExtractor(config = SpeakerEmbeddingExtractorConfig(model = modelPath, numThreads = threads))
        } else {
            null
        }
    } catch (t: Throwable) {
        null
    }

    override fun embed(samples: FloatArray, sampleRate: Int): Embedding? {
        val ex = extractor ?: return null
        return try {
            val stream = ex.createStream()
            stream.acceptWaveform(samples, sampleRate)
            stream.inputFinished()
            if (!ex.isReady(stream)) return null
            Embedding(ex.compute(stream))
        } catch (t: Throwable) {
            null
        }
    }

    override fun release() {
        extractor?.release()
    }
}
