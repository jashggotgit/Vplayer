"""Unit and desktop UI tests for the simplified VPlayer app."""

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app import VPlayer
from organizer import PREFS_FILE, load_json, parse_subtitles, scan_library


class TestVPlayer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication(["VPlayerTest"])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.tv_dir = self.root / "TV Shows"
        self.show_dir = self.tv_dir / "Breaking Bad"
        self.season_dir = self.show_dir / "Season 1"
        self.movie_dir = self.root / "Parasite (2019)"
        self.data_file = self.root / "vplayer_data.json"

        self.season_dir.mkdir(parents=True)
        self.movie_dir.mkdir(parents=True)
        (self.movie_dir / "Subs").mkdir()

        (self.season_dir / "Breaking.Bad.S01E10.720p.mp4").write_bytes(b"EP10" * 50)
        (self.season_dir / "Breaking.Bad.S01E02.720p.mp4").write_bytes(b"EP02" * 50)
        (self.season_dir / "Breaking.Bad.S01E02.720p.en.srt").write_text(
            "1\n00:00:01,000 --> 00:00:03,500\nSay my name.\n",
            encoding="utf-8",
        )
        (self.movie_dir / "Parasite.2019.1080p.mp4").write_bytes(b"MOVIE" * 100)
        (self.movie_dir / "Subs" / "2_English.srt").write_text(
            "1\n00:00:02,000 --> 00:00:04,000\n<i>Respect.</i>\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_sorts_tv_shows_and_movies(self):
        lib = scan_library([str(self.tv_dir), str(self.movie_dir)])
        self.assertEqual(len(lib["tv_shows"]), 1)
        self.assertEqual(len(lib["movies"]), 1)

        show = lib["tv_shows"][0]
        self.assertEqual(show["title"], "Breaking Bad")
        self.assertEqual(show["folders"], [str(self.show_dir.resolve())])
        self.assertEqual([e["episode"] for e in show["seasons"][0]["episodes"]], [2, 10])
        self.assertEqual(show["seasons"][0]["episodes"][0]["subtitles"][0]["language"], "english")

        movie = lib["movies"][0]
        self.assertEqual(movie["title"], "Parasite")
        self.assertEqual(movie["year"], 2019)
        self.assertEqual(movie["subtitles"][0]["label"], "English")

    def test_parse_subtitles_and_binary_search(self):
        srt = self.season_dir / "Breaking.Bad.S01E02.720p.en.srt"
        self.assertEqual(parse_subtitles(srt), [(1.0, 3.5, "Say my name.")])

        ass = self.season_dir / "test.ass"
        ass.write_text(
            "[Events]\nFormat: Layer, Start, End, Style, Text\n"
            "Dialogue: 0,0:00:02.00,0:00:04.50,Default,{\\i1}Line 1{\\i0}\\NLine 2\n",
            encoding="utf-8",
        )
        self.assertEqual(parse_subtitles(ass), [(2.0, 4.5, "Line 1\nLine 2")])

    def test_prefs_save_restart_and_reclassify(self):
        win = VPlayer(self.data_file, [str(self.tv_dir), str(self.movie_dir)])
        try:
            show = win.library["tv_shows"][0]
            ep = show["seasons"][0]["episodes"][0]
            win.play_item(ep, show)
            win.set_delay(0.3)
            win.slider_size.setValue(28)
            win.save_prefs()

            # Check fast bisect lookup respects delay (+0.3s shifts 1.0..3.5 -> 1.3..3.8)
            win.update_subtitle(1500)
            self.assertEqual(win.view.current_text, "Say my name.")
            win.update_subtitle(1100)
            self.assertEqual(win.view.current_text, "")

            prefs_path = self.show_dir / PREFS_FILE
            self.assertTrue(prefs_path.is_file())
            saved = load_json(prefs_path, {})
            self.assertEqual(saved["delay"], 0.3)
            self.assertEqual(saved["size"], 28)
        finally:
            win.close()

        # Reopen window -> remembers folders, prefs, and supports movie -> TV reclassification
        win2 = VPlayer(self.data_file)
        try:
            self.assertEqual(len(win2.library["tv_shows"]), 1)
            self.assertEqual(len(win2.library["movies"]), 1)
            self.assertEqual(win2.prefs_map["breaking bad"]["delay"], 0.3)
            self.assertEqual(win2.prefs_map["breaking bad"]["size"], 28)

            win2.movies_list.setCurrentRow(0)
            win2.move_movie_to_tv()
            self.assertEqual(len(win2.library["movies"]), 0)
            self.assertEqual(len(win2.library["tv_shows"]), 2)
        finally:
            win2.close()


if __name__ == "__main__":
    unittest.main()
