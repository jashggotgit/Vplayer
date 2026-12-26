"""Sorts video folders into TV shows and movies, parses subtitles, and saves JSON files."""

import json
import os
import re
from pathlib import Path

VIDEO_EXTS = {".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".ogv"}
SUB_EXTS = {".srt", ".vtt", ".ass", ".ssa"}
PREFS_FILE = "vplayer_prefs.json"

IGNORE_DIRS = {"extras", "featurettes", "trailers", "sample", "samples", "$recycle.bin", "system volume information"}
SUB_DIRS = {"subs", "subtitles", "sub", "subtitle", "captions"}
CONTAINER_DIRS = {"tv", "tv shows", "tv_shows", "tv-shows", "shows", "series", "anime", "downloads", "media", "videos", "movies", "films"}

# Patterns used to detect TV episodes and clean up filenames
SEASON_DIR_RE = re.compile(r"^(?:season|series|s)[\s._-]*(\d{1,2})\b", re.I)
SXXEXX_RE = re.compile(r"(?:^|[\s._\-\[(])S(\d{1,2})[\s._-]*E(\d{1,3})\b", re.I)
NXNN_RE = re.compile(r"(?:^|[\s._\-\[(])(\d{1,2})x(\d{2,3})\b", re.I)
SEASON_EP_RE = re.compile(r"Season[\s._-]*(\d{1,2})[\s._-]*(?:Episode|Ep\.?)[\s._-]*(\d{1,3})\b", re.I)
EP_WORD_RE = re.compile(r"(?:^|[\s._\-\[(])(?:Episode|Ep\.?)[\s._-]*(\d{1,3})\b", re.I)
ANIME_RE = re.compile(r"^(?:\[[^\]]+\]\s*)?(.+?)\s+-\s+(\d{1,3})(?:v\d)?(?:\s*[\(\[-]|$)", re.I)
LEAD_NUM_RE = re.compile(r"^E?(\d{1,3})[\s._-]+(.+)$", re.I)
TAG_RE = re.compile(
    r"\b(?:3840x2160|2560x1440|1920x1080|1280x720|720x480|2160p|1080p|720p|480p|4k|hdr|"
    r"web[\s._-]*dl|webrip|bluray|blu[\s._-]*ray|bdrip|brrip|hdtv|remux|"
    r"x264|x265|h[\s._-]?264|h[\s._-]?265|hevc|av1|10bit|aac[\d.]*|ac3|eac3|ddp?[\d.]*|dts|flac|"
    r"proper|repack|extended|unrated|complete)\b",
    re.I,
)
TIME_RE = re.compile(r"(?:(\d{1,3}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})")
LANGS = {
    "en": "English", "eng": "English", "english": "English",
    "es": "Spanish", "spa": "Spanish", "spanish": "Spanish",
    "fr": "French", "fre": "French", "fra": "French", "french": "French",
    "de": "German", "ger": "German", "deu": "German", "german": "German",
    "ja": "Japanese", "jpn": "Japanese", "japanese": "Japanese",
    "ko": "Korean", "kor": "Korean", "korean": "Korean",
    "zh": "Chinese", "chi": "Chinese", "chinese": "Chinese",
    "pt": "Portuguese", "por": "Portuguese", "portuguese": "Portuguese",
    "it": "Italian", "ita": "Italian", "italian": "Italian",
    "ru": "Russian", "rus": "Russian", "russian": "Russian",
    "hi": "Hindi", "hin": "Hindi", "hindi": "Hindi",
    "ar": "Arabic", "ara": "Arabic", "arabic": "Arabic",
}


# ---------- Simple JSON helpers ----------

def load_json(path, default):
    p = Path(path)
    if not p.is_file():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


# ---------- Filename cleanup & episode detection ----------

def clean_name(raw, strip_year=True):
    """Turn 'Dune.2021.1080p.WEB-DL' into ('Dune', 2021)."""
    text = re.sub(r"^\s*\[[^\]]*\]\s*|\s*\[[^\]]*\]\s*$", "", raw.strip())
    text = TAG_RE.sub(" ", text).replace("_", " ").replace(".", " ")
    text = re.sub(r"\(\s*\)|\[\s*\]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -._")

    year = None
    if strip_year:
        m = re.match(r"^(.*?)\s*[\(\[]?((?:19|20)\d{2})[\)\]]?$", text)
        if m and m.group(1).strip(" -._"):
            text, year = m.group(1).strip(" -._"), int(m.group(2))
    return text.strip(" -._"), year


def make_key(title):
    cleaned, _ = clean_name(title)
    return re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip() or title.lower().strip()


def find_season_folder(folder_names):
    for name in reversed(folder_names):
        low = name.strip().lower()
        if low in {"specials", "special", "s00", "season 0"}:
            return 0
        m = SEASON_DIR_RE.match(name.strip())
        if m:
            return int(m.group(1))
    return None


def find_episode(stem, folder_names):
    """Return (season, episode, show_guess, ep_title) or None if it looks like a movie."""
    folder_season = find_season_folder(folder_names)

    for pattern, kind in (
        (SXXEXX_RE, "se"), (NXNN_RE, "se"), (SEASON_EP_RE, "se"),
        (EP_WORD_RE, "e"), (ANIME_RE, "anime"),
    ):
        m = pattern.search(stem) if kind != "anime" else pattern.match(stem)
        if not m:
            continue
        if kind == "se":
            season, ep = int(m.group(1)), int(m.group(2))
            if season > 50 or ep > 500:
                continue
            show_guess = clean_name(stem[:m.start()], strip_year=False)[0]
            ep_title = clean_name(stem[m.end():], strip_year=False)[0]
            return season, ep, show_guess, ep_title
        if kind == "e":
            ep = int(m.group(1))
            show_guess = clean_name(stem[:m.start()], strip_year=False)[0]
            ep_title = clean_name(stem[m.end():], strip_year=False)[0]
            return (folder_season if folder_season is not None else 1), ep, show_guess, ep_title
        if kind == "anime":
            show_guess = clean_name(m.group(1), strip_year=False)[0]
            ep = int(m.group(2))
            if show_guess and 1 <= ep <= 500 and not (1920 <= ep <= 2039):
                return (folder_season if folder_season is not None else 1), ep, show_guess, ""

    # Inside a Season folder, filenames like "01 Pilot.mp4" count as episodes
    if folder_season is not None:
        m = LEAD_NUM_RE.match(stem.strip())
        if m and int(m.group(1)) <= 500:
            return folder_season, int(m.group(1)), "", clean_name(m.group(2), strip_year=False)[0]

    return None


def guess_sub_info(sub_path, video_stem):
    """Guess a subtitle's language code, readable label, and Forced flag from its filename."""
    stem = sub_path.stem
    tail = stem[len(video_stem):] if stem.lower().startswith(video_stem.lower()) else stem
    tail = re.sub(r"^\d+[\s._-]+", "", tail.strip("._- "))
    tokens = [t for t in re.split(r"[\s._\-\(\)\[\]]+", tail.lower()) if t]

    code, label = "auto", "Default"
    is_forced = "forced" in tokens
    for tok in tokens:
        if tok in LANGS:
            label = LANGS[tok]
            code = label.lower()
            break
    if code == "auto" and tail:
        label = clean_name(tail, strip_year=False)[0] or "Default"
        code = label.lower()
    if is_forced:
        label = f"{label} (Forced)"
    return {"language": code, "label": label, "is_forced": is_forced}


def find_show_folder(video_path, root_dir, ep_show_guess):
    """Find the TV show's own folder (stepping out of Season/Episode subfolders)."""
    folder = video_path.parent
    while folder != root_dir and folder.parent != folder:
        low = folder.name.lower()
        if low in SUB_DIRS or low in IGNORE_DIRS or SEASON_DIR_RE.match(folder.name) or SXXEXX_RE.search(folder.name):
            folder = folder.parent
        else:
            break
    # If root_dir is a container like "TV Shows", keep the show folder inside it
    if root_dir and root_dir.name.lower() in CONTAINER_DIRS and folder != root_dir:
        while folder.parent != root_dir and folder.parent != folder:
            folder = folder.parent
    elif ep_show_guess and folder.parent == root_dir and make_key(folder.name) == make_key(ep_show_guess):
        return folder
    return folder


def match_subtitles(video_path, subs_by_dir, ep_info, videos_in_dir):
    """Find external subtitle files in the same folder or inside a Subs/ subfolder."""
    v_dir = video_path.parent
    v_stem_low = video_path.stem.lower()
    single_video = len(videos_in_dir) == 1
    found = []

    candidate_dirs = [v_dir] + [v_dir / name for name in SUB_DIRS if (v_dir / name).is_dir()]
    for folder in candidate_dirs:
        # Also handle Subs/<video_stem>/*.srt release layout
        sub_list = list(subs_by_dir.get(folder, []))
        if folder != v_dir:
            for child in folder.iterdir():
                if child.is_dir() and (child.name.lower() == v_stem_low or make_key(child.name) == make_key(video_path.stem)):
                    sub_list.extend(subs_by_dir.get(child, []))

        for sub in sub_list:
            s_low = sub.stem.lower()
            is_match = (
                s_low == v_stem_low
                or s_low.startswith(v_stem_low + ".")
                or s_low.startswith(v_stem_low + "_")
                or (folder != v_dir and sub.parent != folder)
                or single_video
            )
            if not is_match and ep_info:
                sub_ep = find_episode(sub.stem, [])
                is_match = sub_ep is not None and sub_ep[:2] == ep_info[:2]
            if is_match:
                info = guess_sub_info(sub, video_path.stem)
                found.append({"path": str(sub), "name": sub.name, **info})

    # Sort regular English/matching tracks ahead of Forced tracks
    found.sort(key=lambda s: (s["is_forced"], s["label"].lower(), s["name"].lower()))
    return found


# ---------- Main folder scanner ----------

def scan_library(paths, overrides=None):
    """Scan saved folders/files once and split them into TV Shows and discrete Movies."""
    overrides = overrides or {}
    videos = []         # list of (video_path, root_dir)
    subs_by_dir = {}    # folder -> list[Path]
    vids_by_dir = {}    # folder -> list[Path]
    seen = set()

    for raw in paths:
        p = Path(raw).expanduser()
        if not p.exists():
            continue
        p = p.resolve()
        if p.is_file():
            items = [(p, None)]
        else:
            items = []
            for cur, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in IGNORE_DIRS)
                cur_path = Path(cur)
                for fname in sorted(files):
                    items.append((cur_path / fname, p))

        for fpath, root_dir in items:
            key = str(fpath)
            if key in seen:
                continue
            seen.add(key)
            ext = fpath.suffix.lower()
            if ext in VIDEO_EXTS:
                videos.append((fpath, root_dir))
                vids_by_dir.setdefault(fpath.parent, []).append(fpath)
            elif ext in SUB_EXTS:
                subs_by_dir.setdefault(fpath.parent, []).append(fpath)

    shows = {}   # show_key -> show dict
    movies = []

    for vpath, root_dir in videos:
        siblings = vids_by_dir.get(vpath.parent, [])
        # Skip tiny torrent sample clips when a real video is next to them
        if len(siblings) > 1 and "sample" in vpath.stem.lower():
            biggest = max(s.stat().st_size for s in siblings)
            if vpath.stat().st_size < biggest * 0.25:
                continue

        folder_names = list(vpath.relative_to(root_dir).parts[:-1]) if root_dir else []
        if root_dir:
            folder_names.insert(0, root_dir.name)
        ep_info = find_episode(vpath.stem, folder_names)
        override = overrides.get(str(vpath))
        is_tv = (override == "tv") if override else (ep_info is not None or find_season_folder(folder_names) is not None)

        if is_tv:
            season, ep, show_guess, ep_title = ep_info or (find_season_folder(folder_names) or 1, 1, "", "")
            show_dir = find_show_folder(vpath, root_dir, show_guess) if root_dir else None
            folder_title = clean_name(show_dir.name)[0] if show_dir else ""
            title = folder_title if (folder_title and folder_title.lower() not in CONTAINER_DIRS) else (show_guess or folder_title or "Unsorted TV Show")
            show_key = make_key(title)

            show = shows.setdefault(show_key, {"key": show_key, "title": title, "folders": [], "seasons": {}})
            if show_dir and str(show_dir) not in show["folders"]:
                show["folders"].append(str(show_dir))

            show["seasons"].setdefault(season, []).append({
                "path": str(vpath),
                "name": vpath.name,
                "size": vpath.stat().st_size,
                "season": season,
                "episode": ep,
                "code": f"S{season:02d}E{ep:02d}",
                "title": ep_title or f"Episode {ep}",
                "subtitles": match_subtitles(vpath, subs_by_dir, (season, ep), siblings),
            })
        else:
            title, year = clean_name(vpath.stem)
            folder = vpath.parent if (root_dir and len(siblings) == 1) else None
            if not title and folder:
                title, year = clean_name(folder.name)
            movies.append({
                "path": str(vpath),
                "name": vpath.name,
                "size": vpath.stat().st_size,
                "title": title or vpath.stem,
                "year": year,
                "folder": str(folder) if folder else "",
                "subtitles": match_subtitles(vpath, subs_by_dir, None, siblings),
            })

    # Convert seasons dicts to sorted lists
    show_list = []
    for show in sorted(shows.values(), key=lambda s: s["title"].lower()):
        seasons_sorted = []
        for s_num in sorted(show["seasons"]):
            eps = sorted(show["seasons"][s_num], key=lambda e: (e["episode"], e["name"].lower()))
            seasons_sorted.append({"season": s_num, "label": "Specials" if s_num == 0 else f"Season {s_num}", "episodes": eps})
        show["seasons"] = seasons_sorted
        show["episode_count"] = sum(len(s["episodes"]) for s in seasons_sorted)
        show_list.append(show)

    movies.sort(key=lambda m: m["title"].lower())
    return {"tv_shows": show_list, "movies": movies}


