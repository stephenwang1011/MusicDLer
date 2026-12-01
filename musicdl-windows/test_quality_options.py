from copy import deepcopy
from pathlib import Path
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import MusicDLApp
from backend import _verify_audio_quality
from quality_options import LOSSLESS_LEVELS, NOMINAL_BITRATES, SOURCE_LEVELS, available_levels, fallback_levels, quality_choices, quality_label


def migu_row(*formats):
    return {"source": "MiguMusicClient", "raw_data": {"search": {"rateFormats": [{"formatType": value} for value in formats]}}}


class QualityCapabilities(unittest.TestCase):
    def test_source_menus_follow_native_formats(self):
        qianqian = quality_choices("QianqianMusicClient")
        self.assertNotIn("low", qianqian.values())
        self.assertIn("standard", qianqian.values())
        self.assertNotIn("hires", qianqian.values())
        self.assertNotIn("higher", quality_choices("KuwoMusicClient").values())
        migu = quality_choices("MiguMusicClient")
        self.assertIn("migu_zq32", migu.values())
        self.assertNotIn("hires", migu.values())
        qq = quality_choices("QQMusicClient")
        self.assertNotIn("aac48", qq.values())
        self.assertIn("ogg192", qq.values())

    def test_display_threshold_keeps_128_and_labels_every_choice(self):
        for source in SOURCE_LEVELS:
            with self.subTest(source=source):
                options = quality_choices(source)
                self.assertIn("standard", options.values())
                for label, level in options.items():
                    self.assertIn("kbps", label)
                    self.assertTrue(level in LOSSLESS_LEVELS or NOMINAL_BITRATES[level] >= 128000)
                self.assertNotIn("aac96", options.values())

    def test_catalog_files_and_rates_hide_missing_profiles(self):
        qq = {"source": "QQMusicClient", "raw_data": {"search": {"file": {"size_128mp3": 100, "size_flac": 1000, "size_hires": 0}}}}
        self.assertEqual(available_levels(qq), ("standard", "lossless"))
        netease = {"source": "NeteaseMusicClient", "raw_data": {"search": {"l": {"br": 128000}, "m": {"br": 192000}, "h": None, "sq": None, "hr": None, "je": None, "jm": None}}}
        self.assertEqual(available_levels(netease), ("standard", "higher"))
        qianqian = {"source": "QianqianMusicClient", "raw_data": {"search": {"allRate": ["64", "128"]}}}
        self.assertEqual(available_levels(qianqian), ("low", "standard"))

    def test_enhanced_profiles_missing_from_cloudsearch_are_still_attempted(self):
        row = {"source": "NeteaseMusicClient", "raw_data": {"search": {"sq": {"size": 42000000}, "hr": {"size": 42000000}}}}
        self.assertEqual(fallback_levels(row, "jymaster"), ["jymaster", "jyeffect", "hires", "lossless"])
        self.assertEqual(fallback_levels(row, "lossless"), ["lossless"])
        for source in SOURCE_LEVELS:
            enhanced = set(quality_choices(source).values()) & {"jyeffect", "jymaster"}
            self.assertEqual(enhanced, {"jyeffect", "jymaster"} if source == "NeteaseMusicClient" else set())

    def test_preferred_tier_stays_available_when_tracks_need_fallback(self):
        rows = [migu_row("PQ", "HQ", "SQ", "ZQ24"), migu_row("PQ", "HQ")]
        original = deepcopy(rows)
        self.assertEqual(fallback_levels(rows[1], "lossless"), ["exhigh", "standard"])
        self.assertIn("lossless", quality_choices("MiguMusicClient").values())
        self.assertEqual(fallback_levels(rows[0], "lossless"), ["lossless", "exhigh", "standard"])
        self.assertEqual(rows, original)

    def test_encrypted_only_track_has_no_plain_audio_choice(self):
        self.assertEqual(available_levels(migu_row("Z3D", "3D")), ())

    def test_extra_profiles_validate_bitrate_and_sample_depth(self):
        for level, bits, rate, bitrate, codec in (("low", 0, 44100, 64000, "mp3"), ("higher", 0, 44100, 192000, "mp3"), ("aac48", 16, 44100, 48000, "mp4a.40.2"), ("migu_zq24", 24, 96000, 3000000, "flac"), ("migu_zq32", 32, 96000, 4000000, "flac")):
            with self.subTest(level=level), patch("mutagen.File", return_value=SimpleNamespace(info=SimpleNamespace(bits_per_sample=bits, sample_rate=rate, bitrate=bitrate, codec=codec))):
                _verify_audio_quality("unused", level)
        for level, bits, bitrate, codec in (("low", 0, 128000, "mp3"), ("higher", 0, 320000, "mp3"), ("aac48", 0, 48000, "mp3"), ("migu_zq32", 24, 3000000, "flac")):
            with self.subTest(wrong_level=level), patch("mutagen.File", return_value=SimpleNamespace(info=SimpleNamespace(bits_per_sample=bits, sample_rate=96000, bitrate=bitrate, codec=codec))), self.assertRaises(RuntimeError):
                _verify_audio_quality("unused", level)

    def test_gui_updates_with_source_and_checked_tracks(self):
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as temp, patch("app.data_folder", return_value=Path(temp)):
                app = MusicDLApp(root)
                app.source.set("咪咕音乐")
                app.source_changed()
                self.assertIn(quality_label("migu_zq32", "MiguMusicClient"), app.quality_combo.cget("values"))
                rows = [{**migu_row("PQ", "SQ"), "song_name": "歌曲 A"}, {**migu_row("HQ"), "song_name": "歌曲 B"}]
                app._event({"type": "search_done", "songs": rows})
                app.set_checked(0, True)
                app.refresh_selection()
                self.assertIn("lossless", app.quality_options.values())
                self.assertEqual(app.quality_options[app.quality.get()], "lossless")
                app.set_checked(1, True)
                app.refresh_selection()
                self.assertEqual(app.quality_options[app.quality.get()], "lossless")
                self.assertEqual(str(app.download_button.cget("state")), "normal")
                app.source.set("千千音乐")
                app.source_changed()
                self.assertFalse(app.rows)
                self.assertEqual(tuple(app.quality_options.values()), ("standard", "exhigh", "lossless"))
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
