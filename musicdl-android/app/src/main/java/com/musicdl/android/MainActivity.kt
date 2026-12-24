package com.musicdl.android

import android.Manifest
import android.app.Application
import android.content.ClipData
import android.content.Intent
import android.content.SharedPreferences
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.AudioManager
import android.media.MediaPlayer
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.DocumentsContract
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.SoftwareKeyboardController
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray

data class SearchUi(
    val keyword: String = "", val source: Source = Source.NETEASE, val quality: Quality = Quality.LOSSLESS,
    val page: Int = 1, val result: SearchPage = SearchPage(emptyList(), 0),
    val selected: Set<String> = emptySet(), val busy: Boolean = false, val searched: Boolean = false,
    val error: String = "", val elapsed: Long = 0
)

data class PlayerUi(
    val song: Song? = null,
    val visible: Boolean = false,
    val loading: Boolean = false,
    val playing: Boolean = false,
    val lyrics: List<LyricLine> = emptyList(),
    val cover: Bitmap? = null,
    val error: String = "",
    val positionMs: Int = 0,
    val durationMs: Int = 0
)

data class LyricLine(val timeMs: Int, val text: String)

private val lyricTimestamp = Regex("""\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?]""")

private fun parseLyrics(raw: String): List<LyricLine> {
    val timed = raw.lines().flatMap { line ->
        val matches = lyricTimestamp.findAll(line).toList()
        if (matches.isEmpty()) emptyList()
        else {
            val text = line.substring(matches.last().range.last + 1).trim()
            if (text.isBlank() || text.startsWith("[")) emptyList()
            else matches.map { match ->
                val fraction = match.groupValues[3].padEnd(3, '0').take(3).toIntOrNull() ?: 0
                LyricLine(match.groupValues[1].toInt() * 60_000 + match.groupValues[2].toInt() * 1_000 + fraction, text)
            }
        }
    }.sortedBy { it.timeMs }
    if (timed.isNotEmpty()) return timed
    return raw.lines().mapNotNull { it.trim().takeIf(String::isNotBlank) }.map { LyricLine(0, it) }
}

private fun formatTime(milliseconds: Int): String {
    val seconds = (milliseconds.coerceAtLeast(0) / 1_000)
    return "%d:%02d".format(seconds / 60, seconds % 60)
}

internal const val SEARCH_HISTORY_LIMIT = 10

internal fun addSearchHistory(history: List<String>, query: String): List<String> {
    val text = query.trim()
    if (text.isBlank()) return history.take(SEARCH_HISTORY_LIMIT)
    return listOf(text) + history.filterNot { it.equals(text, ignoreCase = true) }.take(SEARCH_HISTORY_LIMIT - 1)
}

internal fun removeSearchHistory(history: List<String>, query: String): List<String> =
    history.filterNot { it == query }.take(SEARCH_HISTORY_LIMIT)

private fun readSearchHistory(prefs: SharedPreferences): List<String> = runCatching {
    val array = JSONArray(prefs.getString("searchHistory", "[]"))
    (0 until array.length()).mapNotNull { index -> array.optString(index).trim().takeIf(String::isNotBlank) }
        .distinctBy { it.lowercase() }
        .take(SEARCH_HISTORY_LIMIT)
}.getOrDefault(emptyList())

