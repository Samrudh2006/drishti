package com.voice

import com.sun.net.httpserver.HttpServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.net.InetSocketAddress
import java.security.MessageDigest

/**
 * Tests for the downloaded-model path. A model that arrives truncated or
 * substituted has to fail here, not on a phone at load time.
 */
class DownloadTest {

    private lateinit var server: HttpServer
    private val payload = ByteArray(200_000) { (it % 251).toByte() }
    private lateinit var dir: File

    @Before
    fun setUp() {
        dir = File(System.getProperty("java.io.tmpdir"), "voice-download-test-" + System.nanoTime())
        dir.mkdirs()
        server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/model.onnx") { exchange ->
            val range = exchange.requestHeaders.getFirst("Range")
            val start = range?.removePrefix("bytes=")?.substringBefore("-")?.toIntOrNull() ?: 0
            val body = payload.copyOfRange(start, payload.size)
            exchange.responseHeaders.add("Content-Type", "application/octet-stream")
            exchange.sendResponseHeaders(if (start > 0) 206 else 200, body.size.toLong())
            exchange.responseBody.use { it.write(body) }
        }
        server.createContext("/redirect.onnx") { exchange ->
            exchange.responseHeaders.add("Location", "/model.onnx")
            exchange.sendResponseHeaders(302, -1)
            exchange.close()
        }
        server.createContext("/missing.onnx") { exchange ->
            exchange.sendResponseHeaders(404, -1)
            exchange.close()
        }
        server.start()
    }

    @After
    fun tearDown() {
        server.stop(0)
        dir.deleteRecursively()
    }

    private fun url(path: String): String = "http://127.0.0.1:${server.address.port}$path"

    private fun sha(bytes: ByteArray): String {
        val d = MessageDigest.getInstance("SHA-256").digest(bytes)
        return d.joinToString("") { "%02x".format(it) }
    }

    @Test
    fun downloadsAndVerifies() {
        val target = File(dir, "model.onnx")
        val result = ModelDownload().fetch(url("/model.onnx"), target, sha(payload))
        assertTrue(result is ModelDownload.Result.Ok)
        assertTrue(target.exists())
        assertEquals(payload.size.toLong(), target.length())
        assertTrue(payload.contentEquals(target.readBytes()))
        assertFalse(File(dir, "model.onnx.part").exists())
    }

    /** A dropped connection must continue from what is already on disk. */
    @Test
    fun resumesFromPartFile() {
        val target = File(dir, "model.onnx")
        val part = File(dir, "model.onnx.part")
        part.writeBytes(payload.copyOfRange(0, 50_000))

        var lastDone = 0L
        val result = ModelDownload().fetch(url("/model.onnx"), target, sha(payload)) { p ->
            lastDone = p.bytesDone
        }
        assertTrue("resume failed: $result", result is ModelDownload.Result.Ok)
        assertTrue("payload mismatch after resume", payload.contentEquals(target.readBytes()))
        assertEquals(payload.size.toLong(), lastDone)
    }

    @Test
    fun rejectsWrongShaAndLeavesNothingBehind() {
        val target = File(dir, "model.onnx")
        val wrong = "0".repeat(64)
        val result = ModelDownload().fetch(url("/model.onnx"), target, wrong)
        assertTrue(result is ModelDownload.Result.Failed)
        assertTrue((result as ModelDownload.Result.Failed).reason.contains("sha256"))
        assertFalse("a rejected file must not be left where it can be loaded", target.exists())
    }

    /** Model hosts redirect to a CDN; the Range header has to survive that. */
    @Test
    fun resumesThroughARedirect() {
        val target = File(dir, "model.onnx")
        File(dir, "model.onnx.part").writeBytes(payload.copyOfRange(0, 120_000))
        val result = ModelDownload().fetch(url("/redirect.onnx"), target, sha(payload))
        assertTrue("redirect resume failed: $result", result is ModelDownload.Result.Ok)
        assertTrue(payload.contentEquals(target.readBytes()))
    }

    @Test
    fun missingFileFailsWithoutHanging() {
        val target = File(dir, "missing.onnx")
        val result = ModelDownload().fetch(url("/missing.onnx"), target, sha(payload))
        assertTrue(result is ModelDownload.Result.Failed)
        assertFalse(target.exists())
    }

    @Test
    fun emptyShaIsRefused() {
        val target = File(dir, "model.onnx")
        val result = ModelDownload().fetch(url("/model.onnx"), target, "")
        assertTrue(result is ModelDownload.Result.Failed)
        assertFalse(target.exists())
    }
}
