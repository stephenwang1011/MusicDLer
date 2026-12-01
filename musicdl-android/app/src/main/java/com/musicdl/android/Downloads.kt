package com.musicdl.android

import android.app.*
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.os.Build
import android.os.IBinder
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import org.json.JSONObject
import java.io.File
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

class MusicApp : Application() {
    val providers by lazy { Providers() }
    val downloads by lazy { Downloads(this, providers) }
}

private class TaskDatabase(context: Context, name: String) : SQLiteOpenHelper(context, name, null, 1) {
    override fun onCreate(db: SQLiteDatabase) { db.execSQL("CREATE TABLE tasks (id TEXT PRIMARY KEY, payload TEXT NOT NULL)") }
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit
    @Synchronized fun save(task: DownloadTask) { writableDatabase.execSQL("INSERT OR REPLACE INTO tasks(id,payload) VALUES (?,?)", arrayOf(task.id, task.json().toString())) }
    @Synchronized fun read(): List<DownloadTask> = readableDatabase.rawQuery("SELECT payload FROM tasks ORDER BY rowid DESC LIMIT 300", null).use { cursor ->
        buildList { while (cursor.moveToNext()) runCatching { DownloadTask.from(JSONObject(cursor.getString(0))) }.getOrNull()?.let { add(it) } }
    }
    @Synchronized fun remove(id: String) { writableDatabase.delete("tasks", "id=?", arrayOf(id)) }
}