class MusicViewModel(app: Application) : AndroidViewModel(app) {
    private val application = app as MusicApp
    val downloads = application.downloads
    private val prefs = app.getSharedPreferences("settings", android.content.Context.MODE_PRIVATE)
    val ui = MutableStateFlow(SearchUi())
    val tree = MutableStateFlow(prefs.getString("tree", "").orEmpty())
    val treeName = MutableStateFlow(prefs.getString("treeName", "下载/MusicDL").orEmpty())
    val searchHistory = MutableStateFlow(readSearchHistory(prefs))
    val dialog = MutableStateFlow("")
    val player = MutableStateFlow(PlayerUi())
    private var search: Job? = null
    private var playerJob: Job? = null
    private var progressJob: Job? = null
    private var playerMedia: MediaPlayer? = null
    private var playerToken: String? = null
    private val pages = mutableMapOf<Int, SearchPage>()
    private var query = ""
    private var revision = 0
    fun keyword(value: String) { ui.update { it.copy(keyword = value) } }
    fun source(source: Source) {
        closePlayer()
        search?.cancel(); revision++; pages.clear(); query = ""
        ui.update { SearchUi(keyword = it.keyword, source = source) }
    }
    fun quality(quality: Quality) { closePlayer(); ui.update { it.copy(quality = quality) } }
    fun select(key: String) { ui.update { it.copy(selected = if (key in it.selected) it.selected - key else it.selected + key) } }
    fun all() { ui.update { it.copy(selected = if (it.selected.size == it.result.songs.size) emptySet() else it.result.songs.map { s -> s.key }.toSet()) } }
    fun cancelSearch() { revision++; search?.cancel(); ui.update { it.copy(busy = false, error = "搜索已停止") } }
    private fun saveSearchHistory(items: List<String>) {
        prefs.edit().putString("searchHistory", JSONArray(items).toString()).apply()
    }
    fun removeSearchHistory(query: String) {
        val updated = removeSearchHistory(searchHistory.value, query)
        searchHistory.value = updated
        saveSearchHistory(updated)
    }
    fun clearSearchHistory() {
        searchHistory.value = emptyList()
        prefs.edit().remove("searchHistory").apply()
    }
    fun search(page: Int = 1) {
        val snapshot = ui.value
        val text = if (page == 1) snapshot.keyword.trim() else query
        if (text.isEmpty() || page !in 1..5) return
        search?.cancel()
        val ticket = ++revision
        if (page == 1) {
            query = text
            pages.clear()
            searchHistory.value = addSearchHistory(searchHistory.value, text)
            saveSearchHistory(searchHistory.value)
        }
        pages[page]?.let { cached -> ui.update { it.copy(page = page, result = cached, selected = emptySet(), busy = false, error = "", searched = true) }; return }
        ui.update { it.copy(busy = true, error = "", selected = emptySet()) }
        search = viewModelScope.launch {
            val started = System.currentTimeMillis()
            try {
                val result = application.providers.search(snapshot.source, text, page)
                if (ticket != revision) return@launch
                pages[page] = result
                ui.update { it.copy(page = page, result = result, busy = false, searched = true, elapsed = System.currentTimeMillis() - started) }
            } catch (_: CancellationException) { }
            catch (e: Exception) { if (ticket == revision) ui.update { it.copy(busy = false, searched = true, error = e.message.orEmpty().take(180)) } }
        }
    }
    fun download() {
        val snapshot = ui.value
        val songs = snapshot.result.songs.filter { it.key in snapshot.selected }
        try {
            val count = downloads.enqueue(songs, snapshot.quality, tree.value)
            dialog.value = if (count == 0) "所选歌曲已在下载中" else "已添加 $count 首到下载任务"
            ui.update { it.copy(selected = emptySet()) }
        } catch (e: Exception) { dialog.value = e.message.orEmpty() }
    }
    fun downloadCurrent() {
        val song = player.value.song ?: return
        try {
            val count = downloads.enqueue(listOf(song), ui.value.quality, tree.value)
            dialog.value = if (count == 0) "所选歌曲已在下载中" else "已添加 $count 首到下载任务"
        } catch (e: Exception) { dialog.value = e.message.orEmpty() }
    }
    fun openPlayer(song: Song) {
        closePlayer()
        val token = song.key
        val quality = ui.value.quality
        playerToken = token
        player.value = PlayerUi(song = song, visible = true, loading = true)
        playerJob = viewModelScope.launch {
            try {
                val link = application.providers.resolve(song, quality)
                if (playerToken != token) return@launch
                coroutineScope {
                    val lyric = async { application.providers.lyric(song, link.lyric) }
                    val cover = async { loadCover(link.cover.ifBlank { song.cover }) }
                    val lyricText = lyric.await()
                    player.update { it.copy(lyrics = parseLyrics(lyricText), cover = cover.await()) }
                }
                if (playerToken != token) return@launch
                val media = MediaPlayer()
                playerMedia = media
                media.setAudioStreamType(AudioManager.STREAM_MUSIC)
                val referer = when (song.source) {
                    Source.QQ -> "https://y.qq.com/"
                    Source.KUWO -> "https://www.kuwo.cn/"
                    Source.QIANQIAN -> "https://music.91q.com/player"
                    else -> "https://music.163.com/"
                }
                media.setDataSource(getApplication(), Uri.parse(link.url), hashMapOf(
                    "User-Agent" to "Mozilla/5.0 MusicDL/1.0 Android",
                    "Referer" to referer
                ))
                media.setOnPreparedListener {
                    if (playerToken != token) media.release()
                    else {
                        player.update { it.copy(loading = false, playing = true, error = "", positionMs = 0, durationMs = media.duration.coerceAtLeast(0)) }
                        media.start()
                        startProgress(token)
                    }
                }
                media.setOnCompletionListener {
                    if (playerToken == token) player.update { it.copy(loading = false, playing = false, positionMs = it.durationMs) }
                }
                media.setOnErrorListener { _, _, _ ->
                    if (playerToken == token) {
                        releaseMedia()
                        player.update { it.copy(loading = false, playing = false, error = "播放失败，当前音质可能暂不可用") }
                    }
                    true
                }
                media.prepareAsync()
            } catch (_: CancellationException) {
                if (playerToken == token) closePlayer()
            } catch (e: Exception) {
                if (playerToken == token) {
                    releaseMedia()
                    player.update {
                        it.copy(loading = false, playing = false, error = e.message.orEmpty().ifBlank { "无法获取播放地址" }.take(180))
                    }
                }
            }
        }
    }
    private suspend fun loadCover(url: String): Bitmap? {
        if (!url.startsWith("http://") && !url.startsWith("https://")) return null
        return try {
            val bytes = application.providers.net.bytes(application.providers.net.request(url).build(), 6 * 1024 * 1024)
            withContext(Dispatchers.Default) { BitmapFactory.decodeByteArray(bytes, 0, bytes.size) }
        } catch (_: CancellationException) {
            throw CancellationException()
        } catch (_: Exception) {
            null
        }
    }
    private fun releaseMedia() {
        playerMedia?.runCatching { if (isPlaying) stop() }
        playerMedia?.release()
        playerMedia = null
    }
    private fun startProgress(token: String) {
        progressJob?.cancel()
        progressJob = viewModelScope.launch {
            while (playerToken == token) {
                val media = playerMedia
                if (media != null) try {
                    val position = media.currentPosition.coerceAtLeast(0)
                    val duration = media.duration.coerceAtLeast(0)
                    player.update { it.copy(positionMs = position, durationMs = duration) }
                } catch (_: IllegalStateException) { }
                delay(250)
            }
        }
    }
    fun togglePlayback() {
        val media = playerMedia
        if (media == null) {
            player.value.song?.let(::openPlayer)
            return
        }
        try {
            if (media.isPlaying) {
                media.pause()
                player.update { it.copy(playing = false) }
            } else {
                media.start()
                player.update { it.copy(playing = true, error = "") }
            }
        } catch (_: IllegalStateException) {
            player.update { it.copy(playing = false, error = "播放器状态不可用，请重新播放") }
        }
    }
    fun seekTo(positionMs: Int) {
        val media = playerMedia ?: return
        val target = positionMs.coerceIn(0, player.value.durationMs.coerceAtLeast(0))
        try {
            media.seekTo(target)
            player.update { it.copy(positionMs = target) }
        } catch (_: IllegalStateException) { }
    }
    fun stopPlayback() {
        playerToken = null
        playerJob?.cancel()
        playerJob = null
        progressJob?.cancel()
        progressJob = null
        releaseMedia()
        player.value = PlayerUi()
    }
    fun hidePlayer() {
        if (player.value.song != null) player.update { it.copy(visible = false) }
    }
    fun showPlayer() {
        if (player.value.song != null) player.update { it.copy(visible = true) }
    }
    fun closePlayer() {
        playerToken = null
        playerJob?.cancel()
        playerJob = null
        progressJob?.cancel()
        progressJob = null
        releaseMedia()
        if (player.value.song != null) player.value = PlayerUi()
    }
    fun retry(task: DownloadTask) { try { downloads.retry(task.id) } catch (e: Exception) { dialog.value = e.message.orEmpty() } }
    fun setTree(uri: Uri?, name: String = "下载/MusicDL") {
        tree.value = uri?.toString().orEmpty(); treeName.value = name
        prefs.edit().putString("tree", tree.value).putString("treeName", name).apply()
    }
    override fun onCleared() {
        closePlayer()
        super.onCleared()
    }
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val model = ViewModelProvider(this)[MusicViewModel::class.java]
        setContent { MusicTheme { MusicScreen(model) } }
    }
}

