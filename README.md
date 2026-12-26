# VPlayer — Simple Local Browser Video Player

A beginner-friendly Python project that runs a local video player in your browser. Drag and drop your downloaded TV show folders and movies onto the page — VPlayer sorts TV shows into seasons and episodes, puts discrete movies in their own section, remembers your files across restarts, and lets you save subtitle preferences directly inside each TV show's folder.

---

## Project Structure

```text
Vplayer/
├── app.py            # Python web server, video streaming, and saved state
├── organizer.py      # Sorts TV shows vs movies and converts .srt/.ass subtitles to .vtt
├── static/
│   ├── index.html    # Web page layout
│   ├── style.css     # Styling (including subtitle look)
│   └── app.js        # Drag & drop, browser storage, player controls, folder prefs
├── tests/
│   └── test_vplayer.py
└── README.md
```

No third-party `pip install` packages are needed — it uses only Python's built-in standard library!

---

## How to Set It Up and Run

1. **Make sure Python 3.10+ is installed** (tested on Python 3.13).
2. **Open a terminal inside the `Vplayer` folder** and run:
   ```bash
   python app.py
   ```
   *(On Windows, if `python` points to the Microsoft Store stub, run your Python executable directly, for example:*
   ```powershell
   & "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" app.py
   ```
   *)*
3. **Your browser opens automatically** to `http://127.0.0.1:8765/`.
4. **Add your videos**:
   - **Drag and drop** TV show folders and/or movie files anywhere onto the page (best in Chrome or Edge so your browser can save `vplayer_prefs.json` directly into dropped folders), **or**
   - Click **Link Local Path** to pick a folder via Python (works in every browser and plays directly off disk across restarts).
5. **Save subtitle preferences inside a TV show folder**:
   - Play any episode, pick your preferred language / sync offset / size / color / background, and click **Save Preferences to Show Folder**.
   - VPlayer saves a small `vplayer_prefs.json` file inside that show's folder and loads it automatically next time.

---

## Stopping & Restarting Without Losing Files

- Linked folders, your dropped session list, and cached settings are saved in `vplayer_data.json` (plus browser IndexedDB for dragged folders).
- When you stop `app.py` (`Ctrl+C`) and start it again later, your previous TV shows and movies still appear.
- If Chrome/Edge asks for permission again after restarting, click **Unlock Playback Access** (or just click **Play** on any episode or movie).

---

## Optional Command-Line Flags

```bash
# Pre-link a folder when starting
python app.py --library "D:\Downloads\TV Shows"

# Use a custom port without opening a browser tab automatically
python app.py --port 9000 --no-browser
```

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```
