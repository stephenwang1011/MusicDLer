package com.musicdl.android

import org.json.JSONObject
import kotlin.math.ceil

enum class Source(val label: String) {
    NETEASE("网易云音乐"), QQ("QQ 音乐"), MIGU("咪咕音乐"), KUWO("酷我音乐"), QIANQIAN("千千音乐")
}

enum class Quality(val label: String, val rank: Int) {
    STANDARD("标准", 128), HIGHER("较高", 192), OGG192("OGG", 192), HIGH("极高", 320),
    LOSSLESS("无损", 1000), ZQ("臻音", 2000), HIRES("Hi-Res", 3000),
    ZQ24("臻音 24bit", 3000), ZQ32("臻音 32bit", 4000),
    JYEFFECT("高清臻音", 4000), JYMASTER("超清母带", 5000);
    companion object {
        fun options(source: Source): List<Quality> = when (source) {
            Source.NETEASE -> listOf(STANDARD, HIGHER, HIGH, LOSSLESS, HIRES, JYEFFECT, JYMASTER)
            Source.QQ -> listOf(STANDARD, HIGHER, OGG192, HIGH, LOSSLESS, HIRES)
            Source.MIGU -> listOf(STANDARD, HIGH, LOSSLESS, ZQ, ZQ24, ZQ32)
            Source.KUWO -> listOf(STANDARD, HIGH, LOSSLESS, HIRES)
            Source.QIANQIAN -> listOf(STANDARD, HIGH, LOSSLESS)
        }
        fun fallback(source: Source, selected: Quality): List<Quality> =
            options(source).filter { it.rank <= selected.rank }.sortedByDescending { it.rank }
                .let { lower -> listOf(selected).filter { it in options(source) } + lower.filter { q -> q != selected } }
    }
}

data class Song(
    val source: Source, val id: String, val title: String, val artist: String, val album: String,
    val duration: Int = 0, val cover: String = "", val year: String = "", val raw: String = "{}"
) {
    val key get() = "${source.name}:$id"
    fun json() = JSONObject().put("source", source.name).put("id", id).put("title", title)
        .put("artist", artist).put("album", album).put("duration", duration).put("cover", cover)
        .put("year", year).put("raw", raw)
    companion object {
        fun from(j: JSONObject) = Song(Source.valueOf(j.getString("source")), j.getString("id"),
            j.getString("title"), j.getString("artist"), j.optString("album"), j.optInt("duration"),
            j.optString("cover"), j.optString("year"), j.optString("raw", "{}"))
    }
}
data class SearchPage(val songs: List<Song>, val total: Int) {
    val pages get() = ceil(total.coerceIn(0, 50) / 10.0).toInt().coerceAtLeast(1)
}
data class AudioLink(val url: String, val quality: Quality, val lyric: String = "", val cover: String = "", val year: String = "")
enum class TaskState(val label: String) {
    RESOLVING("解析中"), DOWNLOADING("下载中"), TAGGING("写入标签"), SAVING("保存中"),
    SUCCESS("已完成"), FAILED("失败"), CANCELLED("已停止"), INTERRUPTED("已中断");
    val active get() = this in listOf(RESOLVING, DOWNLOADING, TAGGING, SAVING)
}
data class DownloadTask(
    val id: String, val song: Song, val requested: Quality, val tree: String,
    val state: TaskState = TaskState.RESOLVING, val progress: Float? = null,
    val message: String = "正在获取下载地址", val uri: String = "", val created: Long = System.currentTimeMillis(),
    val actual: Quality? = null
) {
    val qualityText get() = actual?.let { if (it == requested) it.label else "${it.label}（由 ${requested.label} 降级）" } ?: "请求 ${requested.label}"
    fun json() = JSONObject().put("id", id).put("song", song.json()).put("quality", requested.name)
        .put("tree", tree).put("state", state.name).put("message", message).put("uri", uri).put("created", created).put("actualQuality", actual?.name)
    companion object {
        fun from(j: JSONObject): DownloadTask {
            val state = TaskState.valueOf(j.getString("state"))
            return DownloadTask(j.getString("id"), Song.from(j.getJSONObject("song")),
                Quality.valueOf(j.getString("quality")), j.optString("tree"),
                if (state.active) TaskState.INTERRUPTED else state,
                message = if (state.active) "应用退出，点击重试会重新解析" else j.optString("message"),
                uri = j.optString("uri"), created = j.optLong("created"),
                actual = j.optString("actualQuality").takeIf { it.isNotEmpty() }?.let(Quality::valueOf))
        }
    }
}

class CapacityGate(private val limit: Int = 10) {
    private val active = mutableSetOf<String>()
    @Synchronized fun reserve(keys: List<String>): List<String> {
        val fresh = keys.distinct().filterNot { it in active }
        require(active.size + fresh.size <= limit) { "最多同时下载 $limit 首；当前 ${active.size} 首进行中，本次新增 ${fresh.size} 首。" }
        active.addAll(fresh)
        return fresh
    }
    @Synchronized fun release(key: String) { active.remove(key) }
}

fun safeBaseName(title: String, artist: String): String =
    "$title-$artist".replace(Regex("[\\\\/:*?\"<>|\\p{Cntrl}]"), "_")
        .trim().trimEnd('.', ' ').take(100).ifBlank { "未命名歌曲" }