@Composable internal fun MusicScreen(model: MusicViewModel) {
    val ui by model.ui.collectAsStateWithLifecycle()
    val tasks by model.downloads.tasks.collectAsStateWithLifecycle()
    val treeName by model.treeName.collectAsStateWithLifecycle()
    val searchHistory by model.searchHistory.collectAsStateWithLifecycle()
    val dialog by model.dialog.collectAsStateWithLifecycle()
    val player by model.player.collectAsStateWithLifecycle()
    val active = tasks.count { it.state.active }
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val context = LocalContext.current
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) try {
            context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
            model.setTree(uri, androidx.documentfile.provider.DocumentFile.fromTreeUri(context, uri)?.name ?: "自选目录")
        } catch (_: Exception) { model.dialog.value = "无法获取目录权限，请重新选择" }
    }
    val download: () -> Unit = {
        if (Build.VERSION.SDK_INT >= 33 && context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED)
            permission.launch(Manifest.permission.POST_NOTIFICATIONS)
        model.download()
    }
    val playerVisible = player.song != null && player.visible
    BackHandler(enabled = playerVisible) { model.hidePlayer() }
    if (playerVisible) PlayerScreen(player, model)
    else Box(Modifier.fillMaxSize()) {
        Scaffold(containerColor = MaterialTheme.colorScheme.background,
            topBar = {
                Row(Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = 20.dp, vertical = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(painterResource(R.drawable.ic_musicdl), null, Modifier.size(36.dp), tint = Color.Unspecified)
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text("MusicDLer", fontSize = 23.sp, fontWeight = FontWeight.Bold)
                        Text(if (tab == 0) "音乐搜索" else if (tab == 1) "下载任务" else "偏好设置", fontSize = 12.sp, color = Muted)
                    }
                }
            }, bottomBar = {
                NavigationBar(containerColor = MaterialTheme.colorScheme.surface) {
                    listOf("搜索", "下载", "设置").forEachIndexed { index, label ->
                        NavigationBarItem(selected = tab == index, onClick = { tab = index }, icon = {
                            BadgedBox(badge = { if (index == 1 && active > 0) Badge { Text("$active") } }) {
                                Icon(when (index) { 0 -> Icons.Default.Search; 1 -> Icons.Default.List; else -> Icons.Default.Settings }, label)
                            }
                        }, label = { Text(label) })
                    }
                }
            }) { insets ->
            Box(Modifier.padding(insets).imePadding().fillMaxSize()) {
                when (tab) {
                    0 -> SearchScreen(ui, model, download, searchHistory)
                    1 -> TaskScreen(tasks, model)
                    else -> SettingsScreen(treeName, { picker.launch(null) }, { model.setTree(null) })
                }
            }
        }
        if (player.song != null) {
            MiniPlayer(player, model, Modifier.align(Alignment.TopEnd).statusBarsPadding().padding(end = 16.dp, top = 8.dp))
        }
    }
    if (dialog.isNotEmpty()) AlertDialog(onDismissRequest = { model.dialog.value = "" },
        modifier = Modifier.solidDialogModifier(), containerColor = MaterialTheme.colorScheme.surface, tonalElevation = 0.dp, shape = RoundedCornerShape(24.dp),
        title = { Text(if (dialog.startsWith("已添加")) "已加入下载" else "提示") }, text = { Text(dialog) },
        confirmButton = { TextButton(onClick = { model.dialog.value = "" }) { Text("确定") } },
        dismissButton = { if (dialog.startsWith("已添加")) TextButton(onClick = { model.dialog.value = ""; model.closePlayer(); tab = 1 }) { Text("查看任务") } })
}

