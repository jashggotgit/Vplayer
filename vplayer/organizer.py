"""Smart media organizer for sorting dropped TV show folders, episodes, discrete movies, and subtitles."""

from __future__ import annotations

import hashlib
import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from vplayer.subtitles import SUPPORTED_SUBTITLE_EXTENSIONS

VIDEO_EXTENSIONS = {
    ".mp4",
    ".m4v",
    ".mkv",
    ".webm",
    ".mov",
    ".avi",
    ".ogv",
    ".ts",
    ".m2ts",
}

PREFS_FILENAME = "vplayer_prefs.json"

GENERIC_CONTAINER_NAMES = {
    "tv",
    "tv shows",
    "tv_shows",
    "tv-shows",
    "tvshows",
    "shows",
    "series",
    "tv series",
    "anime",
    "cartoons",
    "downloads",
    "download",
    "media",
    "videos",
    "video",
    "movies",
    "films",
    "cinema",
    "library",
    "watch",
    "new folder",
    "desktop",
}

SUBTITLE_DIR_NAMES = {"subs", "subtitles", "sub", "subtitle", "captions"}
SKIP_DIR_NAMES = {"extras", "extra", "featurettes", "behind the scenes", "trailers", "samples", "sample", "bdmv", "certificate", "video_ts"}

SEASON_DIR_RE = re.compile(
    r"^(?:season|series|staffel|temporada|saison|s)[\s._-]*(\d{1,2})(?:\b.*)?$",
    re.IGNORECASE,
)
SPECIALS_DIR_RE = re.compile(r"^(?:specials?|season[\s._-]*0+|s00|extras?)$", re.IGNORECASE)

# Episode patterns
SXXEXX_RE = re.compile(
    r"(?:^|[\s._\-\[\(])S(\d{1,2})[\s._-]*E(\d{1,3})"
    r"(?:(?:[\s._-]*-[\s._-]*E?|E)(\d{1,3})(?![pP]\b))?(?=$|[\s._\-\]\)])",
    re.IGNORECASE,
)
NXNN_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(\d{1,2})x(\d{2,3})(?:-(\d{2,3}))?(?=$|[\s._\-\]\)])",
    re.IGNORECASE,
)
SEASON_EP_RE = re.compile(
    r"(?:^|[\s._\-])Season[\s._-]*(\d{1,2})[\s._-]*(?:Episode|Ep\.?)[\s._-]*(\d{1,3})(?=$|[\s._\-\]\)])",
    re.IGNORECASE,
)
EPISODE_WORD_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(?:Episode|Ep\.?)[\s._-]*(\d{1,3})(?=$|[\s._\-\]\)])",
    re.IGNORECASE,
)
PART_WORD_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(?:Part|Pt\.?)[\s._-]*(\d{1,2})(?=$|[\s._\-\]\)])",
    re.IGNORECASE,
)
ANIME_DASH_RE = re.compile(
    r"^(?:\[[^\]]+\][\s._-]*)?(.+?)[\s._]+-[\s._]+(\d{1,3})(?:v\d)?(?:[\s._]*(?:\(|\[|$|-[\s._]))",
    re.IGNORECASE,
)
LEADING_EP_RE = re.compile(r"^(?:E)?(\d{1,3})(?:[\s._-]+(.+))?$", re.IGNORECASE)

RESOLUTION_PAIRS = {
    (640, 480),
    (720, 480),
    (720, 576),
    (800, 600),
    (1024, 768),
    (1280, 720),
    (1920, 1080),
    (2560, 1440),
    (3840, 2160),
}

YEAR_RE = re.compile(r"(?:^|[\s._\-\(\[])((?:19|20)\d{2})(?=$|[\s._\-\)\]])")

# Technical / release tags to strip when extracting clean titles
RELEASE_TAG_RE = re.compile(
    r"\b(?:"
    r"3840x2160|2560x1440|1920x1080|1280x720|720x576|720x480|640x480|"
    r"2160p|1080p|1080i|720p|576p|480p|4k|uhd|fhd|hd|sd|"
    r"hdr10\+?|hdr|dolby[\s._-]*vision|dovi|dv|sdr|"
    r"web[\s._-]*dl|webrip|web|bluray|blu[\s._-]*ray|bdrip|brrip|hdrip|dvdrip|hdtv|pdtv|tvrip|remux|"
    r"x264|x265|h[\s._-]?264|h[\s._-]?265|hevc|avc|av1|vp9|xvid|divx|mpeg2|10bit|8bit|hi10p|"
    r"aac(?:2\.0|5\.1)?|ac3|eac3|ddp?(?:2\.0|5\.1|7\.1)?|dts(?:[\s._-]*hd)?|truehd|atmos|flac|mp3|opus|"
    r"proper|repack|rerip|internal|extended|uncut|unrated|theatrical|directors[\s._-]*cut|multi|dual[\s._-]*audio|"
    r"complete|full[\s._-]*season|season[\s._-]*\d+|s\d{1,2}|subbed|dubbed"
    r")\b",
    re.IGNORECASE,
)

