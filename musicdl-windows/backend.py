"""Run the upstream musicdl engine outside the GUI process."""

import contextlib
import errno
import os
from pathlib import Path
import shutil
import time
import traceback

from quality_options import BITRATE_RANGES, LOSSLESS_LEVELS, QUALITIES, SOURCE_LEVELS, fallback_levels, quality_label

SOURCES = {
    "网易云音乐": "NeteaseMusicClient",
    "QQ 音乐": "QQMusicClient",
    "咪咕音乐": "MiguMusicClient",
    "酷我音乐": "KuwoMusicClient",
    "千千音乐": "QianqianMusicClient",
}
NETEASE = "NeteaseMusicClient"
NETWORK_TIMEOUT = (4, 10)
MAX_SEARCH_PAGES = 5


def _netease_catalog(keyword, count, page=None):
    import requests

    with requests.post(
        "https://music.163.com/api/cloudsearch/pc",
        data={"s": keyword, "type": 1, "limit": count, "offset": ((page or 1) - 1) * count},
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://music.163.com/"},
        timeout=NETWORK_TIMEOUT,
    ) as response:
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise RuntimeError("网易云搜索接口返回错误，请稍后重试")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("songs", []), list):
        raise RuntimeError("网易云搜索结果格式异常")
    songs, seen = [], set()
    for raw in result.get("songs", []):
        if not isinstance(raw, dict) or not raw.get("id") or not raw.get("name") or raw["id"] in seen:
            continue
        seen.add(raw["id"])
        seconds = max(0, int(raw.get("dt") or 0) // 1000)
        artists = raw.get("ar") if isinstance(raw.get("ar"), list) else []
        album = raw.get("al") if isinstance(raw.get("al"), dict) else {}
        songs.append({
            "source": NETEASE, "identifier": str(raw["id"]), "song_name": raw["name"],
            "singers": ", ".join(str(artist["name"]) for artist in artists if isinstance(artist, dict) and artist.get("name")),
            "album": album.get("name", ""), "cover_url": album.get("picUrl"),
            "duration_s": seconds, "duration": f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}",
            "ext": None, "file_size": None, "needs_resolution": True, "raw_data": {"search": raw},
        })
        if len(songs) == count:
            break
    if page is None:
        return songs
    from source_adapters import page_result
    return page_result(songs, len(result.get("songs", [])), result.get("songCount"), page, count)


def run_job(request, events):
    try:
        with open(os.devnull, "w", encoding="utf-8") as null:
            with contextlib.redirect_stdout(null), contextlib.redirect_stderr(null):
                if request["kind"] == "search":
                    _search(request, events)
                elif request["kind"] == "download":
                    _download(request, events)
                elif request["kind"] == "preview":
                    _preview(request, events)
                else:
                    raise ValueError("未知任务")
    except Exception as exc:
        events.put({"type": "error", "message": str(exc), "details": traceback.format_exc()})


class EngineLogger:
    def __init__(self):
        self.errors = []

    def error(self, message, disable_print=False):
        self.errors.append(str(message))

    def info(self, message, disable_print=False):
        pass

    debug = warning = info


def _client(sources, count=20, cache_dir="data/cache", logger=None):
    from musicdl.musicdl import MusicClient

    if not sources or any(source not in SOURCES.values() for source in sources):
        raise ValueError("不支持的音乐源")
    client = MusicClient(
        music_sources=sources,
        init_music_clients_cfg={source: {
            "search_size_per_source": count,
            "search_size_per_page": min(count, 10),
            "work_dir": str(cache_dir),
            "max_retries": 2,
            **({"logger_handle": logger} if logger else {}),
        } for source in sources},
    )
    if logger:
        client.logger_handle = logger
        for engine in client.music_clients.values():
            engine.logger_handle = logger
    for engine in client.music_clients.values():
        for name in ("get", "post"):
            original = getattr(engine, name)

            def bounded_request(url, _method=original, **kwargs):
                if kwargs.get("timeout") is None:
                    kwargs["timeout"] = NETWORK_TIMEOUT
                return _method(url, **kwargs)

            setattr(engine, name, bounded_request)
    return client


