"""Downloadable quality profiles and catalog capability hints."""

QUALITIES = {
    "流畅（64 kbps）": "low", "AAC 48 kbps": "aac48", "AAC 96 kbps": "aac96",
    "标准": "standard", "较高（192 kbps）": "higher", "极高": "exhigh",
    "Ogg 96 kbps": "ogg96", "Ogg 192 kbps": "ogg192",
    "无损": "lossless", "Hi-Res": "hires", "臻品（ZQ）": "migu_zq",
    "高清臻音": "jyeffect", "超清母带": "jymaster",
    "臻品 24-bit": "migu_zq24", "臻品 32-bit": "migu_zq32",
}
SOURCE_LEVELS = {
    "NeteaseMusicClient": ("standard", "higher", "exhigh", "lossless", "hires", "jyeffect", "jymaster"),
    "QQMusicClient": ("aac48", "aac96", "standard", "higher", "exhigh", "ogg96", "ogg192", "lossless", "hires"),
    "MiguMusicClient": ("low", "standard", "exhigh", "lossless", "migu_zq", "migu_zq24", "migu_zq32"),
    "KuwoMusicClient": ("standard", "exhigh", "lossless", "hires"),
    "QianqianMusicClient": ("low", "standard", "exhigh", "lossless"),
}
LOSSLESS_LEVELS = {"lossless", "hires", "jyeffect", "jymaster", "migu_zq", "migu_zq24", "migu_zq32"}
BITRATE_RANGES = {
    "low": (40_000, 80_000), "aac48": (32_000, 64_000), "aac96": (70_000, 125_000),
    "standard": (64_000, 160_000), "higher": (160_000, 235_000), "exhigh": (256_000, 360_000),
    "ogg96": (64_000, 130_000), "ogg192": (145_000, 245_000),
}
MIN_DISPLAY_BITRATE = 128_000
NOMINAL_BITRATES = {"low": 64_000, "aac48": 48_000, "aac96": 96_000, "standard": 128_000, "higher": 192_000, "exhigh": 320_000, "ogg96": 96_000, "ogg192": 192_000}
LOSSLESS_ESTIMATES = {"lossless": "600-1200", "hires": "1500-6000", "jyeffect": "1500-6000", "jymaster": "3000-9000", "migu_zq": "1000-4000", "migu_zq24": "1500-6000", "migu_zq32": "3000-9000"}
MIGU_FORMATS = {"low": "LQ", "standard": "PQ", "exhigh": "HQ", "lossless": "SQ", "migu_zq": "ZQ", "migu_zq24": "ZQ24", "migu_zq32": "ZQ32"}
QQ_FILES = {
    "aac48": ("C200", ".m4a", "size_48aac"), "aac96": ("C400", ".m4a", "size_96aac"),
    "standard": ("M500", ".mp3", "size_128mp3"), "higher": ("C600", ".m4a", "size_192aac"),
    "exhigh": ("M800", ".mp3", "size_320mp3"), "ogg96": ("O400", ".ogg", "size_96ogg"),
    "ogg192": ("O600", ".ogg", "size_192ogg"), "lossless": ("F000", ".flac", "size_flac"),
    "hires": ("AI00", ".flac", "size_hires"),
}


def quality_label(level, source=None):
    label = next((label for label, value in QUALITIES.items() if value == level), level)
    label = {"low": "流畅", "higher": "较高", "aac48": "AAC", "aac96": "AAC", "ogg96": "Ogg", "ogg192": "Ogg"}.get(level, label)
    if source == "QQMusicClient" and level == "higher":
        label = "较高 AAC"
    if source == "MiguMusicClient":
        label = {"low": "流畅 LQ", "standard": "标准 PQ", "exhigh": "极高 HQ", "lossless": "无损 SQ", "migu_zq": "臻品 ZQ"}.get(level, label)
    estimate = LOSSLESS_ESTIMATES.get(level)
    if level in NOMINAL_BITRATES:
        estimate = str(NOMINAL_BITRATES[level] // 1000)
    return f"{label}（约 {estimate} kbps）" if estimate else label


def available_levels(row):
    source = row["source"]
    levels = SOURCE_LEVELS.get(source, ())
    raw = row.get("raw_data", {}).get("search", {})
    if source == "MiguMusicClient":
        keys = ("rateFormats", "newRateFormats", "audioFormats")
        if any(key in raw for key in keys):
            formats = {item.get("formatType") for key in keys for item in (raw.get(key) or []) if isinstance(item, dict)}
            return tuple(level for level in levels if MIGU_FORMATS[level] in formats)
    elif source == "QianqianMusicClient" and isinstance(raw.get("allRate"), list):
        rates = {str(value) for value in raw["allRate"]}
        return tuple(level for level in levels if {"low": "64", "standard": "128", "exhigh": "320", "lossless": "3000"}[level] in rates)
    elif source == "QQMusicClient" and isinstance(raw.get("file"), dict):
        files = raw["file"]
        def exists(level):
            try:
                return float(files.get(QQ_FILES[level][2]) or 0) > 0
            except (ValueError, TypeError):
                return False
        return tuple(level for level in levels if exists(level))
    elif source == "NeteaseMusicClient":
        fields = {"standard": "l", "higher": "m", "exhigh": "h", "lossless": "sq", "hires": "hr", "jyeffect": "je", "jymaster": "jm"}
        if any(key in raw for key in fields.values()):
            # Cloudsearch often omits enhanced profiles even when their URLs exist.
            return tuple(level for level in levels if
                         (level in {"jyeffect", "jymaster"} and fields[level] not in raw) or
                         (isinstance(raw.get(fields[level]), dict) and (raw[fields[level]].get("size") or raw[fields[level]].get("br"))))
    return levels


def quality_choices(source):
    levels = tuple(level for level in SOURCE_LEVELS.get(source, ()) if level in LOSSLESS_LEVELS or NOMINAL_BITRATES.get(level, 0) >= MIN_DISPLAY_BITRATE)
    return {quality_label(level, source): level for level in levels}


def fallback_levels(row, preferred):
    levels = tuple(quality_choices(row["source"]).values())
    if preferred not in levels:
        raise ValueError("当前音源不支持所选音质或低于 128 kbps 下限")
    ranks = {**NOMINAL_BITRATES, "lossless": 1_000_000, "migu_zq": 2_000_000, "hires": 3_000_000, "migu_zq24": 3_000_000, "migu_zq32": 4_000_000, "jyeffect": 4_000_000, "jymaster": 5_000_000}
    supported = set(available_levels(row))
    candidates = [level for level in levels if level in supported and ranks[level] <= ranks[preferred]]
    return sorted(candidates, key=lambda level: (level != preferred, -ranks[level]))
