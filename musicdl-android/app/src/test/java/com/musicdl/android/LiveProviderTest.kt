package com.musicdl.android

import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

class LiveProviderTest {
    @Test fun downloadsReportedNeteaseSongWithDownwardFallback() = runBlocking {
        assumeTrue(System.getProperty("musicdl.live") == "true")
        val providers = Providers()
        val song = providers.search(Source.NETEASE, "我的亲爱 黎明", 1).songs.first { it.title == "我的亲爱" && it.artist.contains("黎明") }
        var completed = false
        for (quality in Quality.fallback(Source.NETEASE, Quality.LOSSLESS)) {
            val temp = java.io.File.createTempFile("musicdl-live", ".part")
            var renamed: java.io.File? = null
            try {
                providers.resolve(song, quality) { link ->
                    renamed?.delete()
                    providers.net.download(link.url, temp) { _, _ -> }
                    val ext = AudioFiles.detect(temp)
                    val audio = java.io.File(temp.parentFile, temp.nameWithoutExtension + ".$ext")
                    check(temp.renameTo(audio)); renamed = audio
                    val details = AudioFiles.inspect(audio)
                    AudioFiles.verifyTier(details, quality)
                    AudioFiles.verify(details, song.duration, quality)
                    AudioFiles.verify(details, song.duration, Quality.LOSSLESS)
                    println("${song.title}/${song.artist}: ${AudioFiles.description(details)}, ${details.seconds} seconds, ${audio.length()} bytes")
                    completed = true
                }
                break
            } catch (error: Exception) { println("${quality.name}: ${userError(error)}") }
            finally { temp.delete(); renamed?.delete() }
        }
        assertTrue("No full audio available at or below lossless", completed)
    }
    @Test fun searchXieTingFengOnAllSources() = runBlocking {
        assumeTrue(System.getProperty("musicdl.live") == "true")
        val providers = Providers()
        val errors = mutableListOf<String>()
        Source.entries.forEach { source ->
            val started = System.currentTimeMillis()
            try {
                val page = providers.search(source, "谢霆锋", 1)
                assertTrue("${source.label} returned no songs", page.songs.isNotEmpty())
                assertTrue(page.songs.size <= 10); assertTrue(page.pages <= 5)
                println("${source.label}: ${page.songs.size} songs, ${page.pages} pages, ${System.currentTimeMillis() - started} ms; first=${page.songs.first().title}/${page.songs.first().artist}")
            } catch (e: Exception) { errors.add("${source.label}: ${e.message}") }
        }
        assertTrue(errors.joinToString("\n"), errors.isEmpty())
    }
}
