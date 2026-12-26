"""Threaded HTTP server with API routes, subtitle conversion, and HTTP Range video streaming."""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import subprocess
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from vplayer import __version__
from vplayer.organizer import organize_media
from vplayer.storage import MediaStore
from vplayer.subtitles import cues_to_vtt, parse_subtitle_bytes

STATIC_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

VIDEO_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".ogv": "video/ogg",
    ".avi": "video/x-msvideo",
    ".ts": "video/mp2t",
    ".m2ts": "video/mp2t",
}

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
STREAM_CHUNK_SIZE = 256 * 1024
MAX_JSON_BODY_BYTES = 16 * 1024 * 1024  # 16 MB


def _has_tkinter() -> bool:
    try:
        import tkinter  # noqa: F401
        return True
    except Exception:
        return False


def parse_byte_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Parse an HTTP Range header into inclusive (start, end) byte bounds, or None if invalid."""
    if file_size <= 0:
        return None
    m = RANGE_RE.match(range_header.strip())
    if not m:
        return None
    start_str, end_str = m.groups()
    if not start_str and not end_str:
        return None

    if not start_str:
        # Suffix range: bytes=-500
        suffix = int(end_str)
        if suffix <= 0:
            return None
        start = max(0, file_size - suffix)
        end = file_size - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str else file_size - 1
        if start >= file_size:
            return None
        end = min(end, file_size - 1)
        if end < start:
            return None

    return start, end


class VPlayerHTTPServer(ThreadingHTTPServer):
    """Multi-threaded HTTP server carrying MediaStore and static asset directory."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        store: MediaStore,
        static_dir: Path,
    ) -> None:
        self.store = store
        self.static_dir = static_dir.resolve()
        self.project_root = self.static_dir.parent.resolve()
        super().__init__(server_address, VPlayerRequestHandler)