# ---------- Subtitle cue parser (.srt / .vtt / .ass / .ssa) ----------

def _read_text(path):
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", "replace")


def _parse_time(text):
    m = TIME_RE.search(text.strip())
    if not m:
        return None
    h, mn, s, frac = m.groups()
    ms = int(frac) * 10 if len(frac) == 2 else int(frac.ljust(3, "0")[:3])
    return int(h or 0) * 3600 + int(mn) * 60 + int(s) + ms / 1000.0


def parse_subtitles(path):
    """Return sorted list of (start_sec, end_sec, text) cues."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in SUB_EXTS or not p.is_file():
        return []

    text = _read_text(p).replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    cues = []

    if ext in {".srt", ".vtt"}:
        for block in re.split(r"\n\s*\n+", text.strip()):
            lines = [ln for ln in block.split("\n") if ln.strip()]
            if not lines or lines[0].upper().startswith(("WEBVTT", "NOTE", "STYLE")):
                continue
            for i, line in enumerate(lines[:2]):
                if "-->" in line:
                    left, right = line.split("-->", 1)
                    start, end = _parse_time(left), _parse_time(right)
                    body = re.sub(r"\{\\[^}]*\}|<[^>]+>", "", "\n".join(lines[i + 1:])).strip()
                    if start is not None and end is not None and end > start and body:
                        cues.append((start, end, body))
                    break
    else:
        # ASS / SSA subtitle dialogue lines
        cols = ["Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR", "MarginV", "Effect", "Text"]
        in_events = False
        for line in text.split("\n"):
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                in_events = s.lower() == "[events]"
            elif in_events and s.lower().startswith("format:"):
                cols = [c.strip().lower() for c in s.split(":", 1)[1].split(",")]
            elif in_events and s.lower().startswith("dialogue:"):
                parts = [x.strip() for x in line.split(":", 1)[1].split(",", len(cols) - 1)]
                if len(parts) < len(cols):
                    continue
                row = dict(zip(cols, parts))
                start, end = _parse_time(row.get("start", "")), _parse_time(row.get("end", ""))
                raw_txt = row.get("text", "")
                if start is None or end is None or end <= start or re.search(r"\{[^}]*\\p[1-9]", raw_txt):
                    continue
                body = re.sub(r"\{\\[^}]*\}|<[^>]+>", "", raw_txt.replace(r"\N", "\n").replace(r"\n", "\n")).strip()
                if body:
                    cues.append((start, end, body))

    cues.sort(key=lambda c: (c[0], c[1]))
    return cues
