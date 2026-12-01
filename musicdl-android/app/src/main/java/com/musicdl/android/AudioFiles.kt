package com.musicdl.android

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.provider.MediaStore
import androidx.documentfile.provider.DocumentFile
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.jaudiotagger.audio.AudioFileIO
import org.jaudiotagger.tag.FieldKey
import org.jaudiotagger.tag.TagOptionSingleton
import org.jaudiotagger.tag.images.AndroidArtwork
import java.io.File
import java.io.InputStream

data class AudioDetails(val extension: String, val bitrate: Int, val seconds: Int, val bits: Int, val sampleRate: Int, val lossless: Boolean)

object AudioFiles {
    fun detect(file: File): String {
        val head = ByteArray(16)
        file.inputStream().use { java.io.DataInputStream(it).readFully(head) }
        return detect(head)
    }
    fun detect(head: ByteArray): String {
        check(head.size >= 12) { "无效音频文件" }
        return when {
            head.copyOfRange(0, 4).contentEquals("fLaC".toByteArray()) -> "flac"
            head.copyOfRange(0, 4).contentEquals("OggS".toByteArray()) -> "ogg"
            head.copyOfRange(4, 8).contentEquals("ftyp".toByteArray()) -> "m4a"
            head.copyOfRange(0, 3).contentEquals("ID3".toByteArray()) -> "mp3"
            (head[0].toInt() and 255) == 255 && (head[1].toInt() and 224) == 224 -> "mp3"
            else -> error("服务返回的不是受支持的音频文件")
        }
    }
    fun inspect(file: File): AudioDetails {
        val header = AudioFileIO.read(file).audioHeader
        return AudioDetails(file.extension, header.bitRateAsNumber.toInt(), header.trackLength,
            header.bitsPerSample, header.sampleRateAsNumber, header.isLossless)
    }
    fun verify(details: AudioDetails, expectedSeconds: Int, ceiling: Quality) {
        check(expectedSeconds <= 30 || details.seconds >= maxOf(expectedSeconds - 5, (expectedSeconds * .9).toInt())) { "资源是试听片段或时长不完整" }
        check(details.seconds > 0) { "无法校验音频时长" }
        if (ceiling.rank < 1000) {
            check(!details.lossless) { "资源音质高于所选档位" }
            check(details.bitrate >= 120) { "资源低于 128 kbps 档位" }
            val maximum = when (ceiling) { Quality.STANDARD -> 150; Quality.HIGHER, Quality.OGG192 -> 225; else -> 350 }
            check(details.bitrate <= maximum) { "资源音质高于所选档位" }
        } else if (ceiling == Quality.LOSSLESS && details.lossless) {
            check(details.bits <= 16 && details.sampleRate <= 48000) { "返回的是高解析音频，超过所选无损档位" }
        } else if (!details.lossless) {
            check(details.bitrate >= 120) { "资源低于 128 kbps 档位" }
        }
    }
    fun description(details: AudioDetails, quality: Quality? = null): String = if (details.lossless)
        "${if (quality in listOf(Quality.JYEFFECT, Quality.JYMASTER)) quality!!.label else if (details.bits > 16 || details.sampleRate > 48000) "Hi-Res" else "无损"} · ${details.bits}bit / ${details.sampleRate / 1000.0}kHz"
        else "${details.bitrate} kbps ${details.extension.uppercase()}"

    fun verifyTier(details: AudioDetails, quality: Quality) {
        when (quality) {
            Quality.LOSSLESS, Quality.ZQ, Quality.ZQ24, Quality.ZQ32 -> check(details.lossless) { "返回资源不属于无损音质" }
            Quality.HIRES, Quality.JYEFFECT, Quality.JYMASTER -> check(details.lossless && (details.bits > 16 || details.sampleRate > 48000)) { "返回资源不属于 ${quality.label}" }
            Quality.HIGH -> check(!details.lossless && details.bitrate >= 280) { "返回资源低于 320 kbps 档位" }
            Quality.HIGHER, Quality.OGG192 -> check(!details.lossless && details.bitrate >= 168) { "返回资源低于 192 kbps 档位" }
            Quality.STANDARD -> check(!details.lossless && details.bitrate >= 120) { "返回资源低于 128 kbps 档位" }
        }
    }

