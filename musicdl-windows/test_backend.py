import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from requests import Response

from app import CollectedEvents
from backend import EngineLogger, QUALITIES, _client, _quality_matches, _resolve_netease, _verify_audio_quality, run_job


class SearchFailures(unittest.TestCase):
    def test_logger_survives_upstream_configuration_deepcopy(self):
        with tempfile.TemporaryDirectory() as temp:
            logger = EngineLogger()
            client = _client(["NeteaseMusicClient"], cache_dir=temp, logger=logger)
            client.music_clients["NeteaseMusicClient"].logger_handle.error("connection failed")
            self.assertEqual(logger.errors, ["connection failed"])

    def run_search(self, response=None, error=None):
        events = CollectedEvents()
        with tempfile.TemporaryDirectory() as temp:
            with patch("requests.post", return_value=response, side_effect=error):
                run_job({"kind": "search", "keyword": "test", "count": 20, "source": "NeteaseMusicClient", "cache_dir": str(Path(temp) / "cache")}, events)
        return events.items[-1]

    def test_connection_failure_is_an_error_not_an_empty_result(self):
        event = self.run_search(error=ConnectionError("connection failed"))
        self.assertEqual(event["type"], "error")
        self.assertIn("connection failed", event["message"])

    def test_valid_empty_api_response_remains_an_empty_result(self):
        response = Response()
        response.status_code = 200
        response._content = json.dumps({"code": 200, "result": {"songs": []}}).encode()
        event = self.run_search(response=response)
        self.assertEqual(event["type"], "search_done")
        self.assertEqual(event["songs"], [])

    def test_catalog_uses_one_request_and_does_not_initialize_audio_parsers(self):
        response = Response()
        response.status_code = 200
        response._content = json.dumps({"code": 200, "result": {"songs": [{"id": 1, "name": "歌曲", "ar": [{"name": "歌手"}], "al": {"name": "专辑"}, "dt": 212000}]}}).encode()
        with patch("backend._client", side_effect=AssertionError("catalog must not resolve audio")):
            with patch("requests.post", return_value=response) as post:
                event = run_catalog(100)
        self.assertEqual(event["type"], "search_done")
        self.assertTrue(event["songs"][0]["needs_resolution"])
        self.assertEqual(event["songs"][0]["duration"], "00:03:32")
        self.assertIsNone(event["songs"][0]["ext"])
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["data"]["limit"], 100)
        self.assertEqual(post.call_args.kwargs["timeout"], (4, 10))

    def test_api_failure_is_not_reported_as_no_matches(self):
        response = Response()
        response.status_code = 200
        response._content = b'{"code":301}'
        self.assertEqual(self.run_search(response=response)["type"], "error")


def run_catalog(count):
    events = CollectedEvents()
    run_job({"kind": "search", "keyword": "test", "count": count, "source": "NeteaseMusicClient", "cache_dir": "unused"}, events)
    return events.items[-1]


