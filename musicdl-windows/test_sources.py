from copy import deepcopy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app import CollectedEvents
from backend import _resolve_song, _verify_audio_quality, available_path, run_job
from source_adapters import QQ, MIGU, KUWO, QIANQIAN, SOURCE_LEVELS, _migu, _qianqian, _qq, catalog, catalog_row
from test_tagging import audio_fixture, cover_fixture

RAW = {
    QQ: {"mid": "qq-123", "name": "歌曲", "singer": [{"name": "歌手"}], "album": {"title": "专辑", "mid": "album"}, "time_public": "2000-11-07", "interval": 212},
    MIGU: {"contentId": "migu-123", "copyrightId": "copyright", "name": "歌曲", "singers": [{"name": "歌手"}], "albums": [{"name": "专辑"}], "imgItems": [{"img": "https://example.invalid/cover"}], "duration": 212, "publishDate": "2000-11-07", "lyricUrl": "https://example.invalid/lyric", "rateFormats": [{"formatType": "PQ", "resourceType": "2"}, {"formatType": "HQ", "resourceType": "2"}, {"formatType": "SQ", "resourceType": "2"}]},
    KUWO: {"MUSICRID": "MUSIC_123", "SONGNAME": "歌曲", "ARTIST": "歌手", "ALBUM": "专辑", "DURATION": "212", "PUBTIME": "2000-11-07", "web_albumpic_short": "120/cover.jpg"},
    QIANQIAN: {"TSID": "qianqian-123", "title": "歌曲", "artist": [{"name": "歌手"}], "albumTitle": "专辑", "duration": 212, "releaseDate": "2000-11-07T00:00:00Z", "pic": "https://example.invalid/cover", "lyric": "https://example.invalid/lyric", "allRate": ["128", "320", "3000"]},
}


def payload(source, rows):
    return {
        QQ: {"code": 0, "music.search.SearchCgiService.DoSearchForQQMusicMobile": {"code": 0, "data": {"body": {"item_song": rows}}}},
        MIGU: {"songResultData": {"result": rows}}, KUWO: {"abslist": rows}, QIANQIAN: {"data": {"typeTrack": rows}},
    }[source]