class Downloads(private val context: Context, private val providers: Providers,
    databaseName: String = "downloads.db", private val startBackground: (() -> Unit)? = null) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val db = TaskDatabase(context, databaseName)
    private val outputs = OutputStore(context)
    private val gate = CapacityGate()
    private val jobs = ConcurrentHashMap<String, Job>()
    private val mutableTasks = MutableStateFlow(db.read())
    val tasks: StateFlow<List<DownloadTask>> = mutableTasks
    private val cache = File(context.cacheDir, databaseName.removeSuffix(".db")).apply { mkdirs() }
    init {
        outputs.cleanupPending()
        cache.listFiles()?.filter { it.isFile }?.forEach { it.delete() }
        mutableTasks.value.forEach(db::save)
    }

    @Synchronized fun enqueue(songs: List<Song>, quality: Quality, tree: String): Int {
        val keys = gate.reserve(songs.map { it.key }).toSet()
        val added = songs.distinctBy { it.key }.filter { it.key in keys }.map { DownloadTask(UUID.randomUUID().toString(), it, quality, tree) }
        if (added.isEmpty()) return 0
        added.forEach(db::save)
        mutableTasks.update { added + it }
        try {
            if (startBackground != null) startBackground.invoke()
            else context.startForegroundService(Intent(context, DownloadService::class.java))
        }
        catch (e: Exception) {
            added.forEach { finish(it.id, TaskState.FAILED, "无法启动后台下载，请回到应用后重试"); gate.release(it.song.key) }
            throw IllegalStateException("无法启动后台下载，请回到应用后重试", e)
        }
        return added.size
    }
    @Synchronized fun kick() {
        mutableTasks.value.filter { it.state.active && !jobs.containsKey(it.id) }.forEach { task ->
            val job = scope.launch(start = CoroutineStart.LAZY) { runTask(task) }
            jobs[task.id] = job
            job.invokeOnCompletion { cause ->
                if (cause is CancellationException && mutableTasks.value.any { it.id == task.id && it.state.active })
                    finish(task.id, TaskState.CANCELLED, "任务已停止")
                jobs.remove(task.id, job)
                gate.release(task.song.key)
            }
            job.start()
        }
    }
    @Synchronized private fun update(id: String, state: TaskState? = null, message: String? = null, progress: Float? = null, uri: String? = null, persist: Boolean = false, actual: Quality? = null) {
        var changed: DownloadTask? = null
        mutableTasks.update { list -> list.map { t -> if (t.id != id) t else t.copy(state = state ?: t.state,
            message = message ?: t.message, progress = progress, uri = uri ?: t.uri, actual = actual ?: t.actual).also { changed = it } } }
        if (persist) changed?.let(db::save)
    }
    private fun finish(id: String, state: TaskState, message: String, uri: String? = null) = update(id, state, message, if (state == TaskState.SUCCESS) 1f else null, uri, true)
    fun cancel(id: String) {
        val job = jobs[id]
        if (job != null) job.cancel()
        else mutableTasks.value.find { it.id == id && it.state.active }?.let { finish(id, TaskState.CANCELLED, "任务已停止"); gate.release(it.song.key) }
    }
    fun cancelAll() { mutableTasks.value.filter { it.state.active }.forEach { cancel(it.id) } }
    fun retry(id: String): Int {
        val task = mutableTasks.value.first { it.id == id }
        return enqueue(listOf(task.song), task.requested, task.tree)
    }
    @Synchronized fun clearFinished() {
        val finished = mutableTasks.value.filterNot { it.state.active }
        finished.forEach { db.remove(it.id) }
        mutableTasks.update { it.filter { t -> t.state.active } }
    }
    private suspend fun runTask(task: DownloadTask) {
        var local: File? = null
        try {
            val failures = mutableListOf<String>()
            var ready: Pair<AudioLink, AudioDetails>? = null
            for (quality in Quality.fallback(task.song.source, task.requested)) {
                currentCoroutineContext().ensureActive()
                val adjustment = if (quality == task.requested) "" else "${task.requested.label} 不可用，正在尝试 ${quality.label} · "
                update(task.id, TaskState.RESOLVING, "${adjustment}正在解析 ${quality.label}", persist = true)
                try {
                    // Validate each provider's complete file before falling to a lower tier.
                    providers.resolve(task.song, quality) { link ->
                        local?.delete()
                        val part = File(cache, "${task.id}.part")
                        local = part
                        update(task.id, TaskState.DOWNLOADING, "${adjustment}${quality.label} · 连接中", persist = true)
                        providers.net.download(link.url, part) { done, total ->
                            update(task.id, message = adjustment + "${quality.label} · %.1f MB%s".format(done / 1048576.0, if (total > 0) " / %.1f MB".format(total / 1048576.0) else ""),
                                progress = if (total > 0) (done.toFloat() / total).coerceIn(0f, 1f) else null)
                        }
                        val ext = AudioFiles.detect(part)
                        val named = File(cache, "${task.id}.$ext")
                        check(part.renameTo(named)) { "临时文件无法重命名" }
                        local = named
                        val details = AudioFiles.inspect(named)
                        AudioFiles.verifyTier(details, quality)
                        AudioFiles.verify(details, task.song.duration, quality)
                        AudioFiles.verify(details, task.song.duration, task.requested)
                        ready = link to details
                    }
                    break
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { failures.add("${quality.label.substringBefore('·').trim()}: ${userError(e)}") }
            }
            val (link, details) = ready ?: error(failures.joinToString("；").ifEmpty { "没有可用的下载音质" })
            currentCoroutineContext().ensureActive()
            val outcome = (if (link.quality == task.requested) "" else "已自动降级：${task.requested.label} → ${link.quality.label} · ") + AudioFiles.description(details, link.quality)
            update(task.id, TaskState.TAGGING, "$outcome · 补全音乐标签", persist = true, actual = link.quality)
            val lyric = link.lyric.ifBlank { providers.lyric(task.song) }
            val coverUrl = link.cover.ifBlank { task.song.cover }
            val cover = if (coverUrl.startsWith("http")) try { providers.net.bytes(providers.net.request(coverUrl).build(), 6 * 1024 * 1024) }
                catch (e: CancellationException) { throw e } catch (_: Exception) { null } else null
            val file = checkNotNull(local)
            val warnings = AudioFiles.tag(file, task.song, lyric, cover, link.year.ifBlank { task.song.year })
            currentCoroutineContext().ensureActive()
            update(task.id, TaskState.SAVING, "正在保存文件", persist = true)
            // Once published, record completion even if Stop is pressed at the same instant.
            val uri = withContext(NonCancellable) {
                val uri = outputs.publish(file, task.song, lyric, task.tree)
                finish(task.id, TaskState.SUCCESS, outcome + if (warnings.isEmpty()) " · 标签已写入" else " · ${warnings.joinToString("，")}", uri.toString())
                uri
            }
        } catch (_: CancellationException) {
            if (mutableTasks.value.none { it.id == task.id && it.state == TaskState.SUCCESS }) finish(task.id, TaskState.CANCELLED, "任务已停止")
        }
        catch (e: Exception) { finish(task.id, TaskState.FAILED, e.message.orEmpty().take(500).ifBlank { "下载失败，请重试" }) }
        finally { local?.delete() }
    }
}

class DownloadService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val manager get() = (application as MusicApp).downloads
    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("downloads", "音乐下载", NotificationManager.IMPORTANCE_LOW))
        startForeground(1, notification(0), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
    }
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == "STOP") manager.cancelAll() else manager.kick()
        scope.coroutineContext.cancelChildren()
        scope.launch {
            while (isActive) {
                val active = manager.tasks.value.count { it.state.active }
                if (active == 0) { stopForeground(STOP_FOREGROUND_REMOVE); stopSelfResult(startId); break }
                getSystemService(NotificationManager::class.java).notify(1, notification(active))
                delay(1000)
            }
        }
        return START_NOT_STICKY
    }
    private fun notification(active: Int): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val stop = PendingIntent.getService(this, 1, Intent(this, DownloadService::class.java).setAction("STOP"), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, "downloads").setSmallIcon(R.drawable.ic_musicdl)
            .setContentTitle("MusicDLer · $active 首正在下载").setContentText("点击查看下载任务")
            .setContentIntent(open).setOnlyAlertOnce(true).setOngoing(true)
            .addAction(Notification.Action.Builder(null, "停止全部", stop).build()).build()
    }
    override fun onTimeout(startId: Int, fgsType: Int) { manager.cancelAll(); stopSelf() }
    override fun onDestroy() { scope.cancel(); super.onDestroy() }
    override fun onBind(intent: Intent?): IBinder? = null
}
