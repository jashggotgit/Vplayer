"""Subtitle parsing and normalization utilities (.srt, .vtt, .ass, .ssa, .sub)."""

from __future__ import annotations

import html
import re
from dataclasses import asdict, dataclass
from typing import Iterable


SUPPORTED_SUBTITLE_EXTENSIONS = {".srt", ".vtt", ".ass", ".ssa", ".sub"}

_SRT_TIME_RE = re.compile(
    r"(?:(\d{1,3}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})"
)
_ASS_TIME_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})\.(\d{1,3})")
_MICRODVD_RE = re.compile(r"^\{(\d+)\}\{(\d+)\}(.*)$")
_ASS_TAG_BLOCK_RE = re.compile(r"\{([^}]*)\}")
_VTT_TIME_LINE_RE = re.compile(
    r"^\s*((?:\d{1,3}:)?\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d{1,3}:)?\d{2}:\d{2}[.,]\d{1,3})(.*)$"
)
_SRT_TIME_LINE_RE = re.compile(
    r"^\s*((?:\d{1,3}:)?\d{1,2}:\d{2}[,.]\d{1,3})\s*-->\s*((?:\d{1,3}:)?\d{1,2}:\d{2}[,.]\d{1,3})(.*)$"
)


@dataclass(slots=True)
class SubtitleCue:
    """Normalized subtitle cue with seconds timestamps and sanitized safe markup."""

    start: float
    end: float
    text: str
    align: str = "bottom"  # "bottom" or "top"

    def to_dict(self) -> dict:
        return asdict(self)


def decode_subtitle_bytes(raw: bytes) -> str:
    """Decode raw subtitle bytes using BOM and common encodings."""
    if not raw:
        return ""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass

    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_timestamp(value: str) -> float | None:
    """Parse HH:MM:SS.mmm, MM:SS.mmm, or HH:MM:SS,mmm into seconds."""
    m = _SRT_TIME_RE.search(value.strip())
    if not m:
        return None
    hours_str, mins_str, secs_str, ms_str = m.groups()
    hours = int(hours_str) if hours_str is not None else 0
    mins = int(mins_str)
    secs = int(secs_str)
    ms_padded = ms_str.ljust(3, "0")[:3]
    ms = int(ms_padded)
    return round(hours * 3600 + mins * 60 + secs + ms / 1000.0, 3)


def _parse_ass_timestamp(value: str) -> float | None:
    """Parse H:MM:SS.cc (ASS centiseconds) into seconds."""
    m = _ASS_TIME_RE.search(value.strip())
    if not m:
        return None
    hours, mins, secs, frac = m.groups()
    if len(frac) == 2:
        ms = int(frac) * 10
    elif len(frac) == 1:
        ms = int(frac) * 100
    else:
        ms = int(frac[:3])
    return round(int(hours) * 3600 + int(mins) * 60 + int(secs) + ms / 1000.0, 3)


def _sanitize_inline_markup(text: str) -> str:
    """Escape HTML while preserving safe basic formatting tags (i, b, u)."""
    if not text:
        return ""
    placeholders: list[tuple[str, str]] = []
    counter = 0

    def _stash_tag(match: re.Match[str]) -> str:
        nonlocal counter
        slash, tag = match.group(1), match.group(2).lower()
        token = f"\x00TAG{counter}\x00"
        counter += 1
        placeholders.append((token, f"<{slash}{tag}>"))
        return token

    # Convert simple BBCode/SRT brace tags like {i}...{/i} into HTML tokens first.
    normalized = re.sub(
        r"\{\s*(/?)\s*([ibu])\s*\}",
        lambda m: f"<{m.group(1)}{m.group(2).lower()}>",
        text,
        flags=re.IGNORECASE,
    )
    # Strip WebVTT voice/class tags like <v Speaker> or <c.color>
    normalized = re.sub(r"</?(?:v|c|lang|ruby|rt)(?:[.\s][^>]*)?>", "", normalized, flags=re.IGNORECASE)
    # Strip <font ...> and </font> while keeping inner text
    normalized = re.sub(r"</?font\b[^>]*>", "", normalized, flags=re.IGNORECASE)

    stashed = re.sub(
        r"<\s*(/?)\s*([ibu])\s*(?:\s+[^>]*)?>",
        _stash_tag,
        normalized,
        flags=re.IGNORECASE,
    )
    escaped = html.escape(stashed, quote=False)
    for token, safe_tag in placeholders:
        escaped = escaped.replace(token, safe_tag)
    return escaped


def _clean_srt_lines(lines: list[str]) -> tuple[str, str]:
    """Normalize SRT/VTT cue text and detect optional top alignment."""
    raw = "\n".join(lines).strip()
    align = "bottom"
    if re.search(r"\{\\an[789]\}", raw):
        align = "top"
    raw = re.sub(r"\{\\[^}]*\}", "", raw)
    cleaned = _sanitize_inline_markup(raw).strip()
    return cleaned, align


