package com.voice

import android.content.Context

/** The phone's own engine, behind the [SpeechSynthesizer] seam. */
class SystemSpeechSynthesizer(
    context: Context,
    spec: TtsSpec,
) : SpeechSynthesizer {

    override val id: String = "system"
    private val engine = TtsEngine(context, spec)

    override fun prepare(onReady: (Boolean) -> Unit) = engine.init(onReady)

    override fun availableLanguages(): List<String> = engine.availableLanguages()

    override fun speak(text: String, language: String): Boolean = engine.speak(text, language) != null

    override fun stop() = engine.stop()

    override fun release() = engine.release()
}
