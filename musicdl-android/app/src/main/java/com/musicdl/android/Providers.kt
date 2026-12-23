package com.musicdl.android

import kotlinx.coroutines.CancellationException
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.security.MessageDigest
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.SecretKeySpec

fun obj(vararg values: Pair<String, Any?>) = JSONObject().apply { values.forEach { put(it.first, it.second) } }
fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }
fun JSONObject.array(key: String) = optJSONArray(key) ?: JSONArray()
fun JSONObject.str(vararg names: String): String = names.firstNotNullOfOrNull { n -> optString(n).takeIf { it.isNotBlank() && it != "null" } }.orEmpty()
private fun JSONObject.names(key: String) = array(key).objects().map { it.str("name") }.filter { it.isNotBlank() }.joinToString(", ")
private fun clean(s: String) = s.replace(Regex("</?em[^>]*>"), "").replace("&amp;", "&").replace("&nbsp;", " ").replace("&quot;", "\"")
fun md5(s: String) = MessageDigest.getInstance("MD5").digest(s.toByteArray()).joinToString("") { "%02x".format(it) }

private val lrcTimestamp = Regex("""\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]""")

private fun lrcTimeKey(match: MatchResult): Int {
    val fraction = match.groupValues[3].padEnd(3, '0').take(3).toIntOrNull() ?: 0
    return match.groupValues[1].toInt() * 60_000 + match.groupValues[2].toInt() * 1_000 + fraction
}

/** Adds source-provided translations as a second LRC line at the same timestamp. */
fun mergeTranslatedLrc(original: String, translated: String): String {
    val base = original.trimEnd()
    val translation = translated.trim()
    if (base.isBlank()) return translation
    if (translation.isBlank()) return base

    val translatedByTime = linkedMapOf<Int, MutableList<Pair<String, String>>>()
    translation.lines().forEach { line ->
        val matches = lrcTimestamp.findAll(line).toList()
        if (matches.isEmpty()) return@forEach
        val text = line.substring(matches.last().range.last + 1).trim()
        if (text.isBlank()) return@forEach
        matches.forEach { match ->
            val values = translatedByTime.getOrPut(lrcTimeKey(match)) { mutableListOf() }
            if (values.none { it.second == text }) values.add(match.value to text)
        }
    }
    if (translatedByTime.isEmpty()) return base

    val existingByTime = mutableMapOf<Int, MutableSet<String>>()
    base.lines().forEach { line ->
        val matches = lrcTimestamp.findAll(line).toList()
        if (matches.isEmpty()) return@forEach
        val text = line.substring(matches.last().range.last + 1).trim()
        matches.forEach { match -> existingByTime.getOrPut(lrcTimeKey(match)) { mutableSetOf() }.add(text) }
    }

    val matchedTimes = mutableSetOf<Int>()
    val emitted = mutableSetOf<Pair<Int, String>>()
    val output = mutableListOf<String>()
    base.lines().forEach { line ->
        output.add(line)
        lrcTimestamp.findAll(line).forEach { match ->
            val key = lrcTimeKey(match)
            matchedTimes.add(key)
            translatedByTime[key].orEmpty().forEach { (timestamp, text) ->
                if (text !in existingByTime[key].orEmpty() && emitted.add(key to text)) output.add(timestamp + text)
            }
        }
    }
    translation.lines().forEach { line ->
        val matches = lrcTimestamp.findAll(line).toList()
        if (matches.isNotEmpty() && matches.none { lrcTimeKey(it) in matchedTimes }) output.add(line)
    }
    return output.joinToString("\n").trimEnd()
}

