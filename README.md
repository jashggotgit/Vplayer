# VPlayer — Simple Desktop Video Player

A beginner-friendly Python desktop app built with **PySide6** (Qt) and packaged into a standalone Windows **`dist\VPlayer.exe`**. No browser needed!

Drag and drop your downloaded TV show folders and movies onto the window — VPlayer sorts TV shows into Seasons and Episodes, puts discrete movies in their own tab, remembers your library across restarts, and saves subtitle preferences directly inside each TV show's folder.

---

## Project Files

```text
Vplayer/
├── app.py            # Desktop window, video player, drag & drop, subtitle overlay
├── organizer.py      # Scans folders, sorts TV shows vs movies, parses subtitles
├── requirements.txt  # PySide6 & PyInstaller
├── tests/
│   └── test_vplayer.py
└── dist/
    └── VPlayer.exe   # Standalone Windows app (double-click to run)
```

---

## How to Run

### Option 1: Double-click the `.exe`
Run **`dist\VPlayer.exe`**.

### Option 2: Run from Python
```bash
pip install -r requirements.txt
python app.py
```
*(On Windows, if `python` points to the Microsoft Store stub, run your Python path directly, e.g. `& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" app.py`.)*

---

## How to Rebuild `VPlayer.exe`

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" -m PyInstaller --noconfirm --onefile --windowed --name VPlayer --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtPdf --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQml app.py
```

---

## Keyboard Shortcuts

| Key | Action |
| --- | --- |
| `Space` | Play / Pause |
| `←` / `→` | Seek `-5s` / `+5s` |
| `F` / Double-click | Toggle Fullscreen |
| `Esc` | Exit Fullscreen |

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```