RELEASE_GROUPS = {
    "rarbg",
    "yts",
    "yify",
    "eztv",
    "tgx",
    "ntb",
    "flux",
    "sparks",
    "fgt",
    "evo",
    "cmrg",
    "psa",
    "qxr",
    "tigole",
    "subsplease",
    "erai-raws",
    "horriblesubs",
    "judas",
    "megusta",
    "ion10",
    "galaxyrg",
    "galaxy",
    "bone",
    "amzn",
    "nf",
    "hmax",
    "dsnp",
    "atvp",
    "pcok",
}

LANGUAGE_MAP: dict[str, tuple[str, str]] = {
    "en": ("en", "English"),
    "eng": ("en", "English"),
    "english": ("en", "English"),
    "es": ("es", "Spanish"),
    "spa": ("es", "Spanish"),
    "esp": ("es", "Spanish"),
    "spanish": ("es", "Spanish"),
    "lat": ("es", "Spanish (Latin)"),
    "fr": ("fr", "French"),
    "fre": ("fr", "French"),
    "fra": ("fr", "French"),
    "french": ("fr", "French"),
    "de": ("de", "German"),
    "ger": ("de", "German"),
    "deu": ("de", "German"),
    "german": ("de", "German"),
    "ja": ("ja", "Japanese"),
    "jp": ("ja", "Japanese"),
    "jpn": ("ja", "Japanese"),
    "japanese": ("ja", "Japanese"),
    "ko": ("ko", "Korean"),
    "kor": ("ko", "Korean"),
    "korean": ("ko", "Korean"),
    "zh": ("zh", "Chinese"),
    "chi": ("zh", "Chinese"),
    "zho": ("zh", "Chinese"),
    "chs": ("zh", "Chinese (Simplified)"),
    "cht": ("zh", "Chinese (Traditional)"),
    "chinese": ("zh", "Chinese"),
    "pt": ("pt", "Portuguese"),
    "por": ("pt", "Portuguese"),
    "portuguese": ("pt", "Portuguese"),
    "pob": ("pt", "Portuguese (BR)"),
    "pt-br": ("pt", "Portuguese (BR)"),
    "it": ("it", "Italian"),
    "ita": ("it", "Italian"),
    "italian": ("it", "Italian"),
    "ru": ("ru", "Russian"),
    "rus": ("ru", "Russian"),
    "russian": ("ru", "Russian"),
    "ar": ("ar", "Arabic"),
    "ara": ("ar", "Arabic"),
    "arabic": ("ar", "Arabic"),
    "hin": ("hi", "Hindi"),
    "hindi": ("hi", "Hindi"),
    "nl": ("nl", "Dutch"),
    "dut": ("nl", "Dutch"),
    "nld": ("nl", "Dutch"),
    "dutch": ("nl", "Dutch"),
    "sv": ("sv", "Swedish"),
    "swe": ("sv", "Swedish"),
    "swedish": ("sv", "Swedish"),
    "no": ("no", "Norwegian"),
    "nor": ("no", "Norwegian"),
    "norwegian": ("no", "Norwegian"),
    "da": ("da", "Danish"),
    "dan": ("da", "Danish"),
    "danish": ("da", "Danish"),
    "fi": ("fi", "Finnish"),
    "fin": ("fi", "Finnish"),
    "finnish": ("fi", "Finnish"),
    "pl": ("pl", "Polish"),
    "pol": ("pl", "Polish"),
    "polish": ("pl", "Polish"),
    "tr": ("tr", "Turkish"),
    "tur": ("tr", "Turkish"),
    "turkish": ("tr", "Turkish"),
    "vi": ("vi", "Vietnamese"),
    "vie": ("vi", "Vietnamese"),
    "vietnamese": ("vi", "Vietnamese"),
    "th": ("th", "Thai"),
    "tha": ("th", "Thai"),
    "thai": ("th", "Thai"),
    "id": ("id", "Indonesian"),
    "ind": ("id", "Indonesian"),
    "indonesian": ("id", "Indonesian"),
    "uk": ("uk", "Ukrainian"),
    "ukr": ("uk", "Ukrainian"),
    "ukrainian": ("uk", "Ukrainian"),
    "cs": ("cs", "Czech"),
    "cze": ("cs", "Czech"),
    "ces": ("cs", "Czech"),
    "czech": ("cs", "Czech"),
    "he": ("he", "Hebrew"),
    "heb": ("he", "Hebrew"),
    "hebrew": ("he", "Hebrew"),
    "el": ("el", "Greek"),
    "gre": ("el", "Greek"),
    "ell": ("el", "Greek"),
    "greek": ("el", "Greek"),
    "ro": ("ro", "Romanian"),
    "rum": ("ro", "Romanian"),
    "ron": ("ro", "Romanian"),
    "romanian": ("ro", "Romanian"),
    "hu": ("hu", "Hungarian"),
    "hun": ("hu", "Hungarian"),
    "hungarian": ("hu", "Hungarian"),
}

SUBTITLE_FLAGS = {
    "forced": "Forced",
    "sdh": "SDH",
    "cc": "CC",
    "hi": "HI",
    "signs": "Signs",
    "songs": "Songs",
    "commentary": "Commentary",
    "full": "Full",
}


def _split_posix_path(path_str: str) -> list[str]:
    clean = path_str.replace("\\", "/").strip("/")
    return [part for part in clean.split("/") if part and part != "."]


def _file_ext(name: str) -> str:
    if "." not in name:
        return ""
    return "." + name.rsplit(".", 1)[-1].lower()


