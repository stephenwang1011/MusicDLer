"""Fetch source metadata and embed it without re-encoding the audio."""

from datetime import datetime, timezone
import base64
import html
from io import BytesIO
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit, urlunsplit

TAG_LABELS = {"title": "标题", "artist": "艺术家", "album": "专辑", "year": "年份", "lyrics": "内嵌歌词", "cover": "专辑图片"}
TAG_TIMEOUT = (3, 6)
_LRC_TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")


def _text(value):
    value = str(value).strip() if value is not None else ""
    return "" if value.lower() in {"", "null", "none"} else value


def _lrc_time_key(match):
    fraction = (match.group(3) or "").ljust(3, "0")[:3]
    return int(match.group(1)) * 60000 + int(match.group(2)) * 1000 + int(fraction or 0)


def _merge_lrc_translation(original, translated):
    """Place source-provided translations on a second LRC line at each timestamp."""
    original, translated = _text(original).rstrip(), _text(translated).strip()
    if not original:
        return translated
    if not translated:
        return original

    translated_by_time = {}
    for line in translated.splitlines():
        matches = list(_LRC_TIMESTAMP.finditer(line))
        if not matches:
            continue
        text = line[matches[-1].end():].strip()
        if not text:
            continue
        for match in matches:
            values = translated_by_time.setdefault(_lrc_time_key(match), [])
            if not any(value[1] == text for value in values):
                values.append((match.group(0), text))
    if not translated_by_time:
        return original

    existing_by_time = {}
    for line in original.splitlines():
        matches = list(_LRC_TIMESTAMP.finditer(line))
        if not matches:
            continue
        text = line[matches[-1].end():].strip()
        for match in matches:
            existing_by_time.setdefault(_lrc_time_key(match), set()).add(text)

    matched_times, emitted, output = set(), set(), []
    for line in original.splitlines():
        output.append(line)
        for match in _LRC_TIMESTAMP.finditer(line):
            key = _lrc_time_key(match)
            matched_times.add(key)
            for timestamp, text in translated_by_time.get(key, []):
                if text not in existing_by_time.get(key, set()) and (key, text) not in emitted:
                    output.append(timestamp + text)
                    emitted.add((key, text))
    for line in translated.splitlines():
        matches = list(_LRC_TIMESTAMP.finditer(line))
        if matches and all(_lrc_time_key(match) not in matched_times for match in matches):
            output.append(line)
    return "\n".join(output).rstrip()


def _decode_lyric(value):
    value = _text(value)
    if not value:
        return ""
    try:
        return base64.b64decode(value).decode("utf-8").strip()
    except (ValueError, UnicodeDecodeError):
        return ""


def _combine_lyrics(existing, source_original, source_translation=""):
    source = _merge_lrc_translation(source_original, source_translation)
    return _merge_lrc_translation(existing, source) if existing else source


def _year(value):
    text = _text(value)
    if re.fullmatch(r"-?\d{11,13}", text):
        try:
            year = datetime.fromtimestamp(int(text) / 1000, timezone.utc).year
            return str(year) if 1900 <= year <= 2100 else ""
        except (ValueError, OverflowError, OSError):
            return ""
    match = re.match(r"^((?:19|20)\d{2})(?:$|[-/])", text)
    return match[1] if match else ""


