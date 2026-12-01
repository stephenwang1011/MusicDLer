package com.musicdl.android

import android.graphics.Bitmap
import android.graphics.Color
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.jaudiotagger.audio.AudioFileIO
import org.jaudiotagger.tag.FieldKey
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.ByteArrayOutputStream
import java.io.File

@RunWith(AndroidJUnit4::class)
class AudioDeviceTest {
    @Test fun writesAndReadsTagsOnAndroidForEveryFormat() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val song = Song(Source.NETEASE, "fixture", "测试歌曲", "测试歌手", "测试专辑", 3, year = "2026")
        val cover = ByteArrayOutputStream().apply {
            Bitmap.createBitmap(32, 32, Bitmap.Config.ARGB_8888).apply { eraseColor(Color.RED) }.compress(Bitmap.CompressFormat.PNG, 100, this)
        }.toByteArray()
        val lyric = "[00:00.00]测试歌词\n[00:01.00]第二行"
        listOf("mp3", "flac", "m4a", "ogg").forEach { ext ->
            val file = File(context.cacheDir, "tag-test.$ext")
            try {
                instrumentation.context.assets.open("tone.$ext").use { input -> file.outputStream().use { input.copyTo(it) } }
                assertEquals(ext, AudioFiles.detect(file))
                assertTrue(AudioFiles.inspect(file).seconds >= 2)
                val warnings = AudioFiles.tag(file, song, lyric, cover, "2026")
                assertEquals("$ext warnings: $warnings", emptyList<String>(), warnings)
                val tag = AudioFileIO.read(file).tag
                assertEquals(song.title, tag.getFirst(FieldKey.TITLE))
                assertEquals(song.artist, tag.getFirst(FieldKey.ARTIST))
                assertEquals(song.album, tag.getFirst(FieldKey.ALBUM))
                assertEquals("2026", tag.getFirst(FieldKey.YEAR))
                assertEquals(lyric, tag.getFirst(FieldKey.LYRICS))
                assertArrayEquals(cover, tag.firstArtwork.binaryData)
            } finally { file.delete() }
        }
    }

    @Test fun publishesMediaStoreWithoutOverwritingAndWritesLrc() = runBlocking {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val file = File(context.cacheDir, "publish-test.mp3")
        val song = Song(Source.NETEASE, "fixture", "MusicDL自检${System.currentTimeMillis()}", "测试", "", 3)
        val store = OutputStore(context)
        val created = mutableListOf<android.net.Uri>()
        try {
            instrumentation.context.assets.open("tone.mp3").use { input -> file.outputStream().use { input.copyTo(it) } }
            created.add(store.publish(file, song, "[00:00.00]测试歌词", ""))
            created.add(store.publish(file, song, "", ""))
            assertNotEquals(created[0], created[1])
            created.forEach { uri -> assertTrue(context.contentResolver.openInputStream(uri)!!.use { it.read() >= 0 }) }
            val columns = arrayOf(android.provider.MediaStore.MediaColumns.DISPLAY_NAME, android.provider.MediaStore.MediaColumns.IS_PENDING)
            context.contentResolver.query(created[1], columns, null, null, null)!!.use {
                assertTrue(it.moveToFirst()); assertTrue(it.getString(0).endsWith(" (2).mp3")); assertEquals(0, it.getInt(1))
            }
        } finally {
            created.forEach { context.contentResolver.delete(it, null, null) }
            val base = safeBaseName(song.title, song.artist)
            context.contentResolver.delete(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, "_display_name=?", arrayOf("$base.lrc"))
            file.delete()
        }
    }
}