@Composable private fun MiniPlayer(state: PlayerUi, model: MusicViewModel, modifier: Modifier = Modifier) {
    val transition = rememberInfiniteTransition(label = "mini-player-rotation")
    val animatedAngle by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(animation = tween(8_000, easing = LinearEasing), repeatMode = RepeatMode.Restart),
        label = "mini-player-angle"
    )
    val angle = if (state.playing) animatedAngle else 0f
    Box(
        modifier.size(48.dp).clip(CircleShape).background(MaterialTheme.colorScheme.surface)
            .clickable { model.showPlayer() },
        contentAlignment = Alignment.Center
    ) {
        if (state.cover != null) {
            Image(state.cover.asImageBitmap(), "打开播放器 ${state.song?.title.orEmpty()}", Modifier.fillMaxSize().rotate(angle))
        } else {
            Icon(Icons.Default.PlayArrow, "打开播放器 ${state.song?.title.orEmpty()}", Modifier.size(24.dp), tint = MaterialTheme.colorScheme.primary)
        }
        if (state.loading) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
    }
}

@Composable private fun <T> Choice(label: String, current: T, options: List<T>, name: (T) -> String, modifier: Modifier = Modifier, choose: (T) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box(modifier) {
        Surface(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth().frostedGlassCard(RoundedCornerShape(8.dp)), shape = RoundedCornerShape(8.dp), color = Color.Transparent) {
            Row(Modifier.fillMaxWidth().padding(start = 12.dp, end = 8.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(label, style = MaterialTheme.typography.labelSmall, color = Muted)
                    Text(name(current), style = MaterialTheme.typography.bodyMedium, maxLines = 2)
                }
                Icon(Icons.Default.ArrowDropDown, "选择$label", tint = Muted)
            }
        }
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            options.forEach { option -> DropdownMenuItem(text = { Text(name(option)) }, onClick = { expanded = false; choose(option) },
                trailingIcon = { if (current == option) Icon(Icons.Default.Check, null, tint = MaterialTheme.colorScheme.primary) }) }
        }
    }
}

