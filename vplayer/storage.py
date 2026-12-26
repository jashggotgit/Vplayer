"""Local disk scanning, linked folder management, and preference persistence."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from vplayer.organizer import PREFS_FILENAME, VIDEO_EXTENSIONS, make_stable_id, organize_media
from vplayer.subtitles import SUPPORTED_SUBTITLE_EXTENSIONS

IGNORED_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    ".git",
    "__pycache__",
    "node_modules",
    ".ds_store",
}


class MediaStore:
    """Thread-safe local folder registry, file index, and subtitle preference store."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._lock = threading.RLock()
        self.data_dir = (data_dir or (Path.home() / ".vplayer")).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.data_dir / "library_state.json"

        self.linked_roots: dict[str, Path] = {}
        self.allowed_dirs: set[Path] = set()
        self.file_index: dict[str, Path] = {}
        self.cached_prefs: dict[str, dict[str, Any]] = {}
        self.overrides: dict[str, str] = {}  # file/path key -> "tv" | "movie"
        self._load_state()

    def _load_state(self) -> None:
        if not self.state_file.exists():
            return
        try:
            payload = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return

        for root_str in payload.get("linked_roots", []):
            p = Path(root_str)
            if p.exists() and p.is_dir():
                resolved = p.resolve()
                root_id = make_stable_id("disk", str(resolved))
                self.linked_roots[root_id] = resolved
                self.allowed_dirs.add(resolved)

        for allowed_str in payload.get("allowed_dirs", []):
            p = Path(allowed_str)
            if p.exists() and p.is_dir():
                self.allowed_dirs.add(p.resolve())

        if isinstance(payload.get("cached_prefs"), dict):
            self.cached_prefs = payload["cached_prefs"]

        if isinstance(payload.get("overrides"), dict):
            self.overrides = payload["overrides"]

    def _save_state(self) -> None:
        data = {
            "linked_roots": [str(p) for p in self.linked_roots.values()],
            "allowed_dirs": [str(p) for p in self.allowed_dirs],
            "cached_prefs": self.cached_prefs,
            "overrides": self.overrides,
        }
        self._atomic_write_json(self.state_file, data)

    @staticmethod
    def _atomic_write_json(target: Path, data: dict[str, Any]) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)

    def add_linked_root(self, folder_path: str | Path) -> tuple[str, Path]:
        resolved = Path(folder_path).expanduser().resolve()
        if not resolved.exists() or not resolved.is_dir():
            raise ValueError(f"Folder does not exist or is not a directory: {folder_path}")
        with self._lock:
            root_id = make_stable_id("disk", str(resolved))
            self.linked_roots[root_id] = resolved
            self.allowed_dirs.add(resolved)
            self._save_state()
            return root_id, resolved

    def remove_linked_root(self, root_id: str) -> bool:
        with self._lock:
            removed = self.linked_roots.pop(root_id, None)
            if removed is not None:
                self._save_state()
                return True
            return False

    def allow_directory(self, folder_path: str | Path) -> Path:
        resolved = Path(folder_path).expanduser().resolve()
        if not resolved.exists() or not resolved.is_dir():
            raise ValueError(f"Directory not found: {folder_path}")
        with self._lock:
            self.allowed_dirs.add(resolved)
            self._save_state()
        return resolved

    def is_allowed_dir(self, folder_path: Path) -> bool:
        resolved = folder_path.resolve()
        with self._lock:
            for allowed in self.allowed_dirs:
                try:
                    if resolved == allowed or resolved.is_relative_to(allowed):
                        return True
                except ValueError:
                    continue
        return False

    def set_override(self, item_key: str, force_type: str) -> None:
        with self._lock:
            if force_type in {"tv", "movie"}:
                self.overrides[item_key] = force_type
            else:
                self.overrides.pop(item_key, None)
            self._save_state()

    def scan_linked_roots(self) -> dict[str, Any]:
        """Scan all registered disk roots and return organized library + disk prefs."""
        with self._lock:
            roots_snapshot = list(self.linked_roots.items())
            overrides_snapshot = dict(self.overrides)

        raw_entries: list[dict[str, Any]] = []
        new_file_index: dict[str, Path] = {}
        disk_prefs: dict[str, dict[str, Any]] = {}

        for root_id, root_path in roots_snapshot:
            if not root_path.exists():
                continue
            for current_root, dirs, files in os.walk(root_path):
                # Prune hidden/system directories in place
                dirs[:] = sorted(
                    d for d in dirs if not d.startswith(".") and d.lower() not in IGNORED_DIR_NAMES
                )
                cur_path = Path(current_root)
                for fname in sorted(files):
                    fpath = cur_path / fname
                    ext = fpath.suffix.lower()
                    is_prefs = fname.lower() == PREFS_FILENAME
                    if not (is_prefs or ext in VIDEO_EXTENSIONS or ext in SUPPORTED_SUBTITLE_EXTENSIONS):
                        continue

                    try:
                        st = fpath.stat()
                    except OSError:
                        continue

                    rel_posix = fpath.relative_to(root_path).as_posix()
                    file_id = make_stable_id("f", f"{root_id}/{rel_posix}")
                    new_file_index[file_id] = fpath

                    if is_prefs:
                        try:
                            rel_dir = fpath.parent.relative_to(root_path).as_posix()
                            if rel_dir == ".":
                                rel_dir = ""
                            disk_prefs[f"{root_id}::{rel_dir}"] = json.loads(
                                fpath.read_text(encoding="utf-8")
                            )
                        except (OSError, json.JSONDecodeError):
                            pass

                    override_key = f"{root_id}/{rel_posix}"
                    raw_entries.append(
                        {
                            "id": file_id,
                            "root_id": root_id,
                            "root_name": root_path.name,
                            "rel_path": rel_posix,
                            "name": fname,
                            "size": st.st_size,
                            "last_modified": int(st.st_mtime * 1000),
                            "force_type": overrides_snapshot.get(override_key, "auto"),
                            "disk_path": str(fpath),
                        }
                    )

        with self._lock:
            self.file_index = new_file_index

        organized = organize_media(raw_entries)
        organized["linked_roots"] = [
            {"root_id": rid, "name": rpath.name, "path": str(rpath)}
            for rid, rpath in roots_snapshot
        ]
        organized["disk_prefs"] = disk_prefs
        return organized

    def get_indexed_file(self, file_id: str) -> Path | None:
        with self._lock:
            fpath = self.file_index.get(file_id)
        if fpath and fpath.exists() and fpath.is_file():
            return fpath
        return None

    def resolve_show_dir(self, root_id: str, rel_dir: str = "") -> Path | None:
        with self._lock:
            root_path = self.linked_roots.get(root_id)
        if root_path is None:
            return None
        candidate = (root_path / rel_dir).resolve() if rel_dir else root_path.resolve()
        if not self.is_allowed_dir(candidate):
            return None
        if not candidate.exists() or not candidate.is_dir():
            return None
        return candidate

    def save_show_prefs(
        self,
        show_key: str,
        prefs: dict[str, Any],
        folder_refs: list[dict[str, Any]] | None = None,
        explicit_dir: str | None = None,
    ) -> dict[str, Any]:
        """
        Save preferences to server cache AND directly into any linked TV show folder(s)
        as vplayer_prefs.json.
        """
        clean_prefs = dict(prefs)
        clean_prefs["schema_version"] = 1
        clean_prefs["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        with self._lock:
            self.cached_prefs[show_key] = clean_prefs
            self._save_state()

        written_paths: list[str] = []

        if explicit_dir:
            target_dir = Path(explicit_dir).expanduser().resolve()
            if self.is_allowed_dir(target_dir) and target_dir.is_dir():
                prefs_path = target_dir / PREFS_FILENAME
                self._atomic_write_json(prefs_path, clean_prefs)
                written_paths.append(str(prefs_path))

        for ref in folder_refs or []:
            root_id = str(ref.get("root_id") or "")
            rel_dir = str(ref.get("rel_dir") or "")
            resolved_dir = self.resolve_show_dir(root_id, rel_dir)
            if resolved_dir is not None:
                prefs_path = resolved_dir / PREFS_FILENAME
                self._atomic_write_json(prefs_path, clean_prefs)
                written_paths.append(str(prefs_path))

        return {
            "saved_to_cache": True,
            "written_files": written_paths,
            "prefs": clean_prefs,
        }

    def find_matching_disk_folder(self, folder_name: str, sample_filenames: list[str]) -> str | None:
        """
        Attempt to match a dropped folder name + sample video filenames against any
        registered linked root directories (useful as a Firefox fallback).
        """
        with self._lock:
            roots = list(self.allowed_dirs)
        if not folder_name or not roots:
            return None

        target_low = folder_name.lower()
        sample_set = {s.lower() for s in sample_filenames if s}

        for root in roots:
            if not root.exists():
                continue
            candidates: list[Path] = []
            if root.name.lower() == target_low:
                candidates.append(root)
            direct_child = root / folder_name
            if direct_child.exists() and direct_child.is_dir():
                candidates.append(direct_child)
            for cand in candidates:
                if not sample_set:
                    return str(cand)
                for _, _, files in os.walk(cand):
                    if any(f.lower() in sample_set for f in files):
                        return str(cand)
        return None
