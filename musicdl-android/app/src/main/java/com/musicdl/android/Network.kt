package com.musicdl.android

import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

class Network(private val client: OkHttpClient = OkHttpClient.Builder()
    .dispatcher(Dispatcher().apply { maxRequests = 32; maxRequestsPerHost = 16 }).connectTimeout(10, TimeUnit.SECONDS)
    .readTimeout(25, TimeUnit.SECONDS).callTimeout(35, TimeUnit.SECONDS).build()) {
    private val unavailableUntil = java.util.concurrent.ConcurrentHashMap<String, Long>()
    private val downloader = client.newBuilder().callTimeout(12, TimeUnit.MINUTES).build()
    fun request(url: String, params: Map<String, String> = emptyMap(), referer: String = ""): Request.Builder {
        val parsed = url.toHttpUrl().newBuilder().apply { params.forEach { (k, v) -> addQueryParameter(k, v) } }.build()
        require(parsed.scheme in listOf("https", "http"))
        return Request.Builder().url(parsed).header("User-Agent", "Mozilla/5.0 MusicDL/1.0 Android")
            .apply { if (referer.isNotEmpty()) header("Referer", referer) }
    }
    suspend fun bytes(request: Request, maxBytes: Int = 8 * 1024 * 1024, prefixOnly: Boolean = false): ByteArray = suspendCancellableCoroutine { cont ->
        if ((unavailableUntil[request.url.host] ?: 0) > System.currentTimeMillis()) {
            cont.resumeWithException(IOException("解析服务暂不可达，已跳过重复请求"))
            return@suspendCancellableCoroutine
        }
        val call = client.newCall(request)
        cont.invokeOnCancellation { call.cancel() }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                if (cont.isActive) {
                    unavailableUntil[request.url.host] = System.currentTimeMillis() + 60000
                    cont.resumeWithException(e)
                }
            }
            override fun onResponse(call: Call, response: Response) {
                try {
                    val result = response.use {
                        if (it.code == 429 || it.code >= 500) unavailableUntil[request.url.host] = System.currentTimeMillis() + 60000
                        check(it.isSuccessful) { "服务返回 HTTP ${it.code}" }
                        val body = checkNotNull(it.body)
                        body.byteStream().use { stream ->
                            val out = java.io.ByteArrayOutputStream()
                            val buffer = ByteArray(16384)
                            while (true) {
                                if (!cont.isActive) throw IOException("已取消")
                                if (prefixOnly && out.size() >= maxBytes) break
                                val n = stream.read(buffer, 0, if (prefixOnly) minOf(buffer.size, maxBytes - out.size()) else buffer.size)
                                if (n < 0) break
                                check(out.size() + n <= maxBytes) { "响应数据过大" }
                                out.write(buffer, 0, n)
                            }
                            out.toByteArray()
                        }
                    }
                    if (cont.isActive) cont.resume(result)
                } catch (e: Exception) { if (cont.isActive) cont.resumeWithException(e) }
            }
        })
    }
    suspend fun text(request: Request) = bytes(request).toString(Charsets.UTF_8)
    suspend fun json(request: Request) = org.json.JSONObject(text(request))
    suspend fun get(url: String, params: Map<String, String> = emptyMap(), referer: String = "") = json(request(url, params, referer).build())
    suspend fun form(url: String, fields: Map<String, String>, referer: String = "") =
        json(request(url, referer = referer).post(FormBody.Builder().apply { fields.forEach { (k, v) -> add(k, v) } }.build()).build())
    suspend fun post(url: String, data: org.json.JSONObject, referer: String = "") =
        json(request(url, referer = referer).post(data.toString().toRequestBody("application/json; charset=utf-8".toMediaType())).build())

    suspend fun download(url: String, file: File, progress: (Long, Long) -> Unit): Unit = suspendCancellableCoroutine { cont ->
        val call = downloader.newCall(request(url).build())
        cont.invokeOnCancellation { call.cancel() }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) { if (cont.isActive) cont.resumeWithException(e) }
            override fun onResponse(call: Call, response: Response) {
                try {
                    response.use {
                        check(it.isSuccessful) { "下载失败 HTTP ${it.code}" }
                        val body = checkNotNull(it.body)
                        val total = body.contentLength()
                        check(total <= 1024L * 1024 * 1024) { "文件超过 1 GB" }
                        var done = 0L
                        var last = 0L
                        body.byteStream().use { input -> file.outputStream().use { output ->
                            val buffer = ByteArray(65536)
                            while (true) {
                                if (!cont.isActive) throw IOException("已取消")
                                val n = input.read(buffer)
                                if (n < 0) break
                                done += n
                                check(done <= 1024L * 1024 * 1024) { "文件超过 1 GB" }
                                output.write(buffer, 0, n)
                                if (System.currentTimeMillis() - last > 250) {
                                    progress(done, total); last = System.currentTimeMillis()
                                }
                            }
                        } }
                        check(done > 1024 && (total < 0 || done == total)) { "文件为空或未下载完整" }
                        progress(done, total)
                    }
                    if (cont.isActive) cont.resume(Unit)
                } catch (e: Exception) { if (cont.isActive) cont.resumeWithException(e) }
            }
        })
    }
}
