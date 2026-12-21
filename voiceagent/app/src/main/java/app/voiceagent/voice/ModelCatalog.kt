package app.voiceagent.voice

import com.voice.ModelDownload
import java.io.File

/**
 * Every file the app downloads, with the size and hash measured from the file itself rather than
 * copied from a page. Nothing is re-hosted: each URL is the upstream project's own, and the hash is
 * what makes that safe.
 */
data class ModelFile(
    val id: String,
    val url: String,
    val sha256: String,
    val bytes: Long,
    val relativePath: String,
)

object ModelCatalog {

    val SPEAKER = ModelFile(
        id = "speaker-wespeaker-resnet34-lm",
        url = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
        sha256 = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b",
        bytes = 26_530_589,
        relativePath = "speakers/wespeaker.onnx",
    )

    val TELUGU_MODEL = ModelFile(
        id = "asr-indicconformer-te",
        url = "https://huggingface.co/csndhanasekar/sherpa-onnx-indicconformer-te-int8/resolve/main/model.int8.onnx",
        sha256 = "076cce7dfc7103d35776323c29cb13422be914d58018f625c08cbb0471683359",
        bytes = 137_563_720,
        relativePath = "asr/indicconformer-te/model.int8.onnx",
    )

    val TELUGU_TOKENS = ModelFile(
        id = "asr-indicconformer-te-tokens",
        url = "https://huggingface.co/csndhanasekar/sherpa-onnx-indicconformer-te-int8/resolve/main/tokens.txt",
        sha256 = "02488cdcc1e893b392b1ba24f47508e7b7c64b117be249a0d09c5d8b65ecdfcb",
        bytes = 2_963,
        relativePath = "asr/indicconformer-te/tokens.txt",
    )

    val all: List<ModelFile> = listOf(SPEAKER, TELUGU_MODEL, TELUGU_TOKENS)

    fun fileFor(root: File, spec: ModelFile): File = File(root, spec.relativePath)
}

/**
 * Fetches one catalog entry. A hash mismatch fails loudly with both hashes rather than leaving a
 * file that looks downloaded and is not the file that was measured.
 */
class ModelFetcher(private val root: File) {

    fun isPresent(spec: ModelFile): Boolean = ModelCatalog.fileFor(root, spec).isFile

    fun fetch(spec: ModelFile, onProgress: (Long, Long) -> Unit = { _, _ -> }): String {
        val target = ModelCatalog.fileFor(root, spec)
        val result = ModelDownload().fetch(spec.url, target, spec.sha256) { progress ->
            onProgress(progress.bytesDone, progress.bytesTotal)
        }
        return when (result) {
            is ModelDownload.Result.Ok -> "downloaded ${target.name}: ${result.bytes} bytes"
            is ModelDownload.Result.Failed -> "failed ${spec.id}: ${result.reason} (expected sha256 ${spec.sha256})"
        }
    }
}