def _source_metadata(song, session, existing=None):
    existing = existing or {}
    raw = song.raw_data.get("search", {})
    raw = raw if isinstance(raw, dict) else {}
    album = raw.get("al") or raw.get("album") or {}
    album = album if isinstance(album, dict) else {}
    artists = raw.get("ar") or raw.get("artists") or []
    artists = [artist["name"] for artist in artists if isinstance(artist, dict) and _text(artist.get("name"))] if isinstance(artists, list) else []
    metadata = {
        "title": _text(song.song_name), "artist": _text(song.singers), "album": _text(song.album),
        "year": _year(song.raw_data.get("metadata", {}).get("date")) or _year(raw.get("publishTime") or album.get("publishTime") or raw.get("publishDate") or raw.get("year")) or existing.get("year", ""),
        "lyrics": _text(song.lyric) or existing.get("lyrics", ""), "cover": _text(song.cover_url),
    }
    if song.source == "NeteaseMusicClient" and raw.get("id"):
        metadata.update({
            "title": _text(raw.get("name")) or metadata["title"],
            "artist": ", ".join(artists) or metadata["artist"],
            "album": _text(album.get("name")) or metadata["album"],
            "cover": _text(album.get("picUrl")) or metadata["cover"],
        })
        if not metadata["year"] or not metadata["cover"]:
            try:
                with session.get("https://music.163.com/api/song/detail/", params={"ids": f"[{int(raw['id'])}]"}, timeout=TAG_TIMEOUT) as response:
                    response.raise_for_status()
                    detail = response.json().get("songs", [{}])[0]
                if str(detail.get("id")) == str(raw["id"]):
                    release = detail.get("album") or detail.get("al") or {}
                    metadata["year"] = metadata["year"] or _year(detail.get("publishTime") or release.get("publishTime"))
                    metadata["cover"] = metadata["cover"] or _text(release.get("picUrl"))
            except Exception:
                pass
        try:
            with session.get("https://music.163.com/api/song/lyric", params={"id": raw["id"], "lv": -1, "kv": -1, "tv": -1}, timeout=TAG_TIMEOUT) as response:
                response.raise_for_status()
                payload = response.json()
            metadata["lyrics"] = _combine_lyrics(
                metadata["lyrics"],
                _text((payload.get("lrc") or {}).get("lyric")),
                _text((payload.get("tlyric") or {}).get("lyric")),
            )
        except Exception:
            pass
    elif song.source == "QQMusicClient":
        if not metadata["year"]:
            try:
                payload = {"songinfo": {"module": "music.pf_song_detail_svr", "method": "get_song_detail_yqq", "param": {"song_mid": song.identifier}}}
                with session.post("https://u.y.qq.com/cgi-bin/musicu.fcg", json=payload, timeout=TAG_TIMEOUT) as response:
                    response.raise_for_status()
                    detail = response.json()["songinfo"]["data"]["track_info"]
                metadata["year"] = _year(detail.get("time_public") or (detail.get("album") or {}).get("time_public"))
            except Exception:
                pass
        try:
            with session.get("https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg", params={"songmid": song.identifier, "g_tk": "5381", "loginUin": "0", "hostUin": "0", "format": "json", "inCharset": "utf8", "outCharset": "utf-8", "platform": "yqq"}, timeout=TAG_TIMEOUT) as response:
                response.raise_for_status()
                payload = response.json()
            metadata["lyrics"] = _combine_lyrics(
                metadata["lyrics"],
                _decode_lyric(payload.get("lyric")),
                _decode_lyric(payload.get("trans") or payload.get("translation")),
            )
        except Exception:
            pass
    elif song.source == "KuwoMusicClient":
        try:
            with session.get("https://m.kuwo.cn/newh5/singles/songinfoandlrc", params={"musicId": song.identifier}, timeout=TAG_TIMEOUT) as response:
                response.raise_for_status()
                detail = response.json().get("data") or {}
            info = detail.get("songinfo") or {}
            metadata["year"] = metadata["year"] or _year(info.get("releaseDate") or info.get("pubTime"))
            metadata["cover"] = info.get("pic") or metadata["cover"]
            lines, translations = [], []
            for line in detail.get("lrclist") or []:
                if line.get("lineLyric") is not None or any(line.get(key) for key in ("translateLyric", "translate", "transLyric", "translation", "lineTranslate")):
                    centiseconds = round(float(line["time"]) * 100)
                    timestamp = f"[{centiseconds // 6000:02}:{centiseconds // 100 % 60:02}.{centiseconds % 100:02}]"
                    lines.append(timestamp + html.unescape(str(line.get("lineLyric") or "")))
                    translation = next((line.get(key) for key in ("translateLyric", "translate", "transLyric", "translation", "lineTranslate") if line.get(key)), "")
                    if translation:
                        translations.append(timestamp + html.unescape(str(translation)))
            metadata["lyrics"] = _combine_lyrics(metadata["lyrics"], "\n".join(lines), "\n".join(translations))
        except Exception:
            pass
        album_id = raw.get("ALBUMID") or raw.get("albumid")
        if album_id and not metadata["year"]:
            try:
                with session.get("https://m.kuwo.cn/newh5app/wapi/api/www/album/albumInfo", params={"albumId": album_id}, timeout=TAG_TIMEOUT) as response:
                    response.raise_for_status()
                    detail = response.json().get("data") or {}
                if str(detail.get("albumid")) == str(album_id):
                    metadata["year"] = _year(detail.get("releaseDate"))
                    metadata["cover"] = detail.get("pic") or metadata["cover"]
            except Exception:
                pass
        if not metadata["lyrics"]:
            try:
                from musicdl.modules.utils.kuwoutils import KuwoMusicClientUtils

                url = "https://newlyric.kuwo.cn/newlyric.lrc?" + KuwoMusicClientUtils.buildlyricsparams(song.identifier, True)
                with session.get(url, timeout=TAG_TIMEOUT) as response:
                    response.raise_for_status()
                    metadata["lyrics"] = KuwoMusicClientUtils.convertrawlrc(KuwoMusicClientUtils.decodelyrics(response.content, True)).strip()
            except Exception:
                pass
    lyric_url = song.raw_data.get("metadata", {}).get("lyric_url")
    if not metadata["lyrics"] and isinstance(lyric_url, str) and lyric_url.startswith(("https://", "http://")):
        try:
            with session.get(lyric_url, timeout=TAG_TIMEOUT) as response:
                response.raise_for_status()
                response.encoding = "utf-8"
                text = response.text.strip()
            if text and not text.startswith(("<!", "<html", "{", "https://", "http://")):
                metadata["lyrics"] = text
        except Exception:
            pass
    song.lyric = metadata["lyrics"] or None
    return metadata


