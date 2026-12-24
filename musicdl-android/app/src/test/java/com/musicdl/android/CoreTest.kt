package com.musicdl.android

import org.junit.Assert.*
import org.junit.Test
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class CoreTest {
    @Test fun searchHistoryKeepsNewestTenAndDeduplicatesIgnoringCase() {
        val history = (1..10).map { "歌曲$it" }
        assertEquals(listOf("歌曲1") + history.drop(1), addSearchHistory(history, "歌曲1"))
        val updated = addSearchHistory(history, "新歌曲")
        assertEquals(10, updated.size)
        assertEquals("新歌曲", updated.first())
        assertEquals(history.dropLast(1), updated.drop(1))
        assertEquals(updated, addSearchHistory(updated, " 新歌曲 "))
    }

    @Test fun searchHistoryCanRemoveOneOrClearAll() {
        val history = listOf("第一首", "第二首", "第三首")
        assertEquals(listOf("第一首", "第三首"), removeSearchHistory(history, "第二首"))
        assertEquals(emptyList<String>(), removeSearchHistory(emptyList(), "不存在"))
    }

    @Test fun qualityOnlyFallsDownFromLossless() {
        Source.entries.forEach { source ->
            val lower = Quality.fallback(source, Quality.LOSSLESS)
            assertEquals(Quality.LOSSLESS, lower.first())
            assertTrue(lower.all { it.rank <= Quality.LOSSLESS.rank && it.rank >= 128 })
            assertFalse(lower.contains(Quality.HIRES))
            assertEquals(listOf(Quality.STANDARD), Quality.fallback(source, Quality.STANDARD))
        }
    }
    @Test fun sourceSpecificMenus() {
        assertFalse(Quality.options(Source.NETEASE).contains(Quality.OGG192))
        assertTrue(Quality.options(Source.MIGU).contains(Quality.ZQ32))
        assertEquals(3, Quality.options(Source.QIANQIAN).size)
    }
    @Test fun encryptedAudioIsRejectedRatherThanRenamedAsFlac() {
        for (header in listOf("QQMusic EncV2,Key:", "CTENFDAMencrypted", "mflac-encrypted!!", "mgg-encrypted!!!")) {
            assertThrows(IllegalStateException::class.java) { AudioFiles.detect(header.toByteArray()) }
        }
    }
    @Test fun enhancedProfilesAreSourceSpecificAndFallDownInOrder() {
        Source.entries.forEach { source ->
            assertEquals(source == Source.NETEASE, Quality.JYMASTER in Quality.options(source))
            assertEquals(source == Source.NETEASE, Quality.JYEFFECT in Quality.options(source))
        }
        assertEquals(listOf(Quality.JYMASTER, Quality.JYEFFECT, Quality.HIRES, Quality.LOSSLESS,
            Quality.HIGH, Quality.HIGHER, Quality.STANDARD), Quality.fallback(Source.NETEASE, Quality.JYMASTER))
        val audio = AudioDetails("flac", 4800, 197, 24, 192000, true)
        assertTrue(AudioFiles.description(audio, Quality.JYMASTER).startsWith("超清母带"))
        listOf(Quality.JYEFFECT, Quality.JYMASTER).forEach { quality ->
            AudioFiles.verifyTier(audio, quality)
            assertThrows(IllegalStateException::class.java) { AudioFiles.verifyTier(audio.copy(bits = 16, sampleRate = 44100), quality) }
        }
    }
    @Test fun rejectsWholeBatchAboveTen() {
        val gate = CapacityGate()
        assertEquals(9, gate.reserve((1..9).map(Int::toString)).size)
        assertThrows(IllegalArgumentException::class.java) { gate.reserve(listOf("10", "11")) }
        assertEquals(listOf("10"), gate.reserve(listOf("10")))
        gate.release("1")
        assertEquals(listOf("11"), gate.reserve(listOf("11")))
    }
    @Test fun duplicatesDoNotConsumeSlots() {
        val gate = CapacityGate()
        assertEquals(listOf("a"), gate.reserve(listOf("a", "a")))
        assertTrue(gate.reserve(listOf("a")).isEmpty())
        gate.release("a")
        assertEquals(listOf("a"), gate.reserve(listOf("a")))
    }
    @Test fun concurrentReservationsNeverExceedTen() {
        val gate = CapacityGate(); val count = AtomicInteger()
        val executor = Executors.newFixedThreadPool(20)
        repeat(100) { i -> executor.submit { try { count.addAndGet(gate.reserve(listOf("$i")).size) } catch (_: IllegalArgumentException) { } } }
        executor.shutdown(); assertTrue(executor.awaitTermination(10, TimeUnit.SECONDS))
        assertEquals(10, count.get())
    }
    @Test fun processDeathMarksActiveTasksInterrupted() {
        val song = Song(Source.NETEASE, "1", "浮夸", "陈奕迅", "U87")
        val task = DownloadTask("test", song, Quality.LOSSLESS, "content://snapshot", TaskState.DOWNLOADING)
        val restored = DownloadTask.from(task.json())
        assertEquals(TaskState.INTERRUPTED, restored.state)
        assertEquals("content://snapshot", restored.tree)
        assertEquals(Quality.LOSSLESS, restored.requested)
        assertEquals(song, restored.song)
        assertEquals(TaskState.SUCCESS, DownloadTask.from(task.copy(state = TaskState.SUCCESS).json()).state)
    }
    @Test fun fileNameIsReadableAndSafe() {
        assertEquals("浮夸-陈奕迅", safeBaseName("浮夸", "陈奕迅"))
        assertEquals("A_B_C-D_E", safeBaseName("A/B:C", "D?E"))
        assertTrue(safeBaseName("长".repeat(200), "歌手").length <= 100)
    }
    @Test fun capsPaginationAtFivePages() {
        assertEquals(5, SearchPage(emptyList(), 3001).pages)
        assertEquals(1, SearchPage(emptyList(), 0).pages)
        assertEquals(2, SearchPage(emptyList(), 11).pages)
    }
    @Test fun normalizesAllCatalogsWithoutResolving() {
        val providers = Providers()
        val examples = mapOf(
            Source.NETEASE to """{"id":123,"name":"浮夸","ar":[{"name":"陈奕迅"}],"al":{"name":"U87","picUrl":"https://example.org/cover.jpg"},"dt":240000}""",
            Source.QQ to """{"mid":"123","title":"浮夸","singer":[{"name":"陈奕迅"}],"album":{"title":"U87","mid":"album"},"interval":240}""",
            Source.MIGU to """{"contentId":"123","name":"浮夸","singers":[{"name":"陈奕迅"}],"album":"U87","duration":240}""",
            Source.KUWO to """{"MUSICRID":"MUSIC_123","SONGNAME":"浮夸","ARTIST":"陈奕迅","ALBUM":"U87","DURATION":"240"}""",
            Source.QIANQIAN to """{"TSID":"123","title":"浮夸","artist":[{"name":"陈奕迅"}],"albumTitle":"U87","duration":240}"""
        )
        examples.forEach { (source, raw) ->
            val song = checkNotNull(providers.normalize(source, JSONObject(raw)))
            assertEquals("123", song.id); assertEquals("浮夸", song.title)
            assertEquals("陈奕迅", song.artist); assertEquals("U87", song.album); assertEquals(240, song.duration)
        }
        assertNull(providers.normalize(Source.NETEASE, JSONObject("{}")))
    }
    @Test fun rejectsPreviewAndHigherThanRequested() {
        val mp3 = AudioDetails("mp3", 128, 240, 16, 44100, false)
        AudioFiles.verify(mp3, 240, Quality.LOSSLESS)
        assertThrows(IllegalStateException::class.java) { AudioFiles.verify(mp3.copy(seconds = 30), 240, Quality.LOSSLESS) }
        assertThrows(IllegalStateException::class.java) { AudioFiles.verify(mp3.copy(bitrate = 64), 240, Quality.LOSSLESS) }
        assertThrows(IllegalStateException::class.java) { AudioFiles.verify(mp3.copy(bitrate = 320), 240, Quality.STANDARD) }
        val flac = AudioDetails("flac", 960, 240, 24, 96000, true)
        assertThrows(IllegalStateException::class.java) { AudioFiles.verify(flac, 240, Quality.LOSSLESS) }
        AudioFiles.verify(flac, 240, Quality.HIRES)
    }
    @Test fun hiresRequiresVerifiedLosslessResolution() {
        val cd = AudioDetails("flac", 960, 240, 16, 44100, true)
        assertThrows(IllegalStateException::class.java) { AudioFiles.verifyTier(cd, Quality.HIRES) }
        AudioFiles.verifyTier(cd.copy(bits = 24, sampleRate = 96000), Quality.HIRES)
        assertThrows(IllegalStateException::class.java) { AudioFiles.verifyTier(cd.copy(extension = "m4a", sampleRate = 96000, lossless = false), Quality.HIRES) }
    }
    @Test fun actualQualitySurvivesRestartWithoutReplacingRequestedQuality() {
        val task = DownloadTask("quality", Song(Source.NETEASE, "1", "Test", "Artist", "Album"), Quality.HIRES, "",
            state = TaskState.SUCCESS, actual = Quality.LOSSLESS)
        val restored = DownloadTask.from(task.json())
        assertEquals(Quality.HIRES, restored.requested)
        assertEquals(Quality.LOSSLESS, restored.actual)
        assertEquals("无损（由 Hi-Res 降级）", restored.qualityText)
        assertEquals("Hi-Res", task.copy(actual = Quality.HIRES).qualityText)
        val legacy = task.json().apply { remove("actualQuality") }
        assertNull(DownloadTask.from(legacy).actual)
        assertEquals("请求 Hi-Res", DownloadTask.from(legacy).qualityText)
    }
    @Test fun qianqianSignatureIncludesSortedFieldsAndTimestamp() {
        val signed = Protocols.qianqian(mapOf("word" to "test", "appid" to "16073360"), 1700000000)
        assertEquals(md5("appid=16073360&timestamp=1700000000&word=test0b50b02fd0d73a9c4c8c3a781c30845f"), signed["sign"])
    }
    @Test fun miguEncryptedResponsesRoundTrip() {
        val plain = """{"data":{"url":"https://example.org/a.flac"}}""".toByteArray()
        val key = "Jk8qzuePiJ1qE3mDYhLQ3T73DtDoAhLP".toByteArray(); val seed = 41
        val encrypted = byteArrayOf(0xab.toByte(), 0xcd.toByte(), 1, seed.toByte()) + ByteArray(plain.size) { i -> (plain[i] - seed + key[i % key.size]).toByte() }
        assertEquals("https://example.org/a.flac", Protocols.migu(encrypted).getJSONObject("data").getString("url"))
    }
    @Test fun translatedLrcUsesTheOriginalTimestampAndAvoidsDuplicates() {
        val original = "[00:01.00]I love you\n[00:02.50]Stay with me"
        val translated = "[00:01.00]我爱你\n[00:02.50]和我在一起"
        assertEquals(
            "[00:01.00]I love you\n[00:01.00]我爱你\n[00:02.50]Stay with me\n[00:02.50]和我在一起",
            mergeTranslatedLrc(original, translated)
        )
        assertEquals(original, mergeTranslatedLrc(original, original))
    }
}
