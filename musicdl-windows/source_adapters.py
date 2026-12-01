"""Metadata-only catalogs and explicit quality requests for musicdl sources."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import html
from io import BytesIO
import re
import time
from types import SimpleNamespace
from urllib.parse import urlencode, urlsplit, urlunsplit

import requests

from quality_options import BITRATE_RANGES, MIGU_FORMATS, QQ_FILES, SOURCE_LEVELS

TIMEOUT = (4, 10)
QQ = "QQMusicClient"
MIGU = "MiguMusicClient"
KUWO = "KuwoMusicClient"
QIANQIAN = "QianqianMusicClient"
MAX_SEARCH_PAGES = 5


def _names(value):
    if isinstance(value, list):
        return ", ".join(str(item["name"]) for item in value if isinstance(item, dict) and item.get("name"))
    return str(value or "")


def catalog_row(source, raw):
    if not isinstance(raw, dict):
        return None
    metadata = {"date": next((raw[key] for key in ("time_public", "releaseDate", "publishDate", "publishTime", "pubDate", "PUBTIME", "releaseTime", "year") if raw.get(key)), "")}
    if source == QQ:
        album = raw.get("album") if isinstance(raw.get("album"), dict) else {}
        identifier, title = raw.get("mid") or raw.get("songmid"), raw.get("name") or raw.get("title") or raw.get("songname")
        artist, album_name = _names(raw.get("singer")), album.get("title") or album.get("name") or raw.get("albumname")
        album_mid = album.get("mid") or raw.get("albummid")
        cover = f"https://y.gtimg.cn/music/photo_new/T002R800x800M000{album_mid}.jpg" if album_mid else None
        seconds = raw.get("interval", 0)
    elif source == MIGU:
        identifier, title = raw.get("contentId"), raw.get("name") or raw.get("songName")
        artist, album_name = _names(raw.get("singers") or raw.get("singerList")), raw.get("album") or _names(raw.get("albums"))
        images = raw.get("imgItems") or []
        cover = next((item.get("img") for item in reversed(images) if isinstance(item, dict) and item.get("img")), None) or raw.get("img3") or raw.get("img2") or raw.get("img1")
        if cover and not cover.startswith("http"):
            from urllib.parse import urljoin
            cover = urljoin("https://d.musicapp.migu.cn", cover)
        seconds = raw.get("duration") or raw.get("songDuration") or 0
        metadata["lyric_url"] = raw.get("lyricUrl")
    elif source == KUWO:
        identifier = str(raw.get("MUSICRID") or raw.get("musicrid") or "").removeprefix("MUSIC_")
        title, artist = raw.get("SONGNAME") or raw.get("NAME") or raw.get("name"), raw.get("ARTIST") or raw.get("artist")
        album_name = raw.get("ALBUM") or raw.get("album")
        cover = raw.get("hts_MVPIC") or raw.get("albumpic") or raw.get("pic")
        if not cover and raw.get("web_albumpic_short"):
            cover = "https://img4.kuwo.cn/star/albumcover/" + raw["web_albumpic_short"]
        seconds = raw.get("DURATION") or raw.get("duration") or 0
    elif source == QIANQIAN:
        identifier, title = raw.get("TSID") or raw.get("assetId") or raw.get("id"), raw.get("title")
        artist, album_name, cover = _names(raw.get("artist")), raw.get("albumTitle"), raw.get("pic")
        seconds = raw.get("duration", 0)
        metadata["lyric_url"] = raw.get("lyric")
    else:
        raise ValueError("不支持的音乐源")
    if not identifier or not title:
        return None
    try:
        seconds = max(0, int(float(seconds)))
    except (ValueError, TypeError):
        seconds = 0
    return {"source": source, "identifier": str(identifier), "song_name": html.unescape(str(title)), "singers": html.unescape(str(artist or "")), "album": html.unescape(str(album_name or "")), "cover_url": cover,
            "duration_s": seconds, "duration": f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}" if seconds else "未知",
            "ext": None, "file_size": None, "needs_resolution": True, "raw_data": {"search": raw, "metadata": metadata}}


def _qq_identity():
    from musicdl.modules.utils import qqutils

    utils = qqutils.QQMusicClientUtils
    if utils.qimei_result:
        return
    original = qqutils.requests

    def post(url, **kwargs):
        kwargs.setdefault("timeout", TIMEOUT)
        return original.post(url, **kwargs)

    # Only this worker uses the module while its device parameters are obtained.
    qqutils.requests = SimpleNamespace(post=post)
    try:
        utils.qimei_result = utils().qimei
    finally:
        qqutils.requests = original


def page_result(songs, raw_count, total, page, count):
    try:
        total = max(0, int(total)) if total is not None else None
    except (ValueError, TypeError):
        total = None
    has_more = raw_count > 0 and (page * count < total if total is not None else raw_count >= count)
    return {"songs": songs, "total": total, "has_more": has_more}


def catalog(engine, keyword, count, page=None):
    if page is not None and page > MAX_SEARCH_PAGES:
        raise ValueError(f"最多展示前 {MAX_SEARCH_PAGES} 页结果")
    if engine.source == QQ:
        _qq_identity()
    engine.search_size_per_page = count if page is not None else min(count, 20)
    if page is not None:
        engine.search_size_per_source = page * count
    pages = engine._constructsearchurls(keyword)
    if page is not None:
        pages = pages[page - 1:page]
    if not pages:
        raise RuntimeError("无法构造搜索页")

    def fetch(page):
        if isinstance(page, dict):
            options = dict(page)
            url = options.pop("url")
            options.pop("page_no", None)
            method = "POST"
        else:
            url, options, method = page, {}, "GET"
            if engine.source == KUWO:
                url = url.replace("http://", "https://", 1)
        with requests.request(method, url, headers=engine.default_search_headers, cookies=engine.default_search_cookies, timeout=TIMEOUT, **options) as response:
            response.raise_for_status()
            payload = response.json()
        try:
            if engine.source == QQ:
                result = payload["music.search.SearchCgiService.DoSearchForQQMusicMobile"]
                if payload.get("code") != 0 or result.get("code") != 0:
                    raise ValueError("QQ 搜索接口返回错误")
                rows = result["data"]["body"]["item_song"]
                total = (result["data"].get("meta") or {}).get("sum")
            elif engine.source == MIGU:
                rows = payload["songResultData"]["result"]
                total = payload["songResultData"].get("totalCount")
            elif engine.source == KUWO:
                rows = payload["abslist"]
                total = payload.get("TOTAL")
            else:
                rows = payload["data"]["typeTrack"]
                total = payload["data"].get("total")
            if not isinstance(rows, list):
                raise ValueError("歌曲列表格式异常")
            return rows, total
        except (KeyError, TypeError) as exc:
            raise RuntimeError("搜索接口返回异常，请稍后重试") from exc

    with ThreadPoolExecutor(max_workers=min(3, len(pages))) as pool:
        results = list(pool.map(fetch, pages))
    songs, seen = [], set()
    for raw_rows, total in results:
        for raw in raw_rows:
            row = catalog_row(engine.source, raw)
            if row and row["identifier"] not in seen:
                songs.append(row)
                seen.add(row["identifier"])
                if len(songs) == count:
                    break
        if len(songs) == count:
            break
    return page_result(songs, len(results[0][0]), results[0][1], page, count) if page is not None else songs


def _response(response):
    if response is None:
        raise RuntimeError("音源请求失败，请稍后重试")
    response.raise_for_status()
    return response


def _song_from_url(engine, row, url, level, download=None):
    from musicdl.modules import SongInfo

    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        raise RuntimeError("当前音源未提供所选音质的下载地址")
    status = engine.audio_link_tester.test(url=url, renew_session=True)
    if not status.get("ok"):
        raise RuntimeError("音频地址不可用，请稍后重试")
    song = SongInfo.fromdict(row)
    song.raw_data = deepcopy(row["raw_data"])
    song.raw_data.update({"quality": level, "download": download or {}})
    song.ext, song.download_url, song.download_url_status = status.get("ext"), status.get("download_url") or url, status
    song.file_size_bytes, song.file_size = status.get("file_size_bytes"), status.get("file_size")
    return song


def _migu(engine, row, level):
    raw = row["raw_data"]["search"]
    allowed = {MIGU_FORMATS[level]}
    formats = [item for key in ("rateFormats", "newRateFormats", "audioFormats") for item in raw.get(key, []) if isinstance(item, dict) and item.get("formatType") in allowed]
    seen = set()
    for item in formats:
        identity = (item.get("formatType"), item.get("resourceType"))
        if identity in seen:
            continue
        seen.add(identity)
        params = [("contentId", raw.get("contentId")), ("copyrightId", raw.get("copyrightId")), ("resourceType", item.get("resourceType")), ("netType", "01"), ("toneFlag", item["formatType"]), ("scene", ""), ("lowerQualityContentId", raw.get("contentId"))]
        response = _response(engine.get("https://c.musicapp.migu.cn/strategy/listen-url/h5/v2.4", params=params, headers={"Content-Type": "application/json;charset=UTF-8", "birth": "h5page", "signature": "1"}))
        payload = engine._decryptresp(response)
        details = payload.get("data") or {}
        if details.get("url"):
            song = _song_from_url(engine, row, details["url"], level, payload)
            song.raw_data["metadata"]["date"] = song.raw_data["metadata"].get("date") or (details.get("song") or {}).get("publishDate") or (details.get("song") or {}).get("publishTime")
            duration = (details.get("song") or {}).get("duration")
            if duration:
                song.duration_s = int(float(duration))
            return song
    raise RuntimeError("咪咕当前曲目未提供所选音质的可用音频")


def _qianqian(engine, row, level):
    rate = {"low": "64", "standard": "128", "exhigh": "320", "lossless": "3000"}[level]
    raw = row["raw_data"]["search"]
    if raw.get("allRate") and rate not in [str(item) for item in raw["allRate"]]:
        raise RuntimeError("千千当前曲目没有所选音质")
    params = engine._addsignandtstoparams({"TSID": row["identifier"], "appid": engine.APPID, "rate": rate})
    payload = _response(engine.get("https://music.91q.com/v1/song/tracklink", params=params)).json()
    # A trial clip is not a replacement for the selected complete recording.
    url = (payload.get("data") or {}).get("path")
    if not url:
        raise RuntimeError("千千未返回完整歌曲地址，仅有试听信息或缺少下载权限")
    return _song_from_url(engine, row, url, level, payload)


def _kuwo(engine, row, level):
    from musicdl.modules.utils.kuwoutils import KuwoMusicClientUtils

    bitrate, extension = {"standard": ("128kmp3", "mp3"), "higher": ("192kmp3", "mp3"), "exhigh": ("320kmp3", "mp3"), "lossless": ("2000kflac", "flac"), "hires": ("4000kflac", "flac")}[level]
    query = urlencode({"user": "0", "corp": "kuwo", "source": "kwplayer_ar_5.1.0.0_B_jiakong_vh.apk", "p2p": "1", "type": "convert_url2", "sig": "0", "format": extension, "rid": row["identifier"], "br": bitrate})
    response = _response(engine.get("https://mobi.kuwo.cn/mobi.s", params={"f": "kuwo", "q": KuwoMusicClientUtils.encryptquery(query)}, headers={"user-agent": "okhttp/3.10.0"}))
    match = re.search(r'https?://[^\s$\"<>]+', response.text)
    return _song_from_url(engine, row, match[0] if match else None, level)


def _flac_matches(song, level):
    from mutagen.flac import StreamInfo

    if song.ext != "flac" or level not in {"lossless", "hires"}:
        return True
    with requests.get(song.download_url, headers={"Range": "bytes=0-63"}, timeout=TIMEOUT, stream=True) as response:
        response.raise_for_status()
        header = next(response.iter_content(64), b"")
    if header[:4] != b"fLaC" or len(header) < 42:
        return False
    info = StreamInfo(BytesIO(header[8:42]))
    return (info.bits_per_sample == 16 and 0 < info.sample_rate <= 48000) if level == "lossless" else (info.bits_per_sample > 16 or info.sample_rate > 48000)


def _candidate_matches(song, level):
    from backend import _quality_matches

    if not _quality_matches(song, level):
        return False
    if level in BITRATE_RANGES and song.file_size_bytes and song.duration_s and song.duration_s > 30:
        estimate = song.file_size_bytes * 8 / song.duration_s
        lower, upper = BITRATE_RANGES[level]
        if not lower * 0.9 <= estimate <= upper * 1.15:
            return False
    return _flac_matches(song, level)


@contextmanager
def _qq_fallback_requests(level):
    from musicdl.modules.sources import qq

    original, deadline = qq.requests, time.monotonic() + 45

    def get(url, **kwargs):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise requests.Timeout("音频解析超时")
        parts = urlsplit(url)
        if "/url/tx/" in parts.path:
            path = parts.path.rsplit("/", 1)[0] + "/" + {"standard": "128k", "exhigh": "320k", "lossless": "flac", "hires": "flac24bit"}[level]
            url = urlunsplit(parts._replace(path=path))
        kwargs["timeout"] = (min(4, remaining), min(10, remaining))
        return original.get(url, **kwargs)

    def post(url, **kwargs):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise requests.Timeout("音频解析超时")
        kwargs["timeout"] = (min(4, remaining), min(10, remaining))
        return original.post(url, **kwargs)

    qq.requests = SimpleNamespace(get=get, post=post)
    try:
        yield
    finally:
        qq.requests = original


def _qq(engine, row, level, accept=None):
    from musicdl.modules.sources import qq
    from musicdl.modules import SongInfo
    from backend import _quality_matches

    _qq_identity()
    original_types = qq.SongFileType
    selected = [QQ_FILES[level][:2]]

    def matches(candidate):
        return _candidate_matches(candidate, level) and (accept is None or accept(candidate))

    try:
        qq.SongFileType = SimpleNamespace(SORTED_QUALITIES=SimpleNamespace(value=selected))
        candidate = engine._parsewithofficialapiv1(deepcopy(row["raw_data"]["search"]))
        if matches(candidate):
            return candidate
    except Exception:
        pass
    finally:
        qq.SongFileType = original_types
    if level not in {"standard", "exhigh", "lossless", "hires"}:
        raise RuntimeError("QQ 当前接口未提供所选编码档位的可用音频")
    try:
        with requests.get("https://api.vkeys.cn/music/tencent/song/link", params={"mid": row["identifier"], "quality": {"standard": 4, "exhigh": 8, "lossless": 10, "hires": 11}[level]}, timeout=TIMEOUT) as response:
            response.raise_for_status()
            payload = response.json()
        candidate = _song_from_url(engine, row, (payload.get("data") or {}).get("url"), level, payload)
        if matches(candidate):
            return candidate
    except Exception:
        pass
    saved = {}
    try:
        for name in dir(engine):
            if name.startswith("_parsewith") and name.endswith("api"):
                parser = getattr(engine, name)
                saved[name] = parser

                def checked(*args, _parser=parser, **kwargs):
                    candidate = _parser(*args, **kwargs)
                    return candidate if matches(candidate) else SongInfo(source=QQ)

                setattr(engine, name, checked)
        with _qq_fallback_requests(level):
            candidate = engine._parsewiththirdpartapis(deepcopy(row["raw_data"]["search"]))
            if _quality_matches(candidate, level):
                return candidate
    except Exception:
        pass
    finally:
        for name, parser in saved.items():
            setattr(engine, name, parser)
    raise RuntimeError("QQ 当前接口未提供可确认的所选音质，请选择其他音质或音源重试")


def resolve(engine, row, level, accept=None):
    if level not in SOURCE_LEVELS.get(engine.source, ()):
        raise ValueError("当前音源不支持所选音质")
    engine.default_headers = engine.default_parse_headers
    engine.default_cookies = engine.default_parse_cookies
    engine._initsession()
    song = _qq(engine, row, level, accept=accept) if engine.source == QQ else {MIGU: _migu, KUWO: _kuwo, QIANQIAN: _qianqian}[engine.source](engine, row, level)
    return song