def _search(request, events):
    started = time.perf_counter()
    count = int(request["count"])
    if not 1 <= count <= 100:
        raise ValueError("结果数量应在 1 到 100 之间")
    page = int(request["page"]) if request.get("page") is not None else None
    if page is not None and page < 1:
        raise ValueError("页码应大于 0")
    if page is not None and page > MAX_SEARCH_PAGES:
        raise ValueError(f"最多展示前 {MAX_SEARCH_PAGES} 页结果")
    keyword = request["keyword"].strip()
    if not keyword:
        raise ValueError("请输入歌曲名或歌手")
    source = request["source"]
    if source not in SOURCES.values():
        raise ValueError("不支持的音乐源")
    if source == NETEASE:
        result = _netease_catalog(keyword, count, page)
    else:
        from source_adapters import catalog

        engine = _client([source], count * (page or 1), request["cache_dir"], EngineLogger()).music_clients[source]
        result = catalog(engine, keyword, count, page=page)
    result = {"songs": result} if page is None else {**result, "page": page, "has_more": bool(result.get("has_more")) and page < MAX_SEARCH_PAGES}
    events.put({"type": "search_done", **result, "elapsed_seconds": round(time.perf_counter() - started, 3)})


def _quality_matches(song, level):
    if not song.with_valid_download_url:
        return False
    reported = song.raw_data.get("quality")
    provider_level = None
    download = song.raw_data.get("download", {})
    if isinstance(download, dict):
        details = download.get("data", download)
        if isinstance(details, list):
            details = details[0] if details else {}
        if isinstance(details, dict):
            provider_level = details.get("level") or details.get("quality")
            reported = provider_level or reported
    if song.source == NETEASE and level in {"jyeffect", "jymaster"} and provider_level != level:
        return False
    if reported in QUALITIES.values() and reported != level:
        return False
    extension = (song.ext or "").lower()
    if level in LOSSLESS_LEVELS:
        if extension not in {"flac", "wav", "alac", "m4a"}:
            return False
        # Reject obvious Hi-Res-sized files before downloading in CD-quality mode.
        if level == "lossless" and song.file_size_bytes and song.duration_s:
            if song.file_size_bytes * 8 / song.duration_s > 1_800_000:
                return False
    elif extension not in {"mp3", "m4a", "aac", "ogg", "opus"}:
        return False
    if level.startswith("aac") or (level == "higher" and song.source == "QQMusicClient"):
        return extension in {"m4a", "aac"}
    if level.startswith("ogg"):
        return extension == "ogg"
    return True


def _resolve_netease(engine, row, level, accept=None):
    from musicdl.modules.sources import netease
    from musicdl.modules import SongInfo

    raw = row.get("raw_data", {}).get("search")
    if not isinstance(raw, dict) or not raw.get("id"):
        raise ValueError("歌曲信息不完整，请重新搜索")
    original_levels = netease.MUSIC_QUALITIES
    original_parsers = {}

    def matches(candidate):
        return _quality_matches(candidate, level) and (accept is None or accept(candidate))

    # The worker is isolated and resolves one song at a time. Keep upstream's
    # fallback order, but reject a provider that returns another quality tier.
    try:
        netease.MUSIC_QUALITIES = [level]
        for name in dir(engine):
            if name.startswith("_parsewith") and name.endswith("api"):
                original = getattr(engine, name)
                original_parsers[name] = original

                def quality_checked(*args, _parser=original, **kwargs):
                    candidate = _parser(*args, **kwargs)
                    return candidate if matches(candidate) else SongInfo(source=NETEASE)

                setattr(engine, name, quality_checked)
        try:
            candidate = engine._parsewithofficialapiv1(raw)
            if not matches(candidate):
                candidate = SongInfo(source=NETEASE)
        except Exception:
            candidate = SongInfo(source=NETEASE)
        if level != "higher" and not _quality_matches(candidate, level):
            candidate = engine._parsewiththirdpartapis(raw)
        if not _quality_matches(candidate, level):
            label = quality_label(level)
            raise RuntimeError(f"当前接口未提供可确认的{label}音频，可选择其他音质重试")
        candidate.raw_data["requested_quality"] = level
        return candidate
    finally:
        netease.MUSIC_QUALITIES = original_levels
        for name, parser in original_parsers.items():
            setattr(engine, name, parser)


