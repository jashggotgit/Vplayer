"""Standalone helper to open a native OS directory picker cleanly on its own main thread."""

from __future__ import annotations

import json
import sys


def pick_directory(title: str = "Select TV Show or Movie Folder") -> str:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    root.update()
    chosen = filedialog.askdirectory(title=title, mustexist=True)
    root.destroy()
    return chosen or ""


def main() -> int:
    title = sys.argv[1] if len(sys.argv) > 1 else "Select TV Show or Movie Folder"
    try:
        path = pick_directory(title)
        print(json.dumps({"ok": True, "path": path}))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc), "path": ""}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