class Catalogs(unittest.TestCase):
    def test_every_other_source_searches_metadata_without_resolving_audio(self):
        for source, raw in RAW.items():
            with self.subTest(source=source):
                response = Mock()
                response.__enter__ = Mock(return_value=response)
                response.__exit__ = Mock(return_value=False)
                response.json.return_value = payload(source, [raw])
                page = {"url": "https://example.invalid/catalog", "page_no": 1, "data": b"{}"} if source == QQ else "https://example.invalid/catalog"
                engine = SimpleNamespace(source=source, _constructsearchurls=Mock(return_value=[page]), default_search_headers={}, default_search_cookies={}, search=Mock(side_effect=AssertionError("slow search must not be called")), audio_link_tester=SimpleNamespace(test=Mock(side_effect=AssertionError("audio must not be probed during search"))))
                with patch("source_adapters._qq_identity"), patch("requests.request", return_value=response) as request:
                    rows = catalog(engine, "test", 20)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["song_name"], "歌曲")
                self.assertEqual(rows[0]["singers"], "歌手")
                self.assertTrue(rows[0]["needs_resolution"])
                self.assertIsNone(rows[0]["ext"])
                self.assertEqual(request.call_count, 1)
                self.assertEqual(request.call_args.kwargs["timeout"], (4, 10))
                engine.search.assert_not_called()
                engine.audio_link_tester.test.assert_not_called()

    def test_malformed_catalog_is_not_a_valid_empty_result(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.json.return_value = {"error": "denied"}
        engine = SimpleNamespace(source=MIGU, _constructsearchurls=lambda kw: ["https://example.invalid"], default_search_headers={}, default_search_cookies={})
        with patch("requests.request", return_value=response), self.assertRaises(RuntimeError):
            catalog(engine, "test", 20)


class SourceQuality(unittest.TestCase):
    def test_migu_requests_exact_tier_without_changing_standard_url(self):
        engine = SimpleNamespace(source=MIGU, get=Mock(return_value=Mock()), _decryptresp=Mock(return_value={"data": {"url": "https://example.invalid/MP3_128_16_Stero/audio.mp3", "song": {"duration": 212}}}), audio_link_tester=SimpleNamespace(test=Mock(return_value={"ok": True, "ext": "mp3", "download_url": "https://example.invalid/MP3_128_16_Stero/audio.mp3"})))
        row = catalog_row(MIGU, deepcopy(RAW[MIGU]))
        song = _migu(engine, row, "standard")
        params = dict(engine.get.call_args.kwargs["params"])
        self.assertEqual(params["toneFlag"], "PQ")
        self.assertIn("MP3_128_16_Stero", song.download_url)
        self.assertEqual(song.raw_data["quality"], "standard")
        self.assertEqual(len(row["raw_data"]["search"]["rateFormats"]), 3)

    def test_qianqian_does_not_save_a_trial_clip_as_a_complete_song(self):
        engine = SimpleNamespace(APPID="test", _addsignandtstoparams=lambda params: params, get=Mock(return_value=Mock(json=lambda: {"data": {"trail_audio_info": {"path": "https://example.invalid/preview.mp3"}}})))
        with self.assertRaisesRegex(RuntimeError, "试听"):
            _qianqian(engine, catalog_row(QIANQIAN, RAW[QIANQIAN]), "standard")
        self.assertEqual(engine.get.call_args.kwargs["params"]["rate"], "128")

    def test_qianqian_does_not_advertise_an_unsupported_hires_tier(self):
        self.assertNotIn("hires", SOURCE_LEVELS[QIANQIAN])

    def test_qq_only_requests_selected_official_file_type_and_restores_module(self):
        from musicdl.modules.sources import qq
        from musicdl.modules import SongInfo

        original = qq.SongFileType
        requested = []
        def official(raw):
            requested.extend(qq.SongFileType.SORTED_QUALITIES.value)
            return SongInfo(source=QQ, ext="mp3", download_url="https://example.invalid/audio.mp3", download_url_status={"ok": True})
        with patch("source_adapters._qq_identity"):
            result = _qq(SimpleNamespace(_parsewithofficialapiv1=official), catalog_row(QQ, RAW[QQ]), "standard")
        self.assertEqual(requested, [("M500", ".mp3")])
        self.assertEqual(result.ext, "mp3")
        self.assertIs(qq.SongFileType, original)

    def test_high_sample_rate_aac_is_not_mislabeled_as_hires_lossless(self):
        audio = SimpleNamespace(info=SimpleNamespace(bits_per_sample=16, sample_rate=96000, bitrate=320000, codec="mp4a.40.2"))
        with patch("mutagen.File", return_value=audio), self.assertRaises(RuntimeError):
            _verify_audio_quality("unused", "hires")

    def test_qq_rejected_official_file_tries_another_hires_provider(self):
        from musicdl.modules import SongInfo

        def candidate(name):
            return SongInfo(source=QQ, ext="wav", download_url=f"https://example.invalid/{name}",
                            raw_data={"quality": "hires"}, download_url_status={"ok": True})
        ordinary, hires = candidate("ordinary"), candidate("hires")
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.json.return_value = {"data": {"url": hires.download_url}}
        accept = Mock(side_effect=[False, True])
        with patch("source_adapters._qq_identity"), patch("requests.get", return_value=response) as get, patch("source_adapters._song_from_url", return_value=hires):
            result = _qq(SimpleNamespace(_parsewithofficialapiv1=lambda raw: ordinary), catalog_row(QQ, RAW[QQ]), "hires", accept=accept)
        self.assertIs(result, hires)
        self.assertEqual([call.args[0] for call in accept.call_args_list], [ordinary, hires])
        self.assertEqual(get.call_args.kwargs["params"]["quality"], 11)

    def test_short_preview_fails_duration_validation(self):
        audio = SimpleNamespace(info=SimpleNamespace(sample_rate=44100, bitrate=128000, length=30, codec="mp3"))
        with patch("mutagen.File", return_value=audio), self.assertRaisesRegex(RuntimeError, "试听"):
            _verify_audio_quality("unused", "standard", 212)


class Downloads(unittest.TestCase):
    def test_all_other_sources_download_tag_and_name_only_the_selected_song(self):
        from musicdl.modules import SongInfo
        from mutagen import File

        for source, raw in RAW.items():
            with self.subTest(source=source), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                fixture = directory / "fixture.wav"
                audio_fixture(fixture)
                row = catalog_row(source, deepcopy(raw))
                row["duration_s"] = 0
                candidate = SongInfo(source=source, identifier=row["identifier"], song_name="错误的解析标题", singers="错误的解析歌手", ext="wav", downloaded_contents=fixture.read_bytes(), raw_data=deepcopy(row["raw_data"]), lyric="[00:00.00]歌词")
                events = CollectedEvents()
                with patch("source_adapters.resolve", return_value=candidate) as resolve, patch("tagging._cover_bytes", return_value=cover_fixture()):
                    run_job({"kind": "download", "songs": [{"index": 8, "song": row}], "quality": "lossless", "output_dir": str(directory / "out"), "stage_dir": str(directory / "stage")}, events)
                self.assertEqual(events.items[-1], {"type": "download_done", "succeeded": 1, "failed": 0})
                resolve.assert_called_once()
                done = next(event for event in events.items if event["type"] == "item_done")
                self.assertEqual(Path(done["path"]).name, "歌曲-歌手.wav")
                self.assertEqual(done["index"], 8)
                self.assertEqual(len(done["tags"]["written"]), 6)
                self.assertEqual(str(File(done["path"]).tags["TIT2"]), "歌曲")
                self.assertTrue(Path(done["path"]).with_suffix(".lrc").is_file())

    def test_duplicate_names_are_numbered_without_reintroducing_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            path = available_path(temp, "歌曲-歌手", "flac")
            path.touch()
            self.assertEqual(available_path(temp, "歌曲-歌手", "flac").name, "歌曲-歌手 (2).flac")


if __name__ == "__main__":
    unittest.main()