def _resolve_song(engine, row, level, accept=None):
    if level not in SOURCE_LEVELS.get(row["source"], ()):
        raise ValueError("当前音源不支持所选音质")
    accepted = []

    def prepare(song):
        for field in ("song_name", "singers", "album", "cover_url"):
            if row.get(field):
                setattr(song, field, row[field])
        song.raw_data["search"] = row["raw_data"]["search"]
        song.raw_data["metadata"] = {**row.get("raw_data", {}).get("metadata", {}), **song.raw_data.get("metadata", {})}
        song.raw_data["requested_quality"] = level
        return song

    def checked(song):
        if accepted and accepted[0] is song:
            return True
        if accept(prepare(song)):
            accepted[:] = [song]
            return True
        return False

    if row["source"] == NETEASE:
        song = _resolve_netease(engine, row, level, accept=checked) if accept else _resolve_netease(engine, row, level)
    else:
        from source_adapters import resolve

        song = resolve(engine, row, level, accept=checked) if accept else resolve(engine, row, level)
    if not _quality_matches(song, level):
        raise RuntimeError("当前接口返回的音频格式或音质与所选档位不符")
    if accept and not checked(song):
        raise RuntimeError("当前接口返回的音频未通过实际文件校验")
    return prepare(song)


def _verify_audio_quality(path, level, expected_duration=None):
    from mutagen import File

    audio = File(path)
    if audio is None or not getattr(audio, "info", None):
        raise RuntimeError("无法读取音频编码信息，文件未保存")
    info = audio.info
    bits, rate = getattr(info, "bits_per_sample", 0) or 0, getattr(info, "sample_rate", 0) or 0
    bitrate = getattr(info, "bitrate", 0) or 0
    codec = str(getattr(info, "codec", ""))
    is_lossless = audio.__class__.__name__ in {"FLAC", "WAVE", "AIFF"} or codec in {"alac", "flac", "pcm_s16le", "pcm_s24le"}
    if level == "lossless" and (not is_lossless or bits != 16 or not 0 < rate <= 48000):
        raise RuntimeError("接口返回的音频不符合无损（16-bit、最高 48 kHz）档位，文件未保存")
    if level in {"hires", "jyeffect", "jymaster"} and not (is_lossless and (bits > 16 or rate > 48000)):
        raise RuntimeError(f"接口返回的音频未达到{quality_label(level)}档位，文件未保存")
    if level in {"migu_zq", "migu_zq24", "migu_zq32"}:
        required = {"migu_zq": None, "migu_zq24": 24, "migu_zq32": 32}[level]
        if not is_lossless or (required and bits != required):
            raise RuntimeError(f"接口返回的音频不符合{quality_label(level)}档位，文件未保存")
    if level in BITRATE_RANGES:
        lower, upper = BITRATE_RANGES[level]
        if is_lossless or not lower <= bitrate <= upper:
            raise RuntimeError(f"接口返回的音频不符合{quality_label(level)}档位，文件未保存")
    if level.startswith("aac") and not codec.startswith("mp4a"):
        raise RuntimeError("接口返回的音频并非所选 AAC 编码，文件未保存")
    if level.startswith("ogg") and audio.__class__.__name__ != "OggVorbis":
        raise RuntimeError("接口返回的音频并非所选 Ogg Vorbis 编码，文件未保存")
    duration = getattr(info, "length", None)
    if expected_duration and expected_duration > 30 and duration is not None and duration < max(expected_duration - 5, expected_duration * 0.9):
        raise RuntimeError("接口返回的音频时长不足，可能为试听片段，文件未保存")
    return {"bits": bits, "sample_rate": rate, "bitrate": bitrate, "lossless": is_lossless}


def available_path(folder, stem, extension):
    from pathvalidate import sanitize_filename

    folder = Path(folder)
    max_stem = min(110, 225 - len(str(folder.resolve())) - len(extension))
    if max_stem < 12:
        raise ValueError("保存目录路径过长，请选择较短的目录")
    stem = sanitize_filename(stem, platform="Windows")[:max_stem].rstrip(" .") or "music"
    target = folder / f"{stem}.{extension}"
    number = 2
    while target.exists() or target.with_suffix(".lrc").exists():
        target = folder / f"{stem} ({number}).{extension}"
        number += 1
    return target


