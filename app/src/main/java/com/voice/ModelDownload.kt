package com.voice

import java.io.File
import java.io.RandomAccessFile
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * Resumable, verified model download.
 *
 * Three properties matter here and each one is deliberate:
 * - resumable: a dropped connection continues from the bytes already on disk
 *   instead of starting a 137 MB fetch again;
 * - verified: the sha256 is checked before the file is moved into place, so a
 *   truncated or substituted file can never be loaded;
 * - explicit: nothing is fetched until the caller asks, and the caller is the
 *   person choosing a language, not a background job.
 */
class ModelDownload(
    private val connectTimeoutMs: Int = 15000,
    private val readTimeoutMs: Int = 30000,
) {
    data class Progress(val file: String, val bytesDone: Long, val bytesTotal: Long)

    sealed class Result {
        data class Ok(val file: File, val bytes: Long) : Result()
        data class Failed(val file: String, val reason: String) : Result()
    }

    /**
     * Downloads [url] into [target], resuming a previous attempt when [target]
     * already exists. [expectedSha256] is mandatory: an unverified model is a
     * model that can fail in ways nobody can debug later.
     */
    fun fetch(
        url: String,
        target: File,
        expectedSha256: String,
        onProgress: (Progress) -> Unit = {},
    ): Result {
        if (expectedSha256.isBlank()) return Result.Failed(target.name, "no sha256 to verify against")
        target.parentFile?.mkdirs()
        val part = File(target.parentFile, target.name + ".part")

        var attempt = 0
        var lastReason = "unknown"
        while (attempt < 3) {
            attempt++
            val have = if (part.exists()) part.length() else 0L
            val connection = try {
                open(url, have)
            } catch (e: Exception) {
                lastReason = e.javaClass.simpleName + ": " + (e.message ?: "")
                continue
            }
            try {
                val code = connection.responseCode
                val append = have > 0L && code == HttpURLConnection.HTTP_PARTIAL
                if (code != HttpURLConnection.HTTP_OK && code != HttpURLConnection.HTTP_PARTIAL) {
                    lastReason = "http $code"
                    if (code == 416) part.delete()
                    continue
                }
                val total = have + (connection.contentLengthLong.coerceAtLeast(0L))
                connection.inputStream.use { input ->
                    RandomAccessFile(part, "rw").use { out ->
                        if (!append) out.setLength(0L)
                        out.seek(if (append) have else 0L)
                        val buffer = ByteArray(64 * 1024)
                        var done = if (append) have else 0L
                        while (true) {
                            val n = input.read(buffer)
                            if (n <= 0) break
                            out.write(buffer, 0, n)
                            done += n
                            onProgress(Progress(target.name, done, total))
                        }
                    }
                }
                val actual = sha256(part)
                if (!actual.equals(expectedSha256, ignoreCase = true)) {
                    part.delete()
                    return Result.Failed(target.name, "sha256 mismatch: got $actual")
                }
                if (target.exists()) target.delete()
                if (!part.renameTo(target)) return Result.Failed(target.name, "could not move into place")
                return Result.Ok(target, target.length())
            } catch (e: Exception) {
                lastReason = e.javaClass.simpleName + ": " + (e.message ?: "")
            } finally {
                connection.disconnect()
            }
        }
        return Result.Failed(target.name, lastReason)
    }

    /**
     * Opens [url], following redirects by hand so the Range header survives
     * them. Model hosts commonly answer with a 302 to a CDN, and a resumed
     * download that loses its Range header would append a whole file to a
     * partial one.
     */
    private fun open(url: String, rangeStart: Long): HttpURLConnection {
        var current = url
        var hops = 0
        while (hops++ < 6) {
            val connection = (URL(current).openConnection() as HttpURLConnection).apply {
                connectTimeout = connectTimeoutMs
                readTimeout = readTimeoutMs
                instanceFollowRedirects = false
                if (rangeStart > 0L) setRequestProperty("Range", "bytes=$rangeStart-")
            }
            val code = connection.responseCode
            if (code == HttpURLConnection.HTTP_MOVED_PERM ||
                code == HttpURLConnection.HTTP_MOVED_TEMP ||
                code == HttpURLConnection.HTTP_SEE_OTHER ||
                code == 307 || code == 308
            ) {
                val location = connection.getHeaderField("Location")
                connection.disconnect()
                if (location.isNullOrBlank()) throw IllegalStateException("redirect without Location")
                current = URL(URL(current), location).toString()
                continue
            }
            return connection
        }
        throw IllegalStateException("too many redirects")
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(1 shl 20)
            while (true) {
                val n = input.read(buffer)
                if (n <= 0) break
                digest.update(buffer, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }
}
