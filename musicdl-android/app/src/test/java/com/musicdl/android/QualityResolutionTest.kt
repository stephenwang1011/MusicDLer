package com.musicdl.android

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.util.concurrent.TimeUnit

class QualityResolutionTest {
    private val cd get() = File("src/androidTest/assets/tone.flac").readBytes()
    private val hires get() = File("src/androidTest/assets/tone-hires.flac").readBytes()
    private fun json(body: String) = MockResponse().setBody(body)
    private fun audio(bytes: ByteArray) = MockResponse().setBody(Buffer().write(bytes))
    private fun link(name: String) = "https://audio.example/$name.flac"
    private fun song(source: Source = Source.NETEASE) = Song(source, "123", "Test", "Artist", "Album", 3)
    private fun providers(server: MockWebServer): Providers {
        val client = OkHttpClient.Builder().addInterceptor { chain ->
            val original = chain.request().url
            val local = server.url("/${original.host}${original.encodedPath}").newBuilder().encodedQuery(original.encodedQuery).build()
            chain.proceed(chain.request().newBuilder().url(local).build())
        }.build()
        return Providers(Network(client))
    }
    private suspend fun verified(providers: Providers, song: Song, quality: Quality): Pair<AudioLink, AudioDetails> {
        var details: AudioDetails? = null
        val link = providers.resolve(song, quality) { candidate ->
            val file = File.createTempFile("musicdl-quality", ".flac")
            try {
                providers.net.download(candidate.url, file) { _, _ -> }
                val actual = AudioFiles.inspect(file)
                AudioFiles.verifyTier(actual, quality)
                AudioFiles.verify(actual, song.duration, quality)
                details = actual
            } finally { file.delete() }
        }
        return link to checkNotNull(details)
    }
    private fun requests(server: MockWebServer) = List(server.requestCount) {
        checkNotNull(server.takeRequest(2, TimeUnit.SECONDS))
    }

