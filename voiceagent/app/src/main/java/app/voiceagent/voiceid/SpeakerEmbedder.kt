package app.voiceagent.voiceid

/** Where an embedding comes from. Implemented by the sherpa-onnx extractor, faked in tests. */
interface SpeakerEmbedder {
    fun embed(samples: FloatArray, sampleRate: Int): Embedding?
    fun release()
}