object Protocols {
    fun eapi(path: String, payload: String): String {
        val digest = md5("nobody${path}use${payload}md5forencrypt")
        val input = "$path-36cd479b6b5-$payload-36cd479b6b5-$digest"
        return Cipher.getInstance("AES/ECB/PKCS5Padding").run {
            init(Cipher.ENCRYPT_MODE, SecretKeySpec("e82ckenh8dichen8".toByteArray(), "AES"))
            doFinal(input.toByteArray()).joinToString("") { "%02X".format(it) }
        }
    }
    fun qianqian(params: Map<String, String>, timestamp: Long = System.currentTimeMillis() / 1000): Map<String, String> {
        val fields = params + ("timestamp" to timestamp.toString())
        return fields + ("sign" to md5(fields.toSortedMap().entries.joinToString("&") { "${it.key}=${it.value}" } + "0b50b02fd0d73a9c4c8c3a781c30845f"))
    }
    fun migu(raw: ByteArray): JSONObject {
        val magic = byteArrayOf(0xab.toByte(), 0xcd.toByte(), 1)
        if (raw.size < 4 || !raw.copyOfRange(0, 3).contentEquals(magic)) return JSONObject(raw.toString(Charsets.UTF_8))
        val key = "Jk8qzuePiJ1qE3mDYhLQ3T73DtDoAhLP".toByteArray()
        val seed = raw[3].toInt() and 255
        return JSONObject(ByteArray(raw.size - 4) { i -> ((raw[i + 4].toInt() and 255) + seed - key[i % key.size].toInt()).toByte() }.toString(Charsets.UTF_8))
    }
}

open class Providers(val net: Network = Network()) {
    private val qqEndpoint = "https://u.y.qq.com/cgi-bin/musicu.fcg"
    private val anonymousClient = java.util.UUID.randomUUID().toString().replace("-", "") + "0000"
    private fun qqRequest(module: String, method: String, param: JSONObject) = obj(
        "comm" to obj("ct" to 11, "cv" to 13020508, "v" to 13020508, "QIMEI36" to anonymousClient, "tmeAppID" to "qqmusic", "format" to "json", "uin" to "0"),
        "$module.$method" to obj("module" to module, "method" to method, "param" to param))

    open suspend fun search(source: Source, keyword: String, page: Int): SearchPage {
        require(page in 1..5 && keyword.isNotBlank())
        val data: JSONObject
        val rows: List<JSONObject>
        val total: Int
        when (source) {
            Source.NETEASE -> {
                data = net.form("https://music.163.com/api/cloudsearch/pc", mapOf("s" to keyword, "type" to "1", "limit" to "10", "offset" to ((page - 1) * 10).toString()), "https://music.163.com/")
                check(data.optInt("code") == 200) { "网易云搜索暂不可用 (${data.optInt("code")})" }
                val result = data.optJSONObject("result") ?: JSONObject()
                rows = result.array("songs").objects(); total = result.optInt("songCount", rows.size)
            }
            Source.QQ -> {
                val module = "music.search.SearchCgiService"; val method = "DoSearchForQQMusicMobile"
                data = net.post(qqEndpoint, qqRequest(module, method, obj("query" to keyword, "search_type" to 0, "num_per_page" to 10, "page_num" to page, "highlight" to 0, "grp" to 1, "searchid" to System.currentTimeMillis().toString())), "https://y.qq.com/")
                val result = data.getJSONObject("$module.$method")
                check(result.optInt("code") == 0) { "QQ 音乐搜索暂不可用 (${result.optInt("code")})" }
                val body = result.getJSONObject("data")
                rows = body.optJSONObject("body")?.array("item_song")?.objects().orEmpty()
                total = body.optJSONObject("meta")?.optInt("sum", rows.size) ?: rows.size
            }
            Source.MIGU -> {
                data = net.get("https://c.musicapp.migu.cn/v1.0/content/search_all.do", mapOf("text" to keyword, "pageNo" to page.toString(), "pageSize" to "10", "isCopyright" to "1", "sort" to "1", "searchSwitch" to "{\"song\":1}"))
                val result = data.optJSONObject("songResultData") ?: error("咪咕搜索暂不可用")
                rows = result.array("result").objects(); total = result.optInt("totalCount", rows.size)
            }
            Source.KUWO -> {
                data = net.get("https://www.kuwo.cn/search/searchMusicBykeyWord", mapOf("vipver" to "1", "client" to "kt", "ft" to "music", "cluster" to "0", "strategy" to "2012", "encoding" to "utf8", "rformat" to "json", "mobi" to "1", "issubtitle" to "1", "show_copyright_off" to "1", "pn" to (page - 1).toString(), "rn" to "10", "all" to keyword), "https://www.kuwo.cn/")
                check(data.has("abslist") || data.has("TOTAL")) { "酷我搜索暂不可用" }
                rows = data.array("abslist").objects(); total = data.optInt("TOTAL", rows.size)
            }
            Source.QIANQIAN -> {
                data = net.get("https://music.91q.com/v1/search", Protocols.qianqian(mapOf("word" to keyword, "type" to "1", "pageNo" to page.toString(), "pageSize" to "10", "appid" to "16073360")), "https://music.91q.com/player")
                val result = data.optJSONObject("data") ?: error("千千搜索暂不可用")
                rows = result.array("typeTrack").objects(); total = result.optInt("total", rows.size)
            }
        }
        return SearchPage(rows.take(10).mapNotNull { normalize(source, it) }.distinctBy { it.key }, total.coerceIn(0, 50))
    }

