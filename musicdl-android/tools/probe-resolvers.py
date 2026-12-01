"""Bounded live resolver diagnostics; never logs signed audio URLs."""
import concurrent.futures
import json
import time
from urllib.parse import urlparse
import requests

headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://music.163.com/"}
search = requests.post("https://music.163.com/api/cloudsearch/pc", data={"s": "我的亲爱 黎明", "type": 1, "limit": 3, "offset": 0}, headers=headers, timeout=15).json()
song = search["result"]["songs"][0]
print(json.dumps({"song": song["name"], "artist": song["ar"][0]["name"], "id": song["id"]}, ensure_ascii=False), flush=True)

def probe(kind):
    started = time.monotonic()
    try:
        if kind == "rrvenn":
            response = requests.post("https://music.rrvenn.cn/Song_V1", json={"url": str(song["id"]), "level": "lossless", "type": "json"}, headers={"Referer": "https://music.rrvenn.cn/", "User-Agent": "Mozilla/5.0"}, timeout=12)
        elif kind == "haitang":
            response = requests.get("https://musicapi.haitangw.net/music/wy.php", params={"id": song["id"], "level": "lossless", "type": "json"}, headers=headers, timeout=12)
        elif kind == "xiaoqin":
            custom = {"Referer": "https://wyapi.toubiec.cn/", "Origin": "https://wyapi.toubiec.cn", "User-Agent": "Mozilla/5.0"}
            ip = requests.post("https://nextmusic.toubiec.cn/api/ip", json={"timestamp": int(time.time() * 1000)}, headers=custom, timeout=12).json()["data"]["ip"]
            response = requests.post("https://nextmusic.toubiec.cn/api/getSongUrl", json={"id": str(song["id"]), "level": "lossless", "timestamp": int(time.time() * 1000), "ip": ip}, headers=custom, timeout=12)
        elif kind == "gdstudio":
            response = requests.get("https://music-api.gdstudio.xyz/api.php", params={"types": "url", "id": song["id"], "source": "netease", "br": 740}, headers=headers, timeout=12)
        elif kind == "chksz":
            response = requests.get("https://api.chksz.com/api/163_music", params={"id": song["id"], "level": "lossless"}, headers={"Referer": "https://cp.chksz.top/", "User-Agent": "Mozilla/5.0"}, timeout=12)
        elif kind in {"jfjt", "kangqi"}:
            base = "https://dm.jfjt.cc" if kind == "jfjt" else "https://ncm.kangqiovo.com"
            response = requests.post(base + "/Song_V1", data={"url": str(song["id"]), "level": "lossless", "type": "json"}, headers={"Referer": base + "/", "User-Agent": "Mozilla/5.0"}, timeout=12)
        elif kind == "xuanluoge":
            response = requests.get("https://music.qinglvai.top/api/index.php", params={"route": "/music/url", "id": song["id"], "level": "lossless", "use": "play", "source": "netease"}, headers=headers, timeout=12)
        else:
            response = requests.get("https://music.tmetu.cn/api/", params={"miss": "songAll", "id": song["id"], "level": "lossless", "withLyric": "true"}, timeout=12)
        response.raise_for_status()
        payload = response.json()
        data = payload.get("data") or payload
        if isinstance(data, dict) and "song" in data:
            data = data["song"]
        url = data.get("url") or data.get("audioUrl") or ""
        length = ""
        magic = ""
        if url:
            with requests.get(url, headers={"Range": "bytes=0-31"}, stream=True, timeout=12) as audio:
                length = audio.headers.get("Content-Range") or audio.headers.get("Content-Length")
                magic = audio.raw.read(16).hex()
        return {"resolver": kind, "ok": bool(url), "seconds": round(time.monotonic()-started, 2), "keys": list(data) if isinstance(data, dict) else [], "message": str(payload.get("msg") or payload.get("message") or "")[:150], "audioHost": urlparse(url).hostname, "length": length, "magic": magic}
    except Exception as error:
        return {"resolver": kind, "ok": False, "seconds": round(time.monotonic()-started, 2), "errorType": type(error).__name__}

with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    for result in pool.map(probe, ["gdstudio", "chksz", "jfjt", "kangqi", "xuanluoge"]):
        print(json.dumps(result, ensure_ascii=False), flush=True)
