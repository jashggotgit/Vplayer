"""Simple unit and integration tests for VPlayer."""

import base64
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from app import start_server
from organizer import organize_files, to_webvtt

NO_PROXY = build_opener(ProxyHandler({}))


def _item(fid: str, root_id: str, root_name: str, rel_path: str, size: int = 500_000_000) -> dict:
    return {
        "id": fid,
        "root_id": root_id,
        "root_name": root_name,
        "rel_path": rel_path,
        "name": rel_path.rsplit("/", 1)[-1],
        "size": size,
    }


class TestOrganizerAndSubtitles(unittest.TestCase):
    def test_sorts_tv_shows_and_discrete_movies(self) -> None:
        files = [
            _item("v1", "r1", "Breaking Bad", "Season 1/Breaking.Bad.S01E10.720p.mp4"),
            _item("v2", "r1", "Breaking Bad", "Season 1/Breaking.Bad.S01E02.720p.mp4"),
            _item("s1", "r1", "Breaking Bad", "Season 1/Breaking.Bad.S01E02.720p.en.srt", size=20_000),
            _item("s2", "r1", "Breaking Bad", "Season 1/Breaking.Bad.S01E02.720p.en.forced.srt", size=5_000),
            _item("p1", "r1", "Breaking Bad", "vplayer_prefs.json", size=300),
            _item("m1", "r2", "Parasite (2019)", "Parasite.2019.1080p.mp4"),
            _item("ms", "r2", "Parasite (2019)", "Subs/2_English.srt", size=30_000),
            _item("m2", "loose", "", "Blade.Runner.2049.1920x1080.x265.mkv"),
        ]
        res = organize_files(files)

        self.assertEqual(len(res["tv_shows"]), 1)
        show = res["tv_shows"][0]
        self.assertEqual(show["title"], "Breaking Bad")
        eps = show["seasons"][0]["episodes"]
        self.assertEqual([e["episode"] for e in eps], [2, 10])
        self.assertFalse(eps[0]["subtitles"][0]["is_forced"])
        self.assertIsNotNone(show["folder_refs"][0]["prefs_file"])

        self.assertEqual(len(res["movies"]), 2)
        movies = {m["title"]: m for m in res["movies"]}
        self.assertIn("Blade Runner 2049", movies)
        self.assertEqual(movies["Parasite"]["year"], 2019)
        self.assertEqual(movies["Parasite"]["subtitles"][0]["label"], "English")

    def test_container_folder_and_anime_episode_sorting(self) -> None:
        files = [
            _item("a1", "r0", "TV Shows", "Severance/Season 1/Severance.S01E01.mp4"),
            _item("a2", "r0", "TV Shows", "Frieren/[SubsPlease] Frieren - 01 (1080p).mkv"),
            _item("a3", "r0", "TV Shows", "Frieren/[SubsPlease] Frieren - 02 (1080p).mkv"),
        ]
        res = organize_files(files)
        by_title = {s["title"]: s for s in res["tv_shows"]}
        self.assertEqual(by_title["Severance"]["folder_refs"][0]["rel_dir"], "Severance")
        self.assertEqual([e["episode"] for e in by_title["Frieren"]["seasons"][0]["episodes"]], [1, 2])

    def test_srt_and_ass_to_webvtt(self) -> None:
        srt = b"\xef\xbb\xbf1\r\n00:00:01,000 --> 00:00:03,000\r\n<i>Hello</i> <script>x</script>\r\n"
        vtt = to_webvtt(srt, "ep.srt", delay_seconds=0.5)
        self.assertTrue(vtt.startswith("WEBVTT"))
        self.assertIn("00:00:01.500 --> 00:00:03.500", vtt)
        self.assertIn("<i>Hello</i> &lt;script&gt;x&lt;/script&gt;", vtt)

        ass = (
            "[Events]\nFormat: Layer, Start, End, Style, Text\n"
            "Dialogue: 0,0:00:02.00,0:00:04.00,Default,Hi, there\\NLine 2\n"
            "Dialogue: 0,0:00:05.00,0:00:06.00,Draw,{\\p1}m 0 0{\\p0}\n"
        ).encode("utf-8")
        ass_vtt = to_webvtt(ass, "ep.ass")
        self.assertIn("Hi, there\nLine 2", ass_vtt)
        self.assertNotIn("m 0 0", ass_vtt)