    fun normalize(source: Source, j: JSONObject): Song? {
        var cover = ""; var year = j.str("publishDate", "time_public", "releaseDate").take(4)
        val fields = when (source) {
            Source.NETEASE -> {
                val album = j.optJSONObject("al") ?: j.optJSONObject("album") ?: JSONObject()
                cover = album.str("picUrl")
                if (j.optLong("publishTime") > 0) year = java.text.SimpleDateFormat("yyyy", java.util.Locale.ROOT).format(java.util.Date(j.optLong("publishTime")))
                listOf(j.str("id"), j.str("name"), j.names(if (j.has("ar")) "ar" else "artists"), album.str("name"), (j.optInt("dt", j.optInt("duration")) / 1000).toString())
            }
            Source.QQ -> {
                val album = j.optJSONObject("album") ?: JSONObject()
                val mid = album.str("mid").ifEmpty { j.str("albummid") }
                cover = if (mid.isNotBlank()) "https://y.gtimg.cn/music/photo_new/T002R800x800M000$mid.jpg" else ""
                listOf(j.str("mid", "songmid"), j.str("title", "name", "songname"), j.names("singer"), album.str("title", "name").ifEmpty { j.str("albumname") }, j.str("interval"))
            }
            Source.MIGU -> {
                cover = j.array("imgItems").objects().lastOrNull()?.str("img").orEmpty().ifEmpty { j.str("img3", "img2", "img1") }
                if (cover.isNotEmpty() && !cover.startsWith("http")) cover = "https://d.musicapp.migu.cn$cover"
                listOf(j.str("contentId"), j.str("name", "songName"), j.names(if (j.has("singers")) "singers" else "singerList"), j.str("album").ifEmpty { j.names("albums") }, j.str("duration", "songDuration"))
            }
            Source.KUWO -> {
                cover = j.str("hts_MVPIC", "albumpic", "pic")
                if (cover.isEmpty() && j.str("web_albumpic_short").isNotEmpty()) cover = "https://img4.kuwo.cn/star/albumcover/${j.str("web_albumpic_short")}"
                listOf(j.str("MUSICRID", "musicrid", "rid").removePrefix("MUSIC_"), j.str("SONGNAME", "NAME", "name"), j.str("ARTIST", "artist"), j.str("ALBUM", "album"), j.str("DURATION", "duration"))
            }
            Source.QIANQIAN -> {
                cover = j.str("pic")
                listOf(j.str("TSID", "assetId", "id"), j.str("title"), j.names("artist"), j.str("albumTitle"), j.str("duration"))
            }
        }
        if (fields[0].isBlank() || fields[1].isBlank()) return null
        return Song(source, fields[0], clean(fields[1]), clean(fields[2]), clean(fields[3]), fields[4].toDoubleOrNull()?.toInt() ?: 0, cover, year.takeIf { it.matches(Regex("\\d{4}")) }.orEmpty(), j.toString())
    }