def _existing_metadata(path):
    from mutagen import File

    result = {}
    try:
        audio = File(path)
        if audio is None or not audio.tags:
            return result
        if audio.__class__.__name__ in {"MP3", "WAVE"}:
            if audio.tags.get("TDRC"):
                result["year"] = _year(str(audio.tags["TDRC"]))
            if audio.tags.getall("USLT"):
                result["lyrics"] = audio.tags.getall("USLT")[0].text
            result["cover"] = bool(audio.tags.getall("APIC"))
        else:
            mp4 = audio.__class__.__name__ == "MP4"
            result["year"] = _year(audio.get("\xa9day" if mp4 else "date", [""])[0])
            result["lyrics"] = audio.get("\xa9lyr" if mp4 else "lyrics", [""])[0]
            result["cover"] = bool(audio.get("covr")) if mp4 else bool(getattr(audio, "pictures", None) or audio.get("metadata_block_picture"))
    except Exception:
        pass
    return result


def _cover_bytes(url, session):
    from PIL import Image

    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("无效的封面地址")
    if parsed.scheme == "http" and (parsed.hostname or "").endswith(".music.126.net"):
        url = urlunsplit(parsed._replace(scheme="https"))
    with session.get(url, timeout=TAG_TIMEOUT, stream=True) as response:
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_content(64 * 1024):
            content.extend(chunk)
            if len(content) > 8 * 1024 * 1024:
                raise ValueError("封面文件过大")
    with Image.open(BytesIO(content)) as image:
        if image.width * image.height > 16_000_000:
            raise ValueError("封面尺寸过大")
        image.load()
        if image.format in {"JPEG", "PNG"}:
            return bytes(content), "image/png" if image.format == "PNG" else "image/jpeg", image.size
        converted = BytesIO()
        image.convert("RGB").save(converted, format="JPEG", quality=92)
        return converted.getvalue(), "image/jpeg", image.size


