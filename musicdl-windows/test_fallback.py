from copy import deepcopy
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
import wave
from unittest.mock import Mock, patch

from app import CollectedEvents
from backend import _client, run_job
from quality_options import SOURCE_LEVELS, fallback_levels
from test_tagging import audio_fixture


class AutomaticQualityFallback(unittest.TestCase):
    def test_every_source_falls_down_without_going_below_128(self):
        for source in SOURCE_LEVELS:
            with self.subTest(source=source):
                plan = fallback_levels({"source": source}, "lossless")
                self.assertEqual(plan[0], "lossless")
                self.assertEqual(plan[-1], "standard")
                self.assertNotIn("hires", plan)
                self.assertFalse(set(plan) & {"low", "aac48", "aac96", "ogg96", "migu_zq24"})

    def download(self, folder, resolver, preferred="lossless"):
        row = {"source": "NeteaseMusicClient", "identifier": "test", "song_name": "歌曲", "singers": "歌手", "album": "专辑", "needs_resolution": True, "raw_data": {"search": {}, "metadata": {"date": "2000"}}}
        events = CollectedEvents()
        with patch("backend._resolve_song", side_effect=lambda engine, selected, level, **kwargs: resolver(deepcopy(selected), level)) as resolve:
            run_job({"kind": "download", "songs": [{"index": 0, "song": row}], "quality": preferred, "output_dir": str(folder/"out"), "stage_dir": str(folder/"stage")}, events)
        return events.items, [call.args[2] for call in resolve.call_args_list]

    def test_resolution_failure_uses_real_320_audio_and_reports_actual_tier(self):
        from musicdl.modules import SongInfo

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            fixture = folder/"fixture.mp3"
            audio_fixture(fixture, bitrate=320000)
            def resolver(row, level):
                if level == "lossless":
                    raise RuntimeError("无损不可用")
                return SongInfo.fromdict({**row, "needs_resolution": False, "ext": "mp3", "downloaded_contents": fixture.read_bytes(), "lyric": "[00:00.00]歌词"})
            events, attempts = self.download(folder, resolver)
            self.assertEqual(attempts, ["lossless", "exhigh"])
            done = next(event for event in events if event["type"] == "item_done")
            self.assertTrue(done["ok"], str(events))
            self.assertEqual((done["requested_quality"], done["quality"]), ("lossless", "exhigh"))
            self.assertIn("自动调整", done["message"])
            self.assertEqual(Path(done["path"]).name, "歌曲-歌手.mp3")
            self.assertEqual(len(list((folder/"out").glob("*.mp3"))), 1)
            self.assertEqual(list((folder/"stage").iterdir()), [])

    def test_actual_encoding_mismatch_retries_a_lower_tier(self):
        from musicdl.modules import SongInfo

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            fixture = folder/"fixture.flac"
            audio_fixture(fixture)
            def resolver(row, level):
                return SongInfo.fromdict({**row, "ext": "flac", "downloaded_contents": fixture.read_bytes(), "lyric": "[00:00.00]歌词"})
            events, attempts = self.download(folder, resolver, "hires")
            self.assertEqual(attempts, ["hires", "lossless"])
            done = next(event for event in events if event["type"] == "item_done")
            self.assertTrue(done["ok"], str(events))
            self.assertEqual(done["quality"], "lossless")
            self.assertEqual(len(list((folder/"out").glob("*.flac"))), 1)
            self.assertEqual(list((folder/"stage").iterdir()), [])

    def test_all_unavailable_stops_at_128_and_saves_no_file(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            def unavailable(row, level):
                raise RuntimeError("无下载权限")
            events, attempts = self.download(folder, unavailable, "exhigh")
            self.assertEqual(attempts, ["exhigh", "higher", "standard"])
            self.assertEqual(events[-1], {"type": "download_done", "succeeded": 0, "failed": 1})
            self.assertEqual(list((folder/"out").iterdir()), [])
            self.assertEqual(list((folder/"stage").iterdir()), [])

    def run_netease_candidates(self, folder, real_hires, cached=False, preferred="hires", provider_level=None):
        from musicdl.modules import SongInfo
        from musicdl.modules.sources import netease

        cd, hires = folder / "cd.wav", folder / "hires.wav"
        audio_fixture(cd)
        with wave.open(str(hires), "wb") as audio:
            audio.setparams((1, 3, 96000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(9600 * 3))
        row = {"source": "NeteaseMusicClient", "identifier": "1", "song_name": "歌曲", "singers": "歌手", "needs_resolution": True, "raw_data": {"search": {"id": 1}}}
        if cached:
            row.update(needs_resolution=False, resolved_quality="hires", ext="wav", downloaded_contents=cd.read_bytes())
        client = _client([row["source"]], cache_dir=folder / "cache")
        engine = client.music_clients[row["source"]]
        calls = []

        def parser(name, fixture):
            def parse(*args, **kwargs):
                level = netease.MUSIC_QUALITIES[0]
                calls.append((level, name))
                return SongInfo.fromdict({**deepcopy(row), "ext": "wav", "downloaded_contents": fixture.read_bytes(), "raw_data": {"search": {"id": 1}, "quality": level, "download": {"data": {"level": provider_level or level}}}})
            return parse

        with ExitStack() as stack:
            for name in dir(engine):
                if name.startswith("_parsewith") and (name.endswith("api") or name == "_parsewithofficialapiv1"):
                    empty = Mock(side_effect=lambda *a, **k: SongInfo(source=row["source"]))
                    stack.enter_context(patch.object(engine, name, empty))
            stack.enter_context(patch.object(engine, "default_cookies", None))
            stack.enter_context(patch.object(engine, "_parsewithtmetuapi", parser("first", cd)))
            stack.enter_context(patch.object(engine, "_parsewithjfjtapi", parser("second", hires if real_hires else cd)))
            stack.enter_context(patch("backend._client", return_value=client))
            events = CollectedEvents()
            run_job({"kind": "download", "songs": [{"index": 0, "song": row}], "quality": preferred, "output_dir": str(folder / "out"), "stage_dir": str(folder / "stage")}, events)
        done = next(event for event in events.items if event["type"] == "item_done")
        self.assertTrue(done["ok"], str(events.items))
        self.assertEqual(len(list((folder / "out").glob("*.wav"))), 1)
        self.assertEqual(list((folder / "stage").iterdir()), [])
        return done, calls

    def test_master_tries_next_master_provider_before_lower_quality(self):
        with tempfile.TemporaryDirectory() as temp:
            done, calls = self.run_netease_candidates(Path(temp), True, preferred="jymaster")
            self.assertEqual(calls, [("jymaster", "first"), ("jymaster", "second")])
            self.assertEqual((done["requested_quality"], done["quality"]), ("jymaster", "jymaster"))
            self.assertIn("超清母带", done["message"])

    def test_lower_reported_profile_is_not_saved_as_master(self):
        with tempfile.TemporaryDirectory() as temp:
            done, calls = self.run_netease_candidates(Path(temp), True, preferred="jymaster", provider_level="hires")
            self.assertEqual(calls, [("jymaster", "first"), ("jymaster", "second"), ("jyeffect", "first"), ("jyeffect", "second"), ("hires", "first"), ("hires", "second")])
            self.assertEqual((done["requested_quality"], done["quality"]), ("jymaster", "hires"))

    def test_wrong_file_tries_another_provider_before_downgrading(self):
        with tempfile.TemporaryDirectory() as temp:
            done, calls = self.run_netease_candidates(Path(temp), real_hires=True)
            self.assertEqual(calls, [("hires", "first"), ("hires", "second")])
            self.assertEqual(done["quality"], "hires")
            self.assertEqual(done["audio_details"]["bits"], 24)
            self.assertEqual(done["audio_details"]["sample_rate"], 96000)
            self.assertIn("24-bit / 96 kHz", done["message"])
            self.assertNotIn("自动调整", done["message"])

    def test_downgrades_only_after_both_hires_files_fail_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            done, calls = self.run_netease_candidates(Path(temp), real_hires=False)
            self.assertEqual(calls, [("hires", "first"), ("hires", "second"), ("lossless", "first")])
            self.assertEqual((done["requested_quality"], done["quality"]), ("hires", "lossless"))
            self.assertEqual(done["audio_details"]["bits"], 16)
            self.assertIn("自动调整", done["message"])

    def test_wrong_cached_file_is_resolved_again_at_same_tier(self):
        with tempfile.TemporaryDirectory() as temp:
            done, calls = self.run_netease_candidates(Path(temp), real_hires=True, cached=True)
            self.assertEqual(calls, [("hires", "first"), ("hires", "second")])
            self.assertEqual(done["quality"], "hires")
            self.assertEqual(done["audio_details"]["bits"], 24)


if __name__ == "__main__":
    unittest.main()
