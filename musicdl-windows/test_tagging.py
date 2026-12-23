import base64
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mutagen import File
from PIL import Image

from tagging import TAG_LABELS, _embed, _merge_lrc_translation, _year, write_music_tags


def audio_fixture(path, bitrate=128000):
    import av

    codec = {".mp3": "libmp3lame", ".flac": "flac", ".m4a": "aac", ".wav": "pcm_s16le", ".ogg": "vorbis", ".opus": "libopus"}[path.suffix]
    with av.open(str(path), "w") as container:
        rate = 48000 if path.suffix == ".opus" else 44100
        stream = container.add_stream(codec, rate=rate)
        if codec == "vorbis":
            stream.codec_context.options = {"strict": "experimental"}
        layout = "stereo" if codec == "vorbis" else "mono"
        stream.layout = layout
        stream.bit_rate = bitrate
        frame = av.AudioFrame(format="s16", layout=layout, samples=4410)
        frame.sample_rate = rate
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


def cover_fixture():
    content = BytesIO()
    Image.new("RGB", (32, 32), "red").save(content, format="PNG")
    return content.getvalue(), "image/png", (32, 32)


class MusicTags(unittest.TestCase):
    def test_six_fields_roundtrip_in_six_real_audio_formats(self):
        metadata = {"title": "歌曲标题", "artist": "艺术家", "album": "专辑名称", "year": "2000", "lyrics": "[00:01.00]测试歌词"}
        cover = cover_fixture()
        with tempfile.TemporaryDirectory() as temp:
            for extension in ("mp3", "flac", "m4a", "wav", "ogg", "opus"):
                with self.subTest(extension=extension):
                    path = Path(temp) / f"测试音频.{extension}"
                    audio_fixture(path)
                    before = File(path).info.length
                    written = _embed(path, {**metadata, "cover": "https://example.invalid/cover.png"}, cover)
                    self.assertEqual(set(written), set(TAG_LABELS))
                    audio = File(path)
                    self.assertAlmostEqual(audio.info.length, before, places=4)
                    if extension in {"mp3", "wav"}:
                        for key, tag in (("title", "TIT2"), ("artist", "TPE1"), ("album", "TALB"), ("year", "TDRC")):
                            self.assertEqual(str(audio.tags[tag]), metadata[key])
                        self.assertEqual(audio.tags.getall("USLT")[0].text, metadata["lyrics"])
                        self.assertEqual(audio.tags.getall("APIC")[0].data, cover[0])
                    elif extension in {"flac", "ogg", "opus"}:
                        for key, tag in (("title", "title"), ("artist", "artist"), ("album", "album"), ("year", "date"), ("lyrics", "lyrics")):
                            self.assertEqual(audio[tag], [metadata[key]])
                        if extension == "flac":
                            self.assertEqual(audio.pictures[0].data, cover[0])
                        else:
                            from mutagen.flac import Picture

                            picture = Picture(base64.b64decode(audio["metadata_block_picture"][0]))
                            self.assertEqual(picture.data, cover[0])
                    else:
                        for key, tag in (("title", "\xa9nam"), ("artist", "\xa9ART"), ("album", "\xa9alb"), ("year", "\xa9day"), ("lyrics", "\xa9lyr")):
                            self.assertEqual(audio[tag], [metadata[key]])
                        self.assertEqual(bytes(audio["covr"][0]), cover[0])

    def test_source_milliseconds_and_unknown_dates(self):
        self.assertEqual(_year(973008000000), "2000")
        self.assertEqual(_year("2024-01-01"), "2024")
        self.assertEqual(_year(0), "")
        self.assertEqual(_year("NULL"), "")

    def test_translated_lrc_uses_original_timestamps_without_duplicates(self):
        original = "[00:01.00]I love you\n[00:02.50]Stay with me"
        translated = "[00:01.00]我爱你\n[00:02.50]和我在一起"
        self.assertEqual(
            "[00:01.00]I love you\n[00:01.00]我爱你\n[00:02.50]Stay with me\n[00:02.50]和我在一起",
            _merge_lrc_translation(original, translated),
        )
        self.assertEqual(original, _merge_lrc_translation(original, original))

    def test_failed_tag_edit_preserves_original_audio(self):
        from musicdl.modules import SongInfo

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.wav"
            audio_fixture(path)
            original = path.read_bytes()
            with patch("tagging._embed", side_effect=OSError("disk failure")):
                result = write_music_tags(path, SongInfo(song_name="标题", singers="歌手"))
            self.assertEqual(path.read_bytes(), original)
            self.assertTrue(any("标签写入失败" in warning for warning in result["warnings"]))
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_metadata_and_cover_timeouts_still_save_basic_tags(self):
        from musicdl.modules import SongInfo
        from requests.exceptions import Timeout

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.flac"
            audio_fixture(path)
            song = SongInfo(source="NeteaseMusicClient", song_name="标题", singers="歌手", album="专辑", cover_url="https://example.invalid/cover", raw_data={"search": {"id": 123}})
            with patch("requests.Session.get", side_effect=Timeout("offline")):
                result = write_music_tags(path, song)
            self.assertEqual(File(path)["title"], ["标题"])
            self.assertEqual(result["written"], ["标题", "艺术家", "专辑"])
            self.assertIn("封面获取失败", result["warnings"])
            self.assertTrue(any("年份" in warning and "内嵌歌词" in warning for warning in result["warnings"]))


if __name__ == "__main__":
    unittest.main()
