"""Simple TV show/movie organizer and subtitle-to-WebVTT converter."""

from __future__ import annotations

import hashlib
import html
import re
from collections import defaultdict
from typing import Any

VIDEO_EXTS = {".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".ogv"}
SUB_EXTS = {".srt", ".vtt", ".ass", ".ssa"}
PREFS_FILE = "vplayer_prefs.json"

# Generic folder names that usually hold multiple shows/movies rather than being a title themselves
CONTAINER_FOLDERS = {
    "tv", "tv shows", "tv_shows", "tv-shows", "shows", "series", "anime",
    "downloads", "media", "videos", "movies", "films", "library", "desktop",
}
SUB_FOLDERS = {"subs", "subtitles", "sub", "subtitle", "captions"}
IGNORE_FOLDERS = {"extras", "featurettes", "trailers", "samples", "sample", "bdmv"}

SEASON_DIR_RE = re.compile(r"^(?:season|series|s)[\s._-]*(\d{1,2})\b", re.IGNORECASE)
SPECIALS_DIR_RE = re.compile(r"^(?:specials?|season[\s._-]*0+|s00)$", re.IGNORECASE)

# Episode patterns: S01E02, 1x02, Season 1 Episode 2, Episode 02, Anime "Show - 02", Leading "02 Title"
SXXEXX_RE = re.compile(r"(?:^|[\s._\-\[(])S(\d{1,2})[\s._-]*E(\d{1,3})(?:[-E]*(\d{1,3})(?![pP]\b))?(?=$|[\s._\-\])])", re.IGNORECASE)
NXNN_RE = re.compile(r"(?:^|[\s._\-\[(])(\d{1,2})x(\d{2,3})(?=$|[\s._\-\])])", re.IGNORECASE)
SEASON_EP_RE = re.compile(r"Season[\s._-]*(\d{1,2})[\s._-]*(?:Episode|Ep\.?)[\s._-]*(\d{1,3})\b", re.IGNORECASE)
EP_WORD_RE = re.compile(r"(?:^|[\s._\-\[(])(?:Episode|Ep\.?)[\s._-]*(\d{1,3})\b", re.IGNORECASE)
ANIME_DASH_RE = re.compile(r"^(?:\[[^\]]+\]\s*)?(.+?)\s+-\s+(\d{1,3})(?:v\d)?(?:\s*(?:\(|\[|$|-))", re.IGNORECASE)
LEADING_NUM_RE = re.compile(r"^E?(\d{1,3})(?:[\s._-]+(.+))?$", re.IGNORECASE)

RESOLUTIONS = {(640, 480), (720, 480), (720, 576), (1280, 720), (1920, 1080), (2560, 1440), (3840, 2160)}

RELEASE_TAGS_RE = re.compile(
    r"\b(?:3840x2160|2560x1440|1920x1080|1280x720|720x480|2160p|1080p|720p|480p|4k|uhd|hdr10?|dovi|dv|"
    r"web[\s._-]*dl|webrip|web|bluray|blu[\s._-]*ray|bdrip|brrip|hdrip|dvdrip|hdtv|remux|"
    r"x264|x265|h[\s._-]?264|h[\s._-]?265|hevc|av1|xvid|10bit|8bit|aac[\d.]*|ac3|eac3|ddp?[\d.]*|dts|atmos|flac|"
    r"proper|repack|extended|unrated|complete|season[\s._-]*\d+|s\d{1,2})\b",
    re.IGNORECASE,
)

LANGUAGES = {
    "en": ("en", "English"), "eng": ("en", "English"), "english": ("en", "English"),
    "es": ("es", "Spanish"), "spa": ("es", "Spanish"), "spanish": ("es", "Spanish"),
    "fr": ("fr", "French"), "fre": ("fr", "French"), "fra": ("fr", "French"), "french": ("fr", "French"),
    "de": ("de", "German"), "ger": ("de", "German"), "deu": ("de", "German"), "german": ("de", "German"),
    "ja": ("ja", "Japanese"), "jp": ("ja", "Japanese"), "jpn": ("ja", "Japanese"), "japanese": ("ja", "Japanese"),
    "ko": ("ko", "Korean"), "kor": ("ko", "Korean"), "korean": ("ko", "Korean"),
    "zh": ("zh", "Chinese"), "chi": ("zh", "Chinese"), "chs": ("zh", "Chinese"), "chinese": ("zh", "Chinese"),
    "pt": ("pt", "Portuguese"), "por": ("pt", "Portuguese"), "portuguese": ("pt", "Portuguese"),
    "it": ("it", "Italian"), "ita": ("it", "Italian"), "italian": ("it", "Italian"),
    "ru": ("ru", "Russian"), "rus": ("ru", "Russian"), "russian": ("ru", "Russian"),
    "hin": ("hi", "Hindi"), "hindi": ("hi", "Hindi"),
    "ar": ("ar", "Arabic"), "ara": ("ar", "Arabic"), "arabic": ("ar", "Arabic"),
}


def make_id(prefix: str, value: str) -> str:
    return f"{prefix}_{hashlib.sha1(value.encode('utf-8', 'replace')).hexdigest()[:10]}"


def ext_of(name: str) -> str:
    return ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""


def stem_of(name: str) -> str:
    return name.rsplit(".", 1)[0] if "." in name else name


def clean_title(raw: str, extract_year: bool = True) -> tuple[str, int | None]:
    """Turn messy filenames like 'Dune.2021.1080p.WEB-DL-YTS' into ('Dune', 2021)."""
    text = raw.strip()
    text = re.sub(r"^\s*(?:\[[^\]]*\]\s*)+", "", text)
    text = re.sub(r"\s*(?:\[[^\]]*\]\s*)+$", "", text)
    if "-" in text and RELEASE_TAGS_RE.search(text):
        base, grp = text.rsplit("-", 1)
        if re.fullmatch(r"[A-Za-z0-9]{2,14}", grp.strip()):
            text = base
    text = RELEASE_TAGS_RE.sub(" ", text)
    text = text.replace("_", " ").replace(".", " ")
    text = re.sub(r"\(\s*\)|\[\s*\]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -._")

    year = None
    if extract_year:
        ym = re.search(r"^(.*?)\s*[\(\[]?\b((?:19|20)\d{2})\b[\)\]]?\s*$", text)
        if ym and ym.group(1).strip(" -._") and 1920 <= int(ym.group(2)) <= 2035:
            text = ym.group(1).strip(" -._")
            year = int(ym.group(2))
    return re.sub(r"\s+", " ", text).strip(" -._"), year


def normalize_key(title: str) -> str:
    cleaned, _ = clean_title(title)
    return re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip() or title.lower().strip()


def season_from_dirs(dirs: list[str]) -> int | None:
    for d in reversed(dirs):
        if SPECIALS_DIR_RE.match(d.strip()):
            return 0
        m = SEASON_DIR_RE.match(d.strip())
        if m:
            return int(m.group(1))
    return None


def parse_episode(stem: str, dirs: list[str], allow_leading_num: bool = False) -> dict[str, Any] | None:
    """Detect season & episode numbers from filename and parent folders."""
    folder_season = season_from_dirs(dirs)

    if m := SXXEXX_RE.search(stem):
        ep_end = int(m.group(3)) if m.group(3) else None
        if ep_end and (ep_end <= int(m.group(2)) or ep_end > int(m.group(2)) + 10):
            ep_end = None
        return {
            "season": int(m.group(1)),
            "episode": int(m.group(2)),
            "episode_end": ep_end,
            "show_guess": clean_title(stem[: m.start()], extract_year=False)[0],
            "ep_title": clean_title(stem[m.end() :], extract_year=False)[0],
        }

    for m in NXNN_RE.finditer(stem):
        s, e = int(m.group(1)), int(m.group(2))
        if (s, e) not in RESOLUTIONS and s <= 50 and e <= 500:
            return {
                "season": s,
                "episode": e,
                "episode_end": None,
                "show_guess": clean_title(stem[: m.start()], extract_year=False)[0],
                "ep_title": clean_title(stem[m.end() :], extract_year=False)[0],
            }

    if m := SEASON_EP_RE.search(stem):
        return {
            "season": int(m.group(1)),
            "episode": int(m.group(2)),
            "episode_end": None,
            "show_guess": clean_title(stem[: m.start()], extract_year=False)[0],
            "ep_title": clean_title(stem[m.end() :], extract_year=False)[0],
        }

    if m := EP_WORD_RE.search(stem):
        return {
            "season": folder_season if folder_season is not None else 1,
            "episode": int(m.group(1)),
            "episode_end": None,
            "show_guess": clean_title(stem[: m.start()], extract_year=False)[0],
            "ep_title": clean_title(stem[m.end() :], extract_year=False)[0],
        }

    if m := ANIME_DASH_RE.match(stem):
        ep = int(m.group(2))
        show_guess = clean_title(m.group(1), extract_year=False)[0]
        if show_guess and 1 <= ep <= 500 and not (1920 <= ep <= 2039):
            return {
                "season": folder_season if folder_season is not None else 1,
                "episode": ep,
                "episode_end": None,
                "show_guess": show_guess,
                "ep_title": clean_title(stem[m.end() :], extract_year=False)[0],
            }

    if (folder_season is not None or allow_leading_num) and (m := LEADING_NUM_RE.match(stem.strip())):
        ep = int(m.group(1))
        if 0 <= ep <= 500 and not (1920 <= ep <= 2039):
            return {
                "season": folder_season if folder_season is not None else 1,
                "episode": ep,
                "episode_end": None,
                "show_guess": "",
                "ep_title": clean_title(m.group(2) or "", extract_year=False)[0],
            }

    return None


def parse_subtitle_info(sub_name: str, video_stem: str) -> dict[str, Any]:
    """Guess subtitle language & flags (Forced/SDH) from filename."""
    stem = stem_of(sub_name)
    tail = stem[len(video_stem) :].lstrip("._- ") if stem.lower().startswith(video_stem.lower()) else stem
    tail = re.sub(r"^\d+[\s._-]+", "", tail).strip()
    if not tail:
        return {"language": "und", "label": "Default", "is_forced": False, "is_sdh": False}

    tokens = [t for t in re.split(r"[\s._\-\(\)\[\]]+", tail.lower()) if t]
    lang_code, lang_name = "und", ""
    flags: list[str] = []
    for tok in tokens:
        if tok in {"forced", "sdh", "cc", "hi"}:
            flag = "Forced" if tok == "forced" else tok.upper()
            if flag not in flags:
                flags.append(flag)
        elif lang_code == "und" and tok in LANGUAGES:
            lang_code, lang_name = LANGUAGES[tok]

    if lang_code == "und":
        label = clean_title(tail, extract_year=False)[0] or "Default"
    else:
        label = f"{lang_name} ({', '.join(flags)})" if flags else lang_name

    return {
        "language": lang_code,
        "label": label,
        "is_forced": "Forced" in flags,
        "is_sdh": any(f in flags for f in ("SDH", "HI", "CC")),
    }


def _trim_show_dirs(full_dirs: list[str], root_name: str, video_stem: str) -> list[str]:
    """Strip trailing Season/Subs/Episode subfolders to locate the TV show's own folder."""
    trimmed = list(full_dirs)
    changed = True
    while changed and trimmed:
        changed = False
        while trimmed and (
            trimmed[-1].lower() in SUB_FOLDERS
            or trimmed[-1].lower() in IGNORE_FOLDERS
            or bool(SEASON_DIR_RE.match(trimmed[-1]))
            or bool(SPECIALS_DIR_RE.match(trimmed[-1]))
        ):
            trimmed.pop()
            changed = True
        if len(trimmed) > 1 and (
            SXXEXX_RE.search(trimmed[-1])
            or NXNN_RE.search(trimmed[-1])
            or normalize_key(trimmed[-1]) == normalize_key(video_stem)
        ):
            trimmed.pop()
            changed = True
    offset = 1 if root_name else 0
    return trimmed[offset:]


def _match_subtitles(video: dict, subs: list[dict], dir_video_counts: dict[str, int], ep: dict | None) -> list[dict]:
    v_dirs, v_stem = video["full_dirs"], video["stem"]
    v_low, v_norm = v_stem.lower(), normalize_key(v_stem)
    single_video_dir = dir_video_counts.get(video["dir_key"], 1) == 1
    matches: list[tuple[int, dict]] = []

    for sub in subs:
        if sub["root_id"] != video["root_id"]:
            continue
        s_dirs, s_low = sub["full_dirs"], sub["stem"].lower()
        score = 0

        if s_dirs == v_dirs:
            if s_low == v_low:
                score = 100
            elif s_low.startswith(v_low + ".") or s_low.startswith(v_low + "_") or s_low.startswith(v_low + "-"):
                score = 95
            elif single_video_dir:
                score = 70
        elif len(s_dirs) > len(v_dirs) and s_dirs[: len(v_dirs)] == v_dirs and s_dirs[len(v_dirs)].lower() in SUB_FOLDERS:
            sub_rel = s_dirs[len(v_dirs) :]
            if len(sub_rel) >= 2 and (normalize_key(sub_rel[1]) == v_norm or sub_rel[1].lower() == v_low):
                score = 90
            elif ep and len(sub_rel) >= 2:
                sub_ep = parse_episode(sub_rel[1], [])
                if sub_ep and sub_ep["season"] == ep["season"] and sub_ep["episode"] == ep["episode"]:
                    score = 88
            elif single_video_dir and len(sub_rel) == 1:
                score = 80
            elif s_low == v_low or s_low.startswith(v_low + "."):
                score = 85
            elif ep:
                sub_ep = parse_episode(sub["stem"], sub_rel)
                if sub_ep and sub_ep["season"] == ep["season"] and sub_ep["episode"] == ep["episode"]:
                    score = 82
        elif ep and v_dirs and s_dirs and s_dirs[0] == v_dirs[0] and any(d.lower() in SUB_FOLDERS for d in s_dirs):
            sub_ep = parse_episode(sub["stem"], s_dirs)
            if sub_ep and sub_ep["season"] == ep["season"] and sub_ep["episode"] == ep["episode"]:
                score = 75

        if score:
            info = parse_subtitle_info(sub["name"], v_stem)
            matches.append((score, {**sub, **info}))

    matches.sort(key=lambda item: (-item[0], item[1]["is_forced"], item[1]["is_sdh"], item[1]["name"].lower()))
    return [
        {
            "id": m["id"], "name": m["name"], "rel_path": m["rel_path"], "root_id": m["root_id"],
            "format": m["ext"].lstrip("."), "language": m["language"], "label": m["label"],
            "is_forced": m["is_forced"], "is_sdh": m["is_sdh"],
        }
        for _, m in matches
    ]


def organize_files(raw_files: list[dict[str, Any]]) -> dict[str, Any]:
    """Sort dropped or scanned files into TV Shows (by Season/Episode) and Discrete Movies."""
    videos, subs, prefs_map = [], [], {}

    for idx, item in enumerate(raw_files):
        root_id = str(item.get("root_id") or "loose")
        root_name = str(item.get("root_name") or "").strip("/\\")
        rel_path = str(item.get("rel_path") or item.get("name") or f"file_{idx}").replace("\\", "/").strip("/")
        parts = [p for p in rel_path.split("/") if p and p != "."]
        name = str(item.get("name") or (parts[-1] if parts else f"file_{idx}"))
        rel_dirs = parts[:-1]
        full_dirs = ([root_name] if root_name else []) + rel_dirs
        ext = ext_of(name)

        if name.lower() == PREFS_FILE:
            prefs_map[(root_id, "/".join(rel_dirs))] = {
                "id": str(item.get("id") or f"p_{idx}"),
                "root_id": root_id,
                "rel_path": rel_path,
            }
            continue

        if any(d.lower() in IGNORE_FOLDERS for d in rel_dirs):
            continue

        rec = {
            "id": str(item.get("id") or f"item_{idx}"),
            "root_id": root_id,
            "root_name": root_name,
            "rel_path": rel_path,
            "name": name,
            "stem": stem_of(name),
            "ext": ext,
            "size": int(item.get("size") or 0),
            "force_type": str(item.get("force_type") or "auto").lower(),
            "rel_dirs": rel_dirs,
            "full_dirs": full_dirs,
            "dir_key": f"{root_id}::{'/'.join(rel_dirs)}",
        }
        if ext in VIDEO_EXTS:
            videos.append(rec)
        elif ext in SUB_EXTS:
            subs.append(rec)

    # Filter out small sample.mp4 files if a bigger real video exists in the same folder
    by_dir: dict[str, list[dict]] = defaultdict(list)
    for v in videos:
        by_dir[v["dir_key"]].append(v)

    active_videos = []
    for v in videos:
        siblings = by_dir[v["dir_key"]]
        is_sample = len(siblings) > 1 and re.search(r"\bsample\b|^rarbg", v["stem"].lower())
        if is_sample and v["size"] < max(s["size"] for s in siblings) * 0.25:
            continue
        active_videos.append(v)

    dir_video_counts = {k: len(v) for k, v in by_dir.items()}
    root_children: dict[str, set[str]] = defaultdict(set)
    for v in active_videos:
        trimmed_rel = _trim_show_dirs(v["full_dirs"], v["root_name"], v["stem"])
        if v["root_id"] != "loose" and trimmed_rel:
            root_children[v["root_id"]].add(trimmed_rel[0])

    tv_buckets: dict[str, list[dict]] = defaultdict(list)
    tv_titles: dict[str, str] = {}
    tv_refs: dict[str, dict[tuple[str, str], dict]] = defaultdict(dict)
    movies: list[dict] = []

    for v in active_videos:
        trimmed_rel = _trim_show_dirs(v["full_dirs"], v["root_name"], v["stem"])
        has_season_dir = season_from_dirs(v["full_dirs"]) is not None
        ep = parse_episode(v["stem"], v["full_dirs"], allow_leading_num=has_season_dir)

        if v["force_type"] == "movie":
            is_tv = False
        elif v["force_type"] == "tv":
            is_tv = True
        else:
            is_tv = ep is not None or has_season_dir

        if is_tv:
            if ep is None:
                ep = {"season": season_from_dirs(v["full_dirs"]) or 1, "episode": 1, "episode_end": None, "show_guess": "", "ep_title": ""}

            is_container = bool(
                v["root_name"]
                and trimmed_rel
                and (
                    v["root_name"].lower() in CONTAINER_FOLDERS
                    or len(root_children[v["root_id"]]) >= 2
                    or (ep["show_guess"] and normalize_key(trimmed_rel[0]) == normalize_key(ep["show_guess"]))
                )
            )
            show_rel_parts = trimmed_rel[:1] if is_container else []
            raw_folder = show_rel_parts[0] if show_rel_parts else v["root_name"]
            ep_match = SXXEXX_RE.search(raw_folder) or NXNN_RE.search(raw_folder)
            folder_title = clean_title(raw_folder[: ep_match.start()] if ep_match else raw_folder)[0] if raw_folder else ""

            show_title = (
                folder_title if (folder_title and folder_title.lower() not in CONTAINER_FOLDERS)
                else (ep["show_guess"] or folder_title or "Unsorted TV Show")
            )
            show_key = normalize_key(show_title)
            tv_titles.setdefault(show_key, show_title)

            if v["root_id"] != "loose":
                rel_dir = "/".join(show_rel_parts)
                ref_key = (v["root_id"], rel_dir)
                if ref_key not in tv_refs[show_key]:
                    tv_refs[show_key][ref_key] = {
                        "root_id": v["root_id"],
                        "root_name": v["root_name"],
                        "rel_dir": rel_dir,
                        "folder_name": show_rel_parts[-1] if show_rel_parts else v["root_name"],
                        "prefs_file": prefs_map.get(ref_key),
                    }

            s_num, e_num, e_end = ep["season"], ep["episode"], ep["episode_end"]
            code = f"S{s_num:02d}E{e_num:02d}" + (f"-E{e_end:02d}" if e_end else "")
            tv_buckets[show_key].append({
                "id": v["id"], "root_id": v["root_id"], "rel_path": v["rel_path"],
                "name": v["name"], "ext": v["ext"], "size": v["size"],
                "season": s_num, "episode": e_num, "episode_code": code,
                "title": ep["ep_title"] or f"Episode {e_num}",
                "subtitles": _match_subtitles(v, subs, dir_video_counts, ep),
            })
        else:
            title, year = clean_title(v["stem"])
            folder_title, folder_year = ("", None)
            movie_rel_dir = ""
            if v["root_id"] != "loose":
                if trimmed_rel and (v["root_name"].lower() in CONTAINER_FOLDERS or len(root_children[v["root_id"]]) >= 2):
                    movie_rel_dir = trimmed_rel[0]
                    folder_title, folder_year = clean_title(movie_rel_dir)
                elif v["root_name"] and v["root_name"].lower() not in CONTAINER_FOLDERS and dir_video_counts[v["dir_key"]] == 1:
                    folder_title, folder_year = clean_title(v["root_name"])

            final_title = folder_title if (title.lower() in {"movie", "film", "video", ""} and folder_title) else (title or folder_title or v["stem"])
            folder_ref = None
            if v["root_id"] != "loose" and dir_video_counts[v["dir_key"]] == 1:
                ref_key = (v["root_id"], movie_rel_dir)
                folder_ref = {
                    "root_id": v["root_id"], "root_name": v["root_name"],
                    "rel_dir": movie_rel_dir, "folder_name": movie_rel_dir or v["root_name"],
                    "prefs_file": prefs_map.get(ref_key),
                }

            movies.append({
                "id": make_id("movie", f"{v['root_id']}/{v['rel_path']}"),
                "file_id": v["id"], "root_id": v["root_id"], "rel_path": v["rel_path"],
                "name": v["name"], "ext": v["ext"], "size": v["size"],
                "title": final_title, "year": year or folder_year,
                "subtitles": _match_subtitles(v, subs, dir_video_counts, None),
                "folder_ref": folder_ref,
            })

    tv_shows = []
    for key in sorted(tv_buckets, key=lambda k: tv_titles[k].lower()):
        eps = sorted(tv_buckets[key], key=lambda e: (e["season"], e["episode"], e["name"].lower()))
        by_season: dict[int, list[dict]] = defaultdict(list)
        for ep in eps:
            by_season[ep["season"]].append(ep)
        seasons = [
            {"season": s, "label": "Specials" if s == 0 else f"Season {s}", "episodes": by_season[s]}
            for s in sorted(by_season)
        ]
        tv_shows.append({
            "id": make_id("show", key), "key": key, "title": tv_titles[key],
            "season_count": len(seasons), "episode_count": len(eps),
            "folder_refs": list(tv_refs[key].values()), "seasons": seasons,
        })

    movies.sort(key=lambda m: (m["title"].lower(), m["year"] or 0))
    return {"tv_shows": tv_shows, "movies": movies}


# ---------- Subtitle Conversion (.srt / .ass / .vtt -> WebVTT) ----------

def _decode_bytes(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _to_sec(ts: str) -> float | None:
    m = re.search(r"(?:(\d{1,3}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})", ts.strip())
    if not m:
        return None
    h, mn, s, frac = m.groups()
    ms = int(frac.ljust(3, "0")[:3]) if len(frac) != 2 else int(frac) * 10
    return int(h or 0) * 3600 + int(mn) * 60 + int(s) + ms / 1000.0


def _fmt_vtt(seconds: float) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(total_ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}.{ms:03d}"


def _clean_cue_text(text: str) -> str:
    text = re.sub(r"\{\\[^}]*\}", "", text)
    text = re.sub(r"</?(?:v|c|font|lang)\b[^>]*>", "", text, flags=re.IGNORECASE)
    # Keep simple <i>, <b>, <u> tags while escaping everything else
    tokens: list[str] = []
    def stash(m: re.Match[str]) -> str:
        tokens.append(f"<{m.group(1)}{m.group(2).lower()}>")
        return f"\x00T{len(tokens) - 1}\x00"
    safe = re.sub(r"<\s*(/?)\s*([ibu])\s*>", stash, text, flags=re.IGNORECASE)
    safe = html.escape(safe, quote=False)
    for i, tag in enumerate(tokens):
        safe = safe.replace(f"\x00T{i}\x00", tag)
    return safe.strip()


def to_webvtt(raw: bytes, filename: str, delay_seconds: float = 0.0) -> str:
    """Convert .srt, .vtt, or .ass/.ssa bytes into a WebVTT string."""
    ext = ext_of(filename)
    if ext not in SUB_EXTS:
        raise ValueError(f"Unsupported subtitle format: {ext or 'unknown'}")

    text = _decode_bytes(raw).replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    cues: list[tuple[float, float, str]] = []

    if ext in {".srt", ".vtt"}:
        for block in re.split(r"\n\s*\n+", text.strip()):
            lines = [ln for ln in block.split("\n") if ln.strip()]
            if not lines or lines[0].upper().startswith(("WEBVTT", "NOTE", "STYLE")):
                continue
            for idx, ln in enumerate(lines[:2]):
                m = re.match(r"^\s*((?:\d{1,3}:)?\d{1,2}:\d{2}[,.]\d{1,3})\s*-->\s*((?:\d{1,3}:)?\d{1,2}:\d{2}[,.]\d{1,3})", ln)
                if m:
                    s, e = _to_sec(m.group(1)), _to_sec(m.group(2))
                    body = _clean_cue_text("\n".join(lines[idx + 1 :]))
                    if s is not None and e is not None and e > s and body:
                        cues.append((s, e, body))
                    break
    else:
        # ASS / SSA
        cols = ["Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR", "MarginV", "Effect", "Text"]
        in_events = False
        for line in text.split("\n"):
            s_line = line.strip()
            if s_line.startswith("[") and s_line.endswith("]"):
                in_events = s_line.lower() == "[events]"
            elif in_events and s_line.lower().startswith("format:"):
                cols = [c.strip() for c in s_line.split(":", 1)[1].split(",") if c.strip()]
            elif in_events and s_line.lower().startswith("dialogue:"):
                parts = [p.strip() for p in line.split(":", 1)[1].split(",", maxsplit=len(cols) - 1)]
                if len(parts) < len(cols):
                    continue
                row = dict(zip([c.lower() for c in cols], parts))
                s, e = _to_sec(row.get("start", "")), _to_sec(row.get("end", ""))
                raw_txt = row.get("text", "")
                if s is None or e is None or e <= s or re.search(r"\{[^}]*\\p[1-9]\d*", raw_txt):
                    continue
                body = _clean_cue_text(raw_txt.replace(r"\N", "\n").replace(r"\n", "\n"))
                if body:
                    cues.append((s, e, body))

    cues.sort(key=lambda c: (c[0], c[1]))
    out = ["WEBVTT", ""]
    for s, e, body in cues:
        start = max(0.0, s + delay_seconds)
        end = max(start + 0.05, e + delay_seconds)
        out.extend([f"{_fmt_vtt(start)} --> {_fmt_vtt(end)}", body, ""])
    return "\n".join(out)