    fun tag(file: File, song: Song, lyric: String, cover: ByteArray?, year: String): List<String> {
        TagOptionSingleton.getInstance().isAndroid = true
        val audio = AudioFileIO.read(file)
        val tag = audio.tagOrCreateAndSetDefault
        val warnings = mutableListOf<String>()
        listOf(FieldKey.TITLE to song.title, FieldKey.ARTIST to song.artist, FieldKey.ALBUM to song.album,
            FieldKey.YEAR to year, FieldKey.LYRICS to lyric).forEach { (key, value) ->
            if (value.isNotBlank()) {
                try { tag.setField(key, value) } catch (_: Exception) { warnings.add("${key.name} 标签未写入") }
            }
        }
        if (cover != null) try {
            val art = AndroidArtwork().apply {
                binaryData = cover
                mimeType = if (cover.size > 8 && cover[0] == 0x89.toByte()) "image/png" else "image/jpeg"
                pictureType = 3
            }
            check(art.setImageFromData())
            tag.deleteArtworkField()
            tag.setField(art)
        } catch (_: Exception) { warnings.add("封面未写入") }
        audio.commit()
        val saved = AudioFileIO.read(file).tag
        check(saved?.getFirst(FieldKey.TITLE) == song.title) { "音乐标签写入校验失败" }
        if (lyric.isBlank()) warnings.add("音源未提供歌词")
        if (cover == null) warnings.add("音源未提供可用封面")
        if (year.isBlank()) warnings.add("音源未提供年份")
        return warnings
    }
}

class OutputStore(private val context: Context) {
    private val mutex = Mutex()
    private val resolver = context.contentResolver
    private val prefs = context.getSharedPreferences("outputs", Context.MODE_PRIVATE)

    fun cleanupPending() {
        prefs.getStringSet("pending", emptySet()).orEmpty().forEach { runCatching { resolver.delete(Uri.parse(it), null, null) } }
        prefs.edit().remove("pending").commit()
    }
    private fun pending(uris: List<Uri>) { prefs.edit().putStringSet("pending", uris.map { it.toString() }.toSet()).commit() }

    suspend fun publish(file: File, song: Song, lyric: String, tree: String): Uri = mutex.withLock {
        val base = safeBaseName(song.title, song.artist)
        val created = mutableListOf<Uri>()
        try {
            val mime = when (file.extension) { "flac" -> "audio/flac"; "ogg" -> "audio/ogg"; "m4a" -> "audio/mp4"; else -> "audio/mpeg" }
            val directory = if (tree.isNotBlank()) DocumentFile.fromTreeUri(context, Uri.parse(tree)) else null
            check(tree.isBlank() || directory?.canWrite() == true) { "保存目录权限已失效，请重新选择目录" }
            var name = base
            var suffix = 2
            fun exists(candidate: String): Boolean {
                if (directory != null) return directory.findFile("$candidate.${file.extension}") != null || directory.findFile("$candidate.lrc") != null
                return resolver.query(MediaStore.Downloads.EXTERNAL_CONTENT_URI, arrayOf(MediaStore.MediaColumns._ID),
                    "${MediaStore.MediaColumns.RELATIVE_PATH}=? AND (${MediaStore.MediaColumns.DISPLAY_NAME}=? OR ${MediaStore.MediaColumns.DISPLAY_NAME}=?)",
                    arrayOf("Download/MusicDL/", "$candidate.${file.extension}", "$candidate.lrc"), null)?.use { it.moveToFirst() } ?: false
            }
            while (exists(name)) { name = "$base (${suffix++})" }
            fun create(display: String, type: String): Uri {
                val uri = if (directory != null) directory.createFile(type, display)?.uri else resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                    put(MediaStore.MediaColumns.DISPLAY_NAME, display); put(MediaStore.MediaColumns.MIME_TYPE, type)
                    put(MediaStore.MediaColumns.RELATIVE_PATH, "Download/MusicDL/"); put(MediaStore.MediaColumns.IS_PENDING, 1)
                })
                created.add(checkNotNull(uri) { "无法创建下载文件" }); pending(created)
                return uri
            }
            suspend fun copy(input: InputStream, uri: Uri) {
                input.use { source -> checkNotNull(resolver.openOutputStream(uri, "w")).use { out ->
                    val buffer = ByteArray(65536)
                    while (true) {
                        currentCoroutineContext().ensureActive()
                        val size = source.read(buffer)
                        if (size < 0) break
                        out.write(buffer, 0, size)
                    }
                } }
            }
            val main = create("$name.${file.extension}", mime)
            copy(file.inputStream(), main)
            if (lyric.isNotBlank()) copy(lyric.byteInputStream(), create("$name.lrc", "text/plain"))
            currentCoroutineContext().ensureActive()
            if (directory == null) created.forEach { resolver.update(it, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null) }
            pending(emptyList())
            main
        } catch (e: Exception) {
            created.forEach { runCatching { resolver.delete(it, null, null) } }
            pending(emptyList())
            throw e
        }
    }
}