def _file_stem(name: str) -> str:
    if "." not in name:
        return name
    return name.rsplit(".", 1)[0]


def _extract_quality_badges(raw: str) -> list[str]:
    badges: list[str] = []
    lower = raw.lower()
    for res in ("2160p", "4k", "1080p", "720p", "480p"):
        if re.search(rf"\b{res}\b", lower):
            badges.append("4K" if res in {"2160p", "4k"} else res)
            break
    if re.search(r"\bhdr10\b|\bhdr\b|\bdovi\b|\bdolby[\s._-]*vision\b", lower):
        badges.append("HDR")
    for src, label in (
        (r"remux", "Remux"),
        (r"blu[\s._-]*ray|bdrip|brrip", "BluRay"),
        (r"web[\s._-]*dl|webrip", "WEB-DL"),
        (r"hdtv", "HDTV"),
    ):
        if re.search(rf"\b{src}\b", lower):
            badges.append(label)
            break
    return badges


def clean_title(raw: str, strip_trailing_year: bool = True) -> tuple[str, int | None]:
    """Strip release/codec/bracket tags and return (cleaned_title, optional_year)."""
    text = raw.strip()
    if not text:
        return "", None

    # Remove leading/trailing [Bracket] tags like [SubsPlease] or [1080p]
    text = re.sub(r"^\s*(?:\[[^\]]*\]\s*)+", "", text)
    text = re.sub(r"\s*(?:\[[^\]]*\]\s*)+$", "", text)

    # Remove trailing -Group suffix if known release group or preceded by technical tag
    if "-" in text:
        base, maybe_grp = text.rsplit("-", 1)
        grp_clean = maybe_grp.strip().lower()
        if grp_clean in RELEASE_GROUPS or (
            base and RELEASE_TAG_RE.search(base) and re.fullmatch(r"[A-Za-z0-9]{2,14}", grp_clean)
        ):
            text = base

    # Replace dots/underscores used as spaces (keep decimal like 5.1 before tag stripping)
    text = RELEASE_TAG_RE.sub(" ", text)
    # Remove empty parens/brackets left behind after tag stripping
    text = re.sub(r"\(\s*\)|\[\s*\]", " ", text)
    # Replace underscores and dots (unless part of abbreviation like Mr. or U.S.)
    text = text.replace("_", " ")
    text = re.sub(r"(?<!\b[A-Z])\.(?!\s|$)", " ", text)
    text = text.replace(".", " ")

    # Collapse spaces and trim trailing punctuation/hyphens
    text = re.sub(r"\s+", " ", text).strip(" -–—.,_")

    extracted_year: int | None = None
    if strip_trailing_year:
        # Look for year near the end (e.g. "Inception (2010)" or "Dune 2021")
        ym = re.search(r"^(.*?)\s*[\(\[]?\b((?:19|20)\d{2})\b[\)\]]?\s*$", text)
        if ym:
            candidate_title = ym.group(1).strip(" -–—.,_")
            yr = int(ym.group(2))
            if candidate_title and 1920 <= yr <= 2035:
                text = candidate_title
                extracted_year = yr

    # Clean up remaining empty parens/brackets and extra spaces
    text = re.sub(r"\(\s*\)|\[\s*\]", "", text)
    text = re.sub(r"\s+", " ", text).strip(" -–—.,_")
    return text, extracted_year


def normalize_key(title: str) -> str:
    """Create a deterministic normalized comparison key for show/movie titles."""
    cleaned, _ = clean_title(title, strip_trailing_year=True)
    key = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    return key or title.lower().strip()


