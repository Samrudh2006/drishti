package com.voice

import android.content.Context
import android.content.res.AssetManager
import java.io.File

data class InstallReport(
    val copiedFiles: Int,
    val copiedBytes: Long,
    val copyMs: Long,
    val totalBytes: Long,
    val reused: Boolean,
)

/** Raised when a language's model is not on the phone yet. The app asks the person, showing [bytes]. */
class ModelMissing(
    val language: String,
    val engineId: String,
    val bytes: Long,
) : IllegalStateException("model for '$language' is not installed")

/**
 * Where each engine's files live.
 *
 * A **bundled** engine is read straight out of the APK through the asset
 * manager: the phone stores those bytes once, and they work with no network
 * ever. Telugu and English are bundled.
 *
 * A **downloaded** engine lives in `filesDir/voice`, and only after the person
 * chose that language, saw the size and agreed. Hindi is downloaded.
 */
class ModelStore(
    private val context: Context,
    private val rootName: String = "voice",
) {
    private val root: File get() = File(context.filesDir, rootName)

    fun rootDir(): File = root

    /** Path to hand sherpa-onnx for one file of one engine. */
    fun pathFor(spec: EngineSpec, relative: String): String =
        if (spec.bundled) "$rootName/$relative" else File(root, relative).absolutePath

    /** Assets only for bundled engines; null tells sherpa-onnx to read the file system. */
    fun assetManagerFor(spec: EngineSpec): AssetManager? = if (spec.bundled) context.assets else null

    fun vadAssetManager(): AssetManager = context.assets

    fun vadPath(relative: String): String = "$rootName/$relative"

    fun isInstalled(spec: EngineSpec): Boolean {
        if (spec.bundled) return true
        return spec.files.values.all { rel ->
            val f = File(root, rel)
            f.exists() && f.length() > 0L
        }
    }

    /** Bytes the engine occupies on the phone; assets are counted at their asset size. */
    fun sizeOf(spec: EngineSpec, relative: String): Long =
        if (spec.bundled) {
            runCatching { context.assets.openFd("$rootName/$relative").use { it.length } }.getOrElse { -1L }
        } else {
            File(root, relative).length()
        }

    fun installedBytes(config: VoiceConfig): Long {
        var total = 0L
        for (e in config.engines) {
            if (!isInstalled(e)) continue
            for (rel in e.files.values) total += sizeOf(e, rel).coerceAtLeast(0L)
        }
        total += runCatching { context.assets.openFd("$rootName/${config.vad.model}").use { it.length } }.getOrElse { 0L }
        return total
    }

    /** Bundled engines need nothing; downloaded ones are fetched on consent via [installEngine]. */
    fun ensure(config: VoiceConfig): InstallReport {
        var bytes = 0L
        for (e in config.engines) {
            if (!isInstalled(e)) continue
            for (rel in e.files.values) bytes += sizeOf(e, rel).coerceAtLeast(0L)
        }
        return InstallReport(0, 0L, 0L, bytes, true)
    }

    /**
     * Fetches one downloaded engine, resumably and verified. Returns the bytes
     * written, or throws with the reason so the app can name what failed.
     */
    fun installEngine(
        spec: EngineSpec,
        onProgress: (ModelDownload.Progress) -> Unit = {},
    ): Long {
        require(!spec.bundled) { "engine ${spec.id} is bundled; there is nothing to download" }
        var written = 0L
        val downloader = ModelDownload()
        for ((role, rel) in spec.files) {
            val sha = spec.sha256[role]
                ?: throw IllegalStateException("engine ${spec.id} has no sha256 for '$role'")
            val url = spec.downloadBaseUrl.trimEnd('/') + "/" + rel.substringAfterLast('/')
            val target = File(root, rel)
            when (val result = downloader.fetch(url, target, sha, onProgress)) {
                is ModelDownload.Result.Ok -> written += result.bytes
                is ModelDownload.Result.Failed ->
                    throw IllegalStateException("engine ${spec.id}: ${result.file} failed: ${result.reason}")
            }
        }
        return written
    }

    /** Removes a downloaded engine, for when someone changes their mind about the space. */
    fun remove(spec: EngineSpec) {
        if (spec.bundled) return
        for (rel in spec.files.values) File(root, rel).delete()
    }
}