def _embed(path, metadata, cover):
    from mutagen import File
    from mutagen.flac import FLAC, Picture
    from mutagen.id3 import APIC, TALB, TDRC, TIT2, TPE1, USLT
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4, MP4Cover
    from mutagen.oggvorbis import OggVorbis
    from mutagen.oggopus import OggOpus
    from mutagen.wave import WAVE

    audio = File(path)
    if not isinstance(audio, (FLAC, MP3, MP4, WAVE, OggVorbis, OggOpus)):
        raise ValueError("当前音频格式不支持内嵌标签")
    if audio.tags is None:
        audio.add_tags()
    written = []
    if isinstance(audio, (MP3, WAVE)):
        for key, frame in (("title", TIT2), ("artist", TPE1), ("album", TALB), ("year", TDRC)):
            if metadata[key]:
                audio.tags.setall(frame.__name__, [frame(encoding=3, text=metadata[key])])
                written.append(key)
        if metadata["lyrics"]:
            audio.tags.delall("USLT")
            audio.tags.add(USLT(encoding=3, lang="und", desc="Lyrics", text=metadata["lyrics"]))
            written.append("lyrics")
        if cover:
            audio.tags.delall("APIC")
            audio.tags.add(APIC(encoding=3, mime=cover[1], type=3, desc="Cover", data=cover[0]))
            written.append("cover")
    else:
        keys = {"title": "title", "artist": "artist", "album": "album", "year": "date", "lyrics": "lyrics"} if not isinstance(audio, MP4) else {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "year": "\xa9day", "lyrics": "\xa9lyr"}
        for key, tag in keys.items():
            if metadata[key]:
                audio[tag] = [metadata[key]]
                written.append(key)
        if cover:
            if not isinstance(audio, MP4):
                picture = Picture()
                picture.type, picture.mime, picture.desc, picture.data = 3, cover[1], "Cover", cover[0]
                picture.width, picture.height = cover[2]
                if isinstance(audio, FLAC):
                    audio.clear_pictures()
                    audio.add_picture(picture)
                else:
                    audio["metadata_block_picture"] = [base64.b64encode(picture.write()).decode("ascii")]
            else:
                audio["covr"] = [MP4Cover(cover[0], imageformat=MP4Cover.FORMAT_PNG if cover[1] == "image/png" else MP4Cover.FORMAT_JPEG)]
            written.append("cover")
    audio.save()
    if File(path) is None:
        raise ValueError("标签写入后无法读取音频")
    return written


def write_music_tags(path, song):
    import requests

    warnings, written = [], []
    existing = _existing_metadata(path)
    with requests.Session() as session:
        referer = {"QQMusicClient": "https://y.qq.com/", "MiguMusicClient": "https://y.migu.cn/", "KuwoMusicClient": "https://m.kuwo.cn/", "QianqianMusicClient": "https://music.91q.com/"}.get(song.source, "https://music.163.com/")
        session.headers.update({"User-Agent": "Mozilla/5.0", "Referer": referer})
        metadata = _source_metadata(song, session, existing)
        cover = None
        if metadata["cover"]:
            try:
                cover = _cover_bytes(metadata["cover"], session)
            except Exception:
                warnings.append("封面获取失败")
    # Tag a staged copy so a failed edit cannot damage the downloaded audio.
    path = Path(path)
    temporary = path.with_name(path.stem + ".tags" + path.suffix)
    try:
        shutil.copy2(path, temporary)
        written = _embed(temporary, metadata, cover)
        temporary.replace(path)
    except Exception as exc:
        warnings.append(f"标签写入失败：{exc}")
    finally:
        temporary.unlink(missing_ok=True)
    missing = [TAG_LABELS[key] for key, value in metadata.items() if not value and not existing.get(key)]
    if missing:
        warnings.append("音源未提供：" + "、".join(missing))
    return {"written": [TAG_LABELS[key] for key in written], "warnings": warnings}