class VPlayerRequestHandler(BaseHTTPRequestHandler):
    """Request handler for VPlayer static UI, media organization API, subtitles, and video streaming."""

    server_version = f"VPlayer/{__version__}"
    protocol_version = "HTTP/1.1"

    @property
    def app_server(self) -> VPlayerHTTPServer:
        return self.server  # type: ignore[return-value]

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console output clean unless debugging; suppress noisy per-range logs
        pass

    def handle(self) -> None:
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self._send_json({"error": message}, status=status)

    def _read_json_body(self) -> dict[str, Any]:
        length_str = self.headers.get("Content-Length", "0")
        try:
            length = int(length_str)
        except ValueError:
            raise ValueError("Invalid Content-Length header.")
        if length < 0 or length > MAX_JSON_BODY_BYTES:
            raise ValueError("Request body too large.")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON payload: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object.")
        return data

    def _serve_static(self, rel_path: str) -> None:
        static_dir = self.app_server.static_dir
        clean_rel = rel_path.lstrip("/") or "index.html"
        target = (static_dir / clean_rel).resolve()
        try:
            if not target.is_relative_to(static_dir) or not target.exists() or not target.is_file():
                self._send_error_json("Asset not found", HTTPStatus.NOT_FOUND)
                return
        except ValueError:
            self._send_error_json("Forbidden", HTTPStatus.FORBIDDEN)
            return

        data = target.read_bytes()
        mime = STATIC_MIME_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _serve_stream(self, query: dict[str, list[str]]) -> None:
        file_id = (query.get("id") or [""])[0]
        if not file_id:
            self._send_error_json("Missing file id", HTTPStatus.BAD_REQUEST)
            return

        fpath = self.app_server.store.get_indexed_file(file_id)
        if fpath is None:
            self._send_error_json("Media file not found or not indexed", HTTPStatus.NOT_FOUND)
            return

        try:
            file_size = fpath.stat().st_size
        except OSError as exc:
            self._send_error_json(f"Unable to access file: {exc}", HTTPStatus.NOT_FOUND)
            return

        mime = VIDEO_MIME_TYPES.get(fpath.suffix.lower()) or mimetypes.guess_type(fpath.name)[0] or "application/octet-stream"
        range_header = self.headers.get("Range")

        if range_header:
            bounds = parse_byte_range(range_header, file_size)
            if bounds is None:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = bounds
            content_length = end - start + 1
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(content_length))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
        else:
            start = 0
            end = max(0, file_size - 1)
            content_length = file_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(content_length))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()

        if self.command == "HEAD" or content_length == 0:
            return

        remaining = content_length
        try:
            with fpath.open("rb") as fh:
                fh.seek(start)
                while remaining > 0:
                    chunk = fh.read(min(STREAM_CHUNK_SIZE, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Browser cancelled stream while seeking/closing — normal video behavior
            return

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json(
                {
                    "status": "ok",
                    "version": __version__,
                    "has_tkinter": _has_tkinter(),
                }
            )
            return

        if path == "/api/library":
            library = self.app_server.store.scan_linked_roots()
            library["cached_prefs"] = self.app_server.store.cached_prefs
            self._send_json(library)
            return

        if path == "/api/stream":
            self._serve_stream(query)
            return

        if path == "/api/subtitles/cues":
            file_id = (query.get("id") or [""])[0]
            fps_str = (query.get("fps") or ["23.976"])[0]
            try:
                fps = float(fps_str)
            except ValueError:
                fps = 23.976
            fpath = self.app_server.store.get_indexed_file(file_id)
            if fpath is None:
                self._send_error_json("Subtitle file not found", HTTPStatus.NOT_FOUND)
                return
            try:
                result = parse_subtitle_bytes(fpath.read_bytes(), fpath.name, fps=fps)
            except Exception as exc:
                self._send_error_json(str(exc), HTTPStatus.UNPROCESSABLE_ENTITY)
                return
            self._send_json(result)
            return

        if path == "/" or path == "/index.html":
            self._serve_static("index.html")
            return

        if not path.startswith("/api/"):
            self._serve_static(path)
            return

        self._send_error_json("Endpoint not found", HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            return

        store = self.app_server.store

        if path == "/api/organize":
            files = body.get("files")
            if not isinstance(files, list):
                self._send_error_json("Expected 'files' list", HTTPStatus.BAD_REQUEST)
                return
            organized = organize_media(files)

            # Attach server cached prefs and optional matched disk folder hints
            for show in organized["tv_shows"]:
                if show["key"] in store.cached_prefs:
                    show["cached_prefs"] = store.cached_prefs[show["key"]]
                # Check if any folder_ref corresponds to a known registered disk folder
                for ref in show.get("folder_refs", []):
                    sample_files = [
                        ep["name"]
                        for s in show.get("seasons", [])[:1]
                        for ep in s.get("episodes", [])[:3]
                    ]
                    matched_dir = store.find_matching_disk_folder(ref.get("folder_name", ""), sample_files)
                    if matched_dir:
                        ref["matched_disk_dir"] = matched_dir

            self._send_json(organized)
            return

        if path == "/api/subtitles/parse":
            fps = float(body.get("fps") or 23.976)
            file_id = body.get("file_id")
            as_vtt = bool(body.get("as_vtt", False))
            if file_id:
                fpath = store.get_indexed_file(str(file_id))
                if fpath is None:
                    self._send_error_json("Subtitle file not indexed", HTTPStatus.NOT_FOUND)
                    return
                raw = fpath.read_bytes()
                filename = fpath.name
            else:
                filename = str(body.get("filename") or "subtitle.srt")
                b64 = body.get("content_base64")
                if not isinstance(b64, str):
                    self._send_error_json("Provide 'content_base64' or 'file_id'", HTTPStatus.BAD_REQUEST)
                    return
                try:
                    raw = base64.b64decode(b64)
                except Exception as exc:
                    self._send_error_json(f"Invalid base64 payload: {exc}", HTTPStatus.BAD_REQUEST)
                    return

            try:
                parsed_subs = parse_subtitle_bytes(raw, filename, fps=fps)
            except Exception as exc:
                self._send_error_json(str(exc), HTTPStatus.UNPROCESSABLE_ENTITY)
                return

            if as_vtt:
                from vplayer.subtitles import SubtitleCue

                cues = [SubtitleCue(**c) for c in parsed_subs["cues"]]
                parsed_subs["vtt"] = cues_to_vtt(cues)
            self._send_json(parsed_subs)
            return

        if path == "/api/prefs/save":
            show_key = str(body.get("show_key") or "").strip()
            prefs = body.get("prefs")
            if not show_key or not isinstance(prefs, dict):
                self._send_error_json("Provide 'show_key' and 'prefs' object", HTTPStatus.BAD_REQUEST)
                return
            folder_refs = body.get("folder_refs") if isinstance(body.get("folder_refs"), list) else []
            explicit_dir = body.get("explicit_dir")
            result = store.save_show_prefs(
                show_key=show_key,
                prefs=prefs,
                folder_refs=folder_refs,
                explicit_dir=str(explicit_dir) if explicit_dir else None,
            )
            self._send_json(result)
            return

        if path == "/api/prefs/load":
            show_key = str(body.get("show_key") or "").strip()
            self._send_json({"prefs": store.cached_prefs.get(show_key)})
            return

        if path == "/api/library/link":
            folder_path = str(body.get("path") or "").strip()
            if not folder_path:
                self._send_error_json("Folder path is required", HTTPStatus.BAD_REQUEST)
                return
            try:
                root_id, resolved = store.add_linked_root(folder_path)
            except ValueError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
                return
            library = store.scan_linked_roots()
            library["linked"] = {"root_id": root_id, "path": str(resolved)}
            library["cached_prefs"] = store.cached_prefs
            self._send_json(library)
            return

        if path == "/api/library/unlink":
            root_id = str(body.get("root_id") or "").strip()
            store.remove_linked_root(root_id)
            library = store.scan_linked_roots()
            library["cached_prefs"] = store.cached_prefs
            self._send_json(library)
            return

        if path == "/api/library/pick-folder":
            mode = str(body.get("mode") or "link")
            title = "Select TV Show Folder to Save Preferences" if mode == "bind_show" else "Select TV Show or Movie Folder"
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "vplayer.folder_picker", title],
                    cwd=str(self.app_server.project_root),
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
            except Exception as exc:
                self._send_error_json(f"Folder picker unavailable: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            try:
                picker_res = json.loads(proc.stdout.strip() or "{}")
            except json.JSONDecodeError:
                picker_res = {"ok": False, "error": proc.stderr.strip() or "Picker failed"}

            if not picker_res.get("ok"):
                self._send_error_json(
                    picker_res.get("error") or "Could not open native folder picker.",
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                )
                return

            chosen = str(picker_res.get("path") or "").strip()
            if not chosen:
                self._send_json({"cancelled": True})
                return

            if mode == "bind_show":
                try:
                    resolved = store.allow_directory(chosen)
                except ValueError as exc:
                    self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"cancelled": False, "picked_path": str(resolved)})
                return

            try:
                root_id, resolved = store.add_linked_root(chosen)
            except ValueError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
                return
            library = store.scan_linked_roots()
            library["cancelled"] = False
            library["linked"] = {"root_id": root_id, "path": str(resolved)}
            library["cached_prefs"] = store.cached_prefs
            self._send_json(library)
            return

        if path == "/api/override":
            item_key = str(body.get("item_key") or "").strip()
            force_type = str(body.get("force_type") or "auto").lower()
            if not item_key:
                self._send_error_json("Missing item_key", HTTPStatus.BAD_REQUEST)
                return
            store.set_override(item_key, force_type)
            library = store.scan_linked_roots()
            library["cached_prefs"] = store.cached_prefs
            self._send_json(library)
            return

        self._send_error_json("Endpoint not found", HTTPStatus.NOT_FOUND)