class QualitySelection(unittest.TestCase):
    def test_encrypted_formats_are_never_valid_quality_candidates(self):
        from musicdl.modules import SongInfo

        for extension in ("mflac", "mgg", "qmcflac", "qmc0", "ncm"):
            song = SongInfo(source="NeteaseMusicClient", raw_data={"download": {"data": {"level": "jymaster"}}}, ext=extension, download_url="https://example.invalid/audio", download_url_status={"ok": True})
            for level in ("standard", "lossless", "hires", "jymaster"):
                with self.subTest(extension=extension, level=level):
                    self.assertFalse(_quality_matches(song, level))

    def test_enhanced_profiles_require_provider_confirmation(self):
        from musicdl.modules import SongInfo

        for level in ("jyeffect", "jymaster"):
            song = SongInfo(source="NeteaseMusicClient", raw_data={"quality": level}, ext="flac", download_url="https://example.invalid/audio", download_url_status={"ok": True})
            self.assertFalse(_quality_matches(song, level))
            song.raw_data["download"] = {"data": {"level": "hires"}}
            self.assertFalse(_quality_matches(song, level))
            song.raw_data["download"]["data"]["level"] = level
            self.assertTrue(_quality_matches(song, level))

    def test_enhanced_profiles_also_validate_the_actual_audio(self):
        for level in ("jyeffect", "jymaster"):
            for bits, rate, accepted in ((16, 44100, False), (24, 96000, True), (24, 192000, True)):
                with self.subTest(level=level, bits=bits, rate=rate), patch("mutagen.File", return_value=SimpleNamespace(info=SimpleNamespace(bits_per_sample=bits, sample_rate=rate, bitrate=3000000, codec="flac"))):
                    if accepted:
                        _verify_audio_quality("unused.flac", level)
                    else:
                        with self.assertRaises(RuntimeError):
                            _verify_audio_quality("unused.flac", level)

    def test_standard_label_is_preserved_when_profiles_are_extended(self):
        self.assertEqual(QUALITIES["标准"], "standard")
        self.assertNotIn("一般", QUALITIES)

    def test_resolver_only_uses_selected_tier_and_restores_engine_state(self):
        from musicdl.modules.sources import netease
        from musicdl.modules import SongInfo

        old_levels = netease.MUSIC_QUALITIES
        candidate = SongInfo(source="NeteaseMusicClient", raw_data={"quality": "lossless"}, ext="flac", download_url="https://example.invalid/audio", download_url_status={"ok": True}, duration_s=200, file_size_bytes=20_000_000)
        engine = SimpleNamespace(_parsewithofficialapiv1=Mock(side_effect=ConnectionError("temporary error")), _parsewiththirdpartapis=Mock(side_effect=lambda raw: candidate if netease.MUSIC_QUALITIES == ["lossless"] else None))
        result = _resolve_netease(engine, {"raw_data": {"search": {"id": 1}}}, "lossless")
        self.assertIs(result, candidate)
        self.assertIs(netease.MUSIC_QUALITIES, old_levels)
        self.assertEqual(result.raw_data["requested_quality"], "lossless")

    def test_hires_is_not_accepted_as_requested_lossless(self):
        from musicdl.modules.sources import netease
        from musicdl.modules import SongInfo

        old_levels = netease.MUSIC_QUALITIES
        candidate = SongInfo(source="NeteaseMusicClient", raw_data={"quality": "hires"}, ext="flac", download_url="https://example.invalid/audio", download_url_status={"ok": True})
        engine = SimpleNamespace(_parsewithofficialapiv1=lambda raw: candidate, _parsewiththirdpartapis=lambda raw: candidate)
        with self.assertRaisesRegex(RuntimeError, "无损"):
            _resolve_netease(engine, {"raw_data": {"search": {"id": 1}}}, "lossless")
        self.assertIs(netease.MUSIC_QUALITIES, old_levels)

    def test_verify_rejects_wrong_encoding_parameters(self):
        cases = [("lossless", 24, 96000, 3000000), ("hires", 16, 44100, 800000), ("standard", 0, 44100, 320000), ("exhigh", 0, 44100, 128000)]
        for level, bits, rate, bitrate in cases:
            with self.subTest(level=level), patch("mutagen.File", return_value=SimpleNamespace(info=SimpleNamespace(bits_per_sample=bits, sample_rate=rate, bitrate=bitrate, codec="flac" if bits else "mp3"))):
                with self.assertRaises(RuntimeError):
                    _verify_audio_quality("unused", level)

    def test_verify_accepts_the_four_expected_profiles(self):
        cases = [("lossless", 16, 44100, 800000), ("hires", 24, 96000, 3000000), ("standard", 0, 44100, 128000), ("exhigh", 0, 44100, 320000)]
        for level, bits, rate, bitrate in cases:
            with self.subTest(level=level), patch("mutagen.File", return_value=SimpleNamespace(info=SimpleNamespace(bits_per_sample=bits, sample_rate=rate, bitrate=bitrate, codec="flac" if bits else "mp3"))):
                _verify_audio_quality("unused", level)

    def test_aac_sample_depth_does_not_make_lossy_audio_pcm(self):
        audio = SimpleNamespace(info=SimpleNamespace(bits_per_sample=16, sample_rate=44100, bitrate=128000, codec="mp4a.40.2"))
        with patch("mutagen.File", return_value=audio):
            _verify_audio_quality("unused.m4a", "standard")

    def test_only_selected_song_is_resolved_downloaded_and_tagged(self):
        from musicdl.modules import SongInfo
        from mutagen import File
        from test_tagging import audio_fixture, cover_fixture

        row = {"source": "NeteaseMusicClient", "song_name": "选择的歌曲", "needs_resolution": True, "raw_data": {"search": {"id": 123, "name": "选择的歌曲", "ar": [{"name": "歌手"}], "al": {"name": "专辑", "picUrl": "https://example.invalid/cover"}, "publishTime": 973008000000}}}
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            fixture = directory / "fixture.wav"
            audio_fixture(fixture)
            candidate = SongInfo(source="NeteaseMusicClient", identifier="123", song_name="选择的歌曲", singers="歌手", ext="wav", downloaded_contents=fixture.read_bytes(), raw_data=row["raw_data"], lyric="[00:01.00]歌词")
            events = CollectedEvents()
            with patch("backend._resolve_netease", return_value=candidate) as resolve, patch("tagging._cover_bytes", return_value=cover_fixture()):
                run_job({"kind": "download", "songs": [{"index": 7, "song": row}], "quality": "lossless", "output_dir": str(directory / "out"), "stage_dir": str(directory / "stage")}, events)
            self.assertEqual(events.items[-1], {"type": "download_done", "succeeded": 1, "failed": 0})
            self.assertEqual(resolve.call_count, 1)
            self.assertEqual(resolve.call_args.args[1:], (row, "lossless"))
            completed = next(event for event in events.items if event["type"] == "item_done")
            self.assertEqual(completed["index"], 7)
            self.assertEqual(completed["quality"], "lossless")
            self.assertEqual(len(completed["tags"]["written"]), 6)
            self.assertEqual(File(completed["path"]).tags["TDRC"].text[0].year, 2000)
            self.assertTrue(Path(completed["path"]).with_suffix(".lrc").is_file())


if __name__ == "__main__":
    unittest.main()