class TestServerAndPersistence(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.media = self.root / "media"
        self.show_dir = self.media / "Severance"
        self.season_dir = self.show_dir / "Season 1"
        self.movie_dir = self.media / "Dune (2021)"
        self.outside = self.root / "outside"
        self.data_file = self.root / "vplayer_data.json"

        self.season_dir.mkdir(parents=True)
        self.movie_dir.mkdir(parents=True)
        self.outside.mkdir(parents=True)

        self.video_data = b"0123456789ABCDEF" * 32
        (self.season_dir / "Severance.S01E01.mp4").write_bytes(self.video_data)
        (self.season_dir / "Severance.S01E01.en.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nHello world\n", encoding="utf-8"
        )
        (self.movie_dir / "Dune.2021.1080p.mp4").write_bytes(b"MOVIE" * 100)

        self.server = start_server("127.0.0.1", 0, [str(self.media)], self.data_file)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self._tmp.cleanup()

    def _get_json(self, path: str, base: str | None = None) -> dict:
        with NO_PROXY.open(f"{base or self.url}{path}") as r:
            return json.loads(r.read().decode("utf-8"))

    def _post_json(self, path: str, body: dict, base: str | None = None) -> dict:
        req = Request(
            f"{base or self.url}{path}",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with NO_PROXY.open(req) as r:
            return json.loads(r.read().decode("utf-8"))

    def test_streaming_subtitles_and_saving_prefs_in_show_folder(self) -> None:
        lib = self._get_json("/api/library")
        show = lib["tv_shows"][0]
        ep = show["seasons"][0]["episodes"][0]
        sub_id = ep["subtitles"][0]["id"]

        # Range request (206) and invalid range (416)
        req = Request(f"{self.url}/api/stream?id={ep['id']}", headers={"Range": "bytes=4-15"})
        with NO_PROXY.open(req) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.read(), self.video_data[4:16])

        with self.assertRaises(HTTPError) as err:
            NO_PROXY.open(Request(f"{self.url}/api/stream?id={ep['id']}", headers={"Range": "bytes=99999-"}))
        self.assertEqual(err.exception.code, 416)

        # VTT endpoint
        with NO_PROXY.open(f"{self.url}/api/subtitles.vtt?id={sub_id}") as r:
            self.assertIn("Hello world", r.read().decode("utf-8"))

        # Base64 subtitle endpoint
        b64 = base64.b64encode(b"1\n00:00:01,000 --> 00:00:02,000\nSub\n").decode("ascii")
        vtt_res = self._post_json("/api/subtitles.vtt", {"filename": "a.srt", "content_base64": b64})
        self.assertIn("WEBVTT", vtt_res["vtt"])

        # Save prefs inside TV show folder & reject outside folder
        self._post_json("/api/prefs", {
            "key": show["key"],
            "prefs": {"subtitles": {"enabled": True, "language": "en"}},
            "folder_refs": show["folder_refs"],
            "explicit_dir": str(self.outside),
        })
        self.assertTrue((self.show_dir / "vplayer_prefs.json").exists())
        self.assertFalse((self.outside / "vplayer_prefs.json").exists())

    def test_restart_keeps_linked_folders_and_browser_session(self) -> None:
        self._post_json("/api/session", {
            "roots": [{"rootId": "b_1", "rootName": "Andor", "kind": "directory", "entries": [{"name": "S01E01.mp4"}]}],
            "overrides": {"b_1/S01E01.mp4": "tv"},
        })

        # Stop server, then start a fresh server with the same data_file
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

        self.server = start_server("127.0.0.1", 0, data_file=self.data_file)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

        lib = self._get_json("/api/library")
        self.assertEqual(len(lib["tv_shows"]), 1)
        self.assertEqual(len(lib["movies"]), 1)
        self.assertEqual(lib["session"]["roots"][0]["rootName"], "Andor")
        self.assertEqual(lib["session"]["overrides"]["b_1/S01E01.mp4"], "tv")


if __name__ == "__main__":
    unittest.main()
