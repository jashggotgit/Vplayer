# VPlayer — Local Browser Theater

A lightweight, zero-dependency Python video player that runs right in your browser. Drag and drop your downloaded TV show folders and movies onto the page — VPlayer automatically sorts TV shows by season and episode, keeps discrete movies in their own dedicated section, matches external subtitles, and saves your subtitle preferences directly inside each TV show's folder.

---

## Features

- **Drag & Drop Sorting**: Drop one or many TV show folders, movie folders, or loose video files anywhere on the browser window.
  - **TV Shows Section**: Groups episodes by show title, sorts seasons numerically (`Specials`, `Season 1`, `Season 2`, ...), and orders episodes cleanly (`S01E01`, `1x02`, `Episode 03`, anime `Show - 01`, multi-episode `S01E01-E02`, etc.).
  - **Movies Section**: Keeps discrete standalone movies in their own dedicated view with release year, quality badges (`4K`, `1080p`, `WEB-DL`, `BluRay`), and subtitle counts.
  - **Manual Reclassification**: Move any ambiguous item between **TV Shows** and **Movies** (or drop directly onto the **Force TV Shows** / **Force Movies** zones).
- **Per-TV-Show Subtitle Preferences (`vplayer_prefs.json`)**:
  - Save your preferred subtitle language/track (e.g., English, Forced, SDH), default on/off state, sync offset (`-0.1s` / `+0.1s`), font size, font family, color, background pill/box, edge style, vertical position, and watched/resume progress right inside that TV show's folder (`<Show Folder>/vplayer_prefs.json`).
  - Automatically applies your saved subtitle track and styling across every episode in that show, and restores them the next time you drop or open that folder.
- **Built-in Subtitle Engine (Python)**:
  - Parses and normalizes `.srt`, `.vtt`, `.ass`, `.ssa`, and text `.sub` (MicroDVD) subtitles with automatic encoding detection (`UTF-8`, `UTF-8-BOM`, `UTF-16`, `CP1252`, `Latin-1`).
  - Automatically discovers subtitle files next to videos **and** inside `Subs/` or `Subtitles/` subfolders.
- **Zero Third-Party Dependencies**: Built entirely with Python's standard library (`http.server`, `json`, `pathlib`, `re`, `tkinter` optional for native folder picker).

---

## Requirements

- **Python 3.10+** (tested on Python 3.13)
- A modern desktop browser:
  - **Chrome / Edge / Brave / Opera (Recommended)**: Supports direct read/write folder handles on drag-and-drop (`FileSystemDirectoryHandle`), so VPlayer can save `vplayer_prefs.json` directly into your dropped TV show folders without copying files.
  - **Firefox / Safari**: Supports drag-and-drop playback cleanly; to write `vplayer_prefs.json` directly into a TV show folder on disk, use **Link Local Path (Python)** (or the **Link Show Folder via Python** button inside the Subtitle Preferences panel).

---

## Quick Setup & Run

1. **Clone or open the project folder**:
   ```bash
   cd Vplayer
   ```

2. **Start the Python server**:
   ```bash
   python app.py
   ```
   *(On Windows, if `python` points to the Microsoft Store stub instead of your installed Python, run your Python executable directly, or `py app.py` if configured.)*

3. **Open in browser**:
   - VPlayer automatically opens `http://127.0.0.1:8765/` (if port `8765` is busy, it picks the next free port nearby and prints the URL in your terminal).

4. **Start watching**:
   - Drag and drop your TV show folders and/or movies onto the browser window!
   - Open any episode, click **Subtitle Preferences** (or **Subtitles ⚙**), customize language/size/color/sync, and click **Save Preferences to Show Folder**.
   - When prompted by Chrome/Edge to allow editing files in that folder, click **Save changes / Allow** once so `vplayer_prefs.json` can be saved inside that folder.

---

## CLI Options

You can customize how `app.py` starts:

```bash
# Pre-link a local media folder on startup (Python streams files & writes prefs directly on disk)
python app.py --library "D:\Downloads\TV Shows" --library "D:\Movies"

# Choose a specific port and skip auto-opening a browser tab
python app.py --port 9000 --no-browser

# Store VPlayer's fallback cache in a custom directory (default: ~/.vplayer)
python app.py --data-dir "./.vplayer_cache"
```

---

## Player Keyboard Shortcuts

| Key | Action |
| --- | --- |
| `Space` / `K` | Play / Pause |
| `←` / `→` | Seek `-5s` / `+5s` |
| `J` / `L` | Seek `-10s` / `+10s` |
| `C` | Toggle Subtitles On / Off |
| `[` / `]` | Nudge Subtitle Sync `-0.1s` (earlier) / `+0.1s` (later) |
| `N` / `P` | Next Episode / Previous Episode |
| `M` | Mute / Unmute |
| `F` | Toggle Fullscreen |

---

## Project Structure

```text
Vplayer/
├── app.py                  # CLI entry point & local server launcher
├── README.md               # Setup & usage guide
├── vplayer/
│   ├── __init__.py
│   ├── organizer.py        # TV show vs movie sorting, episode parser, subtitle matching
│   ├── subtitles.py        # .srt / .vtt / .ass / .ssa / .sub parser & sanitizer
│   ├── storage.py          # Linked disk folders & vplayer_prefs.json persistence
│   ├── folder_picker.py    # Subprocess native OS directory picker (tkinter)
│   └── server.py           # Threaded HTTP server + Range video streaming + API
├── static/
│   ├── index.html          # Browser theater UI
│   ├── styles.css          # Dark cinema theme & subtitle overlay styling
│   └── app.js              # Drag/drop handlers, IndexedDB persistence, custom video player
└── tests/
    ├── test_organizer.py
    ├── test_subtitles.py
    └── test_server.py
```

---

## Running Tests

Run the unit and integration test suite using Python's built-in test runner:

```bash
python -m unittest discover -s tests -v
```

---

## Notes on Browser Video Codecs

HTML5 `<video>` relies on your browser's built-in decoders:
- `.mp4`, `.m4v`, `.webm` (H.264 / VP9 / AV1 + AAC / Opus) play natively across browsers.
- `.mkv` works natively in Chromium browsers (Chrome/Edge) when the video/audio tracks use supported codecs (such as H.264 + AAC). If a downloaded `.mkv` or `.avi` uses an unsupported audio/video codec (like AC-3/DTS or DivX), the player will display a format notice instead of silently failing.
