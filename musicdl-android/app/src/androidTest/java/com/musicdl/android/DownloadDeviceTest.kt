package com.musicdl.android

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.TimeUnit

@RunWith(AndroidJUnit4::class)
class DownloadDeviceTest {
    private val instrumentation get() = InstrumentationRegistry.getInstrumentation()
    private val context get() = instrumentation.targetContext
    private fun fixture() = instrumentation.context.assets.open("tone.mp3").use { it.readBytes() }
    private fun song(id: Int) = Song(Source.NETEASE, "fixture-$id", "MusicDL自检${System.nanoTime()}", "测试", "专辑", 3, year = "2026")
    private suspend fun await(condition: () -> Boolean) { withTimeout(30000) { while (!condition()) delay(30) } }
    private fun fake(url: String) = object : Providers() {
        override suspend fun resolve(song: Song, quality: Quality, accept: suspend (AudioLink) -> Unit): AudioLink {
            check(quality == Quality.STANDARD) { "此档位不可用" }
            return AudioLink(url, quality, "[00:00.00]自检歌词").also { accept(it) }
        }
    }
    @Test fun tenDownloadsStartTogetherAndEleventhIsRejected() = runBlocking {
        MockWebServer().use { server ->
            repeat(10) { server.enqueue(MockResponse().setBody(Buffer().write(fixture())).setBodyDelay(5, TimeUnit.SECONDS)) }
            server.start()
            val manager = Downloads(context, fake(server.url("/tone.mp3").toString()), "concurrency-test.db", startBackground = {})
            manager.clearFinished()
            val songs = (1..10).map(::song)
            try {
                assertEquals(10, manager.enqueue(songs, Quality.LOSSLESS, ""))
                manager.kick()
                await { server.requestCount == 10 }
                assertEquals(10, manager.tasks.value.count { it.state.active })
                assertEquals(0, manager.enqueue(listOf(songs.first()), Quality.STANDARD, ""))
                val error = runCatching { manager.enqueue(listOf(song(11)), Quality.LOSSLESS, "") }.exceptionOrNull()
                assertTrue(error is IllegalArgumentException)
                assertTrue(error!!.message!!.contains("最多同时下载 10 首"))
                manager.cancelAll()
                await { manager.tasks.value.none { it.state.active } }
                assertTrue(manager.tasks.value.all { it.state == TaskState.CANCELLED })
            } finally {
                manager.cancelAll()
                await { manager.tasks.value.none { it.state.active } }
                manager.clearFinished()
            }
        }
    }

    @Test fun pipelineFallsBackWritesTagsAndPublishesACompleteFile() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody(Buffer().write(fixture()))); server.start()
            val manager = Downloads(context, fake(server.url("/tone.mp3").toString()), "pipeline-test.db", startBackground = {})
            manager.clearFinished()
            val song = song(12)
            try {
                manager.enqueue(listOf(song), Quality.LOSSLESS, ""); manager.kick()
                await { manager.tasks.value.none { it.state.active } }
                val task = manager.tasks.value.first()
                assertEquals(task.message, TaskState.SUCCESS, task.state)
                assertTrue(task.message.contains("128 kbps"))
                assertEquals(Quality.LOSSLESS, task.requested)
                assertEquals(Quality.STANDARD, task.actual)
                assertTrue(task.message.contains("已自动降级"))
                assertEquals("标准（由 无损 降级）", task.qualityText)
                assertTrue(task.uri.startsWith("content://"))
                val file = java.io.File(context.cacheDir, "pipeline-output.mp3")
                try {
                    context.contentResolver.openInputStream(android.net.Uri.parse(task.uri))!!.use { input -> file.outputStream().use { input.copyTo(it) } }
                    val tag = org.jaudiotagger.audio.AudioFileIO.read(file).tag
                    assertEquals(song.title, tag.getFirst(org.jaudiotagger.tag.FieldKey.TITLE))
                    assertEquals("[00:00.00]自检歌词", tag.getFirst(org.jaudiotagger.tag.FieldKey.LYRICS))
                } finally { file.delete() }
            } finally {
                manager.tasks.value.filter { it.uri.isNotEmpty() }.forEach { context.contentResolver.delete(android.net.Uri.parse(it.uri), null, null) }
                context.contentResolver.delete(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, "_display_name=?", arrayOf("${safeBaseName(song.title, song.artist)}.lrc"))
                manager.clearFinished()
            }
        }
    }
}