@Composable private fun SearchScreen(ui: SearchUi, model: MusicViewModel, download: () -> Unit, history: List<String>) {
    val keyboard = LocalSoftwareKeyboardController.current
    val showHistory = history.isNotEmpty() && ui.result.songs.isEmpty() && ui.keyword.isBlank() && !ui.busy
    Column(Modifier.fillMaxSize()) {
        Column(Modifier.padding(horizontal = 16.dp).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(value = ui.keyword, onValueChange = model::keyword, modifier = Modifier.weight(1f),
                    placeholder = { Text("歌曲 / 歌手") }, singleLine = true,
                    leadingIcon = { Icon(Icons.Default.Search, null) }, keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { keyboard?.hide(); model.search() }))
                FilledTonalIconButton(onClick = { keyboard?.hide(); model.search() }, enabled = ui.keyword.isNotBlank() && !ui.busy, modifier = Modifier.size(52.dp)) { Icon(Icons.Default.Search, "搜索") }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Choice("音乐源", ui.source, Source.entries, { it.label }, Modifier.weight(1f), model::source)
                Choice("下载音质", ui.quality, Quality.options(ui.source), { it.label }, Modifier.weight(1f), model::quality)
            }
        }
        if (!showHistory) {
            Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 8.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("歌曲列表", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                if (ui.result.songs.isNotEmpty()) {
                    Text("已选 ${ui.selected.size}", style = MaterialTheme.typography.labelMedium, color = Muted)
                    TextButton(onClick = model::all) { Text(if (ui.selected.size == ui.result.songs.size) "取消选择" else "全选本页") }
                }
            }
        }
        if (ui.busy) {
            Row(Modifier.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("正在搜索…", Modifier.weight(1f), color = Muted, style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = model::cancelSearch) { Icon(Icons.Default.Close, null, Modifier.size(16.dp)); Text("停止搜索") }
            }
            LinearProgressIndicator(Modifier.fillMaxWidth())
        }
        if (ui.error.isNotEmpty()) Text(ui.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(16.dp))
        Box(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 12.dp)) {
            if (ui.result.songs.isEmpty()) {
                if (showHistory) {
                    SearchHistory(history, model, keyboard)
                } else {
                    Column(Modifier.align(Alignment.Center).padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Icon(Icons.Default.Search, null, Modifier.size(40.dp), tint = Muted)
                        Text(if (ui.busy) "正在搜索…" else if (ui.searched) "暂无歌曲" else "搜索歌曲", color = Muted)
                    }
                }
            } else LazyColumn(Modifier.fillMaxSize()) {
                items(ui.result.songs, key = { it.key }) { song ->
                    Row(Modifier.fillMaxWidth().background(if (song.key in ui.selected) MaterialTheme.colorScheme.primaryContainer else Color.Transparent)
                        .clickable { model.select(song.key) }.padding(end = 14.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(checked = song.key in ui.selected, onCheckedChange = { model.select(song.key) })
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(song.title, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.Medium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                            Text(listOf(song.artist, song.album).filter { it.isNotBlank() }.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = Muted, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        }
                        IconButton(onClick = { model.openPlayer(song) }) {
                            Icon(Icons.Default.PlayArrow, "播放歌曲", tint = MaterialTheme.colorScheme.primary)
                        }
                    }
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(.6f), modifier = Modifier.padding(start = 48.dp, end = 14.dp))
                }
            }
        }
        Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(if (ui.result.total > 0) "最多 ${ui.result.total} 首" else "", color = Muted, style = MaterialTheme.typography.labelSmall, modifier = Modifier.weight(1f))
            IconButton(onClick = { model.search(ui.page - 1) }, enabled = !ui.busy && ui.page > 1) { Icon(Icons.Default.KeyboardArrowLeft, "上一页") }
            Text("${ui.page} / ${ui.result.pages}", style = MaterialTheme.typography.labelMedium, color = Muted)
            IconButton(onClick = { model.search(ui.page + 1) }, enabled = !ui.busy && ui.page < ui.result.pages) { Icon(Icons.Default.KeyboardArrowRight, "下一页") }
        }
        Button(onClick = download, enabled = ui.selected.isNotEmpty(), shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, bottom = 12.dp).heightIn(min = 48.dp)) {
            Icon(Icons.Default.Add, null); Spacer(Modifier.width(8.dp)); Text(if (ui.selected.isEmpty()) "下载选中歌曲" else "下载选中歌曲 (${ui.selected.size})")
        }
    }
}