def parse_srt(text: str) -> list[SubtitleCue]:
    """Parse SubRip (.srt) text into sorted SubtitleCue objects."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = re.split(r"\n\s*\n+", normalized.strip())
    cues: list[SubtitleCue] = []

    for block in blocks:
        lines = [line for line in block.split("\n") if line.strip() != ""]
        if not lines:
            continue

        time_idx = -1
        time_match = None
        for idx, line in enumerate(lines[:3]):
            m = _SRT_TIME_LINE_RE.match(line)
            if m:
                time_idx = idx
                time_match = m
                break
        if time_match is None:
            continue

        start = _parse_timestamp(time_match.group(1))
        end = _parse_timestamp(time_match.group(2))
        if start is None or end is None or end <= start:
            continue

        payload_lines = lines[time_idx + 1 :]
        if not payload_lines:
            continue

        cue_text, align = _clean_srt_lines(payload_lines)
        if not cue_text:
            continue
        if "line:0" in time_match.group(3).lower() or "an8" in time_match.group(3).lower():
            align = "top"
        cues.append(SubtitleCue(start=start, end=end, text=cue_text, align=align))

    cues.sort(key=lambda c: (c.start, c.end))
    return cues


def parse_vtt(text: str) -> list[SubtitleCue]:
    """Parse WebVTT (.vtt) text into sorted SubtitleCue objects."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = re.split(r"\n\s*\n+", normalized.strip())
    cues: list[SubtitleCue] = []

    for block in blocks:
        lines = block.split("\n")
        if not lines:
            continue
        header = lines[0].strip().upper()
        if header.startswith("WEBVTT") or header.startswith("NOTE") or header.startswith("STYLE") or header.startswith("REGION"):
            continue

        time_idx = -1
        time_match = None
        for idx, line in enumerate(lines[:2]):
            m = _VTT_TIME_LINE_RE.match(line)
            if m:
                time_idx = idx
                time_match = m
                break
        if time_match is None:
            continue

        start = _parse_timestamp(time_match.group(1))
        end = _parse_timestamp(time_match.group(2))
        if start is None or end is None or end <= start:
            continue

        payload_lines = lines[time_idx + 1 :]
        cue_text, align = _clean_srt_lines(payload_lines)
        if not cue_text:
            continue
        settings = time_match.group(3).lower()
        if re.search(r"\bline:\s*(?:0|1?\d)%", settings) or re.search(r"\bline:\s*[012]\b", settings):
            align = "top"
        cues.append(SubtitleCue(start=start, end=end, text=cue_text, align=align))

    cues.sort(key=lambda c: (c.start, c.end))
    return cues


def _clean_ass_dialogue(raw_text: str) -> tuple[str, str]:
    """Convert ASS/SSA dialogue overrides to clean formatted cue text + alignment."""
    align = "bottom"
    # Skip ASS vector drawing commands (\p1 ... \p0)
    if re.search(r"\{\\[^}]*\\p[1-9]\d*", raw_text):
        return "", align

    italic_open = False
    bold_open = False
    parts: list[str] = []
    pos = 0

    for match in _ASS_TAG_BLOCK_RE.finditer(raw_text):
        if match.start() > pos:
            parts.append(raw_text[pos : match.start()])
        pos = match.end()

        tags = match.group(1)
        if re.search(r"\\an[789]\b", tags):
            align = "top"
        elif re.search(r"\\a(?:5|6|7)\b", tags):
            align = "top"

        if re.search(r"\\i1\b", tags) and not italic_open:
            parts.append("<i>")
            italic_open = True
        elif re.search(r"\\i0\b", tags) and italic_open:
            parts.append("</i>")
            italic_open = False

        if re.search(r"\\b1\b", tags) and not bold_open:
            parts.append("<b>")
            bold_open = True
        elif re.search(r"\\b0\b", tags) and bold_open:
            parts.append("</b>")
            bold_open = False

        if r"\r" in tags:
            if italic_open:
                parts.append("</i>")
                italic_open = False
            if bold_open:
                parts.append("</b>")
                bold_open = False

    if pos < len(raw_text):
        parts.append(raw_text[pos:])

    if italic_open:
        parts.append("</i>")
    if bold_open:
        parts.append("</b>")

    joined = "".join(parts)
    joined = joined.replace(r"\N", "\n").replace(r"\n", "\n").replace(r"\h", " ")
    # Remove empty style tag pairs like <i></i>
    joined = re.sub(r"<([ib])>\s*</\1>", "", joined)
    cleaned = _sanitize_inline_markup(joined).strip()
    return cleaned, align