    open suspend fun resolve(song: Song, quality: Quality, accept: suspend (AudioLink) -> Unit = {}): AudioLink {
        require(quality in Quality.options(song.source)) { "当前音源不支持所选音质" }
        val j = JSONObject(song.raw)
        val triedUrls = mutableSetOf<String>()
        suspend fun checked(link: AudioLink): AudioLink {
            check(link.url.startsWith("https://") || link.url.startsWith("http://")) { "该歌曲没有可下载的完整资源" }
            check(triedUrls.add(link.url)) { "解析接口重复返回已尝试的资源" }
            accept(link)
            return link
        }
        val link = when (song.source) {
            Source.NETEASE -> {
                val level = when (quality) { Quality.STANDARD -> "standard"; Quality.HIGHER -> "higher"; Quality.HIGH -> "exhigh"; Quality.LOSSLESS -> "lossless"; Quality.HIRES -> "hires"; Quality.JYEFFECT -> "jyeffect"; Quality.JYMASTER -> "jymaster"; else -> error("网易云不支持所选音质") }
                return try {
                    val payload = obj("ids" to JSONArray().put(song.id.toLong()), "level" to level, "encodeType" to "flac", "header" to obj("os" to "pc", "deviceId" to "musicdl-android", "requestId" to (20000000..30000000).random().toString()).toString()).toString()
                    val params = Protocols.eapi("/api/song/enhance/player/url/v1", payload)
                    val response = net.json(net.request("https://interface3.music.163.com/eapi/song/enhance/player/url/v1", referer = "https://music.163.com/")
                        .header("Cookie", "os=pc").post(okhttp3.FormBody.Builder().add("params", params).build()).build())
                    val data = response.array("data").objects().firstOrNull()
                    // Official endpoint can return a preview or lower tier; verify the file too.
                    val minimum = when (quality) { Quality.STANDARD -> 128000; Quality.HIGHER -> 192000; Quality.HIGH -> 320000; else -> 0 }
                    val officialTier = when (quality) {
                        Quality.LOSSLESS, Quality.HIRES, Quality.JYEFFECT, Quality.JYMASTER -> data?.str("level") == level
                        else -> (data?.optInt("br") ?: 0) >= minimum
                    }
                    check(!data?.str("url").isNullOrBlank() && data?.optJSONObject("freeTrialInfo") == null && officialTier) { "官方接口没有此音质的完整资源" }
                    checked(AudioLink(data!!.str("url"), quality))
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) {
                    check(quality != Quality.HIGHER) { "该歌曲没有较高音质" }
                    neteaseFallback(song, quality, level, ::checked)
                }
            }
            Source.QQ -> {
                return try {
                    val type = when (quality) { Quality.STANDARD -> "M500" to ".mp3"; Quality.HIGHER -> "C600" to ".m4a"; Quality.OGG192 -> "O600" to ".ogg"; Quality.HIGH -> "M800" to ".mp3"; Quality.LOSSLESS -> "F000" to ".flac"; else -> "AI00" to ".flac" }
                    val module = "music.vkey.GetVkey"; val method = "UrlGetVkey"
                    val result = net.post(qqEndpoint, qqRequest(module, method, obj("filename" to JSONArray().put("${type.first}${song.id}${song.id}${type.second}"), "guid" to (1000000000L..9999999999L).random().toString(), "songmid" to JSONArray().put(song.id), "songtype" to JSONArray().put(0))), "https://y.qq.com/")
                    val data = result.optJSONObject("$module.$method")?.optJSONObject("data")
                    val purl = data?.array("midurlinfo")?.objects()?.firstOrNull()?.str("purl", "wifiurl").orEmpty()
                    check(purl.isNotEmpty()) { "官方接口没有此音质的完整资源" }
                    checked(AudioLink(if (purl.startsWith("http")) purl else "https://isure.stream.qqmusic.qq.com/$purl", quality))
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) {
                    val q = when (quality) { Quality.STANDARD -> "4"; Quality.HIGH -> "8"; Quality.LOSSLESS -> "10"; Quality.HIRES -> "11"; else -> error("该歌曲没有此音质") }
                    val fallback = net.get("https://api.vkeys.cn/music/tencent/song/link", mapOf("mid" to song.id, "quality" to q)).optJSONObject("data") ?: error("未获取到可下载资源")
                    checked(AudioLink(fallback.str("url"), quality))
                }
            }
            Source.MIGU -> {
                val flag = when (quality) { Quality.STANDARD -> "PQ"; Quality.HIGH -> "HQ"; Quality.LOSSLESS -> "SQ"; Quality.ZQ -> "ZQ"; Quality.ZQ24 -> "ZQ24"; else -> "ZQ32" }
                val format = (j.array("rateFormats").objects() + j.array("newRateFormats").objects() + j.array("audioFormats").objects()).firstOrNull { it.str("formatType") == flag } ?: error("该歌曲没有此音质")
                val response = net.bytes(net.request("https://c.musicapp.migu.cn/strategy/listen-url/h5/v2.4", mapOf("contentId" to song.id, "copyrightId" to j.str("copyrightId"), "resourceType" to format.str("resourceType"), "netType" to "01", "toneFlag" to flag, "scene" to "", "lowerQualityContentId" to song.id)).header("birth", "h5page").header("signature", "1").build())
                val data = Protocols.migu(response).optJSONObject("data") ?: error("咪咕解析失败")
                AudioLink(data.str("url"), quality, year = data.optJSONObject("song")?.str("publishDate", "publishTime")?.take(4).orEmpty())
            }
            Source.KUWO -> {
                val br = when (quality) { Quality.STANDARD -> "128kmp3"; Quality.HIGH -> "320kmp3"; Quality.LOSSLESS -> "2000kflac"; else -> "4000kflac" }
                val text = net.text(net.request("https://antiserver.kuwo.cn/anti.s", mapOf("type" to "convert_url3", "rid" to song.id, "format" to if (quality.rank >= 1000) "flac" else "mp3", "br" to br, "response" to "url"), "https://www.kuwo.cn/").build())
                AudioLink(Regex("https?://[^\\s\"<>]+").find(text)?.value.orEmpty(), quality)
            }
            Source.QIANQIAN -> {
                val rate = when (quality) { Quality.STANDARD -> "128"; Quality.HIGH -> "320"; else -> "3000" }
                val data = net.get("https://music.91q.com/v1/song/tracklink", Protocols.qianqian(mapOf("TSID" to song.id, "appid" to "16073360", "rate" to rate)), "https://music.91q.com/player").optJSONObject("data") ?: error("千千解析失败")
                AudioLink(data.str("path"), quality, year = data.str("releaseDate").take(4))
            }
        }
        return checked(link)
    }