@contextlib.contextmanager
def _publish_lock(path):
    if not path:
        yield
        return
    # OS file locks are released even if a download worker is terminated.
    with open(path, "a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0, 2)
            if stream.tell() == 0:
                stream.write(b"\x00")
                stream.flush()
            while True:
                stream.seek(0)
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                        raise
                    time.sleep(0.02)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _song_stem(song):
    title = song.song_name if song.song_name and song.song_name not in {"NULL", "None"} else "未知歌曲"
    artist = song.singers if song.singers and song.singers not in {"NULL", "None"} else "未知歌手"
    return f"{title}-{artist.replace(', ', '、')}"


def _download_attempt(client, row, level, output, stage, events, progress):
    from musicdl.modules import SongInfo

    ready, last_error = None, None
    tried_urls = set()

    def accept(candidate):
        nonlocal ready, last_error
        # Rejected files stay private; try the next provider at the same tier.
        if isinstance(last_error, OSError) and last_error.errno in {errno.EPERM, errno.EACCES, errno.ENOSPC}:
            return False
        if candidate.download_url:
            if candidate.download_url in tried_urls:
                return False
            tried_urls.add(candidate.download_url)
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir()
        try:
            ready = _download_candidate(client, candidate, level, output, stage, events, progress)
            return True
        except Exception as exc:
            last_error = exc
            return False

    song = SongInfo.fromdict(row)
    needs_resolution = row.get("needs_resolution") or (level and row.get("resolved_quality") != level)
    if not needs_resolution:
        if accept(song):
            return ready
        if not level:
            raise last_error
    events.put({"type": "item_start", **progress, "phase": "resolve", "quality": level})
    try:
        song = _resolve_song(client.music_clients[song.source], row, level, accept=accept)
    except Exception:
        if last_error is not None:
            raise last_error
        raise
    events.put({"type": "item_resolved", "index": progress["index"], "song": {**song.todict(), "resolved_quality": level, "needs_resolution": False}})
    return ready or _download_candidate(client, song, level, output, stage, events, progress)


def _download_candidate(client, song, level, output, stage, events, progress):
    events.put({"type": "item_start", **progress, "phase": "download", "quality": level})
    extension = (song.ext or "").lower().lstrip(".")
    if not extension.isalnum() or len(extension) > 6:
        raise ValueError("无效的音频格式")
    target = available_path(output, _song_stem(song), extension)
    song.work_dir, song._save_path = str(stage), str(stage / target.name)
    downloaded = client.music_clients[song.source].download([song], num_threadings=1, auto_supplement_song=False)
    if not downloaded:
        raise RuntimeError("音频下载失败，链接可能已失效")
    actual = Path(downloaded[0].save_path)
    if not actual.is_file() or actual.stat().st_size == 0:
        raise RuntimeError("未生成有效的音频文件")
    if level:
        song.raw_data["audio_details"] = _verify_audio_quality(actual, level, song.duration_s)
    return song, actual, target


class _PreviewEvents:
    def put(self, event):
        pass


def _convert_preview_audio(path):
    if Path(path).suffix.lower() in {".wav", ".mp3"}:
        return Path(path)
    try:
        import av
    except ImportError:
        return Path(path)
    source = Path(path)
    target = source.with_suffix(".wav")
    with av.open(str(source)) as container:
        stream = next(item for item in container.streams if item.type == "audio")
        with av.open(str(target), "w", format="wav") as output:
            output_stream = output.add_stream("pcm_s16le", rate=stream.rate or 44100)
            output_stream.layout = getattr(stream.layout, "name", None) or "stereo"
            for frame in container.decode(stream):
                for packet in output_stream.encode(frame):
                    output.mux(packet)
            for packet in output_stream.encode():
                output.mux(packet)
    source.unlink(missing_ok=True)
    return target


def _preview(request, events):
    """Resolve and fetch one selected-quality track for local playback."""
    row = request["song"]
    level = request["quality"]
    preview_dir = Path(request["preview_dir"]).resolve()
    preview_dir.mkdir(parents=True, exist_ok=True)
    try:
        client = _client([row["source"]], cache_dir=request.get("cache_dir", "data/cache"), logger=EngineLogger())
        engine = client.music_clients[row["source"]]
        song = _resolve_song(engine, row, level)
        _, actual, _ = _download_candidate(
            client, song, level, preview_dir, preview_dir, _PreviewEvents(),
            {"index": 0, "position": 1, "total": 1},
        )
        actual = _convert_preview_audio(actual)
        events.put({"type": "preview_ready", "index": request.get("index"), "path": str(actual), "key": f"{row['source']}:{row['identifier']}", "quality": level})
    except Exception:
        shutil.rmtree(preview_dir, ignore_errors=True)
        raise


def _download(request, events):
    from tagging import write_music_tags

    output = Path(request["output_dir"]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    stage = Path(request["stage_dir"]).resolve()
    stage.mkdir(parents=True, exist_ok=True)
    items = request["songs"]
    client = _client(list(dict.fromkeys(row["song"]["source"] for row in items)), cache_dir=stage)
    succeeded = failed = 0
    for position, item in enumerate(items, 1):
        index = item["index"]
        events.put({"type": "item_start", "index": index, "position": position, "total": len(items)})
        item_stage = stage / str(position)
        item_stage.mkdir()
        try:
            preferred = request.get("quality") or ("lossless" if item["song"].get("needs_resolution") else None)
            levels = fallback_levels(item["song"], preferred) if preferred else [None]
            if not levels:
                raise RuntimeError("这首歌未提供所选音质及以下可用档位（最低 128 kbps）")
            progress = {"index": index, "position": position, "total": len(items)}
            if preferred and levels[0] != preferred:
                events.put({"type": "quality_fallback", "index": index, "from": preferred, "to": levels[0], "reason": "歌曲信息未提供所选档位"})
            for attempt, level in enumerate(levels):
                attempt_stage = item_stage / (level or "original")
                attempt_stage.mkdir()
                try:
                    song, actual, target = _download_attempt(client, item["song"], level, output, attempt_stage, events, progress)
                    break
                except Exception as exc:
                    shutil.rmtree(attempt_stage, ignore_errors=True)
                    if isinstance(exc, OSError) and exc.errno in {errno.EPERM, errno.EACCES, errno.ENOSPC}:
                        raise
                    if attempt + 1 == len(levels):
                        raise RuntimeError(f"所选音质及以下档位均不可用：{exc}") from exc
                    events.put({"type": "quality_fallback", "index": index, "from": level, "to": levels[attempt + 1], "reason": str(exc)})
            events.put({"type": "item_start", "index": index, "position": position, "total": len(items), "phase": "tags"})
            tags = write_music_tags(actual, song)
            warnings = tags["warnings"]
            with _publish_lock(request.get("output_lock")):
                target = available_path(output, _song_stem(song), target.suffix.lstrip("."))
                shutil.move(str(actual), str(target))
                if song.lyric and song.lyric != "NULL":
                    try:
                        target.with_suffix(".lrc").write_text(song.lyric, encoding="utf-8")
                    except OSError:
                        warnings.append("外置歌词保存失败")
            succeeded += 1
            summary = f"；音质自动调整：{quality_label(preferred, song.source)} → {quality_label(level, song.source)}" if preferred and preferred != level else ""
            audio_details = song.raw_data.get("audio_details", {})
            if audio_details.get("lossless"):
                summary += f"；音频：{quality_label(level, song.source)} · {audio_details['bits']}-bit / {audio_details['sample_rate'] / 1000:g} kHz"
            summary += "；标签：" + "、".join(tags["written"]) if tags["written"] else ""
            events.put({"type": "item_done", "index": index, "ok": True, "path": str(target), "quality": level, "requested_quality": preferred, "audio_details": audio_details, "tags": tags, "message": summary + ("；" + "；".join(warnings) if warnings else "")})
        except Exception as exc:
            failed += 1
            events.put({"type": "item_done", "index": index, "ok": False, "message": str(exc)})
        finally:
            shutil.rmtree(item_stage, ignore_errors=True)
    events.put({"type": "download_done", "succeeded": succeeded, "failed": failed})
