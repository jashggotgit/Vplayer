"""Integration tests for VPlayer HTTP server, Range streaming, subtitles, and folder prefs."""

import base64
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from app import start_server

_NO_PROXY_OPENER = build_opener(ProxyHandler({}))


class TestVPlayerServer(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.media_dir = self.root / "media"
        self.show_dir = self.media_dir / "Severance"
        self.season_dir = self.show_dir / "Season 1"
        self.movie_dir = self.media_dir / "Dune (2021)"
        self.outside_dir = self.root / "outside_secret"
        self.data_dir = self.root / "appdata"

        self.season_dir.mkdir(parents=True)
        self.movie_dir.mkdir(parents=True)
        self.outside_dir.mkdir(parents=True)

        self.video_bytes = b"0123456789ABCDEF" * 64  # 1024 bytes
        (self.season_dir / "Severance.S01E01.mp4").write_bytes(self.video_bytes)
        (self.season_dir / "Severance.S01E01.en.srt").write_text(
            "1\n00:00:01,000 --> 00:00:03,000\nWork is mysterious.\n",
            encoding="utf-8",
        )
        (self.movie_dir / "Dune.2021.1080p.mp4").write_bytes(b"MOVIEBYTES" * 100)

        self.server = start_server(
            host="127.0.0.1",
            port=0,
            libraries=[str(self.media_dir)],
            data_dir=str(self.data_dir),
        )
        port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self._tmp.cleanup()

    def _get_json(self, path: str) -> dict:
        with _NO_PROXY_OPENER.open(f"{self.base_url}{path}") as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _post_json(self, path: str, body: dict) -> dict:
        req = Request(
            f"{self.base_url}{path}",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with _NO_PROXY_OPENER.open(req) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def test_static_assets_and_health(self) -> None:
        with _NO_PROXY_OPENER.open(f"{self.base_url}/") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/html", resp.headers["Content-Type"])
            self.assertIn("VPlayer", resp.read().decode("utf-8"))

        with _NO_PROXY_OPENER.open(f"{self.base_url}/app.js") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("javascript", resp.headers["Content-Type"])

        health = self._get_json("/api/health")
        self.assertEqual(health["status"], "ok")

    def test_library_scan_range_streaming_and_subtitles(self) -> None:
        lib = self._get_json("/api/library")
        self.assertEqual(len(lib["tv_shows"]), 1)
        self.assertEqual(len(lib["movies"]), 1)

        show = lib["tv_shows"][0]
        self.assertEqual(show["title"], "Severance")
        ep = show["seasons"][0]["episodes"][0]
        self.assertEqual(ep["episode_code"], "S01E01")
        self.assertEqual(len(ep["subtitles"]), 1)

        # Full stream
        with _NO_PROXY_OPENER.open(f"{self.base_url}/api/stream?id={ep['id']}") as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers["Accept-Ranges"], "bytes")
            self.assertEqual(resp.read(), self.video_bytes)

        # Partial byte range stream
        req = Request(
            f"{self.base_url}/api/stream?id={ep['id']}",
            headers={"Range": "bytes=10-25"},
        )
        with _NO_PROXY_OPENER.open(req) as resp:
            self.assertEqual(resp.status, 206)
            self.assertEqual(resp.headers["Content-Range"], f"bytes 10-25/{len(self.video_bytes)}")
            self.assertEqual(resp.read(), self.video_bytes[10:26])

        # Out-of-bounds range -> 416
        bad_req = Request(
            f"{self.base_url}/api/stream?id={ep['id']}",
            headers={"Range": "bytes=99999-"},
        )
        with self.assertRaises(HTTPError) as ctx:
            _NO_PROXY_OPENER.open(bad_req)
        self.assertEqual(ctx.exception.code, 416)

        # Indexed subtitle cues fetch
        sub_id = ep["subtitles"][0]["id"]
        cues_res = self._get_json(f"/api/subtitles/cues?id={sub_id}")
        self.assertEqual(cues_res["cue_count"], 1)
        self.assertEqual(cues_res["cues"][0]["text"], "Work is mysterious.")

    def test_save_prefs_directly_into_tv_show_folder_and_prevent_outside_writes(self) -> None:
        lib = self._get_json("/api/library")
        show = lib["tv_shows"][0]
        prefs_payload = {
            "show_title": "Severance",
            "subtitles": {
                "enabled": True,
                "preferred_language": "en",
                "delay_seconds": -0.3,
                "style": {"font_size_px": 28, "color": "#ffe066"},
            },
        }
        res = self._post_json(
            "/api/prefs/save",
            {
                "show_key": show["key"],
                "prefs": prefs_payload,
                "folder_refs": show["folder_refs"],
            },
        )
        expected_file = self.show_dir / "vplayer_prefs.json"
        self.assertTrue(expected_file.exists())
        self.assertIn(str(expected_file.resolve()), res["written_files"])

        saved_json = json.loads(expected_file.read_text(encoding="utf-8"))
        self.assertEqual(saved_json["subtitles"]["preferred_language"], "en")
        self.assertEqual(saved_json["subtitles"]["delay_seconds"], -0.3)

        # Attempt to save to an unapproved directory outside linked roots -> must NOT write there
        self._post_json(
            "/api/prefs/save",
            {
                "show_key": "sneaky",
                "prefs": prefs_payload,
                "explicit_dir": str(self.outside_dir),
            },
        )
        self.assertFalse((self.outside_dir / "vplayer_prefs.json").exists())

        # Re-scanning library detects vplayer_prefs.json inside Severance folder
        lib2 = self._get_json("/api/library")
        dp_key = f"{show['folder_refs'][0]['root_id']}::{show['folder_refs'][0]['rel_dir']}"
        self.assertIn(dp_key, lib2["disk_prefs"])
        self.assertEqual(lib2["disk_prefs"][dp_key]["subtitles"]["style"]["color"], "#ffe066")

    def test_organize_and_base64_subtitle_parse_endpoints(self) -> None:
        org = self._post_json(
            "/api/organize",
            {
                "files": [
                    {
                        "id": "x1",
                        "root_id": "drop1",
                        "root_name": "Andor",
                        "rel_path": "Season 1/Andor.S01E01.mp4",
                        "name": "Andor.S01E01.mp4",
                        "size": 1000,
                    },
                    {
                        "id": "m1",
                        "root_id": "loose",
                        "root_name": "",
                        "rel_path": "Interstellar.2014.1080p.mp4",
                        "name": "Interstellar.2014.1080p.mp4",
                        "size": 2000,
                    },
                ]
            },
        )
        self.assertEqual(len(org["tv_shows"]), 1)
        self.assertEqual(len(org["movies"]), 1)
        self.assertEqual(org["tv_shows"][0]["title"], "Andor")
        self.assertEqual(org["movies"][0]["title"], "Interstellar")

        srt_b64 = base64.b64encode(b"1\n00:00:01,000 --> 00:00:02,000\nHello!\n").decode("ascii")
        parsed = self._post_json(
            "/api/subtitles/parse",
            {"filename": "test.srt", "content_base64": srt_b64, "as_vtt": True},
        )
        self.assertEqual(parsed["cue_count"], 1)
        self.assertIn("WEBVTT", parsed["vtt"])

    def test_head_stream_static_traversal_block_and_override(self) -> None:
        lib = self._get_json("/api/library")
        ep = lib["tv_shows"][0]["seasons"][0]["episodes"][0]
        movie = lib["movies"][0]

        head_req = Request(f"{self.base_url}/api/stream?id={ep['id']}", method="HEAD")
        with _NO_PROXY_OPENER.open(head_req) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(int(resp.headers["Content-Length"]), len(self.video_bytes))
            self.assertEqual(resp.read(), b"")

        # Static path traversal must be blocked
        with self.assertRaises(HTTPError) as ctx:
            _NO_PROXY_OPENER.open(f"{self.base_url}/../app.py")
        self.assertIn(ctx.exception.code, (403, 404))

        # Reclassify movie into TV shows via /api/override
        override_key = f"{movie['root_id']}/{movie['rel_path']}"
        updated = self._post_json("/api/override", {"item_key": override_key, "force_type": "tv"})
        self.assertEqual(len(updated["movies"]), 0)
        self.assertEqual(len(updated["tv_shows"]), 2)


if __name__ == "__main__":
    unittest.main()