    private suspend fun neteaseFallback(song: Song, quality: Quality, level: String, accept: suspend (AudioLink) -> AudioLink): AudioLink {
        val enhanced = quality in listOf(Quality.JYEFFECT, Quality.JYMASTER)
        val endpoints = mutableListOf<suspend () -> JSONObject>(
            { net.form("https://dm.jfjt.cc/Song_V1", mapOf("url" to song.id, "level" to level, "type" to "json"), "https://dm.jfjt.cc/") }
        )
        // This endpoint only maps through Hi-Res; it cannot confirm enhanced profiles.
        if (!enhanced) endpoints.add {
                val br = when (quality) { Quality.STANDARD -> "128"; Quality.HIGH -> "320"; Quality.LOSSLESS -> "740"; else -> "999" }
                val result = net.get("https://music-api.gdstudio.xyz/api.php", mapOf("types" to "url", "id" to song.id, "source" to "netease", "br" to br))
                obj("data" to result)
        }
        endpoints.add { net.get("https://musicapi.haitangw.net/music/wy.php", mapOf("id" to song.id, "level" to level, "type" to "json")) }
        val errors = mutableListOf<String>()
        for (endpoint in endpoints) try {
            val data = endpoint().optJSONObject("data") ?: error("解析服务未返回可用资源")
            if (enhanced) check(data.str("level", "quality") == level) { "解析服务未确认${quality.label}档位" }
            val url = data.str("url")
            check(url.startsWith("http://") || url.startsWith("https://")) { "该歌曲没有此音质的完整资源" }
            val prefix = net.bytes(net.request(url).header("Range", "bytes=0-31").build(), 32, prefixOnly = true)
            val ext = AudioFiles.detect(prefix)
            if (quality.rank >= 1000) check(ext in listOf("flac", "m4a")) { "解析服务返回的不是无损文件" }
            return accept(AudioLink(url, quality, data.str("lyric"), data.str("pic")))
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { errors.add(userError(e)) }
        error(errors.distinct().joinToString("；").take(180))
    }

    open suspend fun lyric(song: Song, fallback: String = ""): String = try {
        val sourceLyrics = when (song.source) {
            Source.NETEASE -> {
                val data = net.form("https://interface3.music.163.com/api/song/lyric", mapOf("id" to song.id, "cp" to "false", "lv" to "0", "tv" to "0", "rv" to "0", "kv" to "0"))
                val original = data.optJSONObject("lrc")?.str("lyric").orEmpty()
                val translated = data.optJSONObject("tlyric")?.str("lyric").orEmpty()
                mergeTranslatedLrc(original, translated)
            }
            Source.QQ -> {
                val data = net.get("https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg", mapOf("songmid" to song.id, "g_tk" to "5381", "format" to "json", "inCharset" to "utf8", "outCharset" to "utf-8"), "https://y.qq.com/portal/player.html")
                fun decode(value: String) = value.takeIf { it.isNotBlank() }?.let { Base64.getDecoder().decode(it).toString(Charsets.UTF_8) }.orEmpty()
                mergeTranslatedLrc(decode(data.str("lyric")), decode(data.str("trans", "translation")))
            }
            Source.KUWO -> {
                val data = net.get("https://m.kuwo.cn/newh5/singles/songinfoandlrc", mapOf("musicId" to song.id), "https://m.kuwo.cn/").optJSONObject("data")
                val lines = data?.array("lrclist")?.objects().orEmpty()
                val original = lines.joinToString("\n") {
                    val seconds = it.str("time").toDoubleOrNull() ?: 0.0
                    "[%02d:%05.2f]%s".format(java.util.Locale.ROOT, seconds.toInt() / 60, seconds % 60, it.str("lineLyric"))
                }
                val translated = lines.joinToString("\n") {
                    val seconds = it.str("time").toDoubleOrNull() ?: 0.0
                    "[%02d:%05.2f]%s".format(java.util.Locale.ROOT, seconds.toInt() / 60, seconds % 60,
                        it.str("translateLyric", "translate", "transLyric", "translation", "lineTranslate"))
                }
                mergeTranslatedLrc(original, translated)
            }
            else -> {
                val raw = JSONObject(song.raw); val url = raw.str("lyricUrl", "lyric")
                if (url.startsWith("http")) net.text(net.request(url).build()) else ""
            }
        }
        if (sourceLyrics.isBlank()) fallback else if (fallback.isBlank()) sourceLyrics else mergeTranslatedLrc(fallback, sourceLyrics)
    } catch (e: CancellationException) { throw e } catch (_: Exception) { fallback }
}

fun userError(error: Exception): String = when (error) {
    is java.net.UnknownHostException -> "解析服务域名暂不可达"
    is java.net.SocketTimeoutException, is java.io.InterruptedIOException -> "解析服务响应超时"
    is javax.net.ssl.SSLException -> "解析服务证书不可用"
    is java.net.ConnectException -> "解析服务连接失败"
    else -> error.message.orEmpty().take(150).ifBlank { "未获取到可用资源" }
}