def make_stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha1(value.encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"{prefix}_{digest}"


def _parse_season_from_dirs(dir_parts: list[str]) -> int | None:
    """Inspect parent folders from innermost out to find a Season/Specials folder number."""
    for part in reversed(dir_parts):
        if SPECIALS_DIR_RE.match(part.strip()):
            return 0
        m = SEASON_DIR_RE.match(part.strip())
        if m:
            return int(m.group(1))
    return None


def _is_season_or_structural_dir(dirname: str) -> bool:
    low = dirname.strip().lower()
    if low in SUBTITLE_DIR_NAMES or low in SKIP_DIR_NAMES:
        return True
    if SPECIALS_DIR_RE.match(dirname.strip()) or SEASON_DIR_RE.match(dirname.strip()):
        return True
    return False


def _extract_episode_info(stem: str, dir_parts: list[str], allow_loose_number: bool = False) -> dict[str, Any] | None:
    """Extract TV episode metadata from a filename stem and its parent folders."""
    folder_season = _parse_season_from_dirs(dir_parts)

    # 1. S01E02 / S01E01-E02 / S01E01E02
    m = SXXEXX_RE.search(stem)
    if m:
        season = int(m.group(1))
        ep_start = int(m.group(2))
        ep_end = int(m.group(3)) if m.group(3) else None
        if ep_end is not None and (ep_end <= ep_start or ep_end > ep_start + 10):
            ep_end = None
        prefix_raw = stem[: m.start()]
        suffix_raw = stem[m.end() :]
        show_guess, _ = clean_title(prefix_raw, strip_trailing_year=False)
        ep_title, _ = clean_title(suffix_raw, strip_trailing_year=False)
        return {
            "season": season,
            "episode": ep_start,
            "episode_end": ep_end,
            "show_guess": show_guess,
            "episode_title": ep_title,
            "confidence": "high",
        }

    # 2. 1x02
    for m in NXNN_RE.finditer(stem):
        s_num = int(m.group(1))
        e_num = int(m.group(2))
        if (s_num, e_num) in RESOLUTION_PAIRS or s_num > 50 or e_num > 500:
            continue
        e_end = int(m.group(3)) if m.group(3) else None
        prefix_raw = stem[: m.start()]
        suffix_raw = stem[m.end() :]
        show_guess, _ = clean_title(prefix_raw, strip_trailing_year=False)
        ep_title, _ = clean_title(suffix_raw, strip_trailing_year=False)
        return {
            "season": s_num,
            "episode": e_num,
            "episode_end": e_end,
            "show_guess": show_guess,
            "episode_title": ep_title,
            "confidence": "high",
        }

    # 3. Season 1 Episode 2
    m = SEASON_EP_RE.search(stem)
    if m:
        s_num = int(m.group(1))
        e_num = int(m.group(2))
        prefix_raw = stem[: m.start()]
        suffix_raw = stem[m.end() :]
        show_guess, _ = clean_title(prefix_raw, strip_trailing_year=False)
        ep_title, _ = clean_title(suffix_raw, strip_trailing_year=False)
        return {
            "season": s_num,
            "episode": e_num,
            "episode_end": None,
            "show_guess": show_guess,
            "episode_title": ep_title,
            "confidence": "high",
        }

    # 4. Episode 05 / Ep 05
    m = EPISODE_WORD_RE.search(stem)
    if m:
        e_num = int(m.group(1))
        if 0 <= e_num <= 500:
            prefix_raw = stem[: m.start()]
            suffix_raw = stem[m.end() :]
            show_guess, _ = clean_title(prefix_raw, strip_trailing_year=False)
            ep_title, _ = clean_title(suffix_raw, strip_trailing_year=False)
            return {
                "season": folder_season if folder_season is not None else 1,
                "episode": e_num,
                "episode_end": None,
                "show_guess": show_guess,
                "episode_title": ep_title,
                "confidence": "high",
            }

    # 5. Anime dash pattern: "[SubsPlease] Show - 01 (1080p)"
    m = ANIME_DASH_RE.match(stem)
    if m:
        raw_show = m.group(1)
        ep_num = int(m.group(2))
        if 1 <= ep_num <= 500 and not (1920 <= ep_num <= 2039):
            show_guess, _ = clean_title(raw_show, strip_trailing_year=False)
            suffix_raw = stem[m.end() :]
            ep_title, _ = clean_title(suffix_raw, strip_trailing_year=False)
            if show_guess:
                return {
                    "season": folder_season if folder_season is not None else 1,
                    "episode": ep_num,
                    "episode_end": None,
                    "show_guess": show_guess,
                    "episode_title": ep_title,
                    "confidence": "medium",
                }

    # 6. Folder-assisted patterns (when inside a Season folder or multi-episode show folder)
    if folder_season is not None or allow_loose_number:
        m = PART_WORD_RE.search(stem)
        if m:
            ep_num = int(m.group(1))
            prefix_raw = stem[: m.start()]
            suffix_raw = stem[m.end() :]
            show_guess, _ = clean_title(prefix_raw, strip_trailing_year=False)
            ep_title, _ = clean_title(suffix_raw, strip_trailing_year=False)
            return {
                "season": folder_season if folder_season is not None else 1,
                "episode": ep_num,
                "episode_end": None,
                "show_guess": show_guess,
                "episode_title": ep_title,
                "confidence": "medium",
            }

        m = LEADING_EP_RE.match(stem.strip())
        if m:
            ep_num = int(m.group(1))
            if 0 <= ep_num <= 500 and not (1920 <= ep_num <= 2039):
                ep_title, _ = clean_title(m.group(2) or "", strip_trailing_year=False)
                return {
                    "season": folder_season if folder_season is not None else 1,
                    "episode": ep_num,
                    "episode_end": None,
                    "show_guess": "",
                    "episode_title": ep_title,
                    "confidence": "medium",
                }

    return None


def parse_subtitle_metadata(sub_name: str, video_stem: str | None = None) -> dict[str, Any]:
    """Extract language code, human label, and flags (Forced/SDH) from a subtitle filename."""
    stem = _file_stem(sub_name)
    remainder = stem
    if video_stem and stem.lower().startswith(video_stem.lower()):
        remainder = stem[len(video_stem) :].lstrip("._- ")

    # Strip leading numeric track index like "2_English" or "03.Spanish"
    remainder_clean = re.sub(r"^\d+[\s._-]+", "", remainder).strip()
    if not remainder_clean and remainder == "":
        return {
            "language": "und",
            "label": "Default",
            "flags": [],
            "is_forced": False,
            "is_sdh": False,
        }

    tokens = [t for t in re.split(r"[\s._\-\(\)\[\]]+", remainder_clean.lower()) if t]
    # Check compound codes like pt-br first
    low_rem = remainder_clean.lower()
    lang_code = "und"
    lang_name = ""
    flags: list[str] = []

    if "pt-br" in low_rem or "pt_br" in low_rem:
        lang_code, lang_name = "pt", "Portuguese (BR)"

    for tok in tokens:
        if tok in SUBTITLE_FLAGS:
            flag_label = SUBTITLE_FLAGS[tok]
            if flag_label not in flags:
                flags.append(flag_label)
            continue
        if lang_code == "und" and tok in LANGUAGE_MAP:
            lang_code, lang_name = LANGUAGE_MAP[tok]

    # Disambiguate standalone "hi" when no other language was detected -> keep "HI" flag or label
    if lang_code == "und":
        if "HI" in flags:
            label = "Default (HI)"
        else:
            pretty, _ = clean_title(remainder_clean, strip_trailing_year=False)
            label = pretty or "Default"
    else:
        non_redundant = [f for f in flags if f.lower() not in lang_name.lower()]
        label = f"{lang_name} ({', '.join(non_redundant)})" if non_redundant else lang_name

    return {
        "language": lang_code,
        "label": label,
        "flags": flags,
        "is_forced": "Forced" in flags,
        "is_sdh": "SDH" in flags or "HI" in flags or "CC" in flags,
    }


@dataclass
class _FileRecord:
    id: str
    root_id: str
    root_name: str
    rel_path: str
    name: str
    size: int
    last_modified: int
    force_type: str
    full_dir_parts: list[str]
    rel_dir_parts: list[str]
    ext: str
    stem: str
    path_key: str
    disk_path: str | None = None


def _build_record(raw: dict[str, Any], idx: int) -> _FileRecord:
    root_id = str(raw.get("root_id") or "loose")
    root_name = str(raw.get("root_name") or "").strip("/\\")
    rel_path = str(raw.get("rel_path") or raw.get("name") or f"file_{idx}").replace("\\", "/").strip("/")
    parts = _split_posix_path(rel_path)
    name = str(raw.get("name") or (parts[-1] if parts else f"file_{idx}"))
    rel_dir_parts = parts[:-1] if len(parts) > 1 else []
    full_dir_parts = ([root_name] if root_name else []) + rel_dir_parts
    return _FileRecord(
        id=str(raw.get("id") or f"item_{idx}"),
        root_id=root_id,
        root_name=root_name,
        rel_path=rel_path,
        name=name,
        size=int(raw.get("size") or 0),
        last_modified=int(raw.get("last_modified") or 0),
        force_type=str(raw.get("force_type") or "auto").lower(),
        full_dir_parts=full_dir_parts,
        rel_dir_parts=rel_dir_parts,
        ext=_file_ext(name),
        stem=_file_stem(name),
        path_key=f"{root_id}::{'/'.join(rel_dir_parts)}",
        disk_path=raw.get("disk_path"),
    )


def _find_show_dir_depth(full_dir_parts: list[str], root_name: str, video_stem: str) -> tuple[list[str], list[str]]:
    """
    Trim trailing Season / Specials / Episode-wrapper directories from full_dir_parts.
    Returns (trimmed_full_parts, trimmed_rel_parts).
    """
    trimmed = list(full_dir_parts)
    changed = True
    while changed and trimmed:
        changed = False
        while trimmed and _is_season_or_structural_dir(trimmed[-1]):
            trimmed.pop()
            changed = True
        # If immediate parent folder is an episode-specific release folder (contains S01E01 or matches stem)
        if len(trimmed) > 1:
            last_dir = trimmed[-1]
            if (
                SXXEXX_RE.search(last_dir)
                or NXNN_RE.search(last_dir)
                or normalize_key(last_dir) == normalize_key(video_stem)
            ):
                trimmed.pop()
                changed = True

    rel_offset = 1 if root_name else 0
    trimmed_rel = trimmed[rel_offset:] if len(trimmed) >= rel_offset else []
    return trimmed, trimmed_rel


def _is_sample_video(rec: _FileRecord, siblings: list[_FileRecord]) -> bool:
    """Return True if rec looks like a torrent sample/RARBG clip alongside real video files."""
    if len(siblings) <= 1:
        return False
    low_stem = rec.stem.lower()
    is_named_sample = bool(re.search(r"(?:^|[\W_])sample(?:$|[\W_])", low_stem)) or low_stem.startswith("rarbg")
    if not is_named_sample:
        return False
    max_other = max((s.size for s in siblings if s.id != rec.id), default=0)
    if max_other == 0:
        return False
    return rec.size < max_other * 0.25 or rec.size < 100 * 1024 * 1024


def _match_subtitles_for_video(
    video: _FileRecord,
    sub_records: list[_FileRecord],
    dir_video_counts: dict[str, int],
    ep_info: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Find and rank external subtitle files belonging to a video file."""
    matched: list[tuple[int, _FileRecord]] = []
    v_dir_parts = video.full_dir_parts
    v_stem_low = video.stem.lower()
    v_stem_norm = normalize_key(video.stem)
    same_dir_videos = dir_video_counts.get(video.path_key, 1)

    for sub in sub_records:
        if sub.root_id != video.root_id:
            continue
        s_dir_parts = sub.full_dir_parts
        s_stem_low = sub.stem.lower()

        # 1. Exact same folder
        if s_dir_parts == v_dir_parts:
            if s_stem_low == v_stem_low:
                matched.append((100, sub))
                continue
            if s_stem_low.startswith(v_stem_low + ".") or s_stem_low.startswith(v_stem_low + "_") or s_stem_low.startswith(v_stem_low + "-") or s_stem_low.startswith(v_stem_low + " "):
                matched.append((95, sub))
                continue
            if same_dir_videos == 1:
                matched.append((70, sub))
                continue

        # 2. Inside Subs/Subtitles folder relative to video's folder (e.g., VideoDir/Subs/*.srt or VideoDir/Subs/VideoStem/*.srt)
        if len(s_dir_parts) >= len(v_dir_parts) + 1 and s_dir_parts[: len(v_dir_parts)] == v_dir_parts:
            sub_rel_dirs = s_dir_parts[len(v_dir_parts) :]
            if sub_rel_dirs[0].lower() in SUBTITLE_DIR_NAMES:
                # 2a. Subs/<VideoStem>/2_English.srt
                if len(sub_rel_dirs) >= 2:
                    sub_folder_norm = normalize_key(sub_rel_dirs[1])
                    if sub_folder_norm == v_stem_norm or sub_rel_dirs[1].lower() == v_stem_low:
                        matched.append((90, sub))
                        continue
                    if ep_info:
                        sub_ep = _extract_episode_info(sub_rel_dirs[1], [])
                        if sub_ep and sub_ep["season"] == ep_info["season"] and sub_ep["episode"] == ep_info["episode"]:
                            matched.append((88, sub))
                            continue
                # 2b. Only one video in parent folder -> Subs/2_English.srt belongs to it
                if same_dir_videos == 1 and len(sub_rel_dirs) == 1:
                    matched.append((80, sub))
                    continue
                # 2c. Multiple videos in parent folder -> match by episode or stem inside Subs/
                if s_stem_low == v_stem_low or s_stem_low.startswith(v_stem_low + "."):
                    matched.append((85, sub))
                    continue
                if ep_info:
                    sub_ep = _extract_episode_info(sub.stem, sub_rel_dirs)
                    if sub_ep and sub_ep["season"] == ep_info["season"] and sub_ep["episode"] == ep_info["episode"]:
                        matched.append((82, sub))
                        continue

        # 3. Show-level Subtitles folder (e.g. Show/Subtitles/S01E01.en.srt or Show/Subs/Season 1/S01E01.srt)
        if ep_info and len(v_dir_parts) >= 1 and len(s_dir_parts) >= 2:
            if s_dir_parts[0] == v_dir_parts[0] and any(d.lower() in SUBTITLE_DIR_NAMES for d in s_dir_parts):
                sub_ep = _extract_episode_info(sub.stem, s_dir_parts)
                if sub_ep and sub_ep["season"] == ep_info["season"] and sub_ep["episode"] == ep_info["episode"]:
                    matched.append((75, sub))
                    continue

    # Deduplicate by subtitle id, keeping highest score
    best_by_id: dict[str, tuple[int, _FileRecord]] = {}
    for score, sub in matched:
        prev = best_by_id.get(sub.id)
        if prev is None or score > prev[0]:
            best_by_id[sub.id] = (score, sub)

    results: list[dict[str, Any]] = []
    for score, sub in sorted(best_by_id.values(), key=lambda pair: (-pair[0], pair[1].name.lower())):
        meta = parse_subtitle_metadata(sub.name, video_stem=video.stem)
        results.append(
            {
                "id": sub.id,
                "name": sub.name,
                "rel_path": sub.rel_path,
                "root_id": sub.root_id,
                "format": sub.ext.lstrip("."),
                "language": meta["language"],
                "label": meta["label"],
                "flags": meta["flags"],
                "is_forced": meta["is_forced"],
                "is_sdh": meta["is_sdh"],
                "disk_path": sub.disk_path,
                "_score": score,
            }
        )
    results.sort(
        key=lambda r: (
            -r.pop("_score"),
            r["is_forced"],
            r["is_sdh"],
            r["name"].lower(),
        )
    )
    return results


def organize_media(raw_files: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Sort dropped/scanned files into structured TV Shows (with Seasons/Episodes/Folder Refs)
    and Discrete Movies, matching external subtitles and existing vplayer_prefs.json files.
    """
    records = [_build_record(item, idx) for idx, item in enumerate(raw_files)]
    video_records = [r for r in records if r.ext in VIDEO_EXTENSIONS]
    sub_records = [r for r in records if r.ext in SUPPORTED_SUBTITLE_EXTENSIONS]
    prefs_records = [r for r in records if r.name.lower() == PREFS_FILENAME]

    # Index existing vplayer_prefs.json files by (root_id, rel_dir)
    prefs_index: dict[tuple[str, str], dict[str, Any]] = {}
    for pref in prefs_records:
        rel_dir = "/".join(pref.rel_dir_parts)
        prefs_index[(pref.root_id, rel_dir)] = {
            "id": pref.id,
            "root_id": pref.root_id,
            "rel_path": pref.rel_path,
            "disk_path": pref.disk_path,
        }

    # Filter out sample/trailer clips where appropriate and skip obvious extras folders
    by_dir: dict[str, list[_FileRecord]] = defaultdict(list)
    for v in video_records:
        by_dir[v.path_key].append(v)

    active_videos: list[_FileRecord] = []
    for v in video_records:
        if any(d.lower() in SKIP_DIR_NAMES for d in v.rel_dir_parts):
            continue
        if _is_sample_video(v, by_dir[v.path_key]):
            continue
        active_videos.append(v)

    dir_video_counts: dict[str, int] = defaultdict(int)
    for v in active_videos:
        dir_video_counts[v.path_key] += 1

    # Detect multi-video directories inside dropped folders to assist episode parsing
    trimmed_dir_groups: dict[tuple[str, tuple[str, ...]], list[_FileRecord]] = defaultdict(list)
    for v in active_videos:
        trimmed_full, _ = _find_show_dir_depth(v.full_dir_parts, v.root_name, v.stem)
        trimmed_dir_groups[(v.root_id, tuple(trimmed_full))].append(v)

    # Identify generic root containers that contain multiple distinct child sub-series
    root_children: dict[str, set[str]] = defaultdict(set)
    for (root_id, full_tuple), vids in trimmed_dir_groups.items():
        if root_id == "loose":
            continue
        if len(full_tuple) >= 2:
            root_children[root_id].add(full_tuple[1])

    # Classify each video as TV episode or Discrete Movie
    tv_episodes_bucket: dict[str, list[dict[str, Any]]] = defaultdict(list)
    tv_folder_refs: dict[str, dict[tuple[str, str], dict[str, Any]]] = defaultdict(dict)
    tv_display_titles: dict[str, str] = {}
    movies: list[dict[str, Any]] = []

    for v in active_videos:
        trimmed_full, trimmed_rel = _find_show_dir_depth(v.full_dir_parts, v.root_name, v.stem)
        siblings_in_show_dir = trimmed_dir_groups[(v.root_id, tuple(trimmed_full))]

        has_season_dir = _parse_season_from_dirs(v.full_dir_parts) is not None
        # Allow loose numbered episode parsing (e.g. "01 Pilot.mp4", "Part 1.mp4") if inside a Season dir
        # or if multiple sibling videos share the same folder and look episodic.
        loose_ep_candidates = sum(
            1
            for s in siblings_in_show_dir
            if LEADING_EP_RE.match(s.stem.strip()) or PART_WORD_RE.search(s.stem)
        )
        allow_loose = has_season_dir or (
            len(siblings_in_show_dir) >= 2 and loose_ep_candidates >= max(2, len(siblings_in_show_dir) // 2)
        )

        ep_info = _extract_episode_info(v.stem, v.full_dir_parts, allow_loose_number=allow_loose)

        # Decide classification respecting explicit force_type override
        if v.force_type == "movie":
            is_tv = False
        elif v.force_type == "tv":
            is_tv = True
        else:
            is_tv = ep_info is not None or has_season_dir

        if is_tv:
            if ep_info is None:
                ep_info = {
                    "season": _parse_season_from_dirs(v.full_dir_parts) or 1,
                    "episode": 1,
                    "episode_end": None,
                    "show_guess": "",
                    "episode_title": "",
                    "confidence": "forced",
                }

            # Determine Show Folder Path & Clean Show Title
            show_rel_parts = list(trimmed_rel)
            filename_title = ep_info["show_guess"]
            is_container_root = bool(
                v.root_name
                and show_rel_parts
                and (
                    v.root_name.lower() in GENERIC_CONTAINER_NAMES
                    or len(root_children.get(v.root_id, set())) >= 2
                    or (filename_title and normalize_key(show_rel_parts[0]) == normalize_key(filename_title))
                )
            )
            if is_container_root:
                # Dropped container (e.g., "TV Shows/" or "Downloads/") -> show is inside "<root>/<ShowName>"
                show_folder_rel_parts = show_rel_parts[:1]
                folder_show_raw = show_rel_parts[0]
            elif v.root_name:
                # The dropped folder itself is the show (or season of the show)
                show_folder_rel_parts = []
                folder_show_raw = v.root_name
            else:
                show_folder_rel_parts = []
                folder_show_raw = ""

            folder_ep_match = SXXEXX_RE.search(folder_show_raw) or NXNN_RE.search(folder_show_raw)
            if folder_ep_match:
                folder_show_trimmed = folder_show_raw[: folder_ep_match.start()]
                folder_title, _ = clean_title(folder_show_trimmed, strip_trailing_year=True)
            else:
                folder_title, _ = clean_title(folder_show_raw, strip_trailing_year=True) if folder_show_raw else ("", None)

            # Prefer non-generic folder title unless folder title is empty/generic and filename title is rich
            if folder_title and folder_title.lower() not in GENERIC_CONTAINER_NAMES:
                raw_show_title = folder_title
            elif filename_title:
                raw_show_title = filename_title
            else:
                raw_show_title = folder_title or "Unsorted TV Show"

            show_key = normalize_key(raw_show_title)
            if show_key not in tv_display_titles:
                tv_display_titles[show_key] = raw_show_title

            # Track show folder reference so vplayer_prefs.json saves directly into this TV show's folder
            if v.root_id != "loose":
                rel_dir_str = "/".join(show_folder_rel_parts)
                ref_key = (v.root_id, rel_dir_str)
                if ref_key not in tv_folder_refs[show_key]:
                    folder_display = show_folder_rel_parts[-1] if show_folder_rel_parts else v.root_name
                    tv_folder_refs[show_key][ref_key] = {
                        "root_id": v.root_id,
                        "root_name": v.root_name,
                        "rel_dir": rel_dir_str,
                        "folder_name": folder_display,
                        "prefs_file": prefs_index.get(ref_key),
                    }

            subtitles = _match_subtitles_for_video(v, sub_records, dir_video_counts, ep_info)
            season_num = ep_info["season"]
            ep_num = ep_info["episode"]
            ep_end = ep_info["episode_end"]
            ep_code = f"S{season_num:02d}E{ep_num:02d}" + (f"-E{ep_end:02d}" if ep_end else "")
            ep_title = ep_info["episode_title"] or f"Episode {ep_num}"

            tv_episodes_bucket[show_key].append(
                {
                    "id": v.id,
                    "root_id": v.root_id,
                    "rel_path": v.rel_path,
                    "name": v.name,
                    "size": v.size,
                    "last_modified": v.last_modified,
                    "ext": v.ext,
                    "disk_path": v.disk_path,
                    "season": season_num,
                    "episode": ep_num,
                    "episode_end": ep_end,
                    "episode_code": ep_code,
                    "title": ep_title,
                    "quality_badges": _extract_quality_badges(v.stem),
                    "subtitles": subtitles,
                }
            )
        else:
            # Discrete Movie
            cleaned_file_title, file_year = clean_title(v.stem, strip_trailing_year=True)
            folder_title = ""
            folder_year = None
            movie_rel_dir = ""

            if v.root_id != "loose":
                trimmed_rel_dir = trimmed_rel
                if trimmed_rel_dir and (
                    (v.root_name and v.root_name.lower() in GENERIC_CONTAINER_NAMES)
                    or len(root_children.get(v.root_id, set())) >= 2
                ):
                    movie_rel_dir = trimmed_rel_dir[0]
                    folder_title, folder_year = clean_title(trimmed_rel_dir[0], strip_trailing_year=True)
                elif v.root_name and v.root_name.lower() not in GENERIC_CONTAINER_NAMES and dir_video_counts[v.path_key] == 1:
                    folder_title, folder_year = clean_title(v.root_name, strip_trailing_year=True)
                    movie_rel_dir = ""

            movie_title = cleaned_file_title or folder_title or v.stem
            if folder_title and len(folder_title) > len(movie_title) and normalize_key(folder_title) != "movies":
                # Use cleaner title if filename was cryptic like "movie.mp4"
                if cleaned_file_title.lower() in {"movie", "film", "video", "main"}:
                    movie_title = folder_title

            movie_year = file_year or folder_year
            subtitles = _match_subtitles_for_video(v, sub_records, dir_video_counts, None)

            folder_ref = None
            if v.root_id != "loose" and dir_video_counts[v.path_key] == 1:
                ref_key = (v.root_id, movie_rel_dir)
                folder_ref = {
                    "root_id": v.root_id,
                    "root_name": v.root_name,
                    "rel_dir": movie_rel_dir,
                    "folder_name": movie_rel_dir or v.root_name,
                    "prefs_file": prefs_index.get(ref_key),
                }

            movie_key = make_stable_id("movie", f"{v.root_id}/{v.rel_path}")
            movies.append(
                {
                    "id": movie_key,
                    "file_id": v.id,
                    "root_id": v.root_id,
                    "rel_path": v.rel_path,
                    "name": v.name,
                    "title": movie_title,
                    "year": movie_year,
                    "size": v.size,
                    "last_modified": v.last_modified,
                    "ext": v.ext,
                    "disk_path": v.disk_path,
                    "quality_badges": _extract_quality_badges(v.stem),
                    "subtitles": subtitles,
                    "folder_ref": folder_ref,
                }
            )

    # Assemble sorted TV shows -> seasons -> episodes
    shows: list[dict[str, Any]] = []
    for show_key in sorted(tv_episodes_bucket.keys(), key=lambda k: tv_display_titles[k].lower()):
        episodes = tv_episodes_bucket[show_key]
        episodes.sort(key=lambda e: (e["season"], e["episode"], e["name"].lower()))

        seasons_map: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for ep in episodes:
            seasons_map[ep["season"]].append(ep)

        seasons: list[dict[str, Any]] = []
        for s_num in sorted(seasons_map.keys()):
            seasons.append(
                {
                    "season": s_num,
                    "label": "Specials" if s_num == 0 else f"Season {s_num}",
                    "episode_count": len(seasons_map[s_num]),
                    "episodes": seasons_map[s_num],
                }
            )

        folder_refs = list(tv_folder_refs.get(show_key, {}).values())
        shows.append(
            {
                "id": make_stable_id("show", show_key),
                "key": show_key,
                "title": tv_display_titles[show_key],
                "season_count": len(seasons),
                "episode_count": len(episodes),
                "folder_refs": folder_refs,
                "seasons": seasons,
            }
        )

    movies.sort(key=lambda m: (m["title"].lower(), m.get("year") or 0))

    return {
        "tv_shows": shows,
        "movies": movies,
        "stats": {
            "show_count": len(shows),
            "episode_count": sum(s["episode_count"] for s in shows),
            "movie_count": len(movies),
            "subtitle_count": len(sub_records),
        },
    }