def parse_ass(text: str) -> list[SubtitleCue]:
    """Parse SubStation Alpha (.ass / .ssa) files into sorted SubtitleCue objects."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    in_events = False
    columns = ["Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR", "MarginV", "Effect", "Text"]
    cues: list[SubtitleCue] = []

    for raw_line in normalized.split("\n"):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            in_events = stripped.lower() == "[events]"
            continue
        if not in_events:
            continue

        if stripped.lower().startswith("format:"):
            fmt_body = stripped.split(":", 1)[1]
            columns = [c.strip() for c in fmt_body.split(",") if c.strip()]
            continue

        if not stripped.lower().startswith("dialogue:"):
            continue

        body = raw_line.split(":", 1)[1].lstrip()
        fields = [f.strip() for f in body.split(",", maxsplit=len(columns) - 1)]
        if len(fields) < len(columns):
            continue

        row = dict(zip([c.lower() for c in columns], fields))
        start = _parse_ass_timestamp(row.get("start", ""))
        end = _parse_ass_timestamp(row.get("end", ""))
        if start is None or end is None or end <= start:
            continue

        cue_text, align = _clean_ass_dialogue(row.get("text", ""))
        if not cue_text:
            continue
        cues.append(SubtitleCue(start=start, end=end, text=cue_text, align=align))

    cues.sort(key=lambda c: (c.start, c.end))
    return cues


def parse_microdvd(text: str, fps: float = 23.976) -> list[SubtitleCue]:
    """Parse MicroDVD (.sub) frame-based text subtitles."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    cues: list[SubtitleCue] = []
    active_fps = fps if fps > 0 else 23.976

    for line in normalized.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        m = _MICRODVD_RE.match(stripped)
        if not m:
            continue
        start_f = int(m.group(1))
        end_f = int(m.group(2))
        payload = m.group(3).strip()

        # Check FPS header directive like {1}{1}25.000
        if start_f <= 1 and end_f <= 1:
            try:
                parsed_fps = float(payload.replace(",", "."))
                if 10.0 <= parsed_fps <= 120.0:
                    active_fps = parsed_fps
                    continue
            except ValueError:
                pass

        if end_f <= start_f:
            continue

        start = round(start_f / active_fps, 3)
        end = round(end_f / active_fps, 3)

        # Convert MicroDVD {Y:i} style prefix and pipe line breaks
        italic = bool(re.search(r"\{[Yy]:i\}", payload))
        payload = re.sub(r"\{[^}]*\}", "", payload).replace("|", "\n").strip()
        if not payload:
            continue
        if italic:
            payload = f"<i>{payload}</i>"
        cue_text = _sanitize_inline_markup(payload).strip()
        if cue_text:
            cues.append(SubtitleCue(start=start, end=end, text=cue_text))

    cues.sort(key=lambda c: (c.start, c.end))
    return cues


def _format_vtt_time(seconds: float) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(total_ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}.{ms:03d}"


def cues_to_vtt(cues: Iterable[SubtitleCue], delay_seconds: float = 0.0) -> str:
    """Serialize normalized SubtitleCue items to WebVTT text."""
    lines = ["WEBVTT", ""]
    for cue in cues:
        start = max(0.0, cue.start + delay_seconds)
        end = max(start + 0.05, cue.end + delay_seconds)
        settings = " line:8%" if cue.align == "top" else ""
        lines.append(f"{_format_vtt_time(start)} --> {_format_vtt_time(end)}{settings}")
        lines.append(cue.text)
        lines.append("")
    return "\n".join(lines)


def parse_subtitle_bytes(raw: bytes, filename: str, fps: float = 23.976) -> dict:
    """Parse subtitle file bytes based on extension and return normalized JSON dict."""
    ext = ""
    if "." in filename:
        ext = "." + filename.rsplit(".", 1)[-1].lower()

    if ext not in SUPPORTED_SUBTITLE_EXTENSIONS:
        raise ValueError(f"Unsupported subtitle format: {ext or 'unknown'}")

    text = decode_subtitle_bytes(raw)
    if ext == ".srt":
        cues = parse_srt(text)
    elif ext == ".vtt":
        cues = parse_vtt(text)
    elif ext in {".ass", ".ssa"}:
        cues = parse_ass(text)
    elif ext == ".sub":
        # Check if this is actually an idx+sub binary or MicroDVD text
        if "\x00" in text[:512]:
            raise ValueError("Binary VobSub (.idx/.sub) image subtitles are not supported as text cues.")
        cues = parse_microdvd(text, fps=fps)
    else:
        cues = []

    return {
        "format": ext.lstrip("."),
        "cue_count": len(cues),
        "cues": [c.to_dict() for c in cues],
    }