@Composable private fun SearchHistory(history: List<String>, model: MusicViewModel, keyboard: SoftwareKeyboardController?) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 4.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("搜索历史", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            TextButton(onClick = model::clearSearchHistory) { Text("全部清空") }
        }
        history.forEach { query ->
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.surfaceVariant)
                    .clickable { keyboard?.hide(); model.keyword(query); model.search() }
                    .padding(start = 12.dp, end = 4.dp, top = 2.dp, bottom = 2.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(Icons.Default.History, null, Modifier.size(20.dp), tint = Muted)
                Text(query, Modifier.weight(1f).padding(horizontal = 10.dp), maxLines = 1, overflow = TextOverflow.Ellipsis)
                IconButton(onClick = { model.removeSearchHistory(query) }) {
                    Icon(Icons.Default.Close, "删除历史记录 $query", tint = Muted)
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable private fun PlayerScreen(state: PlayerUi, model: MusicViewModel) {
    val song = state.song ?: return
    val duration = state.durationMs.coerceAtLeast(1)
    var sliderPosition by remember(song.key) { mutableFloatStateOf(0f) }
    var dragging by remember(song.key) { mutableStateOf(false) }
    LaunchedEffect(state.positionMs, dragging) {
        if (!dragging) sliderPosition = state.positionMs.toFloat()
    }
    Column(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
        Row(Modifier.fillMaxWidth().statusBarsPadding().padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = model::hidePlayer) { Icon(Icons.Default.ArrowBack, "返回歌曲列表") }
            Text("正在播放", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
            IconButton(onClick = model::downloadCurrent) { Icon(Icons.Default.Download, "按当前音质下载") }
        }
        Spacer(Modifier.height(18.dp))
        Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
            if (state.cover != null) Image(state.cover.asImageBitmap(), "${song.title}封面", Modifier.size(280.dp).clip(RoundedCornerShape(18.dp)))
            else Surface(Modifier.size(280.dp), shape = RoundedCornerShape(18.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                Box(contentAlignment = Alignment.Center) { Icon(Icons.Default.PlayArrow, null, Modifier.size(84.dp), tint = Muted) }
            }
        }
        Spacer(Modifier.height(20.dp))
        Text(song.title, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Text(listOf(song.artist, song.album).filter { it.isNotBlank() }.joinToString(" · "), color = Muted, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Spacer(Modifier.height(14.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically) {
            FilledIconButton(onClick = model::togglePlayback, modifier = Modifier.size(64.dp)) {
                Icon(if (state.playing) Icons.Default.Pause else Icons.Default.PlayArrow, if (state.playing) "暂停播放" else "继续播放", Modifier.size(32.dp))
            }
        }
        Spacer(Modifier.height(10.dp))
        Slider(value = sliderPosition.coerceIn(0f, duration.toFloat()), valueRange = 0f..duration.toFloat(), onValueChange = {
            dragging = true
            sliderPosition = it
        }, onValueChangeFinished = {
            dragging = false
            model.seekTo(sliderPosition.toInt())
        }, enabled = state.durationMs > 0, modifier = Modifier.fillMaxWidth().height(24.dp),
            track = { sliderState ->
                SliderDefaults.Track(sliderState = sliderState, modifier = Modifier.height(2.dp), thumbTrackGapSize = 0.dp)
            })
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(formatTime(if (dragging) sliderPosition.toInt() else state.positionMs), style = MaterialTheme.typography.labelSmall, color = Muted)
            Spacer(Modifier.weight(1f))
            Text(formatTime(state.durationMs), style = MaterialTheme.typography.labelSmall, color = Muted)
        }
        if (state.loading) {
            Spacer(Modifier.height(12.dp))
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text("正在准备播放…", color = Muted, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 6.dp))
        }
        if (state.error.isNotBlank()) Text(state.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 10.dp))
        Spacer(Modifier.height(22.dp))
        Text("歌词", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 18.dp, bottom = 8.dp))
        if (state.lyrics.isEmpty()) {
            Text("暂无歌词", style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(bottom = 28.dp))
        } else {
            val current = state.lyrics.indexOfLast { it.timeMs <= state.positionMs }.coerceAtLeast(0)
            val first = (current - 1).coerceAtLeast(0)
            val last = (current + 2).coerceAtMost(state.lyrics.lastIndex)
            Column(verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.padding(bottom = 28.dp)) {
                (first..last).forEach { index ->
                    Text(state.lyrics[index].text, style = MaterialTheme.typography.bodyLarge, lineHeight = 28.sp,
                        fontWeight = if (index == current) FontWeight.Bold else FontWeight.Normal,
                        color = if (index == current) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}

@Composable private fun TaskScreen(tasks: List<DownloadTask>, model: MusicViewModel) {
    val context = LocalContext.current
    val active = tasks.count { it.state.active }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("进行中 $active / 10", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            if (active > 0) Button(onClick = model.downloads::cancelAll, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error), shape = RoundedCornerShape(6.dp)) {
                Icon(Icons.Default.Close, null, Modifier.size(18.dp)); Spacer(Modifier.width(4.dp)); Text("停止全部")
            } else TextButton(onClick = model.downloads::clearFinished, enabled = tasks.isNotEmpty()) { Text("清空记录") }
        }
        if (tasks.isEmpty()) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { Text("暂无下载任务", color = Muted) }
        else LazyColumn(contentPadding = PaddingValues(start = 12.dp, end = 12.dp, bottom = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(tasks, key = { it.id }) { task ->
                Card(modifier = Modifier.frostedGlassCard(), shape = RoundedCornerShape(16.dp), colors = CardDefaults.cardColors(containerColor = Color.Transparent)) {
                    Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(task.song.title, style = MaterialTheme.typography.titleSmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                Text("${task.song.artist} · ${task.song.source.label}", style = MaterialTheme.typography.bodySmall, color = Muted, maxLines = 2)
                            }
                            if (task.state.active && task.state != TaskState.SAVING) IconButton(onClick = { model.downloads.cancel(task.id) }) { Icon(Icons.Default.Close, "停止 ${task.song.title}", tint = MaterialTheme.colorScheme.error) }
                            else if (task.state == TaskState.SUCCESS) IconButton(onClick = {
                                try { context.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(task.uri), "audio/*").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)) }
                                catch (_: Exception) { model.dialog.value = "没有可打开此音频的应用" }
                            }) { Icon(Icons.Default.PlayArrow, "打开歌曲", tint = MaterialTheme.colorScheme.primary) }
                            else if (!task.state.active) IconButton(onClick = { model.retry(task) }) { Icon(Icons.Default.Refresh, "重试 ${task.song.title}", tint = MaterialTheme.colorScheme.primary) }
                        }
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                            val color = when (task.state) { TaskState.SUCCESS -> Good; TaskState.FAILED -> MaterialTheme.colorScheme.error; else -> Muted }
                            if (task.state == TaskState.SUCCESS) Icon(Icons.Default.Check, null, Modifier.size(16.dp), tint = color)
                            Text(task.state.label, color = color, style = MaterialTheme.typography.labelMedium)
                            Text(task.qualityText, modifier = Modifier.weight(1f), color = Muted, style = MaterialTheme.typography.labelSmall)
                        }
                        Text(task.message, style = MaterialTheme.typography.bodySmall, color = Muted)
                        if (task.state.active) {
                            if (task.progress == null) LinearProgressIndicator(Modifier.fillMaxWidth())
                            else LinearProgressIndicator(progress = { task.progress }, modifier = Modifier.fillMaxWidth())
                        }
                    }
                }
            }
        }
    }
}

