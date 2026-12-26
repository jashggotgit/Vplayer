(() => {
  "use strict";

  const PREFS_FILENAME = "vplayer_prefs.json";
  const VIDEO_EXTS = new Set([".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".ogv", ".ts", ".m2ts"]);
  const SUB_EXTS = new Set([".srt", ".vtt", ".ass", ".ssa", ".sub"]);
  const SPEED_STEPS = [0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0];

  const FONT_FAMILIES = {
    sans: '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
    rounded: '"Nunito", "Quicksand", "Segoe UI", system-ui, sans-serif',
    serif: 'Georgia, "Times New Roman", serif',
    mono: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
  };

  const POSTER_GRADIENTS = [
    "linear-gradient(135deg, #2b2d5c 0%, #5b3b8c 100%)",
    "linear-gradient(135deg, #1b3a4b 0%, #065a60 100%)",
    "linear-gradient(135deg, #4a1942 0%, #893168 100%)",
    "linear-gradient(135deg, #1d3557 0%, #457b9d 100%)",
    "linear-gradient(135deg, #3a2618 0%, #7f4f24 100%)",
    "linear-gradient(135deg, #22333b 0%, #5e503f 100%)",
    "linear-gradient(135deg, #2d1e2f 0%, #6c2d2c 100%)",
  ];

  // ---------- Global State ----------
  const state = {
    section: "tv", // "tv" | "movies"
    view: "grid", // "grid" | "show-detail" | "player"
    searchQuery: "",
    selectedShowKey: null,
    selectedSeasonNum: null,

    // Browser-dropped / picked roots
    browserRoots: [], // [{ rootId, rootName, dirHandle, entries, needsPermission }]
    fileAccessMap: new Map(), // fileId -> { fileHandle, fileObj, rootId }
    dirHandleCache: new Map(), // `${rootId}::${relDir}` -> FileSystemDirectoryHandle
    browserOverrides: new Map(), // `${rootId}/${relPath}` -> "tv" | "movie"

    // Organized libraries
    browserLibrary: { tv_shows: [], movies: [] },
    diskLibrary: { tv_shows: [], movies: [], linked_roots: [], disk_prefs: {}, cached_prefs: {} },
    mergedLibrary: { tv_shows: [], movies: [] },

    // Preferences keyed by show.key (or movie.prefsKey)
    prefsByKey: new Map(),
    explicitDiskDirs: new Map(), // key -> disk path bound via Python picker
    cueCache: new Map(), // subId -> { cues, format }

    // Active Player State
    currentMedia: null, // { type: "episode"|"movie", showKey, prefsKey, item, show, prevEp, nextEp }
    activeTrackId: "", // "" = off, or subtitle id / "custom"
    activeCues: [],
    currentObjectUrl: null,
    speedIndex: 2,
    controlsHideTimer: null,
    rafId: null,
    lastCueRenderSig: "",
    lastProgressSaveTs: 0,
    upNextTimer: null,
    upNextSeconds: 5,
    dragDepth: 0,
    rootCounter: 0,
    customSubTrack: null, // { id, label, cues }
  };

  // ---------- DOM References ----------
  const el = {
    navTv: document.getElementById("nav-tv"),
    navMovies: document.getElementById("nav-movies"),
    badgeTv: document.getElementById("badge-tv"),
    badgeMovies: document.getElementById("badge-movies"),
    btnBackToGrid: document.getElementById("btn-back-to-grid"),
    pageTitle: document.getElementById("page-title"),
    pageMeta: document.getElementById("page-meta"),
    searchInput: document.getElementById("search-input"),

    emptyState: document.getElementById("empty-state"),
    viewTvGrid: document.getElementById("view-tv-grid"),
    tvGrid: document.getElementById("tv-grid"),
    viewTvDetail: document.getElementById("view-tv-detail"),
    showHeaderCard: document.getElementById("show-header-card"),
    seasonTabs: document.getElementById("season-tabs"),
    episodeList: document.getElementById("episode-list"),
    viewMoviesGrid: document.getElementById("view-movies-grid"),
    moviesGrid: document.getElementById("movies-grid"),
    viewPlayer: document.getElementById("view-player"),
    playerLayout: document.getElementById("player-layout"),

    btnPickBrowserFolder: document.getElementById("btn-pick-browser-folder"),
    btnOpenLinkModal: document.getElementById("btn-open-link-modal"),
    btnPickFiles: document.getElementById("btn-pick-files"),
    heroPickFolder: document.getElementById("hero-pick-folder"),
    heroLinkPath: document.getElementById("hero-link-path"),
    inputFolder: document.getElementById("input-folder"),
    inputFiles: document.getElementById("input-files"),
    inputExtSub: document.getElementById("input-ext-sub"),
    linkedFoldersList: document.getElementById("linked-folders-list"),
    btnReconnectAll: document.getElementById("btn-reconnect-all"),
    btnClearDropped: document.getElementById("btn-clear-dropped"),

    videoContainer: document.getElementById("video-container"),
    video: document.getElementById("video-element"),
    subtitleLayerTop: document.getElementById("subtitle-layer-top"),
    subtitleLayerBottom: document.getElementById("subtitle-layer-bottom"),
    videoErrorOverlay: document.getElementById("video-error-overlay"),
    videoErrorMsg: document.getElementById("video-error-msg"),
    btnErrorBack: document.getElementById("btn-error-back"),
    upNextOverlay: document.getElementById("up-next-overlay"),
    upNextCountdown: document.getElementById("up-next-countdown"),
    upNextTitle: document.getElementById("up-next-title"),
    btnUpNextPlay: document.getElementById("btn-up-next-play"),
    btnUpNextCancel: document.getElementById("btn-up-next-cancel"),
    centerFeedback: document.getElementById("center-feedback"),

    seekBar: document.getElementById("seek-bar"),
    seekTooltip: document.getElementById("seek-tooltip"),
    ctrlPlay: document.getElementById("ctrl-play"),
    ctrlPrev: document.getElementById("ctrl-prev"),
    ctrlNext: document.getElementById("ctrl-next"),
    ctrlRew: document.getElementById("ctrl-rew"),
    ctrlFwd: document.getElementById("ctrl-fwd"),
    ctrlMute: document.getElementById("ctrl-mute"),
    ctrlVolume: document.getElementById("ctrl-volume"),
    timeReadout: document.getElementById("time-readout"),
    ctrlSpeed: document.getElementById("ctrl-speed"),
    ctrlSubsToggle: document.getElementById("ctrl-subs-toggle"),
    ctrlSubsDrawer: document.getElementById("ctrl-subs-drawer"),
    ctrlPip: document.getElementById("ctrl-pip"),
    ctrlFullscreen: document.getElementById("ctrl-fullscreen"),

    npKicker: document.getElementById("np-kicker"),
    npTitle: document.getElementById("np-title"),
    btnToggleSubPanel: document.getElementById("btn-toggle-sub-panel"),
    btnNpPrev: document.getElementById("btn-np-prev"),
    btnNpNext: document.getElementById("btn-np-next"),

    prefsPanel: document.getElementById("prefs-panel"),
    prefsPanelTitle: document.getElementById("prefs-panel-title"),
    prefsScopeBadge: document.getElementById("prefs-scope-badge"),
    btnClosePrefs: document.getElementById("btn-close-prefs"),
    subTrackSelect: document.getElementById("sub-track-select"),
    btnLoadExtSub: document.getElementById("btn-load-ext-sub"),
    prefSubEnabled: document.getElementById("pref-sub-enabled"),
    prefSubLang: document.getElementById("pref-sub-lang"),
    prefSubDelayVal: document.getElementById("pref-sub-delay-val"),
    prefFontSize: document.getElementById("pref-font-size"),
    prefFontSizeVal: document.getElementById("pref-font-size-val"),
    prefFontFamily: document.getElementById("pref-font-family"),
    prefColorSwatches: document.getElementById("pref-color-swatches"),
    prefBgStyle: document.getElementById("pref-bg-style"),
    prefEdgeStyle: document.getElementById("pref-edge-style"),
    prefBottomOffset: document.getElementById("pref-bottom-offset"),
    prefBottomOffsetVal: document.getElementById("pref-bottom-offset-val"),
    prefAutoSave: document.getElementById("pref-auto-save"),
    btnSavePrefsFolder: document.getElementById("btn-save-prefs-folder"),
    prefsFallbackActions: document.getElementById("prefs-fallback-actions"),
    btnBindShowFolder: document.getElementById("btn-bind-show-folder"),
    btnDownloadPrefs: document.getElementById("btn-download-prefs"),
    prefsSaveStatus: document.getElementById("prefs-save-status"),

    dragOverlay: document.getElementById("drag-overlay"),
    linkModal: document.getElementById("link-modal"),
    btnCloseLinkModal: document.getElementById("btn-close-link-modal"),
    btnCancelLinkModal: document.getElementById("btn-cancel-link-modal"),
    inputLinkPath: document.getElementById("input-link-path"),
    btnNativeBrowse: document.getElementById("btn-native-browse"),
    btnConfirmLinkPath: document.getElementById("btn-confirm-link-path"),
    linkModalError: document.getElementById("link-modal-error"),
    toastContainer: document.getElementById("toast-container"),
  };

  // ---------- Utility Helpers ----------
  function showToast(msg, type = "info") {
    const node = document.createElement("div");
    node.className = `toast ${type === "success" ? "toast-success" : type === "error" ? "toast-error" : ""}`;
    node.textContent = msg;
    el.toastContainer.appendChild(node);
    setTimeout(() => {
      node.remove();
    }, 3800);
  }

  function extOf(filename) {
    const idx = filename.lastIndexOf(".");
    return idx >= 0 ? filename.slice(idx).toLowerCase() : "";
  }

  function hashGradient(str) {
    let h = 0;
    for (let i = 0; i < str.length; i += 1) {
      h = (h * 31 + str.charCodeAt(i)) | 0;
    }
    return POSTER_GRADIENTS[Math.abs(h) % POSTER_GRADIENTS.length];
  }

  function getInitials(title) {
    const words = (title || "VP").trim().split(/\s+/).filter(Boolean);
    if (words.length >= 2) {
      return (words[0][0] + words[1][0]).toUpperCase();
    }
    return (words[0] || "VP").slice(0, 2).toUpperCase();
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "";
    const units = ["B", "KB", "MB", "GB"];
    let val = bytes;
    let u = 0;
    while (val >= 1024 && u < units.length - 1) {
      val /= 1024;
      u += 1;
    }
    return `${val.toFixed(u >= 2 ? 1 : 0)} ${units[u]}`;
  }

  function formatTime(secs) {
    if (!Number.isFinite(secs) || secs < 0) return "00:00";
    const total = Math.floor(secs);
    const hrs = Math.floor(total / 3600);
    const mins = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (hrs > 0) {
      return `${hrs}:${String(mins).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    }
    return `${String(mins).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    const chunkSize = 0x8000;
    const chunks = [];
    for (let i = 0; i < bytes.length; i += chunkSize) {
      chunks.push(String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize)));
    }
    return btoa(chunks.join(""));
  }

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  // ---------- Preferences Schema & Storage ----------
  function createDefaultPrefs(title = "") {
    return {
      schema_version: 1,
      show_title: title,
      subtitles: {
        enabled: true,
        preferred_language: "auto",
        preferred_label_pattern: "",
        delay_seconds: 0.0,
        style: {
          font_size_px: 26,
          font_family: "sans",
          color: "#ffffff",
          background: "pill",
          edge_style: "shadow",
          bottom_offset_pct: 8,
        },
      },
      playback: {
        last_episode_key: null,
        episodes: {},
      },
    };
  }

  function normalizePrefs(raw, fallbackTitle = "") {
    const base = createDefaultPrefs(fallbackTitle);
    if (!raw || typeof raw !== "object") return base;
    base.show_title = raw.show_title || fallbackTitle;
    if (raw.updated_at) base.updated_at = raw.updated_at;
    if (raw.subtitles && typeof raw.subtitles === "object") {
      base.subtitles.enabled = raw.subtitles.enabled !== false;
      base.subtitles.preferred_language = raw.subtitles.preferred_language || "auto";
      base.subtitles.preferred_label_pattern = raw.subtitles.preferred_label_pattern || "";
      base.subtitles.delay_seconds = Number(raw.subtitles.delay_seconds) || 0;
      if (raw.subtitles.style && typeof raw.subtitles.style === "object") {
        Object.assign(base.subtitles.style, raw.subtitles.style);
      }
    }
    if (raw.playback && typeof raw.playback === "object") {
      base.playback.last_episode_key = raw.playback.last_episode_key || null;
      if (raw.playback.episodes && typeof raw.playback.episodes === "object") {
        base.playback.episodes = { ...raw.playback.episodes };
      }
    }
    return base;
  }

  function getPrefsForKey(key, fallbackTitle = "") {
    if (!state.prefsByKey.has(key)) {
      // Check localStorage backup first
      let loaded = null;
      try {
        const ls = localStorage.getItem(`vplayer_prefs::${key}`);
        if (ls) loaded = JSON.parse(ls);
      } catch (_) {}
      state.prefsByKey.set(key, normalizePrefs(loaded, fallbackTitle));
    }
    return state.prefsByKey.get(key);
  }

  function storeLocalBackupPrefs(key, prefs) {
    try {
      localStorage.setItem(`vplayer_prefs::${key}`, JSON.stringify(prefs));
    } catch (_) {}
  }

  // ---------- IndexedDB Persistence for Dropped Folder Handles ----------
  const IDB_NAME = "vplayer_handles_db";
  const IDB_STORE = "roots";

  function openIdb() {
    return new Promise((resolve, reject) => {
      if (!window.indexedDB) {
        reject(new Error("IndexedDB unavailable"));
        return;
      }
      const req = indexedDB.open(IDB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(IDB_STORE)) {
          db.createObjectStore(IDB_STORE, { keyPath: "rootId" });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async function saveHandleToIdb(rootId, rootName, dirHandle) {
    try {
      const db = await openIdb();
      await new Promise((resolve, reject) => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).put({ rootId, rootName, dirHandle, savedAt: Date.now() });
        tx.oncomplete = resolve;
        tx.onerror = () => reject(tx.error);
      });
    } catch (_) {}
  }

  async function loadHandlesFromIdb() {
    try {
      const db = await openIdb();
      return await new Promise((resolve) => {
        const tx = db.transaction(IDB_STORE, "readonly");
        const req = tx.objectStore(IDB_STORE).getAll();
        req.onsuccess = () => resolve(req.result || []);
        req.onerror = () => resolve([]);
      });
    } catch (_) {
      return [];
    }
  }

  async function clearHandlesIdb() {
    try {
      const db = await openIdb();
      await new Promise((resolve) => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).clear();
        tx.oncomplete = resolve;
        tx.onerror = resolve;
      });
    } catch (_) {}
  }

  // ---------- Directory Walking (FileSystemHandle + webkitEntry + FileList) ----------
  async function walkDirectoryHandle(dirHandle, rootId, rootName, relPrefix = "", forceType = "auto", outEntries = []) {
    state.dirHandleCache.set(`${rootId}::${relPrefix}`, dirHandle);
    for await (const [name, handle] of dirHandle.entries()) {
      if (name.startsWith(".") && name.toLowerCase() !== PREFS_FILENAME) continue;
      const relPath = relPrefix ? `${relPrefix}/${name}` : name;
      if (handle.kind === "directory") {
        const low = name.toLowerCase();
        if (low === "node_modules" || low === "__pycache__" || low === "$recycle.bin") continue;
        await walkDirectoryHandle(handle, rootId, rootName, relPath, forceType, outEntries);
      } else if (handle.kind === "file") {
        const ext = extOf(name);
        const isPrefs = name.toLowerCase() === PREFS_FILENAME;
        if (!isPrefs && !VIDEO_EXTS.has(ext) && !SUB_EXTS.has(ext)) continue;
        const file = await handle.getFile();
        const fileId = `bh_${rootId}_${relPath}`;
        state.fileAccessMap.set(fileId, { fileHandle: handle, fileObj: null, rootId });
        outEntries.push({
          id: fileId,
          root_id: rootId,
          root_name: rootName,
          rel_path: relPath,
          name,
          size: file.size,
          last_modified: file.lastModified,
          force_type: forceType,
        });
      }
    }
    return outEntries;
  }

  function readAllDirectoryEntries(reader) {
    return new Promise((resolve, reject) => {
      const all = [];
      function step() {
        reader.readEntries(
          (batch) => {
            if (!batch.length) {
              resolve(all);
            } else {
              all.push(...batch);
              step();
            }
          },
          reject
        );
      }
      step();
    });
  }

  function fileFromEntry(fileEntry) {
    return new Promise((resolve, reject) => fileEntry.file(resolve, reject));
  }

  async function walkWebkitEntry(entry, rootId, rootName, relPrefix = "", forceType = "auto", outEntries = []) {
    if (entry.isDirectory) {
      const reader = entry.createReader();
      const children = await readAllDirectoryEntries(reader);
      for (const child of children) {
        if (child.name.startsWith(".") && child.name.toLowerCase() !== PREFS_FILENAME) continue;
        const nextRel = relPrefix ? `${relPrefix}/${child.name}` : child.name;
        await walkWebkitEntry(child, rootId, rootName, nextRel, forceType, outEntries);
      }
    } else if (entry.isFile) {
      const ext = extOf(entry.name);
      const isPrefs = entry.name.toLowerCase() === PREFS_FILENAME;
      if (!isPrefs && !VIDEO_EXTS.has(ext) && !SUB_EXTS.has(ext)) return outEntries;
      const file = await fileFromEntry(entry);
      const relPath = relPrefix || entry.name;
      const fileId = `be_${rootId}_${relPath}`;
      state.fileAccessMap.set(fileId, { fileHandle: null, fileObj: file, rootId });
      outEntries.push({
        id: fileId,
        root_id: rootId,
        root_name: rootName,
        rel_path: relPath,
        name: entry.name,
        size: file.size,
        last_modified: file.lastModified,
        force_type: forceType,
      });
    }
    return outEntries;
  }

  async function readBrowserFileObject(fileId) {
    const access = state.fileAccessMap.get(fileId);
    if (!access) return null;
    if (access.fileObj) return access.fileObj;
    if (access.fileHandle) {
      return await access.fileHandle.getFile();
    }
    return null;
  }

  async function resolveShowDirectoryHandle(rootId, relDir) {
    const cacheKey = `${rootId}::${relDir}`;
    if (state.dirHandleCache.has(cacheKey)) {
      return state.dirHandleCache.get(cacheKey);
    }
    const root = state.browserRoots.find((r) => r.rootId === rootId);
    if (!root || !root.dirHandle) return null;
    let cur = root.dirHandle;
    const parts = (relDir || "").split("/").filter(Boolean);
    for (const part of parts) {
      try {
        cur = await cur.getDirectoryHandle(part);
      } catch (_) {
        return null;
      }
    }
    state.dirHandleCache.set(cacheKey, cur);
    return cur;
  }

  // ---------- Handling Drops & File/Folder Pickers ----------
  async function ingestDropEvent(e, forceMode = "auto") {
    const dt = e.dataTransfer;
    if (!dt) return;

    // CRITICAL: Extract handles/entries synchronously before any await!
    const rawItems = [...(dt.items || [])];
    const hasFSA = rawItems.some((item) => typeof item.getAsFileSystemHandle === "function");
    const handlePromises = hasFSA
      ? rawItems.filter((i) => i.kind === "file").map((i) => i.getAsFileSystemHandle())
      : null;
    const webkitEntries = !handlePromises
      ? rawItems
          .filter((i) => i.kind === "file" && typeof i.webkitGetAsEntry === "function")
          .map((i) => i.webkitGetAsEntry())
          .filter(Boolean)
      : null;
    const fallbackFiles = !handlePromises && (!webkitEntries || !webkitEntries.length) ? [...(dt.files || [])] : null;

    let addedCount = 0;

    if (handlePromises && handlePromises.length) {
      const handles = (await Promise.all(handlePromises)).filter(Boolean);
      const looseEntries = [];
      for (const handle of handles) {
        if (handle.kind === "directory") {
          const rootId = `b_${Date.now()}_${state.rootCounter++}`;
          const entries = await walkDirectoryHandle(handle, rootId, handle.name, "", forceMode, []);
          if (entries.length) {
            state.browserRoots.push({
              rootId,
              rootName: handle.name,
              dirHandle: handle,
              entries,
              needsPermission: false,
            });
            await saveHandleToIdb(rootId, handle.name, handle);
            addedCount += entries.length;
          }
        } else if (handle.kind === "file") {
          const ext = extOf(handle.name);
          if (!VIDEO_EXTS.has(ext) && !SUB_EXTS.has(ext)) continue;
          const file = await handle.getFile();
          const fileId = `bh_loose_${Date.now()}_${state.rootCounter++}`;
          state.fileAccessMap.set(fileId, { fileHandle: handle, fileObj: null, rootId: "loose" });
          looseEntries.push({
            id: fileId,
            root_id: "loose",
            root_name: "",
            rel_path: handle.name,
            name: handle.name,
            size: file.size,
            last_modified: file.lastModified,
            force_type: forceMode,
          });
        }
      }
      if (looseEntries.length) {
        addLooseEntries(looseEntries);
        addedCount += looseEntries.length;
      }
    } else if (webkitEntries && webkitEntries.length) {
      const looseEntries = [];
      for (const entry of webkitEntries) {
        if (entry.isDirectory) {
          const rootId = `b_${Date.now()}_${state.rootCounter++}`;
          const entries = await walkWebkitEntry(entry, rootId, entry.name, "", forceMode, []);
          if (entries.length) {
            state.browserRoots.push({
              rootId,
              rootName: entry.name,
              dirHandle: null,
              entries,
              needsPermission: false,
            });
            addedCount += entries.length;
          }
        } else if (entry.isFile) {
          const ext = extOf(entry.name);
          if (!VIDEO_EXTS.has(ext) && !SUB_EXTS.has(ext)) continue;
          const file = await fileFromEntry(entry);
          const fileId = `be_loose_${Date.now()}_${state.rootCounter++}`;
          state.fileAccessMap.set(fileId, { fileHandle: null, fileObj: file, rootId: "loose" });
          looseEntries.push({
            id: fileId,
            root_id: "loose",
            root_name: "",
            rel_path: entry.name,
            name: entry.name,
            size: file.size,
            last_modified: file.lastModified,
            force_type: forceMode,
          });
        }
      }
      if (looseEntries.length) {
        addLooseEntries(looseEntries);
        addedCount += looseEntries.length;
      }
    } else if (fallbackFiles && fallbackFiles.length) {
      addedCount += ingestFlatFileList(fallbackFiles, forceMode);
    }

    if (addedCount === 0) {
      showToast("No supported video or subtitle files found in dropped items.", "error");
      return;
    }

    await rebuildAndRender({ autoSwitchSection: true });
    showToast(`Added ${addedCount} media/subtitle file(s).`, "success");
  }

  function addLooseEntries(entries) {
    let looseRoot = state.browserRoots.find((r) => r.rootId === "loose");
    if (!looseRoot) {
      looseRoot = { rootId: "loose", rootName: "Loose Files", dirHandle: null, entries: [], needsPermission: false };
      state.browserRoots.push(looseRoot);
    }
    looseRoot.entries.push(...entries);
  }

  function ingestFlatFileList(files, forceMode = "auto") {
    const byRootName = new Map();
    const loose = [];
    let count = 0;

    for (const file of files) {
      const ext = extOf(file.name);
      const isPrefs = file.name.toLowerCase() === PREFS_FILENAME;
      if (!isPrefs && !VIDEO_EXTS.has(ext) && !SUB_EXTS.has(ext)) continue;

      const rel = file.webkitRelativePath || "";
      if (rel && rel.includes("/")) {
        const parts = rel.split("/");
        const rootName = parts[0];
        const innerPath = parts.slice(1).join("/");
        if (!byRootName.has(rootName)) {
          byRootName.set(rootName, {
            rootId: `bf_${Date.now()}_${state.rootCounter++}`,
            rootName,
            entries: [],
          });
        }
        const bucket = byRootName.get(rootName);
        const fileId = `bf_${bucket.rootId}_${innerPath}`;
        state.fileAccessMap.set(fileId, { fileHandle: null, fileObj: file, rootId: bucket.rootId });
        bucket.entries.push({
          id: fileId,
          root_id: bucket.rootId,
          root_name: rootName,
          rel_path: innerPath,
          name: file.name,
          size: file.size,
          last_modified: file.lastModified,
          force_type: forceMode,
        });
        count += 1;
      } else {
        const fileId = `bf_loose_${Date.now()}_${state.rootCounter++}`;
        state.fileAccessMap.set(fileId, { fileHandle: null, fileObj: file, rootId: "loose" });
        loose.push({
          id: fileId,
          root_id: "loose",
          root_name: "",
          rel_path: file.name,
          name: file.name,
          size: file.size,
          last_modified: file.lastModified,
          force_type: forceMode,
        });
        count += 1;
      }
    }

    for (const bucket of byRootName.values()) {
      state.browserRoots.push({
        rootId: bucket.rootId,
        rootName: bucket.rootName,
        dirHandle: null,
        entries: bucket.entries,
        needsPermission: false,
      });
    }
    if (loose.length) {
      addLooseEntries(loose);
    }
    return count;
  }

  async function pickFolderViaBrowser() {
    if (typeof window.showDirectoryPicker === "function") {
      try {
        const dirHandle = await window.showDirectoryPicker({ mode: "readwrite" });
        const rootId = `b_${Date.now()}_${state.rootCounter++}`;
        const entries = await walkDirectoryHandle(dirHandle, rootId, dirHandle.name, "", "auto", []);
        if (!entries.length) {
          showToast("Selected folder has no supported video or subtitle files.", "error");
          return;
        }
        state.browserRoots.push({
          rootId,
          rootName: dirHandle.name,
          dirHandle,
          entries,
          needsPermission: false,
        });
        await saveHandleToIdb(rootId, dirHandle.name, dirHandle);
        await rebuildAndRender({ autoSwitchSection: true });
        showToast(`Loaded "${dirHandle.name}" (${entries.length} files).`, "success");
      } catch (err) {
        if (err && err.name === "AbortError") return;
        showToast(`Unable to open folder: ${err.message}`, "error");
      }
      return;
    }
    el.inputFolder.click();
  }

  // ---------- Organizing & Merging Libraries ----------
  async function organizeBrowserEntries() {
    const allEntries = [];
    for (const root of state.browserRoots) {
      if (root.needsPermission) continue;
      for (const entry of root.entries) {
        const overrideKey = `${entry.root_id}/${entry.rel_path}`;
        const overrideType = state.browserOverrides.get(overrideKey);
        allEntries.push(overrideType ? { ...entry, force_type: overrideType } : entry);
      }
    }

    if (!allEntries.length) {
      state.browserLibrary = { tv_shows: [], movies: [] };
      return;
    }

    const organized = await apiJson("/api/organize", {
      method: "POST",
      body: JSON.stringify({ files: allEntries }),
    });
    state.browserLibrary = organized;

    // Load vplayer_prefs.json files found in dropped show or movie folders
    for (const show of organized.tv_shows || []) {
      let loadedFromFolder = false;
      for (const ref of show.folder_refs || []) {
        if (ref.prefs_file && ref.prefs_file.id) {
          try {
            const file = await readBrowserFileObject(ref.prefs_file.id);
            if (file) {
              const parsed = JSON.parse(await file.text());
              state.prefsByKey.set(show.key, normalizePrefs(parsed, show.title));
              loadedFromFolder = true;
              break;
            }
          } catch (_) {}
        }
      }
      if (!loadedFromFolder && show.cached_prefs) {
        state.prefsByKey.set(show.key, normalizePrefs(show.cached_prefs, show.title));
      } else if (!state.prefsByKey.has(show.key)) {
        getPrefsForKey(show.key, show.title);
      }
    }

    for (const movie of organized.movies || []) {
      const mKey = `movie::${movie.id}`;
      movie.prefsKey = mKey;
      if (movie.folder_ref && movie.folder_ref.prefs_file && movie.folder_ref.prefs_file.id) {
        try {
          const file = await readBrowserFileObject(movie.folder_ref.prefs_file.id);
          if (file) {
            const parsed = JSON.parse(await file.text());
            state.prefsByKey.set(mKey, normalizePrefs(parsed, movie.title));
            continue;
          }
        } catch (_) {}
      }
      getPrefsForKey(mKey, movie.title);
    }
  }

  async function refreshDiskLibrary() {
    const data = await apiJson("/api/library");
    state.diskLibrary = data;

    // Populate prefs from disk_prefs / cached_prefs
    const diskPrefs = data.disk_prefs || {};
    const cachedPrefs = data.cached_prefs || {};

    for (const show of data.tv_shows || []) {
      let foundDisk = false;
      for (const ref of show.folder_refs || []) {
        const dpKey = `${ref.root_id}::${ref.rel_dir || ""}`;
        if (diskPrefs[dpKey]) {
          state.prefsByKey.set(show.key, normalizePrefs(diskPrefs[dpKey], show.title));
          foundDisk = true;
          break;
        }
      }
      if (!foundDisk && cachedPrefs[show.key]) {
        state.prefsByKey.set(show.key, normalizePrefs(cachedPrefs[show.key], show.title));
      } else if (!state.prefsByKey.has(show.key)) {
        getPrefsForKey(show.key, show.title);
      }
    }

    for (const movie of data.movies || []) {
      const mKey = `movie::${movie.id}`;
      movie.prefsKey = mKey;
      if (movie.folder_ref) {
        const dpKey = `${movie.folder_ref.root_id}::${movie.folder_ref.rel_dir || ""}`;
        if (diskPrefs[dpKey]) {
          state.prefsByKey.set(mKey, normalizePrefs(diskPrefs[dpKey], movie.title));
          continue;
        }
      }
      if (cachedPrefs[mKey]) {
        state.prefsByKey.set(mKey, normalizePrefs(cachedPrefs[mKey], movie.title));
      } else if (!state.prefsByKey.has(mKey)) {
        getPrefsForKey(mKey, movie.title);
      }
    }
  }

  function mergeLibraries() {
    const showMap = new Map();

    function mergeShow(srcShow, sourceKind) {
      const existing = showMap.get(srcShow.key);
      const clone = {
        ...srcShow,
        sourceKind,
        folder_refs: [...(srcShow.folder_refs || [])],
        seasons: (srcShow.seasons || []).map((s) => ({
          ...s,
          episodes: s.episodes.map((ep) => ({ ...ep, sourceKind })),
        })),
      };
      if (!existing) {
        showMap.set(srcShow.key, clone);
        return;
      }

      // Merge folder refs & seasons
      existing.folder_refs.push(...clone.folder_refs);
      const seasonMap = new Map(existing.seasons.map((s) => [s.season, s]));
      for (const s of clone.seasons) {
        if (!seasonMap.has(s.season)) {
          seasonMap.set(s.season, s);
        } else {
          const targetSeason = seasonMap.get(s.season);
          const seenIds = new Set(targetSeason.episodes.map((e) => `${e.name}:${e.size}`));
          for (const ep of s.episodes) {
            const sig = `${ep.name}:${ep.size}`;
            if (!seenIds.has(sig)) {
              targetSeason.episodes.push(ep);
              seenIds.add(sig);
            }
          }
          targetSeason.episodes.sort((a, b) => a.season - b.season || a.episode - b.episode || a.name.localeCompare(b.name));
          targetSeason.episode_count = targetSeason.episodes.length;
        }
      }
      existing.seasons = [...seasonMap.values()].sort((a, b) => a.season - b.season);
      existing.season_count = existing.seasons.length;
      existing.episode_count = existing.seasons.reduce((acc, s) => acc + s.episodes.length, 0);
    }

    for (const s of state.diskLibrary.tv_shows || []) mergeShow(s, "disk");
    for (const s of state.browserLibrary.tv_shows || []) mergeShow(s, "browser");

    const shows = [...showMap.values()].sort((a, b) => a.title.localeCompare(b.title));

    const movies = [];
    const seenMovieSig = new Set();
    for (const m of state.diskLibrary.movies || []) {
      const sig = `${m.name}:${m.size}`;
      seenMovieSig.add(sig);
      movies.push({ ...m, sourceKind: "disk", prefsKey: m.prefsKey || `movie::${m.id}` });
    }
    for (const m of state.browserLibrary.movies || []) {
      const sig = `${m.name}:${m.size}`;
      if (!seenMovieSig.has(sig)) {
        movies.push({ ...m, sourceKind: "browser", prefsKey: m.prefsKey || `movie::${m.id}` });
      }
    }
    movies.sort((a, b) => a.title.localeCompare(b.title));

    state.mergedLibrary = { tv_shows: shows, movies };
  }

  async function rebuildAndRender({ autoSwitchSection = false } = {}) {
    await organizeBrowserEntries();
    mergeLibraries();

    if (autoSwitchSection && state.view !== "player") {
      const hasTv = state.mergedLibrary.tv_shows.length > 0;
      const hasMovies = state.mergedLibrary.movies.length > 0;
      if (state.section === "tv" && !hasTv && hasMovies) {
        state.section = "movies";
      } else if (state.section === "movies" && !hasMovies && hasTv) {
        state.section = "tv";
      }
    }

    renderSidebar();
    renderMain();
  }

  // ---------- Rendering UI ----------
  function showHasFolderPrefsOnDisk(show) {
    for (const ref of show.folder_refs || []) {
      if (ref.prefs_file || ref.matched_disk_dir) return true;
      if (ref.root_id && ref.root_id.startsWith("disk_")) {
        const dpKey = `${ref.root_id}::${ref.rel_dir || ""}`;
        if ((state.diskLibrary.disk_prefs || {})[dpKey]) return true;
      }
    }
    return Boolean(state.explicitDiskDirs.get(show.key));
  }

  function showCanWriteToFolder(showOrMovie) {
    const refs = showOrMovie.folder_refs || (showOrMovie.folder_ref ? [showOrMovie.folder_ref] : []);
    for (const ref of refs) {
      if (ref.root_id && ref.root_id.startsWith("disk_")) return "disk";
      if (ref.matched_disk_dir) return "disk";
      const root = state.browserRoots.find((r) => r.rootId === ref.root_id);
      if (root && root.dirHandle) return "fsa";
    }
    const key = showOrMovie.key || showOrMovie.prefsKey;
    if (key && state.explicitDiskDirs.has(key)) return "disk";
    return "cache-only";
  }

  function renderSidebar() {
    const showsCount = state.mergedLibrary.tv_shows.length;
    const moviesCount = state.mergedLibrary.movies.length;
    el.badgeTv.textContent = String(showsCount);
    el.badgeMovies.textContent = String(moviesCount);

    el.navTv.classList.toggle("active", state.section === "tv");
    el.navMovies.classList.toggle("active", state.section === "movies");

    // Linked / dropped folders footer chips
    el.linkedFoldersList.replaceChildren();
    const linked = state.diskLibrary.linked_roots || [];
    for (const root of linked) {
      const chip = document.createElement("div");
      chip.className = "linked-chip";
      const nameSpan = document.createElement("span");
      nameSpan.className = "linked-chip-name";
      nameSpan.textContent = `📁 ${root.name}`;
      nameSpan.title = root.path;
      const rmBtn = document.createElement("button");
      rmBtn.className = "linked-chip-btn";
      rmBtn.textContent = "✕";
      rmBtn.title = "Unlink folder";
      rmBtn.addEventListener("click", async () => {
        await apiJson("/api/library/unlink", { method: "POST", body: JSON.stringify({ root_id: root.root_id }) });
        await refreshDiskLibrary();
        await rebuildAndRender();
      });
      chip.append(nameSpan, rmBtn);
      el.linkedFoldersList.appendChild(chip);
    }

    for (const broot of state.browserRoots) {
      const chip = document.createElement("div");
      chip.className = "linked-chip";
      const nameSpan = document.createElement("span");
      nameSpan.className = "linked-chip-name";
      nameSpan.textContent = `${broot.needsPermission ? "🔒" : "📂"} ${broot.rootName}`;
      nameSpan.title = broot.needsPermission ? "Click Reconnect to grant read access" : "Dropped browser folder";
      chip.appendChild(nameSpan);
      el.linkedFoldersList.appendChild(chip);
    }

    const needsReconnect = state.browserRoots.some((r) => r.needsPermission);
    el.btnReconnectAll.classList.toggle("hidden", !needsReconnect);
    el.btnClearDropped.classList.toggle("hidden", state.browserRoots.length === 0);
  }

  function renderMain() {
    const query = state.searchQuery.trim().toLowerCase();
    const hasAnyMedia =
      state.mergedLibrary.tv_shows.length > 0 || state.mergedLibrary.movies.length > 0;

    el.emptyState.classList.add("hidden");
    el.viewTvGrid.classList.add("hidden");
    el.viewTvDetail.classList.add("hidden");
    el.viewMoviesGrid.classList.add("hidden");
    el.viewPlayer.classList.add("hidden");
    el.btnBackToGrid.classList.add("hidden");

    if (state.view === "player" && state.currentMedia) {
      el.viewPlayer.classList.remove("hidden");
      el.btnBackToGrid.classList.remove("hidden");
      el.pageTitle.textContent = state.currentMedia.type === "episode"
        ? state.currentMedia.show.title
        : state.currentMedia.item.title;
      el.pageMeta.textContent = state.currentMedia.type === "episode"
        ? state.currentMedia.item.episode_code
        : (state.currentMedia.item.year ? String(state.currentMedia.item.year) : "Movie");
      return;
    }

    if (!hasAnyMedia) {
      el.emptyState.classList.remove("hidden");
      el.pageTitle.textContent = state.section === "tv" ? "TV Shows" : "Movies";
      el.pageMeta.textContent = "";
      return;
    }

    if (state.section === "tv") {
      if (state.view === "show-detail" && state.selectedShowKey) {
        const show = state.mergedLibrary.tv_shows.find((s) => s.key === state.selectedShowKey);
        if (show) {
          el.viewTvDetail.classList.remove("hidden");
          el.btnBackToGrid.classList.remove("hidden");
          el.pageTitle.textContent = show.title;
          el.pageMeta.textContent = `${show.season_count} season${show.season_count === 1 ? "" : "s"} · ${show.episode_count} episodes`;
          renderShowDetail(show);
          return;
        }
        state.view = "grid";
      }

      el.viewTvGrid.classList.remove("hidden");
      el.pageTitle.textContent = "TV Shows";
      const filtered = state.mergedLibrary.tv_shows.filter((s) => {
        if (!query) return true;
        if (s.title.toLowerCase().includes(query)) return true;
        return s.seasons.some((sn) =>
          sn.episodes.some((ep) => ep.title.toLowerCase().includes(query) || ep.episode_code.toLowerCase().includes(query))
        );
      });
      el.pageMeta.textContent = `${filtered.length} show${filtered.length === 1 ? "" : "s"}`;
      renderTvGrid(filtered);
      return;
    }

    // Movies section
    el.viewMoviesGrid.classList.remove("hidden");
    el.pageTitle.textContent = "Movies";
    const filteredMovies = state.mergedLibrary.movies.filter((m) => {
      if (!query) return true;
      return m.title.toLowerCase().includes(query) || (m.year && String(m.year).includes(query));
    });
    el.pageMeta.textContent = `${filteredMovies.length} movie${filteredMovies.length === 1 ? "" : "s"}`;
    renderMoviesGrid(filteredMovies);
  }

  function renderTvGrid(shows) {
    el.tvGrid.replaceChildren();
    if (!shows.length) {
      const msg = document.createElement("p");
      msg.style.color = "var(--text-muted)";
      msg.textContent = state.searchQuery
        ? "No TV shows match your search."
        : "No TV shows added yet. Drag & drop a TV show folder anywhere!";
      el.tvGrid.appendChild(msg);
      return;
    }

    for (const show of shows) {
      const prefs = getPrefsForKey(show.key, show.title);
      const epProgressMap = prefs.playback?.episodes || {};
      const watchedCount = Object.values(epProgressMap).filter((p) => p && p.watched).length;
      const pct = show.episode_count > 0 ? Math.round((watchedCount / show.episode_count) * 100) : 0;

      const card = document.createElement("article");
      card.className = "media-card";

      const poster = document.createElement("div");
      poster.className = "poster-art";
      poster.style.background = hashGradient(show.title);
      poster.addEventListener("click", () => openShowDetail(show.key));

      const initials = document.createElement("div");
      initials.className = "poster-initials";
      initials.textContent = getInitials(show.title);

      const badges = document.createElement("div");
      badges.className = "poster-badges";
      const countPill = document.createElement("span");
      countPill.className = "pill";
      countPill.textContent = `${show.season_count}S · ${show.episode_count}E`;
      badges.appendChild(countPill);

      if (showHasFolderPrefsOnDisk(show)) {
        const prefPill = document.createElement("span");
        prefPill.className = "pill pill-green";
        prefPill.textContent = "Subs Saved";
        badges.appendChild(prefPill);
      }
      poster.append(initials, badges);

      const body = document.createElement("div");
      body.className = "card-body";

      const titleEl = document.createElement("div");
      titleEl.className = "card-title";
      titleEl.textContent = show.title;
      titleEl.addEventListener("click", () => openShowDetail(show.key));

      const subEl = document.createElement("div");
      subEl.className = "card-sub";
      const langSummary = prefs.subtitles?.enabled
        ? `Subs: ${prefs.subtitles.preferred_language === "auto" ? "Auto" : prefs.subtitles.preferred_language.toUpperCase()}`
        : "Subs: Off";
      subEl.textContent = `${watchedCount}/${show.episode_count} watched · ${langSummary}`;

      const progTrack = document.createElement("div");
      progTrack.className = "card-progress-track";
      const progFill = document.createElement("div");
      progFill.className = "card-progress-fill";
      progFill.style.width = `${pct}%`;
      progTrack.appendChild(progFill);

      const actions = document.createElement("div");
      actions.className = "card-actions";
      const playBtn = document.createElement("button");
      playBtn.className = "btn btn-primary btn-sm";
      playBtn.style.flex = "1";
      playBtn.textContent = prefs.playback?.last_episode_key ? "Resume" : "Open";
      playBtn.addEventListener("click", () => {
        if (prefs.playback?.last_episode_key) {
          const ep = findEpisodeByCode(show, prefs.playback.last_episode_key);
          if (ep) {
            playEpisode(show, ep);
            return;
          }
        }
        openShowDetail(show.key);
      });
      actions.appendChild(playBtn);

      body.append(titleEl, subEl, progTrack, actions);
      card.append(poster, body);
      el.tvGrid.appendChild(card);
    }
  }

  function findEpisodeByCode(show, code) {
    for (const season of show.seasons || []) {
      for (const ep of season.episodes || []) {
        if (ep.episode_code === code) return ep;
      }
    }
    return null;
  }

  function openShowDetail(showKey) {
    state.section = "tv";
    state.view = "show-detail";
    state.selectedShowKey = showKey;
    const show = state.mergedLibrary.tv_shows.find((s) => s.key === showKey);
    if (show && show.seasons.length) {
      state.selectedSeasonNum = show.seasons[0].season;
    }
    renderSidebar();
    renderMain();
  }

  function renderShowDetail(show) {
    const prefs = getPrefsForKey(show.key, show.title);
    const writeMode = showCanWriteToFolder(show);
    const folderLabel = (show.folder_refs || []).map((r) => r.folder_name).filter(Boolean).join(", ") || "Loose files";

    el.showHeaderCard.replaceChildren();

    const infoDiv = document.createElement("div");
    infoDiv.className = "show-header-info";
    const h2 = document.createElement("h2");
    h2.textContent = show.title;
    const meta = document.createElement("div");
    meta.className = "show-header-meta";

    const folderChip = document.createElement("span");
    folderChip.className = "pill";
    folderChip.textContent = `📁 ${folderLabel}`;

    const modeChip = document.createElement("span");
    modeChip.className = `pill ${writeMode !== "cache-only" ? "pill-green" : "pill-accent"}`;
    modeChip.textContent =
      writeMode === "disk"
        ? "Direct Disk Prefs (vplayer_prefs.json)"
        : writeMode === "fsa"
        ? "Folder Handle Ready (vplayer_prefs.json)"
        : "Browser Session Cache";

    const subSummary = document.createElement("span");
    subSummary.textContent = prefs.subtitles?.enabled
      ? `Default subtitles: ${prefs.subtitles.preferred_language} · ${prefs.subtitles.style.font_size_px}px · delay ${prefs.subtitles.delay_seconds >= 0 ? "+" : ""}${prefs.subtitles.delay_seconds.toFixed(1)}s`
      : "Default subtitles: Off";

    meta.append(folderChip, modeChip, subSummary);
    infoDiv.append(h2, meta);

    const actionsDiv = document.createElement("div");
    actionsDiv.className = "show-header-actions";

    const playNextBtn = document.createElement("button");
    playNextBtn.className = "btn btn-primary btn-sm";
    const resumeCode = prefs.playback?.last_episode_key;
    const resumeEp = resumeCode ? findEpisodeByCode(show, resumeCode) : null;
    const firstEp = show.seasons[0]?.episodes[0];
    playNextBtn.textContent = resumeEp ? `▶ Resume ${resumeEp.episode_code}` : "▶ Play S01E01";
    playNextBtn.addEventListener("click", () => {
      const target = resumeEp || firstEp;
      if (target) playEpisode(show, target);
    });

    const editSubsBtn = document.createElement("button");
    editSubsBtn.className = "btn btn-secondary btn-sm";
    editSubsBtn.textContent = "⚙ Subtitle Preferences";
    editSubsBtn.addEventListener("click", () => {
      const target = resumeEp || firstEp;
      if (target) {
        playEpisode(show, target, { openPrefs: true });
      }
    });

    const moveMoviesBtn = document.createElement("button");
    moveMoviesBtn.className = "btn btn-ghost btn-sm";
    moveMoviesBtn.textContent = "Move Show Items to Movies";
    moveMoviesBtn.addEventListener("click", () => reclassifyShowItems(show, "movie"));

    actionsDiv.append(playNextBtn, editSubsBtn, moveMoviesBtn);
    el.showHeaderCard.append(infoDiv, actionsDiv);

    // Season Tabs
    el.seasonTabs.replaceChildren();
    if (!show.seasons.some((s) => s.season === state.selectedSeasonNum) && show.seasons.length) {
      state.selectedSeasonNum = show.seasons[0].season;
    }

    for (const season of show.seasons) {
      const tab = document.createElement("button");
      tab.className = `season-tab ${season.season === state.selectedSeasonNum ? "active" : ""}`;
      tab.textContent = `${season.label} (${season.episode_count})`;
      tab.addEventListener("click", () => {
        state.selectedSeasonNum = season.season;
        renderShowDetail(show);
      });
      el.seasonTabs.appendChild(tab);
    }

    // Episode List
    el.episodeList.replaceChildren();
    const activeSeason = show.seasons.find((s) => s.season === state.selectedSeasonNum) || show.seasons[0];
    if (!activeSeason) return;

    const q = state.searchQuery.trim().toLowerCase();
    for (const ep of activeSeason.episodes) {
      if (q && !ep.title.toLowerCase().includes(q) && !ep.episode_code.toLowerCase().includes(q) && !show.title.toLowerCase().includes(q)) {
        continue;
      }
      const epState = prefs.playback?.episodes?.[ep.episode_code] || {};
      const row = document.createElement("div");
      row.className = "episode-row";
      row.addEventListener("click", () => playEpisode(show, ep));

      const codeBadge = document.createElement("div");
      codeBadge.className = "ep-code";
      codeBadge.textContent = ep.episode_code;

      const epInfo = document.createElement("div");
      epInfo.className = "ep-info";

      const epTitle = document.createElement("div");
      epTitle.className = "ep-title";
      epTitle.textContent = ep.title;

      const epMeta = document.createElement("div");
      epMeta.className = "ep-meta";
      const sizeSpan = document.createElement("span");
      sizeSpan.textContent = `${ep.ext.replace(".", "").toUpperCase()} · ${formatBytes(ep.size)}`;
      epMeta.appendChild(sizeSpan);

      for (const qb of ep.quality_badges || []) {
        const badge = document.createElement("span");
        badge.className = "pill";
        badge.textContent = qb;
        epMeta.appendChild(badge);
      }

      if (ep.subtitles && ep.subtitles.length) {
        const subBadge = document.createElement("span");
        subBadge.className = "pill pill-accent";
        const langs = [...new Set(ep.subtitles.map((s) => (s.language === "und" ? s.label : s.language.toUpperCase())))];
        subBadge.textContent = `CC: ${langs.slice(0, 4).join(", ")}`;
        epMeta.appendChild(subBadge);
      }

      epInfo.append(epTitle, epMeta);

      const epActions = document.createElement("div");
      epActions.className = "ep-actions";

      if (epState.watched) {
        const w = document.createElement("span");
        w.className = "ep-watched-dot";
        w.textContent = "✓ Watched";
        epActions.appendChild(w);
      } else if (epState.position > 10) {
        const r = document.createElement("span");
        r.className = "pill";
        r.textContent = `Resume ${formatTime(epState.position)}`;
        epActions.appendChild(r);
      }

      const playBtn = document.createElement("button");
      playBtn.className = "btn btn-secondary btn-sm";
      playBtn.textContent = "▶ Play";
      epActions.appendChild(playBtn);

      row.append(codeBadge, epInfo, epActions);
      el.episodeList.appendChild(row);
    }
  }

  function renderMoviesGrid(movies) {
    el.moviesGrid.replaceChildren();
    if (!movies.length) {
      const msg = document.createElement("p");
      msg.style.color = "var(--text-muted)";
      msg.textContent = state.searchQuery
        ? "No discrete movies match your search."
        : "No discrete movies yet. Drop movie files or folders anywhere!";
      el.moviesGrid.appendChild(msg);
      return;
    }

    for (const movie of movies) {
      const prefs = getPrefsForKey(movie.prefsKey, movie.title);
      const mState = prefs.playback?.episodes?.movie || {};

      const card = document.createElement("article");
      card.className = "media-card";

      const poster = document.createElement("div");
      poster.className = "poster-art";
      poster.style.background = hashGradient(movie.title);
      poster.addEventListener("click", () => playMovie(movie));

      const initials = document.createElement("div");
      initials.className = "poster-initials";
      initials.textContent = getInitials(movie.title);

      const badges = document.createElement("div");
      badges.className = "poster-badges";
      if (movie.year) {
        const yr = document.createElement("span");
        yr.className = "pill";
        yr.textContent = String(movie.year);
        badges.appendChild(yr);
      }
      for (const qb of movie.quality_badges || []) {
        const q = document.createElement("span");
        q.className = "pill";
        q.textContent = qb;
        badges.appendChild(q);
      }
      if (movie.subtitles && movie.subtitles.length) {
        const subPill = document.createElement("span");
        subPill.className = "pill pill-accent";
        subPill.textContent = `${movie.subtitles.length} CC`;
        badges.appendChild(subPill);
      }
      poster.append(initials, badges);

      const body = document.createElement("div");
      body.className = "card-body";

      const titleEl = document.createElement("div");
      titleEl.className = "card-title";
      titleEl.textContent = movie.title;
      titleEl.addEventListener("click", () => playMovie(movie));

      const subEl = document.createElement("div");
      subEl.className = "card-sub";
      subEl.textContent = `${movie.ext.replace(".", "").toUpperCase()} · ${formatBytes(movie.size)}${mState.watched ? " · ✓ Watched" : ""}`;

      const actions = document.createElement("div");
      actions.className = "card-actions";

      const playBtn = document.createElement("button");
      playBtn.className = "btn btn-primary btn-sm";
      playBtn.style.flex = "1";
      playBtn.textContent = mState.position > 15 && !mState.watched ? `Resume ${formatTime(mState.position)}` : "▶ Play";
      playBtn.addEventListener("click", () => playMovie(movie));

      const moveBtn = document.createElement("button");
      moveBtn.className = "btn btn-ghost btn-sm";
      moveBtn.title = "Move to TV Shows";
      moveBtn.textContent = "→ TV";
      moveBtn.addEventListener("click", () => reclassifyMovie(movie, "tv"));

      actions.append(playBtn, moveBtn);
      body.append(titleEl, subEl, actions);
      card.append(poster, body);
      el.moviesGrid.appendChild(card);
    }
  }

  async function reclassifyShowItems(show, targetType) {
    for (const season of show.seasons) {
      for (const ep of season.episodes) {
        const key = `${ep.root_id}/${ep.rel_path}`;
        if (ep.sourceKind === "disk") {
          await apiJson("/api/override", { method: "POST", body: JSON.stringify({ item_key: key, force_type: targetType }) });
        } else {
          state.browserOverrides.set(key, targetType);
        }
      }
    }
    await refreshDiskLibrary();
    state.section = targetType === "movie" ? "movies" : "tv";
    state.view = "grid";
    await rebuildAndRender();
    showToast(`Moved "${show.title}" to ${targetType === "movie" ? "Movies" : "TV Shows"}.`, "success");
  }

  async function reclassifyMovie(movie, targetType) {
    const key = `${movie.root_id}/${movie.rel_path}`;
    if (movie.sourceKind === "disk") {
      await apiJson("/api/override", { method: "POST", body: JSON.stringify({ item_key: key, force_type: targetType }) });
      await refreshDiskLibrary();
    } else {
      state.browserOverrides.set(key, targetType);
    }
    state.section = targetType === "tv" ? "tv" : "movies";
    state.view = "grid";
    await rebuildAndRender();
    showToast(`Moved "${movie.title}" to ${targetType === "tv" ? "TV Shows" : "Movies"}.`, "success");
  }

  // ---------- Video Playback & Episode Navigation ----------
  function getAdjacentEpisodes(show, currentEp) {
    const flat = [];
    for (const s of show.seasons || []) {
      for (const ep of s.episodes || []) {
        flat.push(ep);
      }
    }
    const idx = flat.findIndex((e) => e.id === currentEp.id);
    return {
      prevEp: idx > 0 ? flat[idx - 1] : null,
      nextEp: idx >= 0 && idx < flat.length - 1 ? flat[idx + 1] : null,
    };
  }

  async function playEpisode(show, ep, { openPrefs = false } = {}) {
    const { prevEp, nextEp } = getAdjacentEpisodes(show, ep);
    await startPlayback({
      type: "episode",
      showKey: show.key,
      prefsKey: show.key,
      item: ep,
      show,
      prevEp,
      nextEp,
      openPrefs,
    });
  }

  async function playMovie(movie, { openPrefs = false } = {}) {
    await startPlayback({
      type: "movie",
      showKey: null,
      prefsKey: movie.prefsKey || `movie::${movie.id}`,
      item: movie,
      show: null,
      prevEp: null,
      nextEp: null,
      openPrefs,
    });
  }

  async function startPlayback(mediaContext) {
    cancelUpNext();
    stopCueLoop();
    state.currentMedia = mediaContext;
    state.customSubTrack = null;
    state.activeCues = [];
    state.lastCueRenderSig = "";
    renderSubtitlesAtTime(0);

    el.videoErrorOverlay.classList.add("hidden");
    state.view = "player";
    renderMain();

    if (mediaContext.openPrefs) {
      togglePrefsDrawer(true);
    }

    const { type, item, show, prevEp, nextEp, prefsKey } = mediaContext;
    const prefs = getPrefsForKey(prefsKey, show ? show.title : item.title);

    // Update Now Playing header + prev/next buttons
    if (type === "episode") {
      el.npKicker.textContent = `${show.title} · ${item.episode_code}`;
      el.npTitle.textContent = item.title;
      el.ctrlPrev.classList.toggle("hidden", !prevEp);
      el.ctrlNext.classList.toggle("hidden", !nextEp);
      el.btnNpPrev.classList.toggle("hidden", !prevEp);
      el.btnNpNext.classList.toggle("hidden", !nextEp);
      prefs.playback.last_episode_key = item.episode_code;
      storeLocalBackupPrefs(prefsKey, prefs);
    } else {
      el.npKicker.textContent = item.year ? `Discrete Movie · ${item.year}` : "Discrete Movie";
      el.npTitle.textContent = item.title;
      el.ctrlPrev.classList.add("hidden");
      el.ctrlNext.classList.add("hidden");
      el.btnNpPrev.classList.add("hidden");
      el.btnNpNext.classList.add("hidden");
    }

    // Revoke previous object URL
    if (state.currentObjectUrl) {
      URL.revokeObjectURL(state.currentObjectUrl);
      state.currentObjectUrl = null;
    }

    // Load video source
    try {
      if (item.sourceKind === "disk") {
        el.video.src = `/api/stream?id=${encodeURIComponent(item.id)}`;
      } else {
        const file = await readBrowserFileObject(item.id);
        if (!file) {
          throw new Error("File access expired. Click 'Reconnect Folder Access' in the sidebar.");
        }
        state.currentObjectUrl = URL.createObjectURL(file);
        el.video.src = state.currentObjectUrl;
      }
    } catch (err) {
      el.videoErrorMsg.textContent = err.message;
      el.videoErrorOverlay.classList.remove("hidden");
      return;
    }

    el.video.playbackRate = SPEED_STEPS[state.speedIndex];

    // Resume saved position if applicable
    const epProgKey = type === "episode" ? item.episode_code : "movie";
    const savedEpState = prefs.playback?.episodes?.[epProgKey];
    const onMetadata = () => {
      if (savedEpState && savedEpState.position > 5 && !savedEpState.watched) {
        if (!el.video.duration || savedEpState.position < el.video.duration - 15) {
          el.video.currentTime = savedEpState.position;
        }
      }
      el.video.removeEventListener("loadedmetadata", onMetadata);
    };
    el.video.addEventListener("loadedmetadata", onMetadata);

    // Populate subtitle preferences controls & select matching subtitle track
    populatePrefsPanel();
    await applyShowPreferredSubtitle();
    applySubtitleStyleToDOM();

    try {
      await el.video.play();
    } catch (_) {
      // Autoplay might be blocked if initiated programmatically; controls stay visible
    }
    showControlsTemporarily();
    startCueLoop();
  }

  // ---------- Subtitle Matching, Parsing & Custom Cue Rendering ----------
  function scoreSubtitleTrack(sub, prefs) {
    const prefLang = (prefs.subtitles?.preferred_language || "auto").toLowerCase();
    const prefPattern = (prefs.subtitles?.preferred_label_pattern || "").toLowerCase();
    let score = 0;

    if (prefLang === "auto") {
      // Prefer English or non-forced first track
      if (sub.language === "en") score += 40;
      if (!sub.is_forced) score += 20;
      if (!sub.is_sdh) score += 5;
      return score;
    }

    if (prefLang.includes(":forced")) {
      const baseLang = prefLang.split(":")[0];
      if (sub.language === baseLang) score += 50;
      if (sub.is_forced) score += 30;
    } else if (prefLang.includes(":sdh")) {
      const baseLang = prefLang.split(":")[0];
      if (sub.language === baseLang) score += 50;
      if (sub.is_sdh) score += 30;
    } else {
      if (sub.language === prefLang) score += 60;
      if (!sub.is_forced) score += 15;
    }

    if (prefPattern && (sub.label || "").toLowerCase().includes(prefPattern)) {
      score += 25;
    }
    return score;
  }

  async function applyShowPreferredSubtitle() {
    const ctx = state.currentMedia;
    if (!ctx) return;
    const prefs = getPrefsForKey(ctx.prefsKey, ctx.show ? ctx.show.title : ctx.item.title);
    const tracks = ctx.item.subtitles || [];

    if (!prefs.subtitles?.enabled || !tracks.length) {
      state.activeTrackId = "";
      state.activeCues = [];
      el.subTrackSelect.value = "";
      updateSubsToggleButton();
      renderSubtitlesAtTime(el.video.currentTime || 0);
      return;
    }

    const sorted = [...tracks].sort((a, b) => scoreSubtitleTrack(b, prefs) - scoreSubtitleTrack(a, prefs));
    await selectSubtitleTrack(sorted[0].id);
  }

  async function selectSubtitleTrack(trackId) {
    state.activeTrackId = trackId || "";
    el.subTrackSelect.value = state.activeTrackId;
    updateSubsToggleButton();

    if (!trackId) {
      state.activeCues = [];
      state.lastCueRenderSig = "";
      renderSubtitlesAtTime(el.video.currentTime || 0);
      return;
    }

    if (trackId === "__custom__" && state.customSubTrack) {
      state.activeCues = state.customSubTrack.cues;
      state.lastCueRenderSig = "";
      renderSubtitlesAtTime(el.video.currentTime || 0);
      return;
    }

    if (state.cueCache.has(trackId)) {
      state.activeCues = state.cueCache.get(trackId).cues;
      state.lastCueRenderSig = "";
      renderSubtitlesAtTime(el.video.currentTime || 0);
      return;
    }

    const ctx = state.currentMedia;
    const track = (ctx?.item?.subtitles || []).find((s) => s.id === trackId);
    if (!track) return;

    try {
      let parsed;
      if (ctx.item.sourceKind === "disk") {
        parsed = await apiJson(`/api/subtitles/cues?id=${encodeURIComponent(trackId)}`);
      } else {
        const file = await readBrowserFileObject(trackId);
        if (!file) throw new Error("Subtitle file handle missing");
        const buf = await file.arrayBuffer();
        const b64 = arrayBufferToBase64(buf);
        parsed = await apiJson("/api/subtitles/parse", {
          method: "POST",
          body: JSON.stringify({ filename: track.name, content_base64: b64 }),
        });
      }
      state.cueCache.set(trackId, parsed);
      if (state.activeTrackId === trackId) {
        state.activeCues = parsed.cues || [];
        state.lastCueRenderSig = "";
        renderSubtitlesAtTime(el.video.currentTime || 0);
      }
    } catch (err) {
      showToast(`Could not load subtitle "${track.name}": ${err.message}`, "error");
    }
  }

  function updateSubsToggleButton() {
    const active = Boolean(state.activeTrackId);
    el.ctrlSubsToggle.classList.toggle("active", active);
  }

  function buildSafeCueFragment(cueHtml) {
    // Allow strictly <i>, <b>, <u> tags produced by subtitles.py sanitizer; strip everything else safely.
    const frag = document.createDocumentFragment();
    const parts = cueHtml.split(/(<\/?(?:i|b|u)>)/gi);
    let stack = [frag];
    for (const part of parts) {
      if (!part) continue;
      const lower = part.toLowerCase();
      if (lower === "<i>" || lower === "<b>" || lower === "<u>") {
        const tag = document.createElement(lower.slice(1, 2));
        stack[stack.length - 1].appendChild(tag);
        stack.push(tag);
      } else if (lower === "</i>" || lower === "</b>" || lower === "</u>") {
        if (stack.length > 1) stack.pop();
      } else {
        // Decode basic HTML entities safely via textarea/text node? Wait: subtitles.py uses html.escape(quote=False)
        // Decode &lt; &gt; &amp; into literal text inside textContent!
        const decoded = part.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
        stack[stack.length - 1].appendChild(document.createTextNode(decoded));
      }
    }
    return frag;
  }

  function renderSubtitlesAtTime(videoTime) {
    if (!state.activeTrackId || !state.activeCues.length) {
      if (state.lastCueRenderSig !== "empty") {
        el.subtitleLayerTop.replaceChildren();
        el.subtitleLayerBottom.replaceChildren();
        state.lastCueRenderSig = "empty";
      }
      return;
    }

    const ctx = state.currentMedia;
    const prefs = ctx ? getPrefsForKey(ctx.prefsKey) : createDefaultPrefs();
    const delay = Number(prefs.subtitles?.delay_seconds) || 0;
    const style = prefs.subtitles?.style || {};
    const adjTime = videoTime - delay;

    const topCues = [];
    const bottomCues = [];
    for (let i = 0; i < state.activeCues.length; i += 1) {
      const cue = state.activeCues[i];
      if (cue.start <= adjTime && adjTime <= cue.end) {
        if (cue.align === "top") topCues.push(cue);
        else bottomCues.push(cue);
      }
    }

    const sig = `${topCues.map((c) => `${c.start}:${c.text}`).join("|")}#${bottomCues.map((c) => `${c.start}:${c.text}`).join("|")}`;
    if (sig === state.lastCueRenderSig) return;
    state.lastCueRenderSig = sig;

    const renderGroup = (container, cuesList) => {
      container.replaceChildren();
      for (const cue of cuesList) {
        const span = document.createElement("div");
        span.className = `subtitle-cue bg-${style.background || "pill"} edge-${style.edge_style || "shadow"}`;
        span.style.fontSize = `${style.font_size_px || 26}px`;
        span.style.fontFamily = FONT_FAMILIES[style.font_family || "sans"] || FONT_FAMILIES.sans;
        span.style.color = style.color || "#ffffff";
        span.appendChild(buildSafeCueFragment(cue.text));
        container.appendChild(span);
      }
    };

    renderGroup(el.subtitleLayerTop, topCues);
    renderGroup(el.subtitleLayerBottom, bottomCues);
  }

  function applySubtitleStyleToDOM() {
    const ctx = state.currentMedia;
    if (!ctx) return;
    const prefs = getPrefsForKey(ctx.prefsKey);
    const pct = Number(prefs.subtitles?.style?.bottom_offset_pct) || 8;
    el.subtitleLayerBottom.style.bottom = `${pct}%`;
    state.lastCueRenderSig = "";
    renderSubtitlesAtTime(el.video.currentTime || 0);
  }

  function startCueLoop() {
    stopCueLoop();
    const tick = () => {
      if (state.view === "player") {
        renderSubtitlesAtTime(el.video.currentTime || 0);
        if (!el.video.paused && !el.video.ended) {
          state.rafId = requestAnimationFrame(tick);
        } else {
          state.rafId = null;
        }
      }
    };
    state.rafId = requestAnimationFrame(tick);
  }

  function stopCueLoop() {
    if (state.rafId !== null) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
  }

  // ---------- Subtitle Preferences Panel & Saving Inside TV Show Folder ----------
  function togglePrefsDrawer(forceOpen = null) {
    const isOpen = !el.prefsPanel.classList.contains("hidden");
    const nextOpen = forceOpen === null ? !isOpen : forceOpen;
    el.prefsPanel.classList.toggle("hidden", !nextOpen);
    el.playerLayout.classList.toggle("drawer-open", nextOpen);
  }

  function populatePrefsPanel() {
    const ctx = state.currentMedia;
    if (!ctx) return;
    const isShow = ctx.type === "episode";
    const targetObj = isShow ? ctx.show : ctx.item;
    const prefs = getPrefsForKey(ctx.prefsKey, targetObj.title);
    const subPrefs = prefs.subtitles;

    el.prefsPanelTitle.textContent = isShow ? `Subtitle Prefs: ${ctx.show.title}` : "Movie Subtitle Prefs";

    const writeMode = showCanWriteToFolder(targetObj);
    const folderNames = isShow
      ? (ctx.show.folder_refs || []).map((r) => r.folder_name).filter(Boolean).join(", ")
      : ctx.item.folder_ref?.folder_name || "";

    if (writeMode === "disk") {
      el.prefsScopeBadge.textContent = `Writes directly to ${folderNames || "folder"}/${PREFS_FILENAME}`;
      el.prefsFallbackActions.classList.add("hidden");
      el.btnSavePrefsFolder.textContent = isShow ? "Save Preferences to Show Folder" : "Save Preferences to Folder";
    } else if (writeMode === "fsa") {
      el.prefsScopeBadge.textContent = `Saves directly into dropped folder "${folderNames}" (${PREFS_FILENAME})`;
      el.prefsFallbackActions.classList.add("hidden");
      el.btnSavePrefsFolder.textContent = isShow ? "Save Preferences to Show Folder" : "Save Preferences to Folder";
    } else {
      el.prefsScopeBadge.textContent = "Read-only browser session — link folder or download JSON";
      el.prefsFallbackActions.classList.remove("hidden");
      el.btnSavePrefsFolder.textContent = "Save to Session Cache";
    }

    // Track selector for current episode/movie
    el.subTrackSelect.replaceChildren();
    const offOpt = document.createElement("option");
    offOpt.value = "";
    offOpt.textContent = "Off (No subtitles)";
    el.subTrackSelect.appendChild(offOpt);

    for (const sub of ctx.item.subtitles || []) {
      const opt = document.createElement("option");
      opt.value = sub.id;
      opt.textContent = `${sub.label} (.${sub.format}) — ${sub.name}`;
      el.subTrackSelect.appendChild(opt);
    }
    if (state.customSubTrack) {
      const opt = document.createElement("option");
      opt.value = "__custom__";
      opt.textContent = `Loaded: ${state.customSubTrack.label}`;
      el.subTrackSelect.appendChild(opt);
    }
    el.subTrackSelect.value = state.activeTrackId;

    // Preferred Language options gathered across ALL episodes of show (or movie tracks)
    el.prefSubLang.replaceChildren();
    const langChoices = new Map([["auto", "Auto (Best Match / English)"]]);
    const pool = isShow
      ? ctx.show.seasons.flatMap((s) => s.episodes.flatMap((e) => e.subtitles || []))
      : ctx.item.subtitles || [];

    for (const s of pool) {
      const suffix = s.is_forced ? ":forced" : s.is_sdh ? ":sdh" : "";
      const key = `${s.language}${suffix}`;
      if (!langChoices.has(key)) {
        langChoices.set(key, s.label);
      }
    }
    for (const [val, label] of langChoices.entries()) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      el.prefSubLang.appendChild(opt);
    }
    if (!langChoices.has(subPrefs.preferred_language)) {
      const extra = document.createElement("option");
      extra.value = subPrefs.preferred_language;
      extra.textContent = subPrefs.preferred_language;
      el.prefSubLang.appendChild(extra);
    }
    el.prefSubLang.value = subPrefs.preferred_language;

    // Sync controls
    el.prefSubEnabled.checked = subPrefs.enabled !== false;
    el.prefSubDelayVal.textContent = `${subPrefs.delay_seconds >= 0 ? "+" : ""}${Number(subPrefs.delay_seconds).toFixed(1)}s`;
    el.prefFontSize.value = String(subPrefs.style.font_size_px || 26);
    el.prefFontSizeVal.textContent = `${subPrefs.style.font_size_px || 26}px`;
    el.prefFontFamily.value = subPrefs.style.font_family || "sans";
    el.prefBgStyle.value = subPrefs.style.background || "pill";
    el.prefEdgeStyle.value = subPrefs.style.edge_style || "shadow";
    el.prefBottomOffset.value = String(subPrefs.style.bottom_offset_pct || 8);
    el.prefBottomOffsetVal.textContent = `${subPrefs.style.bottom_offset_pct || 8}%`;

    const activeColor = (subPrefs.style.color || "#ffffff").toLowerCase();
    for (const sw of el.prefColorSwatches.querySelectorAll(".swatch")) {
      sw.classList.toggle("active", sw.dataset.color.toLowerCase() === activeColor);
    }

    el.prefsSaveStatus.textContent = "";
  }

  async function persistPreferences(interactive = false) {
    const ctx = state.currentMedia;
    if (!ctx) return;
    const isShow = ctx.type === "episode";
    const targetObj = isShow ? ctx.show : ctx.item;
    const key = ctx.prefsKey;
    const prefs = getPrefsForKey(key, targetObj.title);
    prefs.updated_at = new Date().toISOString();

    storeLocalBackupPrefs(key, prefs);

    const refs = isShow
      ? ctx.show.folder_refs || []
      : ctx.item.folder_ref
      ? [ctx.item.folder_ref]
      : [];
    const explicitDir = state.explicitDiskDirs.get(key) || null;
    const matchedDisk = refs.map((r) => r.matched_disk_dir).find(Boolean) || null;

    // 1. Try writing directly to FileSystemDirectoryHandle(s) if browser dropped with FSA
    const browserSavedFolders = [];
    for (const ref of refs) {
      const dirHandle = await resolveShowDirectoryHandle(ref.root_id, ref.rel_dir || "");
      if (!dirHandle) continue;
      try {
        let perm = await dirHandle.queryPermission({ mode: "readwrite" });
        if (perm !== "granted" && interactive) {
          perm = await dirHandle.requestPermission({ mode: "readwrite" });
        }
        if (perm === "granted") {
          const fh = await dirHandle.getFileHandle(PREFS_FILENAME, { create: true });
          const writable = await fh.createWritable();
          await writable.write(JSON.stringify(prefs, null, 2));
          await writable.close();
          ref.prefs_file = { ...(ref.prefs_file || {}), name: PREFS_FILENAME };
          browserSavedFolders.push(ref.folder_name || ref.rel_dir || "Show Folder");
        }
      } catch (err) {
        if (interactive) {
          showToast(`Could not write to folder "${ref.folder_name}": ${err.message}`, "error");
        }
      }
    }

    // 2. Always sync with Python backend (and write to disk if linked/matched/explicit dir!)
    let serverRes = { written_files: [] };
    try {
      serverRes = await apiJson("/api/prefs/save", {
        method: "POST",
        body: JSON.stringify({
          show_key: key,
          prefs,
          folder_refs: refs,
          explicit_dir: explicitDir || matchedDisk,
        }),
      });
    } catch (_) {}

    const allDiskFiles = [...browserSavedFolders, ...(serverRes.written_files || [])];
    if (allDiskFiles.length > 0) {
      for (const ref of refs) {
        if (!ref.prefs_file) {
          ref.prefs_file = { name: PREFS_FILENAME };
        }
      }
      const msg = `Saved ${PREFS_FILENAME} in: ${allDiskFiles.join(", ")}`;
      el.prefsSaveStatus.textContent = `✓ ${msg}`;
      if (interactive) showToast(msg, "success");
    } else if (interactive) {
      const msg = "Saved to local browser & Python session cache.";
      el.prefsSaveStatus.textContent = msg;
      showToast(msg, "info");
    }
  }

  function maybeAutoSavePrefs() {
    if (el.prefAutoSave.checked) {
      persistPreferences(false);
    } else if (state.currentMedia) {
      const key = state.currentMedia.prefsKey;
      storeLocalBackupPrefs(key, getPrefsForKey(key));
    }
  }

  function savePlaybackProgress(force = false) {
    const ctx = state.currentMedia;
    if (!ctx || !el.video.duration) return;
    const now = Date.now();
    if (!force && now - state.lastProgressSaveTs < 4500) return;
    state.lastProgressSaveTs = now;

    const prefs = getPrefsForKey(ctx.prefsKey, ctx.show ? ctx.show.title : ctx.item.title);
    const epKey = ctx.type === "episode" ? ctx.item.episode_code : "movie";
    const pos = el.video.currentTime || 0;
    const dur = el.video.duration || 0;
    const watched = dur > 0 && (pos / dur >= 0.9 || dur - pos <= 25);

    prefs.playback.episodes[epKey] = {
      position: Math.round(pos * 10) / 10,
      duration: Math.round(dur * 10) / 10,
      watched,
    };
    if (ctx.type === "episode") {
      prefs.playback.last_episode_key = epKey;
    }

    storeLocalBackupPrefs(ctx.prefsKey, prefs);
    if (force && el.prefAutoSave.checked) {
      persistPreferences(false);
    }
  }

  // ---------- Player Controls & Keyboard Shortcuts ----------
  function showControlsTemporarily() {
    el.videoContainer.classList.add("controls-visible");
    el.videoContainer.classList.remove("idle-cursor");
    clearTimeout(state.controlsHideTimer);
    if (!el.video.paused && !el.video.ended) {
      state.controlsHideTimer = setTimeout(() => {
        el.videoContainer.classList.remove("controls-visible");
        if (document.fullscreenElement === el.videoContainer) {
          el.videoContainer.classList.add("idle-cursor");
        }
      }, 2600);
    }
  }

  let feedbackTimer = null;
  function flashCenterFeedback(text) {
    el.centerFeedback.textContent = text;
    el.centerFeedback.classList.remove("hidden");
    clearTimeout(feedbackTimer);
    feedbackTimer = setTimeout(() => el.centerFeedback.classList.add("hidden"), 900);
  }

  function togglePlayPause() {
    if (!el.video.src) return;
    if (el.video.paused || el.video.ended) {
      el.video.play().catch(() => {});
      flashCenterFeedback("▶ Play");
    } else {
      el.video.pause();
      flashCenterFeedback("⏸ Pause");
    }
    showControlsTemporarily();
  }

  function seekRelative(delta) {
    if (!el.video.duration) return;
    el.video.currentTime = Math.max(0, Math.min(el.video.duration, el.video.currentTime + delta));
    flashCenterFeedback(delta > 0 ? `+${delta}s` : `${delta}s`);
    renderSubtitlesAtTime(el.video.currentTime);
    showControlsTemporarily();
  }

  function adjustSubtitleDelay(delta, reset = false) {
    if (!state.currentMedia) return;
    const prefs = getPrefsForKey(state.currentMedia.prefsKey);
    const cur = Number(prefs.subtitles.delay_seconds) || 0;
    const next = reset ? 0.0 : Math.round((cur + delta) * 10) / 10;
    prefs.subtitles.delay_seconds = Math.max(-30, Math.min(30, next));
    el.prefSubDelayVal.textContent = `${prefs.subtitles.delay_seconds >= 0 ? "+" : ""}${prefs.subtitles.delay_seconds.toFixed(1)}s`;
    renderSubtitlesAtTime(el.video.currentTime || 0);
    flashCenterFeedback(`Sub Delay: ${el.prefSubDelayVal.textContent}`);
    maybeAutoSavePrefs();
  }

  function toggleSubtitlesQuick() {
    if (!state.currentMedia) return;
    const prefs = getPrefsForKey(state.currentMedia.prefsKey);
    if (state.activeTrackId) {
      prefs.subtitles.enabled = false;
      el.prefSubEnabled.checked = false;
      selectSubtitleTrack("");
      flashCenterFeedback("Subtitles: Off");
    } else {
      prefs.subtitles.enabled = true;
      el.prefSubEnabled.checked = true;
      applyShowPreferredSubtitle();
      flashCenterFeedback("Subtitles: On");
    }
    maybeAutoSavePrefs();
  }

  function startUpNextCountdown(nextEp, show) {
    cancelUpNext();
    state.upNextSeconds = 5;
    el.upNextCountdown.textContent = "5";
    el.upNextTitle.textContent = `${nextEp.episode_code} — ${nextEp.title}`;
    el.upNextOverlay.classList.remove("hidden");

    state.upNextTimer = setInterval(() => {
      state.upNextSeconds -= 1;
      el.upNextCountdown.textContent = String(Math.max(0, state.upNextSeconds));
      if (state.upNextSeconds <= 0) {
        cancelUpNext();
        playEpisode(show, nextEp);
      }
    }, 1000);
  }

  function cancelUpNext() {
    if (state.upNextTimer) {
      clearInterval(state.upNextTimer);
      state.upNextTimer = null;
    }
    el.upNextOverlay.classList.add("hidden");
  }

  // ---------- Event Wiring ----------
  function bindEvents() {
    // Navigation
    el.navTv.addEventListener("click", () => {
      state.section = "tv";
      state.view = "grid";
      renderSidebar();
      renderMain();
    });
    el.navMovies.addEventListener("click", () => {
      state.section = "movies";
      state.view = "grid";
      renderSidebar();
      renderMain();
    });
    el.btnBackToGrid.addEventListener("click", () => {
      if (state.view === "player") {
        savePlaybackProgress(true);
        el.video.pause();
        stopCueLoop();
        cancelUpNext();
        state.view = state.currentMedia?.type === "episode" ? "show-detail" : "grid";
      } else {
        state.view = "grid";
      }
      renderMain();
    });

    el.searchInput.addEventListener("input", () => {
      state.searchQuery = el.searchInput.value;
      if (state.view === "player") state.view = "grid";
      renderMain();
    });

    // Folder & File Pickers
    el.btnPickBrowserFolder.addEventListener("click", pickFolderViaBrowser);
    el.heroPickFolder.addEventListener("click", pickFolderViaBrowser);
    el.btnPickFiles.addEventListener("click", () => el.inputFiles.click());

    el.inputFolder.addEventListener("change", async (e) => {
      const files = [...(e.target.files || [])];
      e.target.value = "";
      if (!files.length) return;
      const n = ingestFlatFileList(files, "auto");
      if (n) {
        await rebuildAndRender({ autoSwitchSection: true });
        showToast(`Loaded ${n} file(s).`, "success");
      }
    });

    el.inputFiles.addEventListener("change", async (e) => {
      const files = [...(e.target.files || [])];
      e.target.value = "";
      if (!files.length) return;
      const n = ingestFlatFileList(files, "auto");
      if (n) {
        await rebuildAndRender({ autoSwitchSection: true });
        showToast(`Added ${n} file(s).`, "success");
      }
    });

    // Reconnect & Clear Dropped Browser Handles
    el.btnReconnectAll.addEventListener("click", async () => {
      let restored = 0;
      for (const broot of state.browserRoots) {
        if (!broot.dirHandle) continue;
        try {
          const perm = await broot.dirHandle.requestPermission({ mode: "readwrite" });
          if (perm === "granted") {
            broot.entries = await walkDirectoryHandle(broot.dirHandle, broot.rootId, broot.rootName, "", "auto", []);
            broot.needsPermission = false;
            restored += 1;
          }
        } catch (_) {}
      }
      await rebuildAndRender();
      if (restored) showToast(`Reconnected ${restored} folder(s).`, "success");
    });

    el.btnClearDropped.addEventListener("click", async () => {
      state.browserRoots = [];
      state.fileAccessMap.clear();
      state.dirHandleCache.clear();
      await clearHandlesIdb();
      await rebuildAndRender();
      showToast("Cleared dropped browser folders.", "info");
    });

    // Link Local Folder Modal (Python)
    const openLinkModal = () => {
      el.linkModalError.classList.add("hidden");
      el.linkModal.classList.remove("hidden");
      el.inputLinkPath.focus();
    };
    const closeLinkModal = () => el.linkModal.classList.add("hidden");

    el.btnOpenLinkModal.addEventListener("click", openLinkModal);
    el.heroLinkPath.addEventListener("click", openLinkModal);
    el.btnCloseLinkModal.addEventListener("click", closeLinkModal);
    el.btnCancelLinkModal.addEventListener("click", closeLinkModal);

    el.btnNativeBrowse.addEventListener("click", async () => {
      el.linkModalError.classList.add("hidden");
      try {
        const res = await apiJson("/api/library/pick-folder", {
          method: "POST",
          body: JSON.stringify({ mode: "link" }),
        });
        if (!res.cancelled) {
          state.diskLibrary = res;
          await refreshDiskLibrary();
          await rebuildAndRender({ autoSwitchSection: true });
          closeLinkModal();
          showToast(`Linked folder "${res.linked?.path || ""}"`, "success");
        }
      } catch (err) {
        el.linkModalError.textContent = err.message;
        el.linkModalError.classList.remove("hidden");
      }
    });

    el.btnConfirmLinkPath.addEventListener("click", async () => {
      const pathVal = el.inputLinkPath.value.trim();
      if (!pathVal) {
        el.linkModalError.textContent = "Please enter a local folder path.";
        el.linkModalError.classList.remove("hidden");
        return;
      }
      el.linkModalError.classList.add("hidden");
      try {
        await apiJson("/api/library/link", {
          method: "POST",
          body: JSON.stringify({ path: pathVal }),
        });
        await refreshDiskLibrary();
        await rebuildAndRender({ autoSwitchSection: true });
        el.inputLinkPath.value = "";
        closeLinkModal();
        showToast("Linked local folder.", "success");
      } catch (err) {
        el.linkModalError.textContent = err.message;
        el.linkModalError.classList.remove("hidden");
      }
    });

    // Global Drag & Drop
    window.addEventListener("dragenter", (e) => {
      if (!e.dataTransfer || !e.dataTransfer.types.includes("Files")) return;
      e.preventDefault();
      state.dragDepth += 1;
      el.dragOverlay.classList.remove("hidden");
    });

    window.addEventListener("dragover", (e) => {
      if (!e.dataTransfer || !e.dataTransfer.types.includes("Files")) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      const zone = e.target.closest?.(".drag-zone");
      for (const z of el.dragOverlay.querySelectorAll(".drag-zone")) {
        z.classList.toggle("hover-active", z === zone);
      }
    });

    window.addEventListener("dragleave", (e) => {
      if (!e.dataTransfer || !e.dataTransfer.types.includes("Files")) return;
      state.dragDepth = Math.max(0, state.dragDepth - 1);
      const leftWindow =
        !e.relatedTarget ||
        e.clientX <= 0 ||
        e.clientY <= 0 ||
        e.clientX >= window.innerWidth ||
        e.clientY >= window.innerHeight;
      if (state.dragDepth === 0 || leftWindow) {
        state.dragDepth = 0;
        el.dragOverlay.classList.add("hidden");
      }
    });

    window.addEventListener("dragend", () => {
      state.dragDepth = 0;
      el.dragOverlay.classList.add("hidden");
    });

    window.addEventListener("drop", async (e) => {
      if (!e.dataTransfer || !e.dataTransfer.types.includes("Files")) return;
      e.preventDefault();
      state.dragDepth = 0;
      el.dragOverlay.classList.add("hidden");
      const zone = e.target.closest?.(".drag-zone");
      const mode = zone?.dataset?.dropMode || "auto";
      await ingestDropEvent(e, mode);
    });

    // Video Events
    el.video.addEventListener("play", () => {
      el.ctrlPlay.textContent = "⏸";
      startCueLoop();
      showControlsTemporarily();
    });
    el.video.addEventListener("pause", () => {
      el.ctrlPlay.textContent = "▶";
      stopCueLoop();
      renderSubtitlesAtTime(el.video.currentTime || 0);
      savePlaybackProgress(true);
      showControlsTemporarily();
    });
    el.video.addEventListener("timeupdate", () => {
      const cur = el.video.currentTime || 0;
      const dur = el.video.duration || 0;
      el.timeReadout.textContent = `${formatTime(cur)} / ${formatTime(dur)}`;
      if (dur > 0) {
        el.seekBar.value = String(Math.round((cur / dur) * 1000));
      }
      renderSubtitlesAtTime(cur);
      savePlaybackProgress(false);
    });
    el.video.addEventListener("seeked", () => {
      renderSubtitlesAtTime(el.video.currentTime || 0);
    });
    el.video.addEventListener("ended", () => {
      savePlaybackProgress(true);
      const ctx = state.currentMedia;
      if (ctx && ctx.type === "episode" && ctx.nextEp) {
        startUpNextCountdown(ctx.nextEp, ctx.show);
      }
    });
    el.video.addEventListener("error", () => {
      const ext = state.currentMedia?.item?.ext || "";
      el.videoErrorMsg.textContent =
        `Your browser could not decode this ${ext.toUpperCase() || "video"} file natively. ` +
        "MP4/WebM (H.264/VP9 + AAC/Opus) play directly; some MKV/AVI files with AC-3, DTS, or HEVC tracks require browser codec support.";
      el.videoErrorOverlay.classList.remove("hidden");
    });

    el.video.addEventListener("click", togglePlayPause);
    el.video.addEventListener("dblclick", () => el.ctrlFullscreen.click());
    el.videoContainer.addEventListener("mousemove", showControlsTemporarily);
    el.btnErrorBack.addEventListener("click", () => el.btnBackToGrid.click());

    el.btnUpNextPlay.addEventListener("click", () => {
      const ctx = state.currentMedia;
      cancelUpNext();
      if (ctx?.nextEp) playEpisode(ctx.show, ctx.nextEp);
    });
    el.btnUpNextCancel.addEventListener("click", cancelUpNext);

    // Control Buttons
    el.ctrlPlay.addEventListener("click", togglePlayPause);
    el.ctrlRew.addEventListener("click", () => seekRelative(-10));
    el.ctrlFwd.addEventListener("click", () => seekRelative(10));
    el.ctrlPrev.addEventListener("click", () => {
      const ctx = state.currentMedia;
      if (ctx?.prevEp) playEpisode(ctx.show, ctx.prevEp);
    });
    el.ctrlNext.addEventListener("click", () => {
      const ctx = state.currentMedia;
      if (ctx?.nextEp) playEpisode(ctx.show, ctx.nextEp);
    });
    el.btnNpPrev.addEventListener("click", () => el.ctrlPrev.click());
    el.btnNpNext.addEventListener("click", () => el.ctrlNext.click());

    el.seekBar.addEventListener("input", () => {
      const dur = el.video.duration || 0;
      if (!dur) return;
      el.video.currentTime = (Number(el.seekBar.value) / 1000) * dur;
      renderSubtitlesAtTime(el.video.currentTime);
    });
    el.seekBar.addEventListener("mousemove", (e) => {
      const dur = el.video.duration || 0;
      if (!dur) return;
      const rect = el.seekBar.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      el.seekTooltip.textContent = formatTime(ratio * dur);
      el.seekTooltip.style.left = `${ratio * 100}%`;
      el.seekTooltip.classList.remove("hidden");
    });
    el.seekBar.addEventListener("mouseleave", () => el.seekTooltip.classList.add("hidden"));

    el.ctrlMute.addEventListener("click", () => {
      el.video.muted = !el.video.muted;
      el.ctrlMute.textContent = el.video.muted || el.video.volume === 0 ? "🔇" : "🔊";
    });
    el.ctrlVolume.addEventListener("input", () => {
      el.video.volume = Number(el.ctrlVolume.value);
      el.video.muted = el.video.volume === 0;
      el.ctrlMute.textContent = el.video.muted ? "🔇" : "🔊";
    });

    el.ctrlSpeed.addEventListener("click", () => {
      state.speedIndex = (state.speedIndex + 1) % SPEED_STEPS.length;
      const rate = SPEED_STEPS[state.speedIndex];
      el.video.playbackRate = rate;
      el.ctrlSpeed.textContent = `${rate}x`;
    });

    el.ctrlSubsToggle.addEventListener("click", toggleSubtitlesQuick);
    el.ctrlSubsDrawer.addEventListener("click", () => togglePrefsDrawer());
    el.btnToggleSubPanel.addEventListener("click", () => togglePrefsDrawer());
    el.btnClosePrefs.addEventListener("click", () => togglePrefsDrawer(false));

    el.ctrlPip.addEventListener("click", async () => {
      if (document.pictureInPictureElement) {
        await document.exitPictureInPicture().catch(() => {});
      } else if (document.pictureInPictureEnabled) {
        await el.video.requestPictureInPicture().catch(() => {});
      }
    });

    el.ctrlFullscreen.addEventListener("click", async () => {
      if (document.fullscreenElement === el.videoContainer) {
        await document.exitFullscreen().catch(() => {});
      } else {
        await el.videoContainer.requestFullscreen().catch(() => {});
      }
    });

    // Subtitle Preferences Controls
    el.subTrackSelect.addEventListener("change", async () => {
      const trackId = el.subTrackSelect.value;
      await selectSubtitleTrack(trackId);
      if (state.currentMedia) {
        const prefs = getPrefsForKey(state.currentMedia.prefsKey);
        prefs.subtitles.enabled = Boolean(trackId);
        el.prefSubEnabled.checked = prefs.subtitles.enabled;
        // Also learn preferred language when user picks a track!
        if (trackId && trackId !== "__custom__") {
          const track = (state.currentMedia.item.subtitles || []).find((s) => s.id === trackId);
          if (track) {
            const suffix = track.is_forced ? ":forced" : track.is_sdh ? ":sdh" : "";
            const langKey = `${track.language}${suffix}`;
            prefs.subtitles.preferred_language = langKey;
            prefs.subtitles.preferred_label_pattern = track.label;
            populatePrefsPanel();
          }
        }
        maybeAutoSavePrefs();
      }
    });

    el.btnLoadExtSub.addEventListener("click", () => el.inputExtSub.click());
    el.inputExtSub.addEventListener("change", async (e) => {
      const file = (e.target.files || [])[0];
      e.target.value = "";
      if (!file) return;
      try {
        const buf = await file.arrayBuffer();
        const parsed = await apiJson("/api/subtitles/parse", {
          method: "POST",
          body: JSON.stringify({ filename: file.name, content_base64: arrayBufferToBase64(buf) }),
        });
        state.customSubTrack = { id: "__custom__", label: file.name, cues: parsed.cues || [] };
        populatePrefsPanel();
        await selectSubtitleTrack("__custom__");
        showToast(`Loaded "${file.name}" (${parsed.cue_count} cues).`, "success");
      } catch (err) {
        showToast(`Failed to parse subtitle: ${err.message}`, "error");
      }
    });

    el.prefSubEnabled.addEventListener("change", () => {
      if (!state.currentMedia) return;
      const prefs = getPrefsForKey(state.currentMedia.prefsKey);
      prefs.subtitles.enabled = el.prefSubEnabled.checked;
      applyShowPreferredSubtitle();
      maybeAutoSavePrefs();
    });

    el.prefSubLang.addEventListener("change", () => {
      if (!state.currentMedia) return;
      const prefs = getPrefsForKey(state.currentMedia.prefsKey);
      prefs.subtitles.preferred_language = el.prefSubLang.value;
      prefs.subtitles.preferred_label_pattern = el.prefSubLang.selectedOptions[0]?.textContent || "";
      if (prefs.subtitles.enabled) applyShowPreferredSubtitle();
      maybeAutoSavePrefs();
    });

    for (const btn of document.querySelectorAll("[data-delay-delta], [data-delay-reset]")) {
      btn.addEventListener("click", () => {
        if (btn.dataset.delayReset) {
          adjustSubtitleDelay(0, true);
        } else {
          adjustSubtitleDelay(Number(btn.dataset.delayDelta));
        }
      });
    }

    el.prefFontSize.addEventListener("input", () => {
      if (!state.currentMedia) return;
      const px = Number(el.prefFontSize.value);
      const prefs = getPrefsForKey(state.currentMedia.prefsKey);
      prefs.subtitles.style.font_size_px = px;
      el.prefFontSizeVal.textContent = `${px}px`;
      applySubtitleStyleToDOM();
      maybeAutoSavePrefs();
    });

    el.prefFontFamily.addEventListener("change", () => {
      if (!state.currentMedia) return;
      const prefs = getPrefsForKey(state.currentMedia.prefsKey);
      prefs.subtitles.style.font_family = el.prefFontFamily.value;
      applySubtitleStyleToDOM();
      maybeAutoSavePrefs();
    });

    for (const sw of el.prefColorSwatches.querySelectorAll(".swatch")) {
      sw.addEventListener("click", () => {
        if (!state.currentMedia) return;
        const prefs = getPrefsForKey(state.currentMedia.prefsKey);
        prefs.subtitles.style.color = sw.dataset.color;
        for (const s of el.prefColorSwatches.querySelectorAll(".swatch")) {
          s.classList.toggle("active", s === sw);
        }
        applySubtitleStyleToDOM();
        maybeAutoSavePrefs();
      });
    }

    el.prefBgStyle.addEventListener("change", () => {
      if (!state.currentMedia) return;
      const prefs = getPrefsForKey(state.currentMedia.prefsKey);
      prefs.subtitles.style.background = el.prefBgStyle.value;
      applySubtitleStyleToDOM();
      maybeAutoSavePrefs();
    });

    el.prefEdgeStyle.addEventListener("change", () => {
      if (!state.currentMedia) return;
      const prefs = getPrefsForKey(state.currentMedia.prefsKey);
      prefs.subtitles.style.edge_style = el.prefEdgeStyle.value;
      applySubtitleStyleToDOM();
      maybeAutoSavePrefs();
    });

    el.prefBottomOffset.addEventListener("input", () => {
      if (!state.currentMedia) return;
      const pct = Number(el.prefBottomOffset.value);
      const prefs = getPrefsForKey(state.currentMedia.prefsKey);
      prefs.subtitles.style.bottom_offset_pct = pct;
      el.prefBottomOffsetVal.textContent = `${pct}%`;
      applySubtitleStyleToDOM();
      maybeAutoSavePrefs();
    });

    el.btnSavePrefsFolder.addEventListener("click", () => persistPreferences(true));

    el.btnBindShowFolder.addEventListener("click", async () => {
      if (!state.currentMedia) return;
      try {
        const res = await apiJson("/api/library/pick-folder", {
          method: "POST",
          body: JSON.stringify({ mode: "bind_show", show_key: state.currentMedia.prefsKey }),
        });
        if (!res.cancelled && res.picked_path) {
          state.explicitDiskDirs.set(state.currentMedia.prefsKey, res.picked_path);
          populatePrefsPanel();
          await persistPreferences(true);
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    el.btnDownloadPrefs.addEventListener("click", () => {
      if (!state.currentMedia) return;
      const prefs = getPrefsForKey(state.currentMedia.prefsKey);
      const blob = new Blob([JSON.stringify(prefs, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = PREFS_FILENAME;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });

    // Keyboard shortcuts while in player view
    window.addEventListener("keydown", (e) => {
      if (state.view !== "player") return;
      const tag = document.activeElement?.tagName?.toLowerCase();
      if (tag === "input" || tag === "select" || tag === "textarea") {
        if (document.activeElement.type !== "range") return;
      }

      switch (e.key.toLowerCase()) {
        case " ":
        case "k":
          e.preventDefault();
          togglePlayPause();
          break;
        case "arrowleft":
        case "j":
          e.preventDefault();
          seekRelative(e.key.toLowerCase() === "j" ? -10 : -5);
          break;
        case "arrowright":
        case "l":
          e.preventDefault();
          seekRelative(e.key.toLowerCase() === "l" ? 10 : 5);
          break;
        case "f":
          e.preventDefault();
          el.ctrlFullscreen.click();
          break;
        case "m":
          e.preventDefault();
          el.ctrlMute.click();
          break;
        case "c":
          e.preventDefault();
          toggleSubtitlesQuick();
          break;
        case "[":
          e.preventDefault();
          adjustSubtitleDelay(-0.1);
          break;
        case "]":
          e.preventDefault();
          adjustSubtitleDelay(0.1);
          break;
        case "n":
          if (state.currentMedia?.nextEp) {
            e.preventDefault();
            playEpisode(state.currentMedia.show, state.currentMedia.nextEp);
          }
          break;
        case "p":
          if (state.currentMedia?.prevEp) {
            e.preventDefault();
            playEpisode(state.currentMedia.show, state.currentMedia.prevEp);
          }
          break;
      }
    });
  }

  // ---------- Bootstrap ----------
  async function init() {
    bindEvents();

    // Load Python-linked library folders
    try {
      await refreshDiskLibrary();
    } catch (_) {}

    // Restore saved FileSystemDirectoryHandles from IndexedDB
    const savedRoots = await loadHandlesFromIdb();
    for (const saved of savedRoots) {
      if (!saved.dirHandle) continue;
      try {
        const perm = await saved.dirHandle.queryPermission({ mode: "read" });
        if (perm === "granted") {
          const entries = await walkDirectoryHandle(saved.dirHandle, saved.rootId, saved.rootName, "", "auto", []);
          state.browserRoots.push({
            rootId: saved.rootId,
            rootName: saved.rootName,
            dirHandle: saved.dirHandle,
            entries,
            needsPermission: false,
          });
        } else {
          state.browserRoots.push({
            rootId: saved.rootId,
            rootName: saved.rootName,
            dirHandle: saved.dirHandle,
            entries: [],
            needsPermission: true,
          });
        }
      } catch (_) {}
    }

    await rebuildAndRender();
  }

  init();
})();
