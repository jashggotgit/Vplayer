(() => {
  "use strict";

  const PREFS_FILE = "vplayer_prefs.json";
  const VIDEO_EXTS = new Set([".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".ogv"]);
  const SUB_EXTS = new Set([".srt", ".vtt", ".ass", ".ssa"]);
  const $ = (id) => document.getElementById(id);

  // App state
  const state = {
    tab: "tv",             // "tv" | "movies"
    view: "grid",          // "grid" | "show" | "player"
    showKey: null,
    seasonNum: null,
    browserRoots: [],      // [{ rootId, rootName, kind, dirHandle, fileHandles, entries, needsPermission, snapshotOnly }]
    files: new Map(),      // fileId -> { fileHandle, fileObj, rootId, relPath, needsPermission, snapshotOnly }
    overrides: new Map(),  // `${rootId}/${relPath}` -> "tv" | "movie"
    explicitDirs: new Map(),
    diskLib: { tv_shows: [], movies: [], linked_folders: [], disk_prefs: {}, cached_prefs: {} },
    browserLib: { tv_shows: [], movies: [] },
    shows: [],
    movies: [],
    prefs: new Map(),      // key -> prefs object
    playing: null,         // { type, key, item, show, prevEp, nextEp }
    videoUrl: null,
    subUrl: null,
    customSub: null,       // { name, base64 }
    dragDepth: 0,
  };

  // ---------- Small Helpers ----------
  const extOf = (name) => (name.includes(".") ? "." + name.split(".").pop().toLowerCase() : "");
  const fmtSize = (b) => (!b ? "" : b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round(b / 1e6)} MB`);

  async function api(url, body = null) {
    const opts = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function toBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    }
    return btoa(bin);
  }

  function defaultPrefs(title = "") {
    return {
      show_title: title,
      subtitles: { enabled: true, language: "auto", delay: 0, size: 22, color: "#ffffff", bg: "rgba(0, 0, 0, 0.72)" },
      playback: { last_episode: null, watched: {} },
    };
  }

  function getPrefs(key, title = "") {
    if (!state.prefs.has(key)) {
      let saved = null;
      try { saved = JSON.parse(localStorage.getItem(`vp_prefs::${key}`)); } catch (_) {}
      const p = defaultPrefs(title);
      if (saved?.subtitles) Object.assign(p.subtitles, saved.subtitles);
      if (saved?.playback) Object.assign(p.playback, saved.playback);
      state.prefs.set(key, p);
    }
    return state.prefs.get(key);
  }

  // ---------- IndexedDB (keeps dropped folders/files across restarts) ----------
  function openDB() {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open("vplayer_simple_db", 1);
      req.onupgradeneeded = () => req.result.createObjectStore("roots", { keyPath: "rootId" });
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async function idbSave(record) {
    const db = await openDB().catch(() => null);
    if (!db) return;
    const item = {
      rootId: record.rootId, rootName: record.rootName, kind: record.kind,
      dirHandle: record.dirHandle || null, fileHandles: record.fileHandles || null, entries: record.entries || [],
    };
    await new Promise((res) => {
      const tx = db.transaction("roots", "readwrite");
      tx.objectStore("roots").put(item);
      tx.oncomplete = res;
      tx.onerror = res;
    });
  }

  async function idbAll() {
    const db = await openDB().catch(() => null);
    if (!db) return [];
    return await new Promise((res) => {
      const req = db.transaction("roots").objectStore("roots").getAll();
      req.onsuccess = () => res(req.result || []);
      req.onerror = () => res([]);
    });
  }

  async function idbDelete(rootId) {
    const db = await openDB().catch(() => null);
    if (!db) return;
    await new Promise((res) => {
      const tx = db.transaction("roots", "readwrite");
      tx.objectStore("roots").delete(rootId);
      tx.oncomplete = res;
      tx.onerror = res;
    });
  }

  async function saveSessionToPython() {
    try {
      await api("/api/session", {
        roots: state.browserRoots.map((r) => ({ rootId: r.rootId, rootName: r.rootName, kind: r.kind, entries: r.entries })),
        overrides: Object.fromEntries(state.overrides),
        explicit_dirs: Object.fromEntries(state.explicitDirs),
      });
    } catch (_) {}
  }

  // ---------- Walking Dropped Folders & Files ----------
  async function walkDirHandle(dirHandle, rootId, rootName, prefix = "", force = "auto", out = []) {
    for await (const [name, handle] of dirHandle.entries()) {
      if (name.startsWith(".") && name.toLowerCase() !== PREFS_FILE) continue;
      const rel = prefix ? `${prefix}/${name}` : name;
      if (handle.kind === "directory") {
        await walkDirHandle(handle, rootId, rootName, rel, force, out);
      } else {
        const ext = extOf(name);
        if (name.toLowerCase() !== PREFS_FILE && !VIDEO_EXTS.has(ext) && !SUB_EXTS.has(ext)) continue;
        const file = await handle.getFile();
        const id = `bh_${rootId}_${rel}`;
        state.files.set(id, { fileHandle: handle, fileObj: null, rootId, relPath: rel });
        out.push({ id, root_id: rootId, root_name: rootName, rel_path: rel, name, size: file.size, force_type: force });
      }
    }
    return out;
  }

  async function walkWebkitEntry(entry, rootId, rootName, prefix = "", force = "auto", out = []) {
    if (entry.isDirectory) {
      const reader = entry.createReader();
      const children = await new Promise((res) => {
        const all = [];
        const step = () => reader.readEntries((b) => (b.length ? (all.push(...b), step()) : res(all)));
        step();
      });
      for (const child of children) {
        const rel = prefix ? `${prefix}/${child.name}` : child.name;
        await walkWebkitEntry(child, rootId, rootName, rel, force, out);
      }
    } else if (entry.isFile) {
      const ext = extOf(entry.name);
      if (entry.name.toLowerCase() !== PREFS_FILE && !VIDEO_EXTS.has(ext) && !SUB_EXTS.has(ext)) return out;
      const file = await new Promise((res) => entry.file(res));
      const rel = prefix || entry.name;
      const id = `be_${rootId}_${rel}`;
      state.files.set(id, { fileHandle: null, fileObj: file, rootId, relPath: rel });
      out.push({ id, root_id: rootId, root_name: rootName, rel_path: rel, name: entry.name, size: file.size, force_type: force });
    }
    return out;
  }

  async function addDirHandle(dirHandle, force = "auto") {
    let existing = null;
    for (const r of state.browserRoots) {
      if (r.dirHandle && await r.dirHandle.isSameEntry?.(dirHandle).catch(() => false)) { existing = r; break; }
      if (r.rootName === dirHandle.name && r.snapshotOnly) { existing = r; break; }
    }
    const rootId = existing ? existing.rootId : `b_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const entries = await walkDirHandle(dirHandle, rootId, dirHandle.name, "", force, []);
    if (!entries.length) return 0;

    const rec = { rootId, rootName: dirHandle.name, kind: "directory", dirHandle, fileHandles: null, entries, needsPermission: false, snapshotOnly: false };
    if (existing) state.browserRoots[state.browserRoots.indexOf(existing)] = rec;
    else state.browserRoots.push(rec);
    await idbSave(rec);
    return entries.length;
  }

  async function addLooseHandles(entries, handlesMap) {
    let root = state.browserRoots.find((r) => r.rootId === "loose_handles");
    if (!root) {
      root = { rootId: "loose_handles", rootName: "Loose Files", kind: "loose_handles", dirHandle: null, fileHandles: {}, entries: [], needsPermission: false, snapshotOnly: false };
      state.browserRoots.push(root);
    }
    Object.assign(root.fileHandles, handlesMap);
    for (const e of entries) {
      const i = root.entries.findIndex((x) => x.name === e.name && x.size === e.size);
      if (i >= 0) root.entries[i] = e;
      else root.entries.push(e);
    }
    await idbSave(root);
  }

  async function handleDrop(e, force = "auto") {
    const items = [...(e.dataTransfer?.items || [])];
    const hasFSA = items.some((i) => typeof i.getAsFileSystemHandle === "function");
    // Must grab handles/entries synchronously before any await
    const fsaPromises = hasFSA ? items.filter((i) => i.kind === "file").map((i) => i.getAsFileSystemHandle()) : null;
    const webkitEntries = !fsaPromises ? items.map((i) => i.webkitGetAsEntry?.()).filter(Boolean) : null;

    let count = 0;
    if (fsaPromises?.length) {
      const handles = (await Promise.all(fsaPromises)).filter(Boolean);
      const loose = [], looseHandles = {};
      for (const h of handles) {
        if (h.kind === "directory") {
          count += await addDirHandle(h, force);
        } else if (VIDEO_EXTS.has(extOf(h.name)) || SUB_EXTS.has(extOf(h.name))) {
          const f = await h.getFile();
          const id = `bh_loose_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
          state.files.set(id, { fileHandle: h, fileObj: null, rootId: "loose_handles" });
          looseHandles[id] = h;
          loose.push({ id, root_id: "loose_handles", root_name: "", rel_path: h.name, name: h.name, size: f.size, force_type: force });
        }
      }
      if (loose.length) {
        await addLooseHandles(loose, looseHandles);
        count += loose.length;
      }
    } else if (webkitEntries?.length) {
      for (const entry of webkitEntries) {
        if (entry.isDirectory) {
          const rootId = `b_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
          const entries = await walkWebkitEntry(entry, rootId, entry.name, "", force, []);
          if (entries.length) {
            const rec = { rootId, rootName: entry.name, kind: "snapshot", dirHandle: null, fileHandles: null, entries, needsPermission: false, snapshotOnly: false };
            state.browserRoots.push(rec);
            await idbSave(rec);
            count += entries.length;
          }
        }
      }
    }

    if (count > 0) {
      await saveSessionToPython();
      await rebuildLibrary(true);
    }
  }

  async function ingestFileList(fileList) {
    const groups = new Map();
    for (const file of fileList) {
      const ext = extOf(file.name);
      if (file.name.toLowerCase() !== PREFS_FILE && !VIDEO_EXTS.has(ext) && !SUB_EXTS.has(ext)) continue;
      const parts = (file.webkitRelativePath || "").split("/").filter(Boolean);
      const rootName = parts.length > 1 ? parts[0] : "Loose Files";
      const rel = parts.length > 1 ? parts.slice(1).join("/") : file.name;
      if (!groups.has(rootName)) groups.set(rootName, { rootId: `bf_${Date.now()}_${groups.size}`, rootName: parts.length > 1 ? rootName : "", entries: [] });
      const g = groups.get(rootName);
      const id = `bf_${g.rootId}_${rel}`;
      state.files.set(id, { fileHandle: null, fileObj: file, rootId: g.rootId });
      g.entries.push({ id, root_id: g.rootId, root_name: g.rootName, rel_path: rel, name: file.name, size: file.size, force_type: "auto" });
    }
    for (const [name, g] of groups) {
      const rec = { rootId: g.rootId, rootName: name, kind: "snapshot", dirHandle: null, fileHandles: null, entries: g.entries, needsPermission: false, snapshotOnly: false };
      state.browserRoots.push(rec);
      await idbSave(rec);
    }
    if (groups.size) {
      await saveSessionToPython();
      await rebuildLibrary(true);
    }
  }

  // ---------- Organize & Merge Disk + Browser Libraries ----------
  async function loadBrowserFolderPrefs(items, isShows) {
    for (const item of items) {
      const refs = isShows ? (item.folder_refs || []) : (item.folder_ref ? [item.folder_ref] : []);
      const key = isShows ? item.key : `movie::${item.id}`;
      if (!isShows) item.prefsKey = key;
      for (const ref of refs) {
        const acc = ref.prefs_file ? state.files.get(ref.prefs_file.id) : null;
        const file = acc?.fileObj || (acc?.fileHandle && !acc.needsPermission ? await acc.fileHandle.getFile().catch(() => null) : null);
        if (file) {
          try {
            const data = JSON.parse(await file.text());
            const merged = defaultPrefs(item.title);
            if (data.subtitles) Object.assign(merged.subtitles, data.subtitles);
            if (data.playback) Object.assign(merged.playback, data.playback);
            state.prefs.set(key, merged);
            break;
          } catch (_) {}
        }
      }
    }
  }

  async function refreshDisk() {
    state.diskLib = await api("/api/library");
    const dp = state.diskLib.disk_prefs || {};
    const cp = state.diskLib.cached_prefs || {};
    for (const s of state.diskLib.tv_shows || []) {
      const diskPref = (s.folder_refs || []).map((r) => dp[`${r.root_id}::${r.rel_dir || ""}`]).find(Boolean);
      const raw = diskPref || cp[s.key];
      if (raw) {
        const p = defaultPrefs(s.title);
        if (raw.subtitles) Object.assign(p.subtitles, raw.subtitles);
        if (raw.playback) Object.assign(p.playback, raw.playback);
        state.prefs.set(s.key, p);
      }
    }
  }

  async function rebuildLibrary(autoTab = false) {
    const allEntries = [];
    for (const r of state.browserRoots) {
      for (const e of r.entries || []) {
        const ov = state.overrides.get(`${e.root_id}/${e.rel_path}`);
        allEntries.push(ov ? { ...e, force_type: ov } : e);
      }
    }
    state.browserLib = allEntries.length ? await api("/api/sort", { files: allEntries }) : { tv_shows: [], movies: [] };
    for (const s of state.browserLib.tv_shows || []) {
      if (state.browserLib.cached_prefs?.[s.key] && !state.prefs.has(s.key)) {
        const p = defaultPrefs(s.title);
        Object.assign(p.subtitles, state.browserLib.cached_prefs[s.key].subtitles || {});
        state.prefs.set(s.key, p);
      }
    }
    await loadBrowserFolderPrefs(state.browserLib.tv_shows || [], true);
    await loadBrowserFolderPrefs(state.browserLib.movies || [], false);

    // Merge shows by key
    const showMap = new Map();
    for (const [src, list] of [["disk", state.diskLib.tv_shows || []], ["browser", state.browserLib.tv_shows || []]]) {
      for (const s of list) {
        const clone = { ...s, seasons: s.seasons.map((sn) => ({ ...sn, episodes: sn.episodes.map((ep) => ({ ...ep, src })) })) };
        if (!showMap.has(s.key)) {
          showMap.set(s.key, clone);
        } else {
          const cur = showMap.get(s.key);
          cur.folder_refs = [...cur.folder_refs, ...clone.folder_refs];
          for (const sn of clone.seasons) {
            const target = cur.seasons.find((x) => x.season === sn.season);
            if (!target) cur.seasons.push(sn);
            else target.episodes = [...target.episodes, ...sn.episodes].sort((a, b) => a.episode - b.episode);
          }
          cur.seasons.sort((a, b) => a.season - b.season);
          cur.season_count = cur.seasons.length;
          cur.episode_count = cur.seasons.reduce((n, x) => n + x.episodes.length, 0);
        }
      }
    }
    state.shows = [...showMap.values()].sort((a, b) => a.title.localeCompare(b.title));
    state.movies = [
      ...(state.diskLib.movies || []).map((m) => ({ ...m, src: "disk", prefsKey: `movie::${m.id}` })),
      ...(state.browserLib.movies || []).map((m) => ({ ...m, src: "browser", prefsKey: `movie::${m.id}` })),
    ].sort((a, b) => a.title.localeCompare(b.title));

    if (autoTab && state.view !== "player") {
      if (state.tab === "tv" && !state.shows.length && state.movies.length) state.tab = "movies";
      if (state.tab === "movies" && !state.movies.length && state.shows.length) state.tab = "tv";
    }
    render();
  }

  // ---------- Rendering ----------
  function render() {
    $("count-tv").textContent = state.shows.length;
    $("count-movies").textContent = state.movies.length;
    $("tab-tv").classList.toggle("active", state.tab === "tv");
    $("tab-movies").classList.toggle("active", state.tab === "movies");

    // Sidebar folder chips
    const fl = $("folder-list");
    fl.replaceChildren();
    for (const f of state.diskLib.linked_folders || []) {
      const chip = document.createElement("div");
      chip.className = "folder-chip";
      chip.innerHTML = `<span title="">📁 </span><button title="Unlink">✕</button>`;
      chip.querySelector("span").textContent = `📁 ${f.name}`;
      chip.querySelector("span").title = f.path;
      chip.querySelector("button").onclick = async () => {
        await api("/api/remove-folder", { root_id: f.root_id });
        await refreshDisk();
        await rebuildLibrary();
      };
      fl.appendChild(chip);
    }
    for (const r of state.browserRoots) {
      const chip = document.createElement("div");
      chip.className = "folder-chip";
      const icon = r.snapshotOnly ? "🗂" : r.needsPermission ? "🔒" : "📂";
      chip.innerHTML = `<span></span><button title="Remove">✕</button>`;
      chip.querySelector("span").textContent = `${icon} ${r.rootName}`;
      chip.querySelector("button").onclick = async () => {
        state.browserRoots = state.browserRoots.filter((x) => x.rootId !== r.rootId);
        await idbDelete(r.rootId);
        await saveSessionToPython();
        await rebuildLibrary();
      };
      fl.appendChild(chip);
    }

    const locked = state.browserRoots.filter((r) => r.needsPermission).length;
    const snapshots = state.browserRoots.filter((r) => r.snapshotOnly).length;
    $("btn-unlock-sidebar").classList.toggle("hidden", locked === 0);
    $("btn-clear-dropped").classList.toggle("hidden", state.browserRoots.length === 0);

    // Restore banner
    const banner = $("restore-banner");
    if (state.view === "player" || (!locked && !snapshots)) {
      banner.classList.add("hidden");
    } else if (locked) {
      banner.classList.remove("hidden");
      $("banner-title").textContent = `Restored ${locked} folder(s) from your previous session`;
      $("banner-desc").textContent = "Click Unlock Playback Access (or press Play on any item) to grant browser permission.";
      $("btn-banner-unlock").classList.remove("hidden");
      $("btn-banner-link").classList.add("hidden");
    } else {
      banner.classList.remove("hidden");
      $("banner-title").textContent = "Restored previous session list";
      $("banner-desc").textContent = "Re-drop folders or click Link Local Path so videos stay playable across restarts.";
      $("btn-banner-unlock").classList.add("hidden");
      $("btn-banner-link").classList.remove("hidden");
    }

    // Views
    ["view-empty", "view-tv", "view-show", "view-movies", "view-player"].forEach((id) => $(id).classList.add("hidden"));
    $("btn-back").classList.toggle("hidden", state.view === "grid");

    if (state.view === "player" && state.playing) {
      $("view-player").classList.remove("hidden");
      $("page-title").textContent = state.playing.type === "episode" ? state.playing.show.title : state.playing.item.title;
      return;
    }

    if (!state.shows.length && !state.movies.length) {
      $("view-empty").classList.remove("hidden");
      $("page-title").textContent = state.tab === "tv" ? "TV Shows" : "Movies";
      return;
    }

    const q = $("search-box").value.trim().toLowerCase();
    if (state.tab === "tv") {
      if (state.view === "show" && state.showKey) {
        const show = state.shows.find((s) => s.key === state.showKey);
        if (show) {
          $("view-show").classList.remove("hidden");
          $("page-title").textContent = show.title;
          renderShow(show);
          return;
        }
      }
      state.view = "grid";
      $("view-tv").classList.remove("hidden");
      $("page-title").textContent = "TV Shows";
      renderShowsGrid(state.shows.filter((s) => !q || s.title.toLowerCase().includes(q)));
    } else {
      state.view = "grid";
      $("view-movies").classList.remove("hidden");
      $("page-title").textContent = "Movies";
      renderMoviesGrid(state.movies.filter((m) => !q || m.title.toLowerCase().includes(q)));
    }
  }

  function renderShowsGrid(shows) {
    const grid = $("view-tv");
    grid.replaceChildren();
    for (const show of shows) {
      const card = document.createElement("div");
      card.className = "card media-card";
      const hasSaved = (show.folder_refs || []).some((r) => r.prefs_file || state.diskLib.disk_prefs?.[`${r.root_id}::${r.rel_dir || ""}`]);

      const poster = document.createElement("div");
      poster.className = "poster";
      poster.onclick = () => { state.view = "show"; state.showKey = show.key; state.seasonNum = show.seasons[0]?.season ?? null; render(); };
      const pt = document.createElement("div");
      pt.className = "poster-title";
      pt.textContent = show.title.slice(0, 2).toUpperCase();
      const pills = document.createElement("div");
      pills.className = "row-gap";
      pills.innerHTML = `<span class="pill">${show.season_count}S · ${show.episode_count}E</span>` + (hasSaved ? `<span class="pill green">Subs Saved</span>` : "");
      poster.append(pt, pills);

      const body = document.createElement("div");
      body.className = "card-body";
      const title = document.createElement("div");
      title.className = "card-title";
      title.textContent = show.title;
      title.onclick = poster.onclick;
      const btn = document.createElement("button");
      btn.className = "btn primary small";
      btn.textContent = "Open Show";
      btn.onclick = poster.onclick;
      body.append(title, btn);

      card.append(poster, body);
      grid.appendChild(card);
    }
  }

  function renderShow(show) {
    const header = $("show-header");
    header.replaceChildren();
    const left = document.createElement("div");
    const h2 = document.createElement("h2");
    h2.textContent = show.title;
    const sub = document.createElement("div");
    sub.className = "muted";
    sub.textContent = `${show.season_count} season(s) · ${show.episode_count} episode(s)`;
    left.append(h2, sub);

    const right = document.createElement("div");
    right.className = "row-gap";
    const moveBtn = document.createElement("button");
    moveBtn.className = "btn small";
    moveBtn.textContent = "Move to Movies";
    moveBtn.onclick = () => reclassify(show.seasons.flatMap((s) => s.episodes), "movie");
    right.appendChild(moveBtn);
    header.append(left, right);

    const tabs = $("season-tabs");
    tabs.replaceChildren();
    if (!show.seasons.some((s) => s.season === state.seasonNum)) state.seasonNum = show.seasons[0]?.season ?? null;
    for (const sn of show.seasons) {
      const b = document.createElement("button");
      b.className = `btn small ${sn.season === state.seasonNum ? "primary" : ""}`;
      b.textContent = `${sn.label} (${sn.episodes.length})`;
      b.onclick = () => { state.seasonNum = sn.season; renderShow(show); };
      tabs.appendChild(b);
    }

    const list = $("episode-list");
    list.replaceChildren();
    const active = show.seasons.find((s) => s.season === state.seasonNum);
    for (const ep of active?.episodes || []) {
      const row = document.createElement("div");
      row.className = "card episode-row";
      row.onclick = () => startPlay("episode", show.key, ep, show);

      const code = document.createElement("div");
      code.className = "ep-code";
      code.textContent = ep.episode_code;

      const info = document.createElement("div");
      const name = document.createElement("div");
      name.textContent = ep.title;
      const meta = document.createElement("div");
      meta.className = "muted";
      meta.textContent = `${fmtSize(ep.size)}${ep.subtitles.length ? ` · ${ep.subtitles.length} sub(s)` : ""}`;
      info.append(name, meta);

      const playBtn = document.createElement("button");
      playBtn.className = "btn small";
      playBtn.textContent = "▶ Play";
      row.append(code, info, playBtn);
      list.appendChild(row);
    }
  }

  function renderMoviesGrid(movies) {
    const grid = $("view-movies");
    grid.replaceChildren();
    for (const m of movies) {
      const card = document.createElement("div");
      card.className = "card media-card";

      const poster = document.createElement("div");
      poster.className = "poster";
      poster.onclick = () => startPlay("movie", m.prefsKey, m, null);
      const pt = document.createElement("div");
      pt.className = "poster-title";
      pt.textContent = m.title.slice(0, 2).toUpperCase();
      const pills = document.createElement("div");
      pills.className = "row-gap";
      pills.innerHTML = (m.year ? `<span class="pill">${m.year}</span>` : "") + (m.subtitles.length ? `<span class="pill">${m.subtitles.length} CC</span>` : "");
      poster.append(pt, pills);

      const body = document.createElement("div");
      body.className = "card-body";
      const title = document.createElement("div");
      title.className = "card-title";
      title.textContent = m.title;
      title.onclick = poster.onclick;

      const actions = document.createElement("div");
      actions.className = "row-gap";
      const play = document.createElement("button");
      play.className = "btn primary small";
      play.textContent = "▶ Play";
      play.style.flex = "1";
      play.onclick = poster.onclick;
      const move = document.createElement("button");
      move.className = "btn small";
      move.textContent = "→ TV";
      move.onclick = () => reclassify([m], "tv");
      actions.append(play, move);

      body.append(title, actions);
      card.append(poster, body);
      grid.appendChild(card);
    }
  }

  async function reclassify(items, targetType) {
    let browserChanged = false;
    for (const it of items) {
      const key = `${it.root_id}/${it.rel_path}`;
      if (it.src === "disk") await api("/api/override", { item_key: key, force_type: targetType });
      else { state.overrides.set(key, targetType); browserChanged = true; }
    }
    if (browserChanged) await saveSessionToPython();
    await refreshDisk();
    state.tab = targetType === "tv" ? "tv" : "movies";
    state.view = "grid";
    await rebuildLibrary();
  }

  // ---------- Permission Unlock & Playback ----------
  async function resolveHandlePath(dirHandle, relPath) {
    const parts = relPath.split("/").filter(Boolean);
    let cur = dirHandle;
    for (let i = 0; i < parts.length - 1; i++) cur = await cur.getDirectoryHandle(parts[i]);
    return await cur.getFileHandle(parts[parts.length - 1]);
  }

  async function ensurePlayable(item) {
    if (item.src === "disk") return true;
    const acc = state.files.get(item.id);
    if (acc && !acc.needsPermission && (acc.fileObj || acc.fileHandle)) return true;

    const root = state.browserRoots.find((r) => r.rootId === item.root_id);
    if (root?.dirHandle) {
      let perm = await root.dirHandle.requestPermission({ mode: "readwrite" }).catch(() => "denied");
      if (perm !== "granted") perm = await root.dirHandle.requestPermission({ mode: "read" }).catch(() => "denied");
      if (perm !== "granted") throw new Error("Browser permission was denied.");

      const fh = await resolveHandlePath(root.dirHandle, item.rel_path);
      state.files.set(item.id, { fileHandle: fh, fileObj: null, rootId: root.rootId, relPath: item.rel_path });
      for (const sub of item.subtitles || []) {
        const sh = await resolveHandlePath(root.dirHandle, sub.rel_path).catch(() => null);
        if (sh) state.files.set(sub.id, { fileHandle: sh, fileObj: null, rootId: root.rootId, relPath: sub.rel_path });
      }
      root.needsPermission = false;
      walkDirHandle(root.dirHandle, root.rootId, root.rootName, "", "auto", []).then((entries) => {
        root.entries = entries;
        idbSave(root);
        saveSessionToPython();
      }).catch(() => {});
      return true;
    }
    if (acc?.fileHandle) {
      const perm = await acc.fileHandle.requestPermission({ mode: "read" }).catch(() => "denied");
      if (perm === "granted") { acc.needsPermission = false; return true; }
      throw new Error("Permission was denied for this file.");
    }
    throw new Error("This file was restored from a session snapshot. Re-drop the folder or Link Local Path to play.");
  }

  async function unlockAllFolders() {
    for (const r of state.browserRoots) {
      if (!r.needsPermission) continue;
      if (r.dirHandle) {
        let perm = await r.dirHandle.requestPermission({ mode: "readwrite" }).catch(() => "denied");
        if (perm !== "granted") perm = await r.dirHandle.requestPermission({ mode: "read" }).catch(() => "denied");
        if (perm === "granted") {
          r.entries = await walkDirHandle(r.dirHandle, r.rootId, r.rootName, "", "auto", []);
          r.needsPermission = false;
          await idbSave(r);
        }
      } else if (r.fileHandles) {
        let locked = false;
        for (const [id, fh] of Object.entries(r.fileHandles)) {
          const p = await fh.requestPermission({ mode: "read" }).catch(() => "denied");
          if (p === "granted") state.files.get(id).needsPermission = false;
          else locked = true;
        }
        r.needsPermission = locked;
      }
    }
    await saveSessionToPython();
    await rebuildLibrary();
  }

  async function startPlay(type, key, item, show) {
    let prevEp = null, nextEp = null;
    if (type === "episode" && show) {
      const flat = show.seasons.flatMap((s) => s.episodes);
      const i = flat.findIndex((e) => e.id === item.id);
      prevEp = i > 0 ? flat[i - 1] : null;
      nextEp = i >= 0 && i < flat.length - 1 ? flat[i + 1] : null;
    }

    state.playing = { type, key, item, show, prevEp, nextEp };
    state.customSub = null;
    state.view = "player";
    $("player-error").classList.add("hidden");
    render();

    $("np-kicker").textContent = type === "episode" ? `${show.title} · ${item.episode_code}` : "Movie";
    $("np-title").textContent = item.title;
    $("btn-prev-ep").classList.toggle("hidden", !prevEp);
    $("btn-next-ep").classList.toggle("hidden", !nextEp);

    if (state.videoUrl) { URL.revokeObjectURL(state.videoUrl); state.videoUrl = null; }

    try {
      await ensurePlayable(item);
      if (item.src === "disk") {
        $("video").src = `/api/stream?id=${encodeURIComponent(item.id)}`;
      } else {
        const acc = state.files.get(item.id);
        const file = acc.fileObj || await acc.fileHandle.getFile();
        state.videoUrl = URL.createObjectURL(file);
        $("video").src = state.videoUrl;
      }
      await setupSubtitles();
      $("video").play().catch(() => {});
    } catch (err) {
      $("player-error").textContent = err.message;
      $("player-error").classList.remove("hidden");
    }
  }

  // ---------- Subtitles & Saving Preferences in Show Folder ----------
  function applySubtitleCss() {
    const p = state.playing ? getPrefs(state.playing.key) : defaultPrefs();
    document.documentElement.style.setProperty("--sub-size", `${p.subtitles.size || 22}px`);
    document.documentElement.style.setProperty("--sub-color", p.subtitles.color || "#ffffff");
    document.documentElement.style.setProperty("--sub-bg", p.subtitles.bg || "rgba(0, 0, 0, 0.72)");
  }

  async function loadTrackVtt(trackId) {
    const video = $("video");
    for (const old of video.querySelectorAll("track")) old.remove();
    if (state.subUrl) { URL.revokeObjectURL(state.subUrl); state.subUrl = null; }
    if (!trackId || !state.playing) return;

    const p = getPrefs(state.playing.key);
    const delay = Number(p.subtitles.delay) || 0;
    let srcUrl = "";

    if (trackId === "__custom__" && state.customSub) {
      const res = await api("/api/subtitles.vtt", { filename: state.customSub.name, content_base64: state.customSub.base64, delay });
      state.subUrl = URL.createObjectURL(new Blob([res.vtt], { type: "text/vtt" }));
      srcUrl = state.subUrl;
    } else if (state.playing.item.src === "disk") {
      srcUrl = `/api/subtitles.vtt?id=${encodeURIComponent(trackId)}&delay=${delay}`;
    } else {
      const sub = (state.playing.item.subtitles || []).find((s) => s.id === trackId);
      const acc = state.files.get(trackId);
      const file = acc?.fileObj || (acc?.fileHandle && await acc.fileHandle.getFile().catch(() => null));
      if (!sub || !file) return;
      const res = await api("/api/subtitles.vtt", { filename: sub.name, content_base64: toBase64(await file.arrayBuffer()), delay });
      state.subUrl = URL.createObjectURL(new Blob([res.vtt], { type: "text/vtt" }));
      srcUrl = state.subUrl;
    }

    const track = document.createElement("track");
    track.kind = "subtitles";
    track.label = "Subtitles";
    track.default = true;
    track.src = srcUrl;
    video.appendChild(track);
    track.track.mode = "showing";
  }

  async function setupSubtitles() {
    const { type, key, item, show } = state.playing;
    const p = getPrefs(key, show ? show.title : item.title);
    const subs = item.subtitles || [];

    $("prefs-heading").textContent = type === "episode" ? `Subtitle Prefs: ${show.title}` : "Subtitle Prefs";
    $("prefs-scope").textContent = type === "episode" ? "Saved inside this TV show folder (vplayer_prefs.json)" : "";
    $("prefs-status").textContent = "";

    const selTrack = $("sel-track");
    selTrack.replaceChildren(new Option("Off", ""));
    for (const s of subs) selTrack.add(new Option(`${s.label} (${s.name})`, s.id));
    if (state.customSub) selTrack.add(new Option(`Loaded: ${state.customSub.name}`, "__custom__"));

    const selLang = $("sel-lang");
    selLang.replaceChildren(new Option("Auto (Best Match)", "auto"));
    const pool = type === "episode" ? show.seasons.flatMap((sn) => sn.episodes.flatMap((e) => e.subtitles)) : subs;
    const seen = new Set(["auto"]);
    for (const s of pool) {
      if (!seen.has(s.language)) { seen.add(s.language); selLang.add(new Option(s.label, s.language)); }
    }

    $("chk-sub-enabled").checked = p.subtitles.enabled !== false;
    selLang.value = seen.has(p.subtitles.language) ? p.subtitles.language : "auto";
    $("lbl-delay").textContent = `${p.subtitles.delay >= 0 ? "+" : ""}${Number(p.subtitles.delay).toFixed(1)}s`;
    $("rng-size").value = p.subtitles.size || 22;
    $("lbl-size").textContent = `${p.subtitles.size || 22}px`;
    $("sel-color").value = p.subtitles.color || "#ffffff";
    $("sel-bg").value = p.subtitles.bg || "rgba(0, 0, 0, 0.72)";
    applySubtitleCss();

    // Auto-select matching track
    let chosen = "";
    if (p.subtitles.enabled && subs.length) {
      const match = subs.find((s) => s.language === p.subtitles.language && !s.is_forced)
        || subs.find((s) => s.language === p.subtitles.language)
        || subs.find((s) => s.language === "en" && !s.is_forced)
        || subs[0];
      chosen = match.id;
    }
    selTrack.value = chosen;
    await loadTrackVtt(chosen);

    const refs = type === "episode" ? show.folder_refs : (item.folder_ref ? [item.folder_ref] : []);
    const hasDir = refs.some((r) => r.root_id.startsWith("disk_") || state.browserRoots.find((b) => b.rootId === r.root_id)?.dirHandle) || state.explicitDirs.has(key);
    $("btn-bind-folder").classList.toggle("hidden", hasDir);
  }

  async function savePrefsToShowFolder() {
    if (!state.playing) return;
    const { type, key, item, show } = state.playing;
    const p = getPrefs(key, show ? show.title : item.title);
    localStorage.setItem(`vp_prefs::${key}`, JSON.stringify(p));

    const refs = type === "episode" ? (show.folder_refs || []) : (item.folder_ref ? [item.folder_ref] : []);
    const savedAt = [];

    // 1. Write directly into dropped browser folder handle if available
    for (const ref of refs) {
      const root = state.browserRoots.find((r) => r.rootId === ref.root_id);
      if (!root?.dirHandle) continue;
      let targetDir = root.dirHandle;
      for (const part of (ref.rel_dir || "").split("/").filter(Boolean)) {
        targetDir = await targetDir.getDirectoryHandle(part).catch(() => null);
        if (!targetDir) break;
      }
      if (!targetDir) continue;
      const perm = await targetDir.requestPermission({ mode: "readwrite" }).catch(() => "denied");
      if (perm === "granted") {
        const fh = await targetDir.getFileHandle(PREFS_FILE, { create: true });
        const w = await fh.createWritable();
        await w.write(JSON.stringify(p, null, 2));
        await w.close();
        ref.prefs_file = { name: PREFS_FILE };
        savedAt.push(ref.folder_name || root.rootName);
      }
    }

    // 2. Also save via Python (writes directly to disk if folder is Python-linked/bound!)
    const res = await api("/api/prefs", {
      key, prefs: p, folder_refs: refs, explicit_dir: state.explicitDirs.get(key) || null,
    }).catch(() => ({ written_files: [] }));
    savedAt.push(...(res.written_files || []));

    $("prefs-status").textContent = savedAt.length
      ? `✓ Saved ${PREFS_FILE} inside: ${savedAt.join(", ")}`
      : "Saved in app cache (link folder via Python to write JSON into folder).";
  }

  // ---------- Events & Startup ----------
  function bindEvents() {
    $("tab-tv").onclick = () => { state.tab = "tv"; state.view = "grid"; render(); };
    $("tab-movies").onclick = () => { state.tab = "movies"; state.view = "grid"; render(); };
    $("btn-back").onclick = () => {
      if (state.view === "player") {
        $("video").pause();
        state.view = state.playing?.type === "episode" ? "show" : "grid";
      } else {
        state.view = "grid";
      }
      render();
    };
    $("search-box").oninput = () => { if (state.view === "player") state.view = "grid"; render(); };

    const pickFolder = async () => {
      if (window.showDirectoryPicker) {
        const dir = await window.showDirectoryPicker({ mode: "readwrite" }).catch(() => null);
        if (dir && await addDirHandle(dir)) {
          await saveSessionToPython();
          await rebuildLibrary(true);
        }
      } else {
        $("input-folder").click();
      }
    };
    $("btn-pick-folder").onclick = pickFolder;
    $("hero-folder").onclick = pickFolder;
    $("btn-pick-files").onclick = () => $("input-files").click();
    $("input-folder").onchange = (e) => { if (e.target.files.length) ingestFileList([...e.target.files]); e.target.value = ""; };
    $("input-files").onchange = (e) => { if (e.target.files.length) ingestFileList([...e.target.files]); e.target.value = ""; };

    $("btn-unlock-sidebar").onclick = unlockAllFolders;
    $("btn-banner-unlock").onclick = unlockAllFolders;
    $("btn-clear-dropped").onclick = async () => {
      state.browserRoots = [];
      state.files.clear();
      state.overrides.clear();
      const db = await openDB().catch(() => null);
      if (db) await new Promise((r) => { const tx = db.transaction("roots", "readwrite"); tx.objectStore("roots").clear(); tx.oncomplete = r; });
      await saveSessionToPython();
      await rebuildLibrary();
    };

    const openLink = () => { $("link-error").textContent = ""; $("link-modal").classList.remove("hidden"); };
    $("btn-link-path").onclick = openLink;
    $("hero-link").onclick = openLink;
    $("btn-banner-link").onclick = openLink;
    $("btn-cancel-link").onclick = () => $("link-modal").classList.add("hidden");
    $("btn-browse-native").onclick = async () => {
      try {
        const res = await api("/api/pick-folder", { mode: "link" });
        if (!res.cancelled) {
          await refreshDisk();
          await rebuildLibrary(true);
          $("link-modal").classList.add("hidden");
        }
      } catch (err) { $("link-error").textContent = err.message; }
    };
    $("btn-confirm-link").onclick = async () => {
      try {
        await api("/api/add-folder", { path: $("inp-path").value.trim() });
        await refreshDisk();
        await rebuildLibrary(true);
        $("inp-path").value = "";
        $("link-modal").classList.add("hidden");
      } catch (err) { $("link-error").textContent = err.message; }
    };

    // Drag & drop anywhere
    window.addEventListener("dragenter", (e) => {
      if (!e.dataTransfer?.types.includes("Files")) return;
      e.preventDefault();
      state.dragDepth += 1;
      $("drop-overlay").classList.remove("hidden");
    });
    window.addEventListener("dragover", (e) => {
      if (!e.dataTransfer?.types.includes("Files")) return;
      e.preventDefault();
      const z = e.target.closest?.(".drop-zone");
      document.querySelectorAll(".drop-zone").forEach((el) => el.classList.toggle("active", el === z));
    });
    window.addEventListener("dragleave", (e) => {
      if (!e.dataTransfer?.types.includes("Files")) return;
      state.dragDepth = Math.max(0, state.dragDepth - 1);
      if (state.dragDepth === 0 || !e.relatedTarget) {
        state.dragDepth = 0;
        $("drop-overlay").classList.add("hidden");
      }
    });
    window.addEventListener("drop", async (e) => {
      if (!e.dataTransfer?.types.includes("Files")) return;
      e.preventDefault();
      state.dragDepth = 0;
      $("drop-overlay").classList.add("hidden");
      const mode = e.target.closest?.(".drop-zone")?.dataset?.mode || "auto";
      await handleDrop(e, mode);
    });

    // Player & subtitle events
    $("btn-prev-ep").onclick = () => state.playing?.prevEp && startPlay("episode", state.playing.key, state.playing.prevEp, state.playing.show);
    $("btn-next-ep").onclick = () => state.playing?.nextEp && startPlay("episode", state.playing.key, state.playing.nextEp, state.playing.show);
    $("video").onended = () => {
      if ($("chk-autoplay").checked && state.playing?.nextEp) {
        startPlay("episode", state.playing.key, state.playing.nextEp, state.playing.show);
      }
    };

    $("sel-track").onchange = (e) => loadTrackVtt(e.target.value);
    $("btn-load-sub").onclick = () => $("input-sub").click();
    $("input-sub").onchange = async (e) => {
      const f = e.target.files[0];
      e.target.value = "";
      if (!f) return;
      state.customSub = { name: f.name, base64: toBase64(await f.arrayBuffer()) };
      const sel = $("sel-track");
      if (![...sel.options].some((o) => o.value === "__custom__")) sel.add(new Option(`Loaded: ${f.name}`, "__custom__"));
      sel.value = "__custom__";
      await loadTrackVtt("__custom__");
    };
    $("chk-sub-enabled").onchange = (e) => {
      if (!state.playing) return;
      getPrefs(state.playing.key).subtitles.enabled = e.target.checked;
      if (!e.target.checked) { $("sel-track").value = ""; loadTrackVtt(""); }
    };
    $("sel-lang").onchange = (e) => {
      if (!state.playing) return;
      getPrefs(state.playing.key).subtitles.language = e.target.value;
    };
    document.querySelectorAll("[data-delay]").forEach((btn) => {
      btn.onclick = () => {
        if (!state.playing) return;
        const subs = getPrefs(state.playing.key).subtitles;
        subs.delay = btn.dataset.delay === "reset" ? 0 : Math.round((subs.delay + Number(btn.dataset.delay)) * 10) / 10;
        $("lbl-delay").textContent = `${subs.delay >= 0 ? "+" : ""}${subs.delay.toFixed(1)}s`;
        if ($("sel-track").value) loadTrackVtt($("sel-track").value);
      };
    });
    $("rng-size").oninput = (e) => {
      if (!state.playing) return;
      getPrefs(state.playing.key).subtitles.size = Number(e.target.value);
      $("lbl-size").textContent = `${e.target.value}px`;
      applySubtitleCss();
    };
    $("sel-color").onchange = (e) => {
      if (!state.playing) return;
      getPrefs(state.playing.key).subtitles.color = e.target.value;
      applySubtitleCss();
    };
    $("sel-bg").onchange = (e) => {
      if (!state.playing) return;
      getPrefs(state.playing.key).subtitles.bg = e.target.value;
      applySubtitleCss();
    };
    $("btn-save-prefs").onclick = savePrefsToShowFolder;
    $("btn-bind-folder").onclick = async () => {
      if (!state.playing) return;
      const res = await api("/api/pick-folder", { mode: "bind" }).catch(() => null);
      if (res && !res.cancelled && res.path) {
        state.explicitDirs.set(state.playing.key, res.path);
        await saveSessionToPython();
        await savePrefsToShowFolder();
      }
    };
  }

  async function init() {
    bindEvents();
    await refreshDisk().catch(() => {});

    const session = state.diskLib.session || { roots: [], overrides: {}, explicit_dirs: {} };
    for (const [k, v] of Object.entries(session.overrides || {})) state.overrides.set(k, v);
    for (const [k, v] of Object.entries(session.explicit_dirs || {})) state.explicitDirs.set(k, v);

    const saved = await idbAll();
    const seenIds = new Set();

    for (const s of saved) {
      if (s.dirHandle) {
        const granted = (await s.dirHandle.queryPermission({ mode: "read" }).catch(() => "denied")) === "granted";
        const entries = granted ? await walkDirHandle(s.dirHandle, s.rootId, s.rootName, "", "auto", []) : (s.entries || []);
        if (!granted) entries.forEach((e) => state.files.set(e.id, { rootId: s.rootId, relPath: e.rel_path, needsPermission: true }));
        const rec = { ...s, kind: "directory", entries, needsPermission: !granted, snapshotOnly: false };
        state.browserRoots.push(rec);
        if (granted) await idbSave(rec);
        seenIds.add(s.rootId);
      } else if (s.kind === "loose_handles" && s.fileHandles) {
        let anyLocked = false;
        for (const e of s.entries || []) {
          const fh = s.fileHandles[e.id] || null;
          const granted = fh && (await fh.queryPermission({ mode: "read" }).catch(() => "denied")) === "granted";
          if (!granted) anyLocked = true;
          state.files.set(e.id, { fileHandle: fh, rootId: s.rootId, needsPermission: Boolean(fh && !granted), snapshotOnly: !fh });
        }
        state.browserRoots.push({ ...s, needsPermission: anyLocked, snapshotOnly: false });
        seenIds.add(s.rootId);
      } else if (s.entries?.length) {
        s.entries.forEach((e) => state.files.set(e.id, { rootId: s.rootId, snapshotOnly: true }));
        state.browserRoots.push({ ...s, kind: "snapshot", needsPermission: false, snapshotOnly: true });
        seenIds.add(s.rootId);
      }
    }

    // Fallback: restore any dropped session roots remembered by Python (e.g. different port)
    for (const r of session.roots || []) {
      if (!r?.rootId || seenIds.has(r.rootId) || !r.entries?.length) continue;
      r.entries.forEach((e) => state.files.set(e.id, { rootId: r.rootId, snapshotOnly: true }));
      state.browserRoots.push({ ...r, dirHandle: null, fileHandles: null, needsPermission: false, snapshotOnly: true });
    }

    await rebuildLibrary();
  }

  init();
})();