@Composable private fun SettingsScreen(treeName: String, choose: () -> Unit, reset: () -> Unit) {
    val context = LocalContext.current
    var showLicenses by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().padding(20.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Text("下载位置", style = MaterialTheme.typography.titleMedium)
        Text(treeName, style = MaterialTheme.typography.bodyMedium, color = Muted)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = choose) { Icon(Icons.Default.Edit, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text("选择目录") }
            TextButton(onClick = reset) { Text("恢复默认") }
        }
        HorizontalDivider()
        Text("MusicDLer Android", style = MaterialTheme.typography.titleMedium)
        Text("版本 ${BuildConfig.VERSION_NAME}", style = MaterialTheme.typography.bodySmall, color = Muted)
        TextButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/stephenwang1011/MusicDLer"))) }) { Text("开源项目") }
        TextButton(onClick = { showLicenses = true }) { Text("开源许可") }
    }
    if (showLicenses) {
        val text = remember { context.assets.list("licenses").orEmpty().sorted().joinToString("\n\n") { name ->
            context.assets.open("licenses/$name").bufferedReader().use { it.readText() }
        } }
        AlertDialog(onDismissRequest = { showLicenses = false }, modifier = Modifier.solidDialogModifier(),
            containerColor = MaterialTheme.colorScheme.surface, tonalElevation = 0.dp, shape = RoundedCornerShape(24.dp),
            title = { Text("开源许可") }, text = {
                Text(text, style = MaterialTheme.typography.bodySmall, modifier = Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState()))
            }, confirmButton = { TextButton(onClick = { showLicenses = false }) { Text("关闭") } })
    }
}