    @Test fun falseHiresFromFirstParserDoesNotSkipNextHiresParser() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(json("""{"data":[]}"""))
            server.enqueue(json("""{"data":{"url":"${link("cd")}"}}"""))
            server.enqueue(audio(cd)); server.enqueue(audio(cd))
            server.enqueue(json("""{"url":"${link("hires")}"}"""))
            server.enqueue(audio(hires)); server.enqueue(audio(hires))
            server.start()
            val (link, details) = verified(providers(server), song(), Quality.HIRES)
            assertEquals(Quality.HIRES, link.quality)
            assertEquals(24, details.bits); assertEquals(96000, details.sampleRate)
            val calls = requests(server)
            assertEquals(7, calls.size)
            assertTrue(calls[1].body.readUtf8().contains("level=hires"))
            assertEquals("999", calls[4].requestUrl!!.queryParameter("br"))
        }
    }

    @Test fun officialFalseHiresAlsoContinuesToThirdPartyAtSameTier() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(json("""{"data":[{"url":"${link("cd")}","level":"hires"}]}"""))
            server.enqueue(audio(cd))
            server.enqueue(json("""{"data":{"url":"${link("hires")}"}}"""))
            server.enqueue(audio(hires)); server.enqueue(audio(hires))
            server.start()
            val (_, details) = verified(providers(server), song(), Quality.HIRES)
            assertEquals(24, details.bits)
            assertEquals(5, server.requestCount)
        }
    }

    @Test fun allHiresParsersMustFailBeforeLosslessIsTried() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(json("""{"data":[]}"""))
            server.enqueue(json("""{"data":{"url":"${link("cd1")}"}}"""))
            server.enqueue(audio(cd)); server.enqueue(audio(cd))
            server.enqueue(json("""{"url":"${link("cd2")}"}"""))
            server.enqueue(audio(cd)); server.enqueue(audio(cd))
            server.enqueue(json("""{"data":{"url":"${link("cd3")}"}}"""))
            server.enqueue(audio(cd)); server.enqueue(audio(cd))
            server.enqueue(json("""{"data":[{"url":"${link("cd")}","level":"lossless"}]}"""))
            server.enqueue(audio(cd))
            server.start()
            val providers = providers(server)
            val attempted = mutableListOf<Quality>()
            var result: Pair<AudioLink, AudioDetails>? = null
            for (quality in Quality.fallback(Source.NETEASE, Quality.HIRES)) {
                attempted.add(quality)
                try { result = verified(providers, song(), quality); break }
                catch (e: CancellationException) { throw e }
                catch (_: Exception) { }
            }
            assertEquals(listOf(Quality.HIRES, Quality.LOSSLESS), attempted)
            assertEquals(Quality.LOSSLESS, checkNotNull(result).first.quality)
            assertEquals(16, result.second.bits)
            assertEquals(12, server.requestCount)
        }
    }

    @Test fun qqRejectsWrongOfficialFileBeforeTryingVkeysHires() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(json("""{"music.vkey.GetVkey.UrlGetVkey":{"data":{"midurlinfo":[{"purl":"${link("cd")}"}]}}}"""))
            server.enqueue(audio(cd))
            server.enqueue(json("""{"data":{"url":"${link("hires")}"}}"""))
            server.enqueue(audio(hires))
            server.start()
            val (_, details) = verified(providers(server), song(Source.QQ), Quality.HIRES)
            assertEquals(24, details.bits)
            val calls = requests(server)
            assertEquals(4, calls.size)
            assertTrue(calls[0].body.readUtf8().contains("AI00123123.flac"))
            assertEquals("11", calls[2].requestUrl!!.queryParameter("quality"))
        }
    }

    @Test fun officialHttpFailureStillTriesSameTierFallback() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setResponseCode(503))
            server.enqueue(json("""{"data":{"url":"${link("hires")}"}}"""))
            server.enqueue(audio(hires)); server.enqueue(audio(hires))
            server.start()
            val (_, details) = verified(providers(server), song(), Quality.HIRES)
            assertEquals(24, details.bits)
            assertEquals(4, server.requestCount)
        }
    }

    @Test fun cancellingValidationDoesNotStartAnotherParser() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(json("""{"data":[{"url":"${link("hires")}","level":"hires"}]}"""))
            server.start()
            val failure = runCatching {
                providers(server).resolve(song(), Quality.HIRES) { throw CancellationException("Stopped") }
            }.exceptionOrNull()
            assertTrue(failure is CancellationException)
            assertEquals(1, server.requestCount)
        }
    }

    @Test fun enhancedProfilesRequestTheirOwnLevelAndVerifyTheFile() = runBlocking {
        for ((quality, level) in listOf(Quality.JYEFFECT to "jyeffect", Quality.JYMASTER to "jymaster")) {
            MockWebServer().use { server ->
                server.enqueue(json("""{"data":[]}"""))
                server.enqueue(json("""{"data":{"url":"${link(level)}","level":"$level"}}"""))
                server.enqueue(audio(hires)); server.enqueue(audio(hires))
                server.start()
                val (link, details) = verified(providers(server), song(), quality)
                assertEquals(quality, link.quality)
                assertEquals(24, details.bits)
                val calls = requests(server)
                assertEquals(4, calls.size)
                assertTrue(calls[1].body.readUtf8().contains("level=$level"))
            }
        }
    }

    @Test fun lowerReportedTierCannotMasqueradeAsMasterAndGdIsSkipped() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(json("""{"data":[{"url":"${link("wrong-official")}","level":"hires"}]}"""))
            server.enqueue(json("""{"data":{"url":"${link("wrong-parser")}","level":"hires"}}"""))
            server.enqueue(json("""{"data":{"url":"${link("master")}","level":"jymaster"}}"""))
            server.enqueue(audio(hires)); server.enqueue(audio(hires))
            server.start()
            val (link, _) = verified(providers(server), song(), Quality.JYMASTER)
            assertEquals(Quality.JYMASTER, link.quality)
            val calls = requests(server)
            assertEquals(5, calls.size)
            assertTrue(calls[2].path!!.contains("musicapi.haitangw.net"))
            assertEquals("jymaster", calls[2].requestUrl!!.queryParameter("level"))
            assertTrue(calls.none { it.path!!.contains("gdstudio") || it.path!!.contains("wrong-") })
        }
    }
}
