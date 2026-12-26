"""Unit tests for vplayer.organizer."""

import unittest

from vplayer.organizer import organize_media


def _entry(
    fid: str,
    root_id: str,
    root_name: str,
    rel_path: str,
    size: int = 500_000_000,
    force_type: str = "auto",
) -> dict:
    name = rel_path.rsplit("/", 1)[-1]
    return {
        "id": fid,
        "root_id": root_id,
        "root_name": root_name,
        "rel_path": rel_path,
        "name": name,
        "size": size,
        "last_modified": 1700000000000,
        "force_type": force_type,
    }


class TestOrganizer(unittest.TestCase):
    def test_separates_tv_shows_and_discrete_movies(self) -> None:
        files = [
            _entry("v1", "r1", "Breaking Bad", "Season 1/Breaking.Bad.S01E10.720p.mp4"),
            _entry("v2", "r1", "Breaking Bad", "Season 1/Breaking.Bad.S01E02.720p.mp4"),
            _entry("s1", "r1", "Breaking Bad", "Season 1/Breaking.Bad.S01E02.720p.en.srt", size=40_000),
            _entry("s2", "r1", "Breaking Bad", "Season 1/Breaking.Bad.S01E02.720p.en.forced.srt", size=12_000),
            _entry("p1", "r1", "Breaking Bad", "vplayer_prefs.json", size=350),
            _entry("m1", "r2", "Parasite (2019)", "Parasite.2019.1080p.WEB-DL.mp4"),
            _entry("ms1", "r2", "Parasite (2019)", "Subs/2_English.srt", size=50_000),
            _entry("m2", "loose", "", "Blade.Runner.2049.1920x1080.x265.mkv"),
        ]
        res = organize_media(files)

        self.assertEqual(len(res["tv_shows"]), 1)
        show = res["tv_shows"][0]
        self.assertEqual(show["title"], "Breaking Bad")
        self.assertEqual(show["season_count"], 1)
        self.assertEqual(show["episode_count"], 2)

        # Numeric episode ordering: E02 before E10
        eps = show["seasons"][0]["episodes"]
        self.assertEqual([e["episode"] for e in eps], [2, 10])

        # Subtitle matching and metadata
        e2_subs = eps[0]["subtitles"]
        self.assertEqual(len(e2_subs), 2)
        self.assertEqual(e2_subs[0]["language"], "en")
        self.assertFalse(e2_subs[0]["is_forced"])
        self.assertTrue(e2_subs[1]["is_forced"])

        # Existing vplayer_prefs.json attached to show folder ref
        self.assertEqual(len(show["folder_refs"]), 1)
        self.assertEqual(show["folder_refs"][0]["rel_dir"], "")
        self.assertIsNotNone(show["folder_refs"][0]["prefs_file"])

        # Discrete movies separated cleanly (1920x1080 did NOT trigger NxNN episode match!)
        self.assertEqual(len(res["movies"]), 2)
        titles = {m["title"]: m for m in res["movies"]}
        self.assertIn("Blade Runner 2049", titles)
        self.assertIn("Parasite", titles)
        self.assertEqual(titles["Parasite"]["year"], 2019)
        self.assertEqual(len(titles["Parasite"]["subtitles"]), 1)
        self.assertEqual(titles["Parasite"]["subtitles"][0]["label"], "English")

    def test_merges_separate_season_folders_and_keeps_both_folder_refs(self) -> None:
        files = [
            _entry("a1", "r1", "The.Bear.S01.1080p.WEB-DL", "The.Bear.S01E01.mp4"),
            _entry("a2", "r2", "The.Bear.S02.1080p.WEB-DL", "The.Bear.S02E01.mp4"),
        ]
        res = organize_media(files)
        self.assertEqual(len(res["tv_shows"]), 1)
        show = res["tv_shows"][0]
        self.assertEqual(show["title"], "The Bear")
        self.assertEqual(show["season_count"], 2)
        self.assertEqual(len(show["folder_refs"]), 2)

    def test_container_folder_targets_individual_show_folders(self) -> None:
        files = [
            _entry("f1", "r0", "TV Shows", "Severance/Season 1/Severance.S01E01.mp4"),
            _entry("p1", "r0", "TV Shows", "Severance/vplayer_prefs.json", size=300),
            _entry("f2", "r0", "TV Shows", "Frieren/[SubsPlease] Frieren - 01 (1080p) [1234ABCD].mkv"),
            _entry("f3", "r0", "TV Shows", "Frieren/[SubsPlease] Frieren - 02 (1080p) [5678EF01].mkv"),
        ]
        res = organize_media(files)
        self.assertEqual(len(res["tv_shows"]), 2)
        by_title = {s["title"]: s for s in res["tv_shows"]}

        sev = by_title["Severance"]
        self.assertEqual(sev["folder_refs"][0]["rel_dir"], "Severance")
        self.assertIsNotNone(sev["folder_refs"][0]["prefs_file"])

        frieren = by_title["Frieren"]
        self.assertEqual(frieren["folder_refs"][0]["rel_dir"], "Frieren")
        self.assertEqual([e["episode"] for e in frieren["seasons"][0]["episodes"]], [1, 2])

    def test_episode_wrapper_subfolders_and_subs_subdir(self) -> None:
        files = [
            _entry("v1", "r0", "Dark", "Season 01/Dark.S01E01.1080p/Dark.S01E01.1080p.mp4"),
            _entry("s1", "r0", "Dark", "Season 01/Dark.S01E01.1080p/Subs/3_English.SDH.srt", size=45_000),
            _entry("v2", "r0", "Dark", "Season 01/Dark.S01E02.1080p/Dark.S01E02.1080p.mp4"),
        ]
        res = organize_media(files)
        self.assertEqual(len(res["tv_shows"]), 1)
        dark = res["tv_shows"][0]
        self.assertEqual(dark["title"], "Dark")
        self.assertEqual(dark["folder_refs"][0]["rel_dir"], "")
        self.assertEqual(len(dark["seasons"][0]["episodes"][0]["subtitles"]), 1)
        self.assertEqual(dark["seasons"][0]["episodes"][0]["subtitles"][0]["label"], "English (SDH)")

    def test_ignores_sample_videos_when_main_movie_present(self) -> None:
        files = [
            _entry("m1", "r0", "Arrival (2016)", "Arrival.2016.1080p.mp4", size=2_000_000_000),
            _entry("smp", "r0", "Arrival (2016)", "sample.mp4", size=15_000_000),
        ]
        res = organize_media(files)
        self.assertEqual(len(res["movies"]), 1)
        self.assertEqual(res["movies"][0]["title"], "Arrival")

    def test_force_type_override(self) -> None:
        files = [
            _entry("v1", "loose", "", "My.Home.Clip.mp4", force_type="tv"),
        ]
        res = organize_media(files)
        self.assertEqual(len(res["tv_shows"]), 1)
        self.assertEqual(len(res["movies"]), 0)


if __name__ == "__main__":
    unittest.main()
