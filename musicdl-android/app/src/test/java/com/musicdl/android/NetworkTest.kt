package com.musicdl.android

import kotlinx.coroutines.*
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.util.concurrent.TimeUnit

class NetworkTest {
    @Test fun rejectsHttpErrorsAndOversizedResponses() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setResponseCode(429))
            server.enqueue(MockResponse().setBody("x".repeat(2048)))
            server.start()
            val net = Network(); val request = net.request(server.url("/").toString()).build()
            assertTrue(runCatching { net.bytes(request) }.exceptionOrNull()?.message.orEmpty().contains("429"))
            assertTrue(runCatching { net.bytes(request, 1024) }.isFailure)
        }
    }
    @Test fun streamsCompleteFileAndReportsProgress() = runBlocking {
        MockWebServer().use { server ->
            val body = "a".repeat(128 * 1024)
            server.enqueue(MockResponse().setBody(body)); server.start()
            val file = File.createTempFile("musicdl", ".part")
            try {
                var completed = 0L
                Network().download(server.url("/").toString(), file) { done, _ -> completed = done }
                assertEquals(body.length.toLong(), completed)
                assertEquals(body.length.toLong(), file.length())
            } finally { file.delete() }
        }
    }
    @Test fun cancellationInterruptsSlowNetworkPromptly() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody("a".repeat(200000)).throttleBody(1000, 1, TimeUnit.SECONDS)); server.start()
            val file = File.createTempFile("musicdl", ".part")
            try {
                val job = launch { Network().download(server.url("/").toString(), file) { _, _ -> } }
                delay(200)
                withTimeout(2000) { job.cancelAndJoin() }
                assertTrue(job.isCancelled)
            } finally { file.delete() }
        }
    }
}
