"""VPlayer: Simple Python local server, video streamer, and folder library manager."""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from organizer import PREFS_FILE, SUB_EXTS, VIDEO_EXTS, make_id, organize_files, to_webvtt

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".ogv": "video/ogg",
    ".avi": "video/x-msvideo",
}

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
IGNORED_DIRS = {"$recycle.bin", "system volume information", ".git", "__pycache__", "node_modules"}


class LibraryStore:
    """Keeps linked folders, file index, subtitle prefs, and dropped session state on disk."""

    def __init__(self, data_file: Path) -> None:
        self._lock = threading.RLock()
        self.data_file = data_file.resolve()
        self.linked_folders: dict[str, Path] = {}
        self.allowed_dirs: set[Path] = set()
        self.file_index: dict[str, Path] = {}
        self.cached_prefs: dict[str, dict[str, Any]] = {}
        self.overrides: dict[str, str] = {}
        self.session: dict[str, Any] = {"roots": [], "overrides": {}, "explicit_dirs": {}}
        self._load()

    def _load(self) -> None:
        if not self.data_file.exists():
            return
        try:
            data = json.loads(self.data_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return

        for p_str in data.get("linked_folders", []):
            p = Path(p_str)
            if p.is_dir():
                resolved = p.resolve()
                self.linked_folders[make_id("disk", str(resolved))] = resolved
                self.allowed_dirs.add(resolved)

        for p_str in data.get("allowed_dirs", []):
            p = Path(p_str)
            if p.is_dir():
                self.allowed_dirs.add(p.resolve())

        self.cached_prefs = data.get("cached_prefs", {}) if isinstance(data.get("cached_prefs"), dict) else {}
        self.overrides = data.get("overrides", {}) if isinstance(data.get("overrides"), dict) else {}
        if isinstance(data.get("session"), dict):
            self.session = {
                "roots": data["session"].get("roots", []),
                "overrides": data["session"].get("overrides", {}),
                "explicit_dirs": data["session"].get("explicit_dirs", {}),
            }

    def _save(self) -> None:
        payload = {
            "linked_folders": [str(p) for p in self.linked_folders.values()],
            "allowed_dirs": [str(p) for p in self.allowed_dirs],
            "cached_prefs": self.cached_prefs,
            "overrides": self.overrides,
            "session": self.session,
        }
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.data_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.data_file)

    def add_folder(self, folder_path: str | Path) -> tuple[str, Path]:
        resolved = Path(folder_path).expanduser().resolve()
        if not resolved.is_dir():
            raise ValueError(f"Folder not found: {folder_path}")
        with self._lock:
            root_id = make_id("disk", str(resolved))
            self.linked_folders[root_id] = resolved
            self.allowed_dirs.add(resolved)
            self._save()
            return root_id, resolved

    def remove_folder(self, root_id: str) -> None:
        with self._lock:
            if self.linked_folders.pop(root_id, None) is not None:
                self._save()

    def allow_dir(self, folder_path: str | Path) -> Path:
        resolved = Path(folder_path).expanduser().resolve()
        if not resolved.is_dir():
            raise ValueError(f"Folder not found: {folder_path}")
        with self._lock:
            self.allowed_dirs.add(resolved)
            self._save()
            return resolved

    def is_allowed(self, target: Path) -> bool:
        resolved = target.resolve()
        with self._lock:
            return any(resolved == root or resolved.is_relative_to(root) for root in self.allowed_dirs)

    def scan(self) -> dict[str, Any]:
        """Scan all linked disk folders and organize them into TV shows and movies."""
        with self._lock:
            roots = list(self.linked_folders.items())
            overrides = dict(self.overrides)

        entries, index, disk_prefs = [], {}, {}
        for root_id, root_path in roots:
            if not root_path.exists():
                continue
            for cur_dir, dirs, files in os.walk(root_path):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in IGNORED_DIRS)
                cur = Path(cur_dir)
                for fname in sorted(files):
                    fpath = cur / fname
                    ext = fpath.suffix.lower()
                    is_prefs = fname.lower() == PREFS_FILE
                    if not (is_prefs or ext in VIDEO_EXTS or ext in SUB_EXTS):
                        continue
                    try:
                        size = fpath.stat().st_size
                    except OSError:
                        continue

                    rel = fpath.relative_to(root_path).as_posix()
                    fid = make_id("f", f"{root_id}/{rel}")
                    index[fid] = fpath

                    if is_prefs:
                        try:
                            rel_dir = fpath.parent.relative_to(root_path).as_posix()
                            disk_prefs[f"{root_id}::{'' if rel_dir == '.' else rel_dir}"] = json.loads(
                                fpath.read_text(encoding="utf-8")
                            )
                        except (OSError, json.JSONDecodeError):
                            pass

                    entries.append({
                        "id": fid, "root_id": root_id, "root_name": root_path.name,
                        "rel_path": rel, "name": fname, "size": size,
                        "force_type": overrides.get(f"{root_id}/{rel}", "auto"),
                    })

        with self._lock:
            self.file_index = index

        result = organize_files(entries)
        result["linked_folders"] = [{"root_id": rid, "name": p.name, "path": str(p)} for rid, p in roots]
        result["disk_prefs"] = disk_prefs
        result["cached_prefs"] = self.cached_prefs
        result["session"] = self.session
        return result

    def save_prefs(self, key: str, prefs: dict[str, Any], folder_refs: list[dict], explicit_dir: str | None) -> dict[str, Any]:
        clean = dict(prefs)
        clean["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with self._lock:
            self.cached_prefs[key] = clean
            self._save()

        written: list[str] = []
        targets: list[Path] = []
        if explicit_dir:
            targets.append(Path(explicit_dir).expanduser().resolve())
        for ref in folder_refs:
            root = self.linked_folders.get(str(ref.get("root_id") or ""))
            if root:
                rel_dir = str(ref.get("rel_dir") or "")
                targets.append((root / rel_dir).resolve() if rel_dir else root.resolve())

        for folder in targets:
            if folder.is_dir() and self.is_allowed(folder):
                dest = folder / PREFS_FILE
                dest.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
                written.append(str(dest))

        return {"written_files": written, "prefs": clean}


def pick_folder_dialog(title: str = "Select TV Show or Movie Folder") -> str:
    """Open the OS folder picker in a tiny subprocess so tkinter never conflicts with HTTP threads."""
    code = (
        "import tkinter as tk; from tkinter import filedialog; "
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
        f"print(filedialog.askdirectory(title={title!r}) or ''); r.destroy()"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Folder picker unavailable")
    return proc.stdout.strip()


def parse_range_header(header: str, size: int) -> tuple[int, int] | None:
    m = RANGE_RE.match(header.strip()) if size > 0 else None
    if not m or (not m.group(1) and not m.group(2)):
        return None
    if not m.group(1):
        start = max(0, size - int(m.group(2)))
        end = size - 1
    else:
        start = int(m.group(1))
        end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
    return (start, end) if 0 <= start <= end < size else None


class VPlayerServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], store: LibraryStore, static_dir: Path) -> None:
        self.store = store
        self.static_dir = static_dir.resolve()
        super().__init__(addr, RequestHandler)


class RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def handle(self) -> None:
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _send_text(self, text: str, mime: str) -> None:
        raw = text.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path, query = parsed.path, parse_qs(parsed.query)
        store: LibraryStore = self.server.store  # type: ignore[attr-defined]
        static_dir: Path = self.server.static_dir  # type: ignore[attr-defined]

        if path == "/api/library":
            self._send_json(store.scan())
            return

        if path == "/api/stream":
            fpath = store.file_index.get((query.get("id") or [""])[0])
            if not fpath or not fpath.is_file():
                self._send_json({"error": "File not found"}, HTTPStatus.NOT_FOUND)
                return
            size = fpath.stat().st_size
            mime = MIME_TYPES.get(fpath.suffix.lower()) or mimetypes.guess_type(fpath.name)[0] or "application/octet-stream"
            range_hdr = self.headers.get("Range")

            if range_hdr:
                bounds = parse_range_header(range_hdr, size)
                if not bounds:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start, end = bounds
                length = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                start, length = 0, size
                self.send_response(HTTPStatus.OK)

            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.end_headers()
            if self.command == "HEAD" or length == 0:
                return

            remaining = length
            with fpath.open("rb") as fh:
                fh.seek(start)
                while remaining > 0:
                    chunk = fh.read(min(262144, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            return

        if path == "/api/subtitles.vtt":
            fpath = store.file_index.get((query.get("id") or [""])[0])
            delay = float((query.get("delay") or ["0"])[0] or 0)
            if not fpath or not fpath.is_file():
                self._send_json({"error": "Subtitle not found"}, HTTPStatus.NOT_FOUND)
                return
            self._send_text(to_webvtt(fpath.read_bytes(), fpath.name, delay), "text/vtt; charset=utf-8")
            return

        # Serve static UI files safely
        rel = "index.html" if path in {"/", "/index.html"} else path.lstrip("/")
        target = (static_dir / rel).resolve()
        if not target.is_relative_to(static_dir) or not target.is_file():
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        data = target.read_bytes()
        mime = MIME_TYPES.get(target.suffix.lower()) or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        store: LibraryStore = self.server.store  # type: ignore[attr-defined]
        try:
            body = self._read_json()
        except Exception as exc:
            self._send_json({"error": f"Invalid JSON: {exc}"}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/sort":
            res = organize_files(body.get("files") or [])
            res["cached_prefs"] = store.cached_prefs
            self._send_json(res)
            return

        if path == "/api/subtitles.vtt":
            try:
                raw = base64.b64decode(body.get("content_base64", ""))
                vtt = to_webvtt(raw, str(body.get("filename") or "sub.srt"), float(body.get("delay") or 0))
                self._send_json({"vtt": vtt})
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/prefs":
            key = str(body.get("key") or "")
            prefs = body.get("prefs")
            if not key or not isinstance(prefs, dict):
                self._send_json({"error": "Missing key or prefs"}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(store.save_prefs(key, prefs, body.get("folder_refs") or [], body.get("explicit_dir")))
            return

        if path == "/api/add-folder":
            try:
                store.add_folder(str(body.get("path") or ""))
                self._send_json(store.scan())
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/remove-folder":
            store.remove_folder(str(body.get("root_id") or ""))
            self._send_json(store.scan())
            return

        if path == "/api/pick-folder":
            try:
                chosen = pick_folder_dialog()
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            if not chosen:
                self._send_json({"cancelled": True})
                return
            if body.get("mode") == "bind":
                store.allow_dir(chosen)
                self._send_json({"cancelled": False, "path": chosen})
            else:
                store.add_folder(chosen)
                res = store.scan()
                res["cancelled"] = False
                self._send_json(res)
            return

        if path == "/api/override":
            item_key = str(body.get("item_key") or "")
            force_type = str(body.get("force_type") or "auto")
            with store._lock:
                if force_type in {"tv", "movie"}:
                    store.overrides[item_key] = force_type
                else:
                    store.overrides.pop(item_key, None)
                store._save()
            self._send_json(store.scan())
            return

        if path == "/api/session":
            with store._lock:
                if isinstance(body.get("roots"), list):
                    store.session["roots"] = body["roots"]
                if isinstance(body.get("overrides"), dict):
                    store.session["overrides"] = body["overrides"]
                if isinstance(body.get("explicit_dirs"), dict):
                    store.session["explicit_dirs"] = body["explicit_dirs"]
                store._save()
            self._send_json(store.session)
            return

        self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)


def start_server(
    host: str = "127.0.0.1",
    port: int | None = None,
    libraries: list[str] | None = None,
    data_file: str | Path | None = None,
) -> VPlayerServer:
    root = Path(__file__).resolve().parent
    store = LibraryStore(Path(data_file) if data_file else (root / "vplayer_data.json"))
    for folder in libraries or []:
        try:
            store.add_folder(folder)
        except ValueError as exc:
            print(f"[warn] Skipping folder: {exc}", file=sys.stderr)

    for p in ([port] if port is not None else range(8765, 8780)):
        try:
            return VPlayerServer((host, p), store, root / "static")
        except OSError:
            continue
    raise OSError("Could not bind a local port for VPlayer.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VPlayer — Simple browser video player for TV shows and movies")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--library", action="append", default=[], help="Folder path to link on startup")
    parser.add_argument("--data-file", default=None, help="Where to save library state (default: ./vplayer_data.json)")
    parser.add_argument("--no-browser", action="store_true", help="Don't auto-open the browser")
    args = parser.parse_args(argv)

    server = start_server(args.host, args.port, args.library, args.data_file)
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    print(f"VPlayer running at {url} (Press Ctrl+C to stop)")

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped VPlayer.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
