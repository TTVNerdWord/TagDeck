(() => {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";
  const FILTERS = new Set(["all", "ready", "up_to_date", "review", "unmatched"]);
  const TAG_FIELD_LABELS = {
    title: "Title", artist: "Artist", album: "Album", album_artist: "Album artist",
    genre: "Genre", year: "Year", track_number: "Track number", track_total: "Track total",
    disc_number: "Disc number", disc_total: "Disc total", comment: "Comment", composer: "Composer",
  };

  const state = {
    initialized: false,
    initializing: false,
    loading: false,
    manualBusy: false,
    converting: false,
    ready: false,
    meta: null,
    configError: null,
    folder: "",
    source: "",
    eras: [],
    coverScopes: [],
    preview: null,
    selected: new Set(),
    activeId: null,
    filter: "all",
    search: "",
    stale: false,
    theme: "light",
  };

  const els = {};

  // ------------------------------------------------------------ DOM helpers

  function icon(name, extraClass = "") {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", `icon${extraClass ? ` ${extraClass}` : ""}`);
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(NS, "use");
    use.setAttribute("href", `#icon-${name}`);
    svg.append(use);
    return svg;
  }

  function appendChildren(node, children) {
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
  }

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = String(value);
      else if (key === "dataset") Object.assign(node.dataset, value);
      else if (key.startsWith("on") && typeof value === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), value);
      } else if ((key === "value") && ["INPUT", "TEXTAREA", "SELECT", "OPTION"].includes(node.tagName)) {
        node.value = String(value);
      } else if (value === true) {
        node.setAttribute(key, "");
      } else {
        node.setAttribute(key, String(value));
      }
    }
    appendChildren(node, children);
    return node;
  }

  function errorMessage(err) {
    if (!err) return "Unknown error.";
    return err.message ? err.message : String(err);
  }

  async function callBridge(method, ...args) {
    const bridge = api();
    if (!bridge) return { ok: false, error: "The desktop bridge is not ready yet." };
    try {
      return await bridge[method](...args);
    } catch (err) {
      return { ok: false, error: errorMessage(err) };
    }
  }

  function api() {
    return window.pywebview && window.pywebview.api;
  }

  function fmtDuration(seconds) {
    if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) return "—";
    const total = Math.max(0, Math.round(Number(seconds)));
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    const hours = Math.floor(mins / 60);
    if (hours) return `${hours}:${String(mins % 60).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
    return `${mins}:${String(secs).padStart(2, "0")}`;
  }

  function baseName(path) {
    return String(path || "").split(/[\\/]/).filter(Boolean).pop() || "";
  }

  function tagFieldLabel(key) {
    return TAG_FIELD_LABELS[key] || String(key).replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
  }

  function eraKey(value) {
    return String(value || "").trim().replace(/\s+/g, " ").toLowerCase();
  }

  function sourceLines(text) {
    return String(text || "").split(/\r?\n/).map((line) => line.trim())
      .filter((line) => line && !line.startsWith("#"));
  }

  function updateSourceBadge() {
    const count = sourceLines(els.sourceInput.value).length;
    els.sourceCountBadge.textContent = `${count} tracker${count === 1 ? "" : "s"}`;
    els.sourceCountBadge.classList.toggle("is-multi", count > 1);
  }

  function mergeCoverScopes(...lists) {
    const result = [];
    const seen = new Set();
    for (const list of lists) {
      for (const raw of list || []) {
        if (!raw || typeof raw.key !== "string") continue;
        const key = raw.key.trim().replace(/\s+/g, " ");
        const norm = eraKey(key);
        if (!key) continue;
        if (seen.has(norm)) continue;
        const scope = {
          key,
          tracker_label: String(raw.tracker_label || ""),
          era: String(raw.era || ""),
          artist: String(raw.artist || ""),
        };
        seen.add(norm);
        result.push(scope);
      }
    }
    return result;
  }

  function coverScopesFromConfigKeys(meta) {
    return (meta && Array.isArray(meta.covers) ? meta.covers : [])
      .map((item) => ({ key: String(item.era || ""), tracker_label: "", era: "", artist: "" }))
      .filter((item) => item.key);
  }

  function trackerRefText(row) {
    const tracker = row && row.tracker;
    if (!tracker) return "not matched";
    return tracker.tracker_label
      ? `${tracker.tracker_label} · row ${tracker.row_number}`
      : `tracker row ${tracker.row_number}`;
  }

  function trackerEraScopeKey(tracker) {
    const label = String(tracker && tracker.tracker_label || "").trim();
    const era = String(tracker && tracker.era || "").trim();
    return label && era ? `${label} — ${era}` : era;
  }

  function candidateMetaText(trackerLabel, artist, era, seconds) {
    const parts = [];
    if (trackerLabel && trackerLabel !== artist) parts.push(trackerLabel);
    if (artist) parts.push(artist);
    if (era) parts.push(era);
    parts.push(fmtDuration(seconds));
    return parts.join(" · ");
  }

  function applyTheme(theme) {
    const dark = theme === "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    if (els.themeBtn) {
      els.themeBtn.replaceChildren(icon(dark ? "sun" : "moon"));
      els.themeBtn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
      els.themeBtn.title = dark ? "Switch to light mode" : "Switch to dark mode";
    }
  }

  async function toggleTheme() {
    const previous = state.theme;
    const next = previous === "dark" ? "light" : "dark";
    state.theme = next;
    applyTheme(next);
    const res = await callBridge("set_theme", next);
    if (!res || !res.ok) {
      state.theme = previous;
      applyTheme(previous);
      showToast((res && res.error) || "Could not save the theme.");
      return;
    }
    try {
      localStorage.setItem("tagdeck-theme", next);
    } catch (err) {
      // Persistence also lives in TagDeck's state file; localStorage is optional.
    }
  }

  // -------------------------------------------------------------- bootstrap

  async function init() {
    if (state.initializing || state.initialized || !api()) return;
    state.initializing = true;
    try {
      const res = await callBridge("bootstrap");
      state.initialized = true;
      applyBootstrap(res);
    } catch (err) {
      showError("TagDeck could not finish starting", errorMessage(err));
    } finally {
      state.initializing = false;
    }
  }

  function applyBootstrap(res) {
    if (!res || !res.ok) {
      state.configError = (res && res.error) || "Could not load config.toml.";
      state.meta = { config_path: (res && res.config_path) || "" };
      state.preview = null;
      state.selected = new Set();
      state.activeId = null;
      state.stale = false;
      state.initialized = true;
      els.folderInput.value = "";
      els.sourceInput.value = "";
      updateSourceBadge();
      renderAll();
      updateControls();
      showError("config.toml needs attention", state.configError);
      return;
    }

    state.configError = null;
    state.meta = res.meta;
    state.ready = true;
    if (res.theme === "light" || res.theme === "dark") {
      state.theme = res.theme;
      applyTheme(state.theme);
    }
    state.eras = Array.isArray(res.eras) ? res.eras : [];
    state.coverScopes = mergeCoverScopes(res.cover_scopes || [], coverScopesFromConfigKeys(res.meta));
    state.folder = res.folder || "";
    state.source = res.source || res.meta.default_source || "";
    state.preview = null;
    state.selected = new Set();
    state.activeId = null;
    state.filter = "all";
    state.search = "";
    state.stale = false;
    els.folderInput.value = state.folder;
    els.sourceInput.value = state.source;
    updateSourceBadge();
    els.searchInput.value = "";
    hideError();
    renderAll();
    updateControls();
    if (res.auto_preview && state.folder && state.source) {
      runPreview();
    }
  }

  // ----------------------------------------------------------- status/banner

  function setStatus(kind, text) {
    els.statusPill.className = `status-pill is-${kind}`;
    els.statusText.textContent = text;
  }

  function updateStatusUi() {
    if (state.configError) {
      setStatus("danger", "Config needs attention");
    } else if (state.converting) {
      setStatus("loading", "Converting files");
    } else if (state.loading) {
      setStatus("loading", "Building preview");
    } else if (state.preview && state.stale) {
      setStatus("warning", "Preview needs refresh");
    } else if (state.preview) {
      setStatus("ready", "Preview only");
    } else {
      setStatus("idle", "Preview first");
    }
    els.staleNotice.hidden = !(state.preview && state.stale);
    els.resultsSection.classList.toggle("is-busy", state.loading || state.manualBusy);
  }

  function updateControls() {
    const busy = state.loading || state.manualBusy || state.converting;
    els.previewBtn.disabled = busy || !!state.configError;
    els.folderInput.disabled = busy;
    els.sourceInput.disabled = busy;
    els.browseFolderBtn.disabled = busy;
    els.browseCsvBtn.disabled = busy;
    els.artistGridBtn.disabled = busy;
    els.settingsBtn.disabled = busy;
    els.previewBtn.classList.toggle("is-busy", state.loading);
    const label = els.previewBtn.querySelector("#previewBtnLabel");
    if (label) label.textContent = state.loading ? "Loading…" : "Preview";
    const iconUse = els.previewBtn.querySelector("use");
    if (iconUse) iconUse.setAttribute("href", state.loading ? "#icon-spinner" : "#icon-sparkles");
    if (state.loading) els.previewBtn.querySelector("svg").style.animation = "spin 0.8s linear infinite";
    else els.previewBtn.querySelector("svg").style.animation = "";
  }

  function showError(title, message) {
    els.errorTitle.textContent = title;
    els.errorMessage.textContent = message;
    els.errorBanner.hidden = false;
  }

  function hideError() {
    els.errorBanner.hidden = true;
  }

  function showToast(message) {
    const toast = el("div", { class: "toast" }, icon("check-circle"), el("span", { text: message }));
    els.toastRoot.append(toast);
    setTimeout(() => {
      toast.classList.add("is-leaving");
      setTimeout(() => toast.remove(), 230);
    }, 3200);
  }

  // -------------------------------------------------------- preview lifecycle

  function onInputsChanged() {
    state.folder = els.folderInput.value.trim();
    state.source = els.sourceInput.value.trim();
    updateSourceBadge();
    if (state.preview && !state.stale) {
      state.stale = true;
      updateStatusUi();
      updateApplyBar();
    }
  }

  function setLoading(value) {
    state.loading = value;
    updateControls();
    updateStatusUi();
    updateApplyBar();
  }

  async function runPreview() {
    if (state.loading || state.manualBusy) return;
    const folder = els.folderInput.value.trim();
    const source = els.sourceInput.value.trim();
    if (!folder) {
      showError("Choose a music folder first", "TagDeck needs a folder to scan for audio files.");
      els.folderInput.focus();
      return;
    }
    if (!source) {
      showError("Add a tracker first", "Use ArtistGrid, paste a public Google Sheet link, or choose a CSV file.");
      els.sourceInput.focus();
      return;
    }
    hideError();
    setLoading(true);
    let res;
    try {
      res = await callBridge("preview", folder, source);
    } catch (err) {
      res = { ok: false, error: errorMessage(err) };
    }
    setLoading(false);
    if (!res || !res.ok) {
      showError("Couldn’t build the preview", (res && res.error) || "Unknown error.");
      if (state.preview) {
        state.stale = true;
        updateStatusUi();
        updateApplyBar();
      }
      return;
    }
    installPreview(res.preview, { resetView: true });
  }

  function installPreview(preview, { resetView = true, activeId, selection } = {}) {
    state.preview = preview;
    state.stale = false;
    state.meta = preview.meta || state.meta;
    state.eras = Array.isArray(preview.eras) ? preview.eras : state.eras;
    state.coverScopes = mergeCoverScopes(preview.cover_scopes || [], coverScopesFromConfigKeys(state.meta));
    state.folder = preview.folder || els.folderInput.value.trim();
    state.source = preview.source || els.sourceInput.value.trim();
    els.folderInput.value = state.folder;
    els.sourceInput.value = state.source;
    updateSourceBadge();

    if (resetView) {
      state.filter = "all";
      state.search = "";
      els.searchInput.value = "";
      state.selected = new Set(preview.rows.map((row) => row.id));
      const firstReady = preview.rows.find((row) => row.selectable);
      state.activeId = (firstReady || preview.rows[0] || {}).id || null;
    } else {
      if (!FILTERS.has(state.filter)) state.filter = "all";
      const keep = selection || state.selected;
      state.selected = new Set(
        [...keep].filter((id) => preview.rows.some((row) => row.id === id))
      );
      state.activeId = preview.rows.some((row) => row.id === activeId)
        ? activeId
        : ((preview.rows[0] || {}).id || null);
    }
    renderAll();
  }

  function getFilteredRows() {
    if (!state.preview) return [];
    const query = state.search.trim().toLowerCase();
    const tokens = query ? query.split(/\s+/).filter(Boolean) : [];
    return state.preview.rows.filter((row) => {
      if (!rowMatchesFilter(row, state.filter)) return false;
      if (!tokens.length) return true;
      const tracker = row.tracker || {};
      const haystack = [
        row.id,
        row.filename,
        row.relative_path,
        row.display_title,
        row.display_artist,
        row.display_era,
        tracker.title,
        tracker.artist,
        tracker.era,
        tracker.original_filename,
        tracker.fields && tracker.fields.original_filename,
      ].filter(Boolean).join(" ").toLowerCase();
      return tokens.every((token) => haystack.includes(token));
    });
  }

  function rowMatchesFilter(row, filter) {
    if (!row) return false;
    if (filter === "all") return true;
    if (filter === "ready") return !!row.selectable;
    if (filter === "up_to_date") return !!row.up_to_date;
    if (filter === "review") return row.match.method === "ambiguous";
    if (filter === "unmatched") return row.match.method === "none";
    return true;
  }

  function rowMatchesSearch(row, search) {
    const tokens = String(search || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (!tokens.length) return true;
    const tracker = row.tracker || {};
    const haystack = [
      row.id, row.filename, row.relative_path, row.display_title, row.display_artist, row.display_era,
      tracker.title, tracker.artist, tracker.era, tracker.original_filename,
      tracker.fields && tracker.fields.original_filename,
    ].filter(Boolean).join(" ").toLowerCase();
    return tokens.every((token) => haystack.includes(token));
  }

  function ensureActiveVisible() {
    if (!state.preview) {
      state.activeId = null;
      return;
    }
    const visible = getFilteredRows();
    if (!visible.some((row) => row.id === state.activeId)) {
      state.activeId = visible.length ? visible[0].id : null;
    }
  }

  function renderAll() {
    updateControls();
    updateStatusUi();
    if (!state.preview) {
      els.emptyState.hidden = false;
      els.resultsSection.hidden = true;
      els.applyBar.hidden = true;
      els.staleNotice.hidden = true;
      return;
    }
    els.emptyState.hidden = true;
    els.resultsSection.hidden = false;
    els.applyBar.hidden = false;
    ensureActiveVisible();
    renderWarnings();
    renderStats();
    renderTable();
    renderInspector();
    updateApplyBar();
  }

  function refreshTableView() {
    ensureActiveVisible();
    renderStats();
    renderTable();
    renderInspector();
  }

  function setFilter(filter) {
    if (!FILTERS.has(filter) || !state.preview) return;
    state.filter = filter;
    refreshTableView();
    updateApplyBar();
    els.tableScroll.scrollTop = 0;
  }

  function renderWarnings() {
    const warnings = state.preview.warnings || [];
    if (!warnings.length) {
      els.warningBanner.hidden = true;
      return;
    }
    els.warningBanner.hidden = false;
    const trackerSkips = warnings.filter((warning) => warning.startsWith("Tracker skipped — ")).length;
    els.warningSummary.textContent = warnings.length === 1
      ? warnings[0]
      : trackerSkips
        ? `${trackerSkips} tracker${trackerSkips === 1 ? "" : "s"} skipped — the other trackers still loaded. Open Details for the reason.`
        : `${warnings.length} notes while reading this folder — review before writing.`;
    els.warningList.replaceChildren(
      ...warnings.map((warning) => el("li", { text: warning }))
    );
    els.warningList.hidden = true;
    els.warningSummaryBtn.setAttribute("aria-expanded", "false");
    const toggle = els.warningSummaryBtn.querySelector(".warning-toggle");
    if (toggle) toggle.textContent = "Details";
  }

  function renderStats() {
    const preview = state.preview;
    if (!preview) return;
    const stats = preview.stats;
    document.querySelectorAll(".filter-tab").forEach((tab) => {
      const active = tab.dataset.filter === state.filter;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".filter-count").forEach((counter) => {
      const key = counter.dataset.count;
      let value = 0;
      if (key === "all") value = preview.rows.length;
      else if (key === "ready") value = stats.ready;
      else if (key === "up_to_date") value = stats.up_to_date;
      else if (key === "review") value = stats.review;
      else if (key === "unmatched") value = stats.unmatched;
      counter.textContent = value;
    });
  }

  // ------------------------------------------------------------------ table

  function matchPill(row) {
    if (row.up_to_date) {
      return el("button", {
        class: "match-pill pill-up-to-date",
        type: "button",
        title: `${row.match.detail || ""} Click to search or change the match.`.trim(),
        "aria-label": `Change match for ${row.filename}. Current: Up to date.`,
        onclick: (event) => {
          event.stopPropagation();
          openMatchMenu(row);
        },
      }, "Up to date");
    }
    const method = row.match.method || "none";
    const labels = {
      original_filename: "OG filename",
      title: "Title",
      fuzzy: "Fuzzy title",
      length: "Length",
      ambiguous: "Needs review",
      none: "No match",
      manual: "Manual pick",
      alias: "Alt title",
    };
    const text = labels[method] || row.match.label || "Match";
    return el("button", {
      class: `match-pill pill-${method}`,
      type: "button",
      title: `${row.match.detail || ""} Click to search or change the match.`.trim(),
      "aria-label": `Change match for ${row.filename}. Current: ${text}.`,
      onclick: (event) => {
        event.stopPropagation();
        openMatchMenu(row);
      },
    }, text);
  }

  function renderTable() {
    const rows = getFilteredRows();
    const fragment = document.createDocumentFragment();
    for (const row of rows) {
      const checked = state.selected.has(row.id);
      const checkbox = el("input", {
        type: "checkbox",
        "aria-label": `Select ${row.filename}`,
      });
      checkbox.checked = checked;
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) state.selected.add(row.id);
        else state.selected.delete(row.id);
        const tr = els.trackTableBody.querySelector(`tr[data-row-id="${CSS.escape(row.id)}"]`);
        if (tr) tr.classList.toggle("is-checked", checkbox.checked);
        syncMasterCheckbox();
        updateApplyBar();
      });
      const fileCell = el("td", {},
        el("span", { class: "file-name", title: row.relative_path, text: row.filename }),
        el("span", { class: "file-sub", title: row.directory || "In this folder", text: row.directory || "In this folder" })
      );
      const titleCell = el("td", {},
        el("span", { class: `title-name${row.display_title ? "" : " is-blank"}`, title: row.display_title || "", text: row.display_title || "—" }),
        el("span", { class: "title-sub", title: row.display_artist || "", text: row.display_artist || (row.tracker ? "" : "Waiting for a match") })
      );
      const trackerEra = row.tracker && row.tracker.era ? row.tracker.era : "";
      const eraCell = el("td", {},
        el("span", {
          class: `era-name${trackerEra ? "" : " is-blank"}`,
          title: trackerEra ? `Tracker era: ${trackerEra}` : "",
          text: trackerEra || "—",
        })
      );
      const albumCell = el("td", {},
        el("span", { class: `album-name${row.display_era ? "" : " is-blank"}`, title: row.display_era || "", text: row.display_era || "—" })
      );
      const durationCell = el("td", { class: "duration-cell", text: row.duration_text });
      const matchCell = el("td", {}, matchPill(row));

      const tr = el("tr", {
        "data-row-id": row.id,
        tabindex: "0",
        "aria-selected": state.activeId === row.id ? "true" : "false",
        class: [state.activeId === row.id ? "is-active" : "", checked ? "is-checked" : ""].filter(Boolean).join(" "),
      },
        el("td", { class: "cell-check" }, checkbox),
        fileCell, titleCell, eraCell, albumCell, durationCell, matchCell
      );
      tr.addEventListener("click", (event) => {
        if (event.target.closest("input, button, a, select, label")) return;
        setActiveRow(row.id);
      });
      tr.addEventListener("keydown", (event) => {
        if (event.target !== tr) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          setActiveRow(row.id);
        }
      });
      fragment.append(tr);
    }
    els.trackTableBody.replaceChildren(fragment);
    els.tableEmpty.hidden = rows.length !== 0;
    if (!rows.length) {
      const noRowsAtAll = state.preview.rows.length === 0;
      els.tableEmptyTitle.textContent = noRowsAtAll ? "No audio files found" : "No files in this view";
      els.tableEmptyText.textContent = noRowsAtAll
        ? "Check the folder path, or add its file types to [scan].extensions in config.toml."
        : (state.search.trim() ? "Try a different search or filter." : "Choose another filter above.");
    }
    const visibleCount = rows.length;
    els.resultsCount.textContent = visibleCount === state.preview.rows.length
      ? `${visibleCount} file${visibleCount === 1 ? "" : "s"}`
      : `Showing ${visibleCount} of ${state.preview.rows.length} files`;
    syncMasterCheckbox();
  }

  function setActiveRow(rowId) {
    if (!state.preview || state.activeId === rowId) return;
    state.activeId = rowId;
    els.trackTableBody.querySelectorAll("tr[data-row-id]").forEach((tr) => {
      const active = tr.dataset.rowId === rowId;
      tr.classList.toggle("is-active", active);
      tr.setAttribute("aria-selected", active ? "true" : "false");
    });
    renderInspector();
    els.inspector.scrollTop = 0;
  }

  function syncMasterCheckbox() {
    if (!state.preview) {
      els.masterCheckbox.disabled = true;
      els.masterCheckbox.checked = false;
      els.masterCheckbox.indeterminate = false;
      return;
    }
    const visible = getFilteredRows();
    const selected = visible.filter((row) => state.selected.has(row.id)).length;
    els.masterCheckbox.disabled = visible.length === 0;
    els.masterCheckbox.checked = visible.length > 0 && selected === visible.length;
    els.masterCheckbox.indeterminate = selected > 0 && selected < visible.length;
  }

  function toggleAllVisible(checked) {
    const visible = getFilteredRows();
    for (const row of visible) {
      if (checked) state.selected.add(row.id);
      else state.selected.delete(row.id);
    }
    els.trackTableBody.querySelectorAll('input[type="checkbox"]:not(:disabled)').forEach((box) => {
      box.checked = checked;
      const tr = box.closest("tr");
      if (tr) tr.classList.toggle("is-checked", checked);
    });
    syncMasterCheckbox();
    updateApplyBar();
  }

  // --------------------------------------------------------------- inspector

  function detailCell(label, value) {
    return el("div", { class: "detail-cell" }, el("span", { text: label }), el("strong", { title: value || "", text: value || "—" }));
  }

  function candidateBlock(candidate, row) {
    const meta = candidateMetaText(candidate.tracker_label, candidate.artist, candidate.era, candidate.length_seconds);
    const reason = candidate.reason || (candidate.score !== null && candidate.score !== undefined ? `${Math.round(candidate.score)}% title match` : "");
    const aliases = Array.isArray(candidate.aliases) && candidate.aliases.length
      ? `aka ${candidate.aliases.join(" · ")}`
      : "";
    const useButton = el("button", {
      class: "button subtle small candidate-use",
      type: "button",
      text: "Use this row",
      onclick: (event) => {
        event.stopPropagation();
        assignManualMatch(row.id, candidate.row_number);
      },
    });
    return el("div", { class: "candidate" },
      el("div", { class: "candidate-copy" },
        el("strong", { class: "candidate-title", text: candidate.title }),
        aliases ? el("span", { class: "candidate-alias", text: aliases }) : null,
        el("span", { class: "candidate-meta", text: [meta, reason].filter(Boolean).join(" · ") })
      ),
      useButton
    );
  }

  function buildPicker(row, options = {}) {
    const resultsBox = el("div", { class: "picker-results" });
    const hint = el("div", { class: "picker-hint", text: "Search by title, OG filename, artist, or era." });
    const input = el("input", {
      type: "search",
      class: "picker-input",
      placeholder: "Search the tracker…",
      autocomplete: "off",
      spellcheck: "false",
      "aria-label": "Search tracker rows",
    });
    let searchSequence = 0;
    let timer = null;

    async function runSearch() {
      const preview = state.preview;
      if (!preview) return;
      const query = input.value.trim();
      const sequence = ++searchSequence;
      if (!query) {
        resultsBox.replaceChildren();
        hint.hidden = false;
        return;
      }
      hint.hidden = true;
      resultsBox.replaceChildren(el("div", { class: "picker-message", text: "Searching…" }));
      const res = await callBridge("search_tracker", preview.preview_id, query, 16);
      if (sequence !== searchSequence || !state.preview || state.preview.preview_id !== preview.preview_id || !input.isConnected) return;
      if (!res || !res.ok) {
        resultsBox.replaceChildren(el("div", { class: "picker-message is-error", text: (res && res.error) || "Could not search the tracker." }));
        return;
      }
      if (!res.rows.length) {
        resultsBox.replaceChildren(el("div", { class: "picker-message", text: "No tracker rows match that search. Try fewer words." }));
        return;
      }
      const nodes = res.rows.map((candidate) => {
        const current = row.match.method === "manual" && row.tracker && row.tracker.row_number === candidate.row_number;
        const useButton = el("button", {
          class: "button small picker-use",
          type: "button",
          text: current ? "Current" : "Use row",
          disabled: current,
          onclick: async () => {
            const assigned = await assignManualMatch(row.id, candidate.row_number);
            if (assigned && options.onAssigned) options.onAssigned();
          },
        });
        const meta = candidateMetaText(candidate.tracker_label, candidate.artist, candidate.era, candidate.length_seconds);
        const aliases = Array.isArray(candidate.aliases) && candidate.aliases.length
          ? `aka ${candidate.aliases.join(" · ")}`
          : "";
        return el("div", { class: "picker-result" },
          el("div", { class: "picker-result-copy" },
            el("strong", { class: "picker-result-title", text: candidate.title }),
            el("span", { class: "picker-result-meta", text: meta }),
            candidate.original_filename
              ? el("span", { class: "picker-result-og", text: `OG: ${candidate.original_filename}` })
              : null,
            aliases ? el("span", { class: "picker-result-alias", text: aliases }) : null
          ),
          useButton
        );
      });
      resultsBox.replaceChildren(...nodes);
    }

    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(runSearch, 170);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        clearTimeout(timer);
        runSearch();
      }
    });
    return el("div", { class: "tracker-picker" },
      el("div", { class: "picker-search" }, icon("search"), input),
      hint,
      resultsBox
    );
  }

  function openMatchMenu(row) {
    if (!state.preview || state.loading || state.manualBusy || state.stale) return;
    let dialog;
    const picker = buildPicker(row, { onAssigned: () => dialog.close() });
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close match menu", onclick: () => dialog.close() }, icon("x"));
    const currentText = row.tracker
      ? `${row.tracker.title || "?"} — ${row.tracker.artist || row.display_artist || "Unknown artist"}${row.tracker.tracker_label ? ` · ${row.tracker.tracker_label}` : ""}`
      : "No automatic match";
    const body = el("div", { class: "modal-body match-menu-body" },
      el("div", { class: "match-menu-current" },
        el("span", { text: "Current match" }),
        el("strong", { text: currentText }),
        el("p", { class: "match-menu-detail", text: row.match.detail || "" })
      ),
      picker
    );
    const footer = el("div", { class: "modal-footer" },
      el("span", { class: "modal-footer-note", text: "Search across every loaded tracker. Choosing a row changes only this file." }),
      el("div", { class: "modal-footer-actions" },
        row.match.method === "manual"
          ? el("button", { class: "button subtle", type: "button", text: "Restore automatic", onclick: async () => {
              const restored = await assignManualMatch(row.id, null);
              if (restored) dialog.close();
            } })
          : null,
        el("button", { class: "button", type: "button", text: "Close", onclick: () => dialog.close() })
      )
    );
    dialog = el("dialog", { class: "modal match-menu-dialog", "aria-labelledby": "matchMenuTitle" },
      modalHeader("Manual match", "Choose a tracker row", `Search for “${row.filename}” by title, OG filename, artist, or era.`, closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "matchMenuTitle";
    wireDialog(dialog);
    dialog.showModal();
    setTimeout(() => dialog.querySelector(".picker-input")?.focus(), 50);
  }

  function pickerSection(row) {
    const picker = buildPicker(row);
    if (row.match.method === "ambiguous" || row.match.method === "none") {
      return el("div", { class: "manual-picker" },
        el("div", { class: "manual-picker-label" },
          icon("search"),
          el("span", { text: row.match.method === "ambiguous" ? "Pick the right row" : "Can’t find it? Search the tracker" })
        ),
        picker
      );
    }
    const details = el("details", { class: "rematch-box" },
      el("summary", { text: "Wrong match? Pick a different tracker row" }),
      picker
    );
    return details;
  }

  function renderInspector() {
    const preview = state.preview;
    if (!preview) {
      els.inspector.replaceChildren();
      return;
    }
    const row = preview.rows.find((item) => item.id === state.activeId);
    if (!row) {
      els.inspector.replaceChildren(
        el("div", { class: "inspector-empty" },
          icon("music"),
          el("strong", { text: "Nothing to inspect" }),
          el("p", {
            text: preview.rows.length
              ? "Choose a row in the preview to see why it matched and what would change."
              : "No readable audio files were found in this folder.",
          })
        )
      );
      return;
    }

    const tracker = row.tracker || null;
    const match = row.match;
    const top = el("div", { class: "inspector-top" },
      el("span", { class: "eyebrow", text: "Inspector" }),
      tracker ? el("span", { class: "row-badge", title: trackerRefText(row), text: trackerRefText(row) }) : null
    );

    const chips = el("div", { class: "meta-chips" },
      el("span", { class: "meta-chip" }, icon("disc"), row.extension.toUpperCase()),
      el("span", { class: "meta-chip" }, icon("music"), row.duration_text),
      el("span", { class: "meta-chip", text: row.size_text })
    );

    const fragment = [top, el("h3", { text: row.filename }), el("p", { class: "inspector-path", text: row.relative_path }), chips];

    if (row.cover && row.cover.assigned) {
      fragment.push(el("div", { class: "cover-note" },
        icon("image"),
        el("span", { text: `${row.cover.overridden ? "Custom cover" : "Era cover"}: ${row.cover.filename}` }),
        el("span", { class: "cover-state", text: row.cover.changed ? "Will be embedded" : "Embedded" })
      ));
    } else if (tracker && tracker.era) {
      const coverText = row.cover && row.cover.embedded
        ? "No era cover assigned; keeping this file’s existing cover."
        : "No era cover assigned and this file has no embedded cover. Not up to date.";
      fragment.push(el("div", { class: "cover-note is-muted" }, icon("image"), el("span", { text: coverText })));
    }

    let cardClass = "match-card";
    let cardIcon = "check-circle";
    if (match.method === "ambiguous") { cardClass += " review"; cardIcon = "alert"; }
    else if (match.method === "none") { cardClass += " none"; cardIcon = "alert-circle"; }
    const cardChildren = [
      el("div", { class: "match-card-head" }, icon(cardIcon), el("span", { text: match.label })),
      el("p", { class: "match-detail", text: match.detail }),
    ];
    if (match.method === "manual") {
      cardChildren.push(el("button", {
        class: "button subtle small restore-auto",
        type: "button",
        onclick: () => assignManualMatch(row.id, null),
      }, icon("refresh"), el("span", { text: "Restore automatic match" })));
    }
    if (match.method === "ambiguous" && match.candidates && match.candidates.length) {
      const candidateWrap = el("div", { class: "candidates" },
        el("span", { class: "candidates-label", text: "Closest rows · pick one if it’s right" }),
        ...match.candidates.map((candidate) => candidateBlock(candidate, row))
      );
      cardChildren.push(candidateWrap);
    }
    fragment.push(el("div", { class: cardClass }, ...cardChildren));

    if (tracker) {
      const details = el("div", { class: "detail-grid" },
        detailCell("Era", tracker.era || "—"),
        detailCell("Features", tracker.features || "None"),
        detailCell("Tracker length", tracker.length_seconds === null ? "Not listed" : fmtDuration(tracker.length_seconds)),
        detailCell("Tracker title", tracker.title)
      );
      fragment.push(details);
      const aliases = Array.isArray(tracker.aliases) ? tracker.aliases : [];
      if (aliases.length) {
        const variantSelect = el("select", {
          class: "variant-select",
          "aria-label": "Title to write",
        });
        variantSelect.append(el("option", { value: "", text: `${tracker.title} (primary)` }));
        for (const alias of aliases) variantSelect.append(el("option", { value: alias, text: `${alias} (alt)` }));
        variantSelect.value = tracker.title_variant || "";
        variantSelect.addEventListener("change", () => {
          assignTitleVariant(row.id, variantSelect.value || null);
        });
        fragment.push(el("div", { class: "variant-row" },
          el("div", { class: "variant-copy" },
            el("span", { class: "variant-label", text: "Title to write" }),
            el("span", { class: "variant-help", text: "Use a title or alias shown by the tracker." })
          ),
          variantSelect
        ));
      }
    }

    const changes = row.changes || [];
    const sectionHead = el("div", { class: "inspector-section-head" },
      el("span", { class: "eyebrow", text: "Tag changes" }),
      el("span", { class: "change-count", text: changes.length ? `${changes.length} planned` : "Nothing to change" })
    );
    if (changes.length) {
      const diffList = el("div", { class: "diff-list" },
        ...changes.map((change) => {
          const oldEl = change.old
            ? el("span", { class: "diff-old", text: change.old })
            : el("span", { class: "diff-placeholder", text: "Not set" });
          const newEl = change.new
            ? el("span", { class: "diff-new", text: change.new })
            : el("span", { class: "diff-new is-clear", text: "Remove this tag" });
          return el("div", { class: "diff-row" },
            el("div", { class: "diff-head" },
              el("span", { class: "diff-key", text: change.label }),
              el("span", { class: `diff-action${change.action === "clear" ? " is-clear" : ""}`, text: change.action === "clear" ? "Clear" : "New" })
            ),
            el("div", { class: "diff-values" },
              el("div", {}, el("span", { class: "diff-caption", text: "Current" }), oldEl),
              el("span", { class: "diff-arrow" }, icon("arrow-right")),
              el("div", {}, el("span", { class: "diff-caption", text: "After writing" }), newEl)
            )
          );
        })
      );
      fragment.push(el("div", { class: "inspector-section" }, sectionHead, diffList));
    } else if (tracker && row.up_to_date) {
      const upToDateText = row.cover && row.cover.assigned
        ? "Already matches the tracker and its assigned era cover. There is nothing to write for this file."
        : "Already matches the tracker and keeps its existing embedded cover. No cover change is assigned.";
      fragment.push(el("div", { class: "inspector-section" },
        sectionHead,
        el("div", { class: "up-to-date-note" }, icon("check-circle"),
          el("span", { text: upToDateText })
        )
      ));
    }

    const overrideTags = Array.isArray(row.overrides && row.overrides.tags) ? row.overrides.tags : [];
    const overrideCount = overrideTags.length + (row.overrides && row.overrides.cover ? 1 : 0);
    fragment.push(el("div", { class: "inspector-edit-row" },
      el("button", {
        class: "button subtle small", type: "button",
        onclick: () => openRowEditor(row),
      }, icon("sliders"), el("span", { text: overrideCount ? "Edit custom tags & cover" : "Edit tags & cover for this file" })),
      overrideCount ? el("span", { class: "override-count", text: `${overrideCount} custom override${overrideCount === 1 ? "" : "s"}` }) : null
    ));

    if (match.method === "none") {
      fragment.push(el("div", { class: "inspector-tip", text: "If nothing is chosen here, this file is skipped. Search by song title, a name fragment, or the tracker’s OG filename." }));
      fragment.push(el("div", { class: "inspector-section" }, pickerSection(row)));
    } else if (match.method === "ambiguous") {
      fragment.push(el("div", { class: "inspector-tip", text: "Automatic matching stopped instead of guessing. Pick a candidate above or search for the right row. Until then, this file is skipped." }));
      fragment.push(el("div", { class: "inspector-section" }, pickerSection(row)));
    } else {
      fragment.push(el("div", { class: "inspector-section" }, pickerSection(row)));
    }

    els.inspector.replaceChildren(...fragment);
  }

  function openRowEditor(row) {
    if (!state.preview || state.manualBusy || state.loading || state.stale) return;
    const previewId = state.preview.preview_id;
    const managedKeys = Object.keys((state.meta && state.meta.tag_rules) || {});
    const autoTags = row.auto_tags || {};
    const currentTags = row.current_tags || {};
    const effectiveTags = row.new_tags || {};
    const previousSelection = new Set(state.selected);
    const previousFilter = state.filter;
    const previousSearch = state.search;
    let draftCover = String(row.overrides && row.overrides.cover_path || "");
    let busy = false;
    let dialog;

    const errorBox = el("div", { class: "inline-error", role: "alert", hidden: true });
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close tag editor", onclick: () => { if (!busy) dialog.close(); } }, icon("x"));
    const cancelButton = el("button", { class: "button", type: "button", text: "Cancel", onclick: () => { if (!busy) dialog.close(); } });
    const saveButton = el("button", { class: "button primary", type: "button" }, icon("check"), el("span", { text: "Save overrides" }));
    const resetButton = el("button", { class: "button subtle small", type: "button" }, icon("refresh"), el("span", { text: "Reset to automatic values" }));
    const inputByKey = {};
    const fields = el("div", { class: "row-editor-fields" });
    managedKeys.forEach((key) => {
      const autoHas = Object.prototype.hasOwnProperty.call(autoTags, key);
      const effectiveHas = Object.prototype.hasOwnProperty.call(effectiveTags, key);
      const baseline = autoHas ? String(autoTags[key] ?? "") : String(currentTags[key] ?? "");
      const value = effectiveHas ? String(effectiveTags[key] ?? "") : baseline;
      const input = key === "comment"
        ? el("textarea", { class: "row-editor-input", rows: "2", "aria-label": tagFieldLabel(key), spellcheck: "false" })
        : el("input", { class: "row-editor-input", type: "text", "aria-label": tagFieldLabel(key), spellcheck: "false", autocomplete: "off" });
      input.value = value;
      inputByKey[key] = input;
      fields.append(el("label", { class: "row-editor-field" },
        el("span", { class: "form-label", text: tagFieldLabel(key) }),
        input,
        el("span", { class: "form-help", text: autoHas ? `Automatic: ${String(autoTags[key] ?? "") || "(blank)"}` : "No automatic value for this row." })
      ));
    });
    if (!managedKeys.length) fields.append(el("p", { class: "form-help", text: "No tag rules are configured in config.toml." }));

    const coverName = el("span", { class: "row-editor-cover-name" });
    const coverHelp = el("span", { class: "form-help" });
    const chooseCoverButton = el("button", { class: "button subtle small", type: "button" }, icon("image"), el("span", { text: "Choose image…" }));
    const clearCoverButton = el("button", { class: "button subtle small", type: "button" }, icon("refresh"), el("span", { text: "Use automatic cover" }));
    function updateCoverUi() {
      if (draftCover) {
        coverName.textContent = `Custom cover: ${baseName(draftCover)}`;
        coverHelp.textContent = "This image replaces the era cover for this file only.";
      } else if (row.cover && row.cover.assigned) {
        coverName.textContent = `Era cover: ${row.cover.filename}`;
        coverHelp.textContent = "Using the era cover assigned in Settings.";
      } else {
        coverName.textContent = "No cover";
        coverHelp.textContent = "No era cover is assigned. Choose an image to override this file.";
      }
      chooseCoverButton.disabled = busy;
      clearCoverButton.disabled = busy || !draftCover;
      resetButton.disabled = busy;
    }
    function editorError(text) {
      errorBox.textContent = String(text || "");
      errorBox.hidden = !text;
    }
    function setBusy(value) {
      busy = value;
      cancelButton.disabled = value;
      closeButton.disabled = value;
      saveButton.disabled = value;
      Object.values(inputByKey).forEach((input) => { input.disabled = value; });
      saveButton.replaceChildren(
        value ? el("span", { class: "button-spinner" }) : icon("check"),
        el("span", { text: value ? "Saving…" : "Save overrides" })
      );
      updateCoverUi();
    }
    chooseCoverButton.addEventListener("click", async () => {
      if (busy) return;
      editorError("");
      const chosen = await callBridge("choose_cover", draftCover || "");
      if (!chosen || !chosen.ok) {
        editorError((chosen && chosen.error) || "Could not open the image picker.");
        return;
      }
      if (!chosen.path) return;
      const checked = await callBridge("cover_preview", chosen.path, true);
      if (!checked || !checked.ok) {
        editorError((checked && checked.error) || "That cover image could not be read.");
        return;
      }
      draftCover = chosen.path;
      updateCoverUi();
    });
    clearCoverButton.addEventListener("click", () => { draftCover = ""; editorError(""); updateCoverUi(); });
    resetButton.addEventListener("click", () => {
      managedKeys.forEach((key) => {
        const autoHas = Object.prototype.hasOwnProperty.call(autoTags, key);
        inputByKey[key].value = autoHas ? String(autoTags[key] ?? "") : String(currentTags[key] ?? "");
      });
      draftCover = "";
      editorError("");
      updateCoverUi();
    });
    saveButton.addEventListener("click", async () => {
      if (busy) return;
      const tags = {};
      for (const key of managedKeys) {
        const autoHas = Object.prototype.hasOwnProperty.call(autoTags, key);
        const baseline = autoHas ? String(autoTags[key] ?? "") : String(currentTags[key] ?? "");
        const value = String(inputByKey[key].value || "").trim();
        if (value !== baseline) tags[key] = value;
      }
      setBusy(true);
      editorError("");
      const res = await callBridge("set_row_overrides", previewId, row.id, tags, draftCover || "");
      if (!res || !res.ok) {
        setBusy(false);
        editorError((res && res.error) || "Could not save the overrides for this file.");
        return;
      }
      const preview = res.preview;
      const newRow = preview.rows.find((item) => item.id === row.id) || null;
      const selection = new Set(
        [...previousSelection].filter((id) => preview.rows.some((item) => item.id === id))
      );
      state.preview = preview;
      state.meta = preview.meta || state.meta;
      state.eras = Array.isArray(preview.eras) ? preview.eras : state.eras;
      state.coverScopes = mergeCoverScopes(preview.cover_scopes || [], coverScopesFromConfigKeys(state.meta));
      state.stale = false;
      state.filter = previousFilter;
      state.search = previousSearch;
      if (newRow && !rowMatchesFilter(newRow, state.filter)) state.filter = "all";
      if (newRow && !rowMatchesSearch(newRow, state.search)) {
        state.search = "";
        els.searchInput.value = "";
      }
      state.selected = selection;
      state.activeId = row.id;
      dialog.close();
      renderAll();
      showToast("Saved custom tags and cover for this file.");
    });

    const coverBox = el("div", { class: "row-editor-cover" },
      el("div", { class: "row-editor-cover-copy" },
        el("span", { class: "form-label", text: "Cover for this file" }),
        coverName,
        coverHelp
      ),
      el("div", { class: "row-editor-cover-actions" }, chooseCoverButton, clearCoverButton)
    );
    const body = el("div", { class: "modal-body" },
      el("p", { class: "confirm-intro", text: "Edits here apply only to this file. They override the tracker template until you reset them or build a new preview." }),
      fields,
      coverBox,
      errorBox
    );
    const footer = el("div", { class: "modal-footer" },
      el("div", { class: "modal-footer-actions" }, resetButton),
      el("div", { class: "modal-footer-actions" }, cancelButton, saveButton)
    );
    dialog = el("dialog", { class: "modal row-editor-dialog", "aria-labelledby": "rowEditorTitle" },
      modalHeader("Per-file overrides", row.filename, row.relative_path, closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "rowEditorTitle";
    wireDialog(dialog, { canClose: () => !busy });
    updateCoverUi();
    dialog.showModal();
    setTimeout(() => {
      const first = managedKeys.length ? inputByKey[managedKeys[0]] : saveButton;
      if (first) first.focus();
    }, 50);
  }

  async function assignManualMatch(fileId, rowNumber) {
    if (!state.preview || state.manualBusy || state.loading) return false;
    const previewId = state.preview.preview_id;
    const previousSelection = new Set(state.selected);
    const previousFilter = state.filter;
    const previousSearch = state.search;
    state.manualBusy = true;
    updateControls();
    updateStatusUi();
    document.querySelectorAll(".picker-results").forEach((node) => node.classList.add("is-busy"));

    const res = await callBridge("manual_match", previewId, fileId, rowNumber);
    state.manualBusy = false;
    updateControls();
    updateStatusUi();

    if (!res || !res.ok) {
      document.querySelectorAll(".picker-results").forEach((node) => node.classList.remove("is-busy"));
      showToast((res && res.error) || "Could not change that match.");
      return false;
    }
    const preview = res.preview;
    const newRow = preview.rows.find((row) => row.id === fileId) || null;
    const selection = new Set([...previousSelection].filter((id) => preview.rows.some((row) => row.id === id)));
    state.preview = preview;
    state.meta = preview.meta || state.meta;
    state.eras = Array.isArray(preview.eras) ? preview.eras : state.eras;
    state.coverScopes = mergeCoverScopes(preview.cover_scopes || [], coverScopesFromConfigKeys(state.meta));
    state.stale = false;
    state.filter = previousFilter;
    state.search = previousSearch;
    if (newRow && !rowMatchesFilter(newRow, state.filter)) state.filter = "all";
    if (newRow && !rowMatchesSearch(newRow, state.search)) {
      state.search = "";
      els.searchInput.value = "";
    }
    state.selected = selection;
    state.activeId = fileId;
    renderAll();
    showToast(rowNumber === null ? "Automatic matching restored." : "Match assigned manually.");
    return true;
  }

  async function assignTitleVariant(fileId, alias) {
    if (!state.preview || state.manualBusy || state.loading) return;
    const previewId = state.preview.preview_id;
    const previousSelection = new Set(state.selected);
    const previousFilter = state.filter;
    const previousSearch = state.search;
    state.manualBusy = true;
    updateControls();
    updateStatusUi();
    const res = await callBridge("set_title_variant", previewId, fileId, alias);
    state.manualBusy = false;
    updateControls();
    updateStatusUi();
    if (!res || !res.ok) {
      showToast((res && res.error) || "Could not change that title.");
      renderInspector();
      return;
    }
    const preview = res.preview;
    const newRow = preview.rows.find((row) => row.id === fileId) || null;
    const selection = new Set(
      [...previousSelection].filter((id) => preview.rows.some((row) => row.id === id))
    );
    state.preview = preview;
    state.meta = preview.meta || state.meta;
    state.eras = Array.isArray(preview.eras) ? preview.eras : state.eras;
    state.coverScopes = mergeCoverScopes(preview.cover_scopes || [], coverScopesFromConfigKeys(state.meta));
    state.stale = false;
    state.filter = previousFilter;
    state.search = previousSearch;
    if (newRow && !rowMatchesFilter(newRow, state.filter)) state.filter = "all";
    if (newRow && !rowMatchesSearch(newRow, state.search)) {
      state.search = "";
      els.searchInput.value = "";
    }
    state.selected = selection;
    state.activeId = fileId;
    renderAll();
    showToast(alias ? `Title set to “${alias}”.` : "Primary title restored.");
  }

  // ---------------------------------------------------------------- apply bar

  function updateApplyBar() {
    if (!state.preview) return;
    const selectedForZip = state.preview.rows.filter((row) => state.selected.has(row.id));
    const selectedRows = selectedForZip.filter((row) => row.selectable);
    const changeCount = selectedRows.reduce((total, row) => total + row.changes.length, 0);
    const stale = state.stale;
    els.applyStatus.replaceChildren(el("i"), document.createTextNode(stale ? "Preview needs refresh" : "Preview only"));
    els.applyStatus.classList.toggle("is-warning", stale);
    if (selectedRows.length) {
      els.applySummary.replaceChildren(
        el("strong", { text: `${selectedForZip.length} selected for Zip & send` }),
        document.createTextNode(` · ${selectedRows.length} ready to write · ${changeCount} change${changeCount === 1 ? "" : "s"}`)
      );
      els.applyNote.textContent = "Nothing is written until you confirm.";
    } else if (selectedForZip.length) {
      els.applySummary.replaceChildren(
        el("strong", { text: `${selectedForZip.length} selected for Zip & send` }),
        document.createTextNode(" · no tag changes to write")
      );
      els.applyNote.textContent = "Only ready files need a tag write.";
    } else {
      els.applySummary.textContent = "No files selected — tick songs to Zip & send or ready rows to write";
      els.applyNote.textContent = "Unready files are skipped when writing tags.";
    }
    if (stale) {
      els.applyNote.textContent = "Write tags is paused until you rebuild. Convert all and Zip & send still use this preview.";
    }
    els.applyBtn.disabled = stale || state.loading || state.manualBusy || state.converting || !!state.configError || selectedRows.length === 0;
    els.convertBtn.disabled = state.loading || state.manualBusy || state.converting || !!state.configError || !state.preview || state.preview.rows.length === 0;
    els.sendBtn.disabled = state.loading || state.manualBusy || state.converting || !!state.configError || !state.preview || selectedForZip.length === 0;
    els.applyBtnLabel.textContent = selectedRows.length && !stale
      ? `Write ${selectedRows.length} file${selectedRows.length === 1 ? "" : "s"}`
      : "Write tags";
  }

  // ------------------------------------------------------------------ dialogs

  function wireDialog(dialog, { canClose = () => true } = {}) {
    dialog.addEventListener("cancel", (event) => {
      if (!canClose()) event.preventDefault();
    });
    dialog.addEventListener("click", (event) => {
      if (event.target !== dialog || !canClose()) return;
      const rect = dialog.getBoundingClientRect();
      const inside = event.clientX >= rect.left && event.clientX <= rect.right
        && event.clientY >= rect.top && event.clientY <= rect.bottom;
      if (!inside) dialog.close();
    });
    dialog.addEventListener("close", () => dialog.remove());
    els.modalRoot.append(dialog);
  }

  function modalHeader(kicker, title, subtitle, closeButton) {
    return el("div", { class: "modal-header" },
      el("div", { class: "modal-header-copy" },
        el("span", { class: "eyebrow", text: kicker }),
        el("h2", { text: title }),
        subtitle ? el("p", { class: "modal-subtitle", text: subtitle }) : null
      ),
      closeButton
    );
  }

  function openConfirmDialog() {
    if (!state.preview || state.loading || state.manualBusy || state.stale) return;
    const rows = state.preview.rows.filter((row) => row.selectable && state.selected.has(row.id));
    if (!rows.length) return;
    const changeCount = rows.reduce((total, row) => total + row.changes.length, 0);
    let busy = false;

    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close confirmation", onclick: () => requestClose() }, icon("x"));
    const errorBox = el("div", { class: "inline-error", role: "alert", hidden: true });
    const cancelButton = el("button", { class: "button", type: "button", text: "Cancel", onclick: () => requestClose() });
    const confirmButton = el("button", { class: "button primary", type: "button" }, icon("check"), el("span", { text: `Write ${rows.length} file${rows.length === 1 ? "" : "s"}` }));
    const closeDialog = () => dialog.close();
    function requestClose() {
      if (!busy) closeDialog();
    }
    function setBusy(value) {
      busy = value;
      cancelButton.disabled = value;
      closeButton.disabled = value;
      confirmButton.disabled = value;
      confirmButton.replaceChildren(
        value ? el("span", { class: "button-spinner" }) : icon("check"),
        el("span", { text: value ? "Writing tags…" : `Write ${rows.length} file${rows.length === 1 ? "" : "s"}` })
      );
    }

    const list = el("div", { class: "confirm-list" },
      ...rows.map((row) => el("div", { class: "confirm-item" },
        el("div", { style: "min-width:0" },
          el("span", { class: "confirm-item-name", title: row.relative_path, text: row.relative_path }),
          el("span", { class: "confirm-item-meta", text: `${row.match.label} · ${trackerRefText(row)}` })
        ),
        el("span", { class: "confirm-item-count", text: `${row.changes.length} change${row.changes.length === 1 ? "" : "s"}` })
      ))
    );
    const body = el("div", { class: "modal-body" },
      el("p", { class: "confirm-intro", text: `TagDeck will update ${rows.length} selected file${rows.length === 1 ? "" : "s"} in place. Audio is not re-encoded. Tags not managed by your config stay untouched.` }),
      el("div", { class: "confirm-summary" },
        el("div", { class: "summary-box" }, el("span", { text: "Files" }), el("strong", { text: rows.length })),
        el("div", { class: "summary-box" }, el("span", { text: "Changes" }), el("strong", { text: changeCount })),
        el("div", { class: "summary-box" }, el("span", { text: "Skipped" }), el("strong", { text: Math.max(0, state.preview.rows.length - rows.length) }))
      ),
      list,
      el("div", { class: "confirm-caution" }, icon("alert"),
        el("span", { text: "This writes to the selected files. Make sure the preview is right. TagDeck saves a JSON report automatically, but it cannot undo a write." })
      ),
      errorBox
    );
    const footer = el("div", { class: "modal-footer" },
      el("span", { class: "modal-footer-note", text: "Only the selected rows above will be touched." }),
      el("div", { class: "modal-footer-actions" }, cancelButton, confirmButton)
    );
    const dialog = el("dialog", { class: "modal", "aria-labelledby": "confirmWriteTitle" },
      modalHeader("Confirm write", `Write tags to ${rows.length} file${rows.length === 1 ? "" : "s"}?`, "", closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "confirmWriteTitle";
    wireDialog(dialog, { canClose: () => !busy });

    confirmButton.addEventListener("click", async () => {
      if (busy) return;
      errorBox.hidden = true;
      setBusy(true);
      const previewId = state.preview.preview_id;
      const previousActive = state.activeId;
      const res = await callBridge("apply", previewId, rows.map((row) => row.id));
      if (!res || !res.ok) {
        setBusy(false);
        errorBox.textContent = (res && res.error) || "Could not write tags.";
        errorBox.hidden = false;
        return;
      }
      if (res.preview) {
        installPreview(res.preview, { resetView: false, activeId: previousActive });
      } else {
        state.preview = null;
        state.selected = new Set();
        state.activeId = null;
        state.filter = "all";
        state.search = "";
        state.stale = false;
        els.searchInput.value = "";
        renderAll();
        if (res.refresh_error) {
          showError("Tags were written, but the preview couldn’t refresh", `${res.refresh_error} Build a preview again to continue.`);
        }
      }
      dialog.close();
      openResultDialog(res);
    });
    dialog.showModal();
  }

  function openResultDialog(res) {
    const summary = res.summary;
    const failed = summary.failed > 0;
    const title = summary.updated === 0
      ? "No tags were written"
      : (failed ? "Finished with a few issues" : "Tags written");
    let dialog;
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close results", onclick: () => dialog.close() }, icon("x"));
    const doneButton = el("button", { class: "button primary", type: "button", text: "Done", onclick: () => dialog.close() });
    const resultsList = el("div", { class: "result-list" },
      ...res.results.map((result) => el("div", { class: `result-item ${result.ok ? "is-ok" : "is-failed"}` },
        icon(result.ok ? "check-circle" : "alert-circle"),
        el("div", { class: "result-item-copy" },
          el("span", { class: "result-item-name", text: result.relative_path }),
          el("span", {
            class: "result-item-detail",
            text: result.ok
              ? `${result.fields_written.length} change${result.fields_written.length === 1 ? "" : "s"} written`
              : result.error || "Could not write this file.",
          })
        )
      ))
    );
    const bodyChildren = [
      el("div", { class: "confirm-summary result-summary" },
        el("div", { class: "summary-box" }, el("span", { text: "Files updated" }), el("strong", { text: summary.updated })),
        el("div", { class: "summary-box" }, el("span", { text: "Tag changes" }), el("strong", { text: summary.fields_written })),
        el("div", { class: "summary-box" }, el("span", { text: "Failed" }), el("strong", { text: summary.failed }))
      ),
      resultsList,
    ];
    if (res.refresh_error) {
      bodyChildren.push(el("div", { class: "inline-warning", text: `The preview could not refresh: ${res.refresh_error}` }));
    }
    if (res.report_path) {
      bodyChildren.push(el("div", { class: "report-note" }, el("strong", { text: "Report saved" }), el("code", { text: res.report_path })));
    } else if (res.report_warning) {
      bodyChildren.push(el("div", { class: "inline-warning", text: res.report_warning }));
    }
    const body = el("div", { class: "modal-body" }, ...bodyChildren);
    const footer = el("div", { class: "modal-footer" },
      el("span", { class: "modal-footer-note", text: failed ? "Successful files were kept; failed files were not changed." : "Select any file again to inspect its updated tags." }),
      el("div", { class: "modal-footer-actions" }, doneButton)
    );
    dialog = el("dialog", { class: "modal", "aria-labelledby": "resultTitle" },
      modalHeader("Write results", title, failed ? "Some files could not be written. Their errors are listed below." : "The write finished and the preview has been rebuilt from the files on disk.", closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "resultTitle";
    wireDialog(dialog);
    dialog.showModal();
  }

  // --------------------------------------------------------------- zip & send

  function openSendDialog() {
    if (!state.preview || state.loading || state.manualBusy || state.converting) return;
    const preview = state.preview;
    const previewId = preview.preview_id;
    const selectedRows = preview.rows.filter((row) => state.selected.has(row.id));
    const selectedIds = selectedRows.map((row) => row.id);
    if (!selectedIds.length) return;
    let zipInfo = null;
    let targets = [];
    let selectedTarget = "";
    let busy = true;
    let dialog;

    const errorBox = el("div", { class: "inline-error", role: "alert", hidden: true });
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close zip and send", onclick: () => { if (!busy) dialog.close(); } }, icon("x"));
    const cancelButton = el("button", { class: "button", type: "button", text: "Close", onclick: () => { if (!busy) dialog.close(); } });
    const reloadButton = el("button", { class: "button subtle small", type: "button" }, icon("refresh"), el("span", { text: "Refresh devices" }));
    const openFolderButton = el("button", { class: "button subtle small", type: "button" }, icon("folder"), el("span", { text: "Open exports folder" }));
    const sendButton = el("button", { class: "button primary", type: "button" }, icon("link"), el("span", { text: "Send zip" }));
    const zipName = el("strong", { class: "send-zip-name", text: "Preparing zip…" });
    const zipMeta = el("span", { class: "send-zip-meta", text: `${selectedRows.length} selected file${selectedRows.length === 1 ? "" : "s"}` });
    const zipPath = el("code", { class: "send-zip-path", text: "" });
    const targetList = el("div", { class: "send-target-list" });
    const statusLine = el("div", { class: "send-status", hidden: true });

    function updateSendControls(sending = false) {
      cancelButton.disabled = busy;
      closeButton.disabled = busy;
      reloadButton.disabled = busy || !zipInfo;
      openFolderButton.disabled = !zipInfo;
      sendButton.disabled = busy || !zipInfo || !selectedTarget;
      sendButton.replaceChildren(
        busy && sending ? el("span", { class: "button-spinner" }) : icon("link"),
        el("span", { text: busy && sending ? "Sending…" : "Send zip" })
      );
    }
    function setBusy(value, sending = false) {
      busy = value;
      updateSendControls(sending);
    }
    function showSendError(text) {
      errorBox.textContent = String(text || "");
      errorBox.hidden = !text;
    }
    function renderTargets() {
      if (!targets.length) {
        selectedTarget = "";
        targetList.replaceChildren(el("div", { class: "cover-none", text: "No online Taildrop devices were found. Open Tailscale on the receiving device, enable file sharing, and refresh." }));
        updateSendControls();
        return;
      }
      if (!targets.some((target) => target.name === selectedTarget)) selectedTarget = targets.length === 1 ? targets[0].name : "";
      targetList.replaceChildren(...targets.map((target) => {
        const radio = el("input", { type: "radio", name: "taildropTarget", value: target.name });
        radio.checked = target.name === selectedTarget;
        radio.addEventListener("change", () => {
          if (radio.checked) { selectedTarget = target.name; showSendError(""); updateSendControls(); }
        });
        return el("label", { class: "send-target" },
          radio,
          el("span", { class: "send-target-copy" },
            el("strong", { text: target.name }),
            el("span", { text: [target.os, target.ip].filter(Boolean).join(" · ") })
          )
        );
      }));
      updateSendControls();
    }
    async function loadTargets() {
      targetList.replaceChildren(el("div", { class: "picker-message", text: "Looking for Taildrop devices…" }));
      const res = await callBridge("taildrop_targets");
      if (!res || !res.ok) {
        targets = [];
        selectedTarget = "";
        targetList.replaceChildren(el("div", { class: "cover-none", text: (res && res.error) || "Could not read the Tailscale device list." }));
        updateSendControls();
        return;
      }
      targets = Array.isArray(res.targets) ? res.targets : [];
      renderTargets();
    }
    async function prepareZip() {
      showSendError("");
      statusLine.hidden = true;
      zipName.textContent = "Preparing zip…";
      zipPath.textContent = "";
      zipInfo = null;
      setBusy(true);
      const res = await callBridge("zip_preview", previewId, selectedIds);
      if (!res || !res.ok) {
        setBusy(false);
        zipName.textContent = "Zip could not be created";
        showSendError((res && res.error) || "Could not zip the files in this preview.");
        return;
      }
      zipInfo = res;
      zipName.textContent = res.filename;
      zipMeta.textContent = `${res.count} file${res.count === 1 ? "" : "s"} · ${res.size_text}`;
      zipPath.textContent = res.zip_path;
      updateSendControls();
      await loadTargets();
      setBusy(false);
    }
    reloadButton.addEventListener("click", async () => {
      if (busy || !zipInfo) return;
      setBusy(true);
      await loadTargets();
      setBusy(false);
    });
    openFolderButton.addEventListener("click", () => {
      if (zipInfo && zipInfo.exports_dir) openOutputFolder(zipInfo.exports_dir);
    });
    sendButton.addEventListener("click", async () => {
      if (busy || !zipInfo || !selectedTarget) return;
      showSendError("");
      setBusy(true, true);
      const res = await callBridge("send_zip", zipInfo.zip_path, selectedTarget);
      if (!res || !res.ok) {
        setBusy(false);
        showSendError((res && res.error) || "Taildrop could not queue that file.");
        return;
      }
      setBusy(false);
      statusLine.className = "send-status is-success";
      statusLine.replaceChildren(icon("check-circle"), el("span", { text: `Queued for ${res.target}. Keep Tailscale open on that device to finish receiving it.` }));
      statusLine.hidden = false;
      showToast(`Zip queued for ${res.target}.`);
    });

    const body = el("div", { class: "modal-body" },
      el("p", { class: "confirm-intro", text: `Create one zip of the ${selectedRows.length} selected file${selectedRows.length === 1 ? "" : "s"}, then send that archive to an online device using Tailscale Taildrop.` }),
      el("div", { class: "send-zip-card" }, icon("file"), el("div", { class: "send-zip-copy" }, zipName, zipMeta), zipPath),
      el("div", { class: "form-label send-target-heading", text: "Send to" }),
      targetList,
      el("div", { class: "convert-note" }, icon("info"),
        el("span", { text: "Taildrop sends the zip to the device you choose. The receiving device must have Tailscale open with file sharing enabled." })
      ),
      statusLine,
      errorBox
    );
    const footer = el("div", { class: "modal-footer" },
      el("div", { class: "modal-footer-actions" }, openFolderButton, reloadButton),
      el("div", { class: "modal-footer-actions" }, cancelButton, sendButton)
    );
    dialog = el("dialog", { class: "modal send-dialog", "aria-labelledby": "sendTitle" },
      modalHeader("Zip & send", "Send with Taildrop", "Pack the selected files into one archive on your Tailscale network.", closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "sendTitle";
    wireDialog(dialog, { canClose: () => !busy });
    updateSendControls();
    dialog.showModal();
    prepareZip();
  }

  // --------------------------------------------------------------- conversion

  function openConvertDialog() {
    if (!state.preview || state.loading || state.manualBusy || state.converting) return;
    const preview = state.preview;
    const fileCount = preview.rows.length;
    if (!fileCount) return;
    let dialog;
    let selectedFormat = "mp3";
    let busy = false;
    const errorBox = el("div", { class: "inline-error", role: "alert", hidden: true });
    const outputPath = el("code", { class: "convert-output-path" });
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close conversion" }, icon("x"));
    const cancelButton = el("button", { class: "button", type: "button", text: "Cancel" });
    const convertButton = el("button", { class: "button primary", type: "button" }, icon("refresh"), el("span", { text: `Convert all ${fileCount} files` }));
    const formatChoices = [
      { value: "mp3", title: "MP3", sample: "320 kbps — widest compatibility", desc: "Good for older players and devices. Tags and cover art are carried over." },
      { value: "m4a", title: "M4A", sample: "AAC 256 kbps — smaller files", desc: "Good for Spotify, Apple Music, phones, and most modern players." },
    ];
    const formatGrid = el("div", { class: "choice-grid convert-format-grid", role: "radiogroup", "aria-label": "Conversion format" });
    function conversionOutputDir(folder, format) {
      const subdir = format === "mp3" ? "MP3" : "M4A";
      const existing = String(folder).match(/^(.*?[\\/]TagDeck Converted)(?=[\\/]|$)/i);
      if (existing) return `${existing[1]}\\${subdir}`;
      return `${String(folder).replace(/[\\/]+$/, "")}\\TagDeck Converted\\${subdir}`;
    }
    function updateDestination() {
      outputPath.textContent = conversionOutputDir(preview.folder, selectedFormat);
    }
    for (const choice of formatChoices) {
      const radio = el("input", { type: "radio", name: "convertFormat", value: choice.value });
      radio.checked = choice.value === selectedFormat;
      radio.addEventListener("change", () => {
        if (radio.checked) {
          selectedFormat = choice.value;
          updateDestination();
        }
      });
      formatGrid.append(el("label", { class: "choice-card" },
        radio,
        el("span", { class: "choice-title", text: choice.title }),
        el("span", { class: "choice-sample", text: choice.sample }),
        el("span", { class: "choice-desc", text: choice.desc })
      ));
    }
    function setBusy(value) {
      busy = value;
      cancelButton.disabled = value;
      closeButton.disabled = value;
      convertButton.disabled = value;
      convertButton.replaceChildren(
        value ? el("span", { class: "button-spinner" }) : icon("refresh"),
        el("span", { text: value ? "Converting files…" : `Convert all ${fileCount} files` })
      );
    }
    async function startConversion() {
      if (busy) return;
      errorBox.hidden = true;
      setBusy(true);
      state.converting = true;
      updateControls();
      updateStatusUi();
      updateApplyBar();
      await new Promise((resolve) => setTimeout(resolve, 50));
      const res = await callBridge("convert_all", preview.preview_id, selectedFormat);
      state.converting = false;
      updateControls();
      updateStatusUi();
      updateApplyBar();
      if (!res || !res.ok) {
        setBusy(false);
        errorBox.textContent = (res && res.error) || "Could not convert the files.";
        errorBox.hidden = false;
        return;
      }
      dialog.close();
      openConversionResultDialog(res);
    }
    closeButton.addEventListener("click", () => { if (!busy) dialog.close(); });
    cancelButton.addEventListener("click", () => { if (!busy) dialog.close(); });
    convertButton.addEventListener("click", startConversion);
    const body = el("div", { class: "modal-body" },
      el("p", { class: "confirm-intro", text: `${fileCount} files in this folder will be converted or copied into a separate folder. Originals stay untouched unless you choose to delete them afterward.` }),
      el("span", { class: "form-label", text: "Convert to" }),
      formatGrid,
      el("div", { class: "convert-destination" },
        el("span", { class: "convert-destination-label", text: "Output folder" }),
        outputPath
      ),
      el("div", { class: "convert-note" }, icon("info"),
        el("span", { text: "Files already in the chosen format are copied without re-encoding. Other audio is converted with FFmpeg; tags and embedded cover art are carried over. Keep TagDeck open while it runs." })
      ),
      errorBox
    );
    const footer = el("div", { class: "modal-footer" },
      el("span", { class: "modal-footer-note", text: "After conversion, TagDeck asks whether to delete the originals." }),
      el("div", { class: "modal-footer-actions" }, cancelButton, convertButton)
    );
    dialog = el("dialog", { class: "modal convert-dialog", "aria-labelledby": "convertTitle" },
      modalHeader("Convert all", "Convert all files", "Make copies in a separate folder. Originals stay untouched until you confirm.", closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "convertTitle";
    wireDialog(dialog, { canClose: () => !busy });
    updateDestination();
    dialog.showModal();
    setTimeout(() => {
      const checked = dialog.querySelector('input[name="convertFormat"]:checked');
      if (checked) checked.focus();
    }, 50);
  }

  async function openOutputFolder(path) {
    const res = await callBridge("open_folder", path);
    if (!res || !res.ok) showToast((res && res.error) || "Could not open the output folder.");
  }

  function openConversionResultDialog(res) {
    const summary = res.summary;
    const failed = summary.failed > 0;
    const eligible = res.results.filter((item) => item.status === "converted" || item.status === "copied");
    const title = failed ? (eligible.length ? "Conversion finished with issues" : "Conversion failed") : "Conversion finished";
    let dialog;
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close conversion results", onclick: () => dialog.close() }, icon("x"));
    const list = el("div", { class: "result-list" },
      ...res.results.map((item) => {
        const ok = item.status !== "failed";
        let detail = item.error || "Conversion failed.";
        if (item.status === "converted") detail = `Converted → ${item.output_relative_path}`;
        else if (item.status === "copied") detail = `Copied without re-encoding → ${item.output_relative_path}`;
        return el("div", { class: `result-item ${ok ? "is-ok" : "is-failed"}` },
          icon(ok ? "check-circle" : "alert-circle"),
          el("div", { class: "result-item-copy" },
            el("span", { class: "result-item-name", text: item.relative_path }),
            el("span", { class: "result-item-detail", text: detail })
          )
        );
      })
    );
    const bodyChildren = [
      el("div", { class: "confirm-summary result-summary" },
        el("div", { class: "summary-box" }, el("span", { text: "Converted" }), el("strong", { text: summary.converted })),
        el("div", { class: "summary-box" }, el("span", { text: "Copied" }), el("strong", { text: summary.copied })),
        el("div", { class: "summary-box" }, el("span", { text: "Failed" }), el("strong", { text: summary.failed }))
      ),
      list,
      el("div", { class: "report-note" }, el("strong", { text: "Output folder" }), el("code", { text: res.output_dir })),
    ];
    if (res.refresh_error) bodyChildren.push(el("div", { class: "inline-warning", text: res.refresh_error }));
    if (res.report_warning) bodyChildren.push(el("div", { class: "inline-warning", text: res.report_warning }));
    const openFolderButton = el("button", { class: "button subtle small", type: "button", onclick: () => openOutputFolder(res.output_dir) }, icon("folder"), el("span", { text: "Open folder" }));
    const keepButton = el("button", { class: "button", type: "button", text: "Keep originals", onclick: () => dialog.close() });
    let deleteButton = null;
    if (res.can_delete_originals && eligible.length) {
      deleteButton = el("button", {
        class: "button danger-outline",
        type: "button",
        onclick: () => openDeleteOriginalsDialog(res, dialog),
      }, icon("trash"), el("span", { text: `Delete ${eligible.length} original${eligible.length === 1 ? "" : "s"}…` }));
    }
    const footer = el("div", { class: "modal-footer" },
      el("div", { class: "modal-footer-actions" }, openFolderButton),
      el("div", { class: "modal-footer-actions" }, keepButton, deleteButton)
    );
    dialog = el("dialog", { class: "modal convert-result-dialog", "aria-labelledby": "convertResultTitle" },
      modalHeader("Conversion results", title, failed ? "Successful copies are ready. Failed files and all originals remain untouched." : "Copies are ready. Originals are still untouched.", closeButton),
      el("div", { class: "modal-body" }, ...bodyChildren), footer
    );
    dialog.querySelector("h2").id = "convertResultTitle";
    wireDialog(dialog);
    dialog.showModal();
  }

  function openDeleteOriginalsDialog(res, resultDialog) {
    const eligible = res.results.filter((item) => item.status === "converted" || item.status === "copied");
    if (!eligible.length) return;
    let dialog;
    let busy = false;
    const errorBox = el("div", { class: "inline-error", role: "alert", hidden: true });
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close delete confirmation" }, icon("x"));
    const keepButton = el("button", { class: "button", type: "button", text: "Keep originals" });
    const deleteButton = el("button", { class: "button danger", type: "button" }, icon("trash"), el("span", { text: `Delete ${eligible.length} original${eligible.length === 1 ? "" : "s"}` }));
    const list = el("div", { class: "confirm-list" },
      ...eligible.map((item) => el("div", { class: "confirm-item" },
        el("span", { class: "confirm-item-name", title: item.relative_path, text: item.relative_path }),
        el("span", { class: "confirm-item-count", text: "copy verified" })
      ))
    );
    function setBusy(value) {
      busy = value;
      keepButton.disabled = value;
      closeButton.disabled = value;
      deleteButton.disabled = value;
      deleteButton.replaceChildren(
        value ? el("span", { class: "button-spinner" }) : icon("trash"),
        el("span", { text: value ? "Deleting originals…" : `Delete ${eligible.length} original${eligible.length === 1 ? "" : "s"}` })
      );
    }
    closeButton.addEventListener("click", () => { if (!busy) dialog.close(); });
    keepButton.addEventListener("click", () => { if (!busy) dialog.close(); });
    deleteButton.addEventListener("click", async () => {
      if (busy) return;
      errorBox.hidden = true;
      setBusy(true);
      const deleted = await callBridge("delete_conversion_originals", res.job_id);
      if (!deleted || !deleted.ok) {
        setBusy(false);
        errorBox.textContent = (deleted && deleted.error) || "Could not delete the original files.";
        errorBox.hidden = false;
        return;
      }
      dialog.close();
      if (resultDialog && resultDialog.open) resultDialog.close();
      openDeletionResultDialog(deleted, res);
      runPreview();
    });
    const body = el("div", { class: "modal-body" },
      el("p", { class: "confirm-intro", text: `The converted copies have been verified. Delete these ${eligible.length} original file${eligible.length === 1 ? "" : "s"} from the music folder?` }),
      list,
      el("div", { class: "confirm-caution danger-caution" }, icon("alert"),
        el("span", { text: "This permanently removes the originals and cannot be undone. Failed conversions and the files in TagDeck Converted are never deleted." })
      ),
      errorBox
    );
    const footer = el("div", { class: "modal-footer" },
      el("span", { class: "modal-footer-note", text: "Only successfully converted originals are listed." }),
      el("div", { class: "modal-footer-actions" }, keepButton, deleteButton)
    );
    dialog = el("dialog", { class: "modal delete-originals-dialog", "aria-labelledby": "deleteOriginalsTitle" },
      modalHeader("Confirm deletion", `Delete ${eligible.length} original file${eligible.length === 1 ? "" : "s"}?`, "The converted copies are ready in the output folder.", closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "deleteOriginalsTitle";
    wireDialog(dialog, { canClose: () => !busy });
    dialog.showModal();
  }

  function openDeletionResultDialog(deleted, conversion) {
    let dialog;
    const failedCount = deleted.failed.length;
    const title = failedCount ? "Originals deleted with issues" : "Originals deleted";
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close deletion results", onclick: () => dialog.close() }, icon("x"));
    const openFolderButton = el("button", { class: "button subtle small", type: "button", onclick: () => openOutputFolder(conversion.output_dir) }, icon("folder"), el("span", { text: "Open folder" }));
    const doneButton = el("button", { class: "button primary", type: "button", text: "Done", onclick: () => dialog.close() });
    const bodyChildren = [
      el("div", { class: "confirm-summary result-summary" },
        el("div", { class: "summary-box" }, el("span", { text: "Deleted" }), el("strong", { text: deleted.deleted.length })),
        el("div", { class: "summary-box" }, el("span", { text: "Originals left" }), el("strong", { text: deleted.remaining_originals })),
        el("div", { class: "summary-box" }, el("span", { text: "Failed" }), el("strong", { text: failedCount }))
      ),
      el("p", { class: "confirm-intro", text: `${deleted.deleted.length} original file${deleted.deleted.length === 1 ? " was" : "s were"} removed. The converted copies remain in the output folder. Any failed files were kept.` }),
      el("div", { class: "report-note" }, el("strong", { text: "Converted copies" }), el("code", { text: conversion.output_dir })),
    ];
    if (deleted.failed.length) {
      bodyChildren.push(el("div", { class: "inline-warning", text: deleted.failed.map((item) => `${item.relative_path}: ${item.error}`).join(" · ") }));
    }
    if (deleted.report_warning) bodyChildren.push(el("div", { class: "inline-warning", text: deleted.report_warning }));
    const footer = el("div", { class: "modal-footer" },
      el("div", { class: "modal-footer-actions" }, openFolderButton),
      el("div", { class: "modal-footer-actions" }, doneButton)
    );
    dialog = el("dialog", { class: "modal deletion-result-dialog", "aria-labelledby": "deletionResultTitle" },
      modalHeader("Cleanup results", title, failedCount ? "Some originals could not be removed; the failures are listed below." : "The preview is refreshing to show the remaining files.", closeButton),
      el("div", { class: "modal-body" }, ...bodyChildren), footer
    );
    dialog.querySelector("h2").id = "deletionResultTitle";
    wireDialog(dialog);
    dialog.showModal();
  }

  // --------------------------------------------------------------- settings

  function openSettings() {
    if (state.configError || !state.meta || !state.meta.tag_rules) {
      openBrokenConfigDialog();
      return;
    }
    const meta = state.meta;
    const rawCovers = Object.fromEntries((meta.covers || []).map((cover) => [cover.era, cover.path]));
    const coverScopes = mergeCoverScopes(state.coverScopes || []);
    for (const cover of meta.covers || []) {
      const key = String(cover.era || "");
      if (!key) continue;
      if (coverScopes.some((scope) => eraKey(scope.key) === eraKey(key) || (scope.era && eraKey(scope.era) === eraKey(key)))) continue;
      coverScopes.push({ key, tracker_label: "", era: "", artist: "" });
    }
    const draft = {
      length_tolerance_seconds: Number(meta.length_tolerance_seconds),
      fuzzy_title_threshold: Number(meta.fuzzy_title_threshold),
      clear_empty_fields: !!meta.clear_empty_fields,
      album_template: String(meta.album_template || (meta.tag_rules && meta.tag_rules.album) || ""),
      feature_placement: ["title", "artist", "tracker"].includes(meta.feature_placement) ? meta.feature_placement : "title",
      versions_in_title: !!meta.versions_in_title,
      covers: {},
    };
    for (const scope of coverScopes) {
      let path = "";
      if (Object.prototype.hasOwnProperty.call(rawCovers, scope.key)) path = rawCovers[scope.key];
      else if (scope.era && Object.prototype.hasOwnProperty.call(rawCovers, scope.era)) path = rawCovers[scope.era];
      draft.covers[scope.key] = path || "";
    }
    let busy = false;
    let dialog;

    const errorBox = el("div", { class: "inline-error", role: "alert", hidden: true });
    function setError(message) {
      if (message) {
        errorBox.textContent = message;
        errorBox.hidden = false;
      } else {
        errorBox.textContent = "";
        errorBox.hidden = true;
      }
    }
    function requestClose() {
      if (!busy) dialog.close();
    }

    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close settings", onclick: () => requestClose() }, icon("x"));
    const body = el("div", { class: "modal-body" });
    const cancelButton = el("button", { class: "button", type: "button", text: "Cancel", onclick: () => requestClose() });
    const saveButton = el("button", { class: "button primary", type: "button", text: "Save & rebuild preview" });
    const footer = el("div", { class: "modal-footer" },
      el("span", { class: "modal-footer-note", text: "Saved to config.toml. Track links and folder stay as they are." }),
      el("div", { class: "modal-footer-actions" }, cancelButton, saveButton)
    );
    dialog = el("dialog", { class: "modal settings-dialog", "aria-labelledby": "settingsTitle" },
      modalHeader("Settings", "Make TagDeck fit your tracker", "Choose how tags should look. Column mappings and advanced templates stay editable in config.toml.", closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "settingsTitle";
    wireDialog(dialog, { canClose: () => !busy });

    // --- Tag layout: album template
    const sampleTrackerRow = ((state.preview && state.preview.rows) || []).find((row) => row.tracker) || null;
    const sampleFields = (sampleTrackerRow && sampleTrackerRow.tracker && sampleTrackerRow.tracker.fields) || {};
    const sampleEra = (sampleTrackerRow && sampleTrackerRow.tracker && sampleTrackerRow.tracker.era)
      || (state.eras && state.eras[0]) || (coverScopes.find((scope) => scope.era) || {}).era || "Era";
    const sampleContext = {
      era: sampleEra,
      album: sampleFields.album || sampleEra,
      year: sampleFields.year || "2026",
      title: sampleFields.title || "Song",
      artist: sampleFields.artist || meta.default_artist || "Artist",
      genre: sampleFields.genre || "Genre",
      comment: sampleFields.comment || "Comment",
      composer: sampleFields.composer || "Writer",
    };
    const albumPresets = ["{era}", "{era} Sessions", "{year}", "{year} Sessions", "Unreleased"];
    const albumInput = el("input", {
      class: "album-template-field",
      id: "settingAlbumTemplate",
      type: "text",
      spellcheck: "false",
      autocomplete: "off",
      placeholder: "{era} Sessions",
      list: "albumTemplatePresets",
      value: draft.album_template,
      "aria-label": "Album template",
    });
    const albumDatalist = el("datalist", { id: "albumTemplatePresets" },
      ...albumPresets.map((preset) => el("option", { value: preset }))
    );
    const albumPresetButtons = el("div", { class: "album-preset-buttons", "aria-label": "Album template presets" },
      ...albumPresets.map((preset) => el("button", {
        class: "album-preset",
        type: "button",
        text: preset,
        onclick: () => {
          albumInput.value = preset;
          updateAlbumHint();
          albumInput.focus();
        },
      }))
    );
    const albumHint = el("p", { class: "album-hint" });
    function updateAlbumHint() {
      draft.album_template = albumInput.value.trim();
      if (!draft.album_template) {
        albumHint.textContent = "Type the Album label you want. Use {era} or {year}, or pick a preset below.";
        return;
      }
      const example = draft.album_template.replace(/\{([a-z_]+)\}/g, (match, field) => (
        Object.prototype.hasOwnProperty.call(sampleContext, field) ? sampleContext[field] : match
      ));
      albumHint.replaceChildren(
        document.createTextNode("Example for this tracker: "),
        el("code", { text: example }),
        document.createTextNode(". Placeholders include {era}, {year}, {album}, {title}, and {artist}.")
      );
    }
    updateAlbumHint();
    albumInput.addEventListener("input", updateAlbumHint);
    const albumRow = el("div", { class: "form-row" },
      el("div", {},
        el("label", { class: "form-label", for: "settingAlbumTemplate", text: "Album label template" }),
        el("span", { class: "form-help", text: "Type the Album tag you want. Match placeholders and punctuation exactly." })
      ),
      el("div", { class: "album-template-control" }, albumInput, albumDatalist)
    );

    // --- Tag layout: features
    const sampleFeatures = `${meta.features.prefix}Guest${meta.features.last_separator}Feature`;
    const sampleTitleSuffix = meta.features.title_suffix.replace("{features}", sampleFeatures);
    const sampleArtistNames = `Guest${meta.features.separator}Feature`;
    const sampleArtistSuffix = meta.features.artist_suffix.replace("{names}", sampleArtistNames);
    const sampleArtist = meta.default_artist || "Artist";
    const featureChoices = [
      {
        value: "title",
        title: "In the title",
        sample: `Song${sampleTitleSuffix}`,
        desc: "Features are added to the track title.",
      },
      {
        value: "artist",
        title: "In artist tag",
        sample: `${sampleArtist}${sampleArtistSuffix}`,
        desc: "Artist becomes Main Artist, Guest, Feature. Album artist stays the main artist.",
      },
      {
        value: "tracker",
        title: "Tracker wording",
        sample: "Song (with Guest)",
        desc: "Uses the tracker’s own “(feat. …)” or “(with …)” wording. Falls back to the title format when none exists.",
      },
    ];
    const featureGrid = el("div", { class: "choice-grid", role: "radiogroup", "aria-label": "Feature placement" });
    for (const choice of featureChoices) {
      const radio = el("input", {
        type: "radio",
        name: "featurePlacement",
        value: choice.value,
      });
      radio.checked = draft.feature_placement === choice.value;
      radio.addEventListener("change", () => {
        if (radio.checked) draft.feature_placement = choice.value;
      });
      featureGrid.append(el("label", { class: "choice-card" },
        radio,
        el("span", { class: "choice-title", text: choice.title }),
        el("span", { class: "choice-sample", text: choice.sample }),
        el("span", { class: "choice-desc", text: choice.desc })
      ));
    }
    const versionsInput = el("input", { type: "checkbox", "aria-label": "Include version tags in Title" });
    versionsInput.checked = draft.versions_in_title;
    versionsInput.addEventListener("change", () => {
      draft.versions_in_title = versionsInput.checked;
    });
    const versionsToggle = el("label", { class: "switch" }, versionsInput, el("span", { class: "switch-track" }));
    const versionsRow = el("div", { class: "toggle-row", style: "margin-top:5px;padding-top:11px;border-top:1px dashed #e1e5da" },
      el("div", {},
        el("span", { class: "form-label", text: "Include version tags in Title" }),
        el("span", { class: "form-help", text: "Off: Dream · On: Dream [V2]. Versions still distinguish tracks while matching either way." })
      ),
      versionsToggle
    );

    const layoutSection = el("section", { class: "settings-section" },
      el("h3", { class: "settings-section-title" }, icon("disc"), el("span", { text: "Album and features" })),
      el("p", { class: "settings-section-desc", text: "These choices change the main tag templates without touching your column mappings." }),
      albumRow, albumPresetButtons, albumHint,
      el("div", { class: "form-row", style: "display:block;padding-top:10px" },
        el("span", { class: "form-label", text: "Show featured artists" }),
        el("span", { class: "form-help", text: "Choose one placement. Features are not duplicated." }),
        featureGrid,
        versionsRow
      )
    );
    body.append(layoutSection);

    // --- Covers
    const coverScroll = el("div", { class: "cover-list-scroll" });
    const coverRows = new Map();
    const thumbCache = new Map();
    const coverUsedKeys = new Set();
    for (const row of (state.preview && state.preview.rows) || []) {
      if (!row.tracker || !row.tracker.era) continue;
      coverUsedKeys.add(eraKey(trackerEraScopeKey(row.tracker)));
    }
    const coverSection = el("section", { class: "settings-section" },
      el("h3", { class: "settings-section-title" }, icon("image"), el("span", { text: "Era covers" })),
      el("p", { class: "settings-section-desc", text: "Assign a JPG or PNG to an era, or use From tracker to pull the era's cover from that tracker's Art tab. Eras are grouped by artist. Eras used by songs in the current preview are pinned at the top." }),
      el("div", { class: "app-folder-row" },
        el("span", { class: "form-help", text: "App cover folder", title: state.meta.covers_dir || "" }),
        el("code", { text: state.meta.covers_dir || "" }),
        state.meta.covers_dir ? el("button", {
          class: "button subtle small", type: "button",
          onclick: () => openOutputFolder(state.meta.covers_dir),
        }, icon("folder"), el("span", { text: "Open" })) : null
      ),
      coverScroll
    );
    async function chooseCover(scopeKey) {
      if (busy) return;
      setError("");
      const chosen = await callBridge("choose_cover", draft.covers[scopeKey] || "");
      if (!chosen || !chosen.ok) {
        setError((chosen && chosen.error) || "Could not open the image picker.");
        return;
      }
      if (!chosen.path) return;
      const preview = await callBridge("cover_preview", chosen.path, true);
      if (!preview || !preview.ok) {
        setError((preview && preview.error) || "That cover image could not be read.");
        return;
      }
      thumbCache.set(chosen.path, preview.data_uri);
      draft.covers[scopeKey] = chosen.path;
      if (dialog.isConnected) refreshCoverRow(scopeKey);
    }
    function loadThumb(path, thumb, scopeKey) {
      const cached = thumbCache.get(path);
      if (cached) {
        thumb.replaceChildren(el("img", { src: cached, alt: "" }));
        return;
      }
      callBridge("cover_preview", path, true).then((res) => {
        if (res && res.ok && thumb.isConnected && (draft.covers[scopeKey] || "") === path) {
          thumbCache.set(path, res.data_uri);
          thumb.replaceChildren(el("img", { src: res.data_uri, alt: "" }));
        }
      });
    }
    async function pullCover(scopeKey, button) {
      if (busy || !state.preview) {
        if (!state.preview) setError("Build a preview first so TagDeck knows which tracker to read.");
        return;
      }
      setError("");
      button.disabled = true;
      button.textContent = "Looking…";
      const res = await callBridge("pull_tracker_cover", state.preview.preview_id, scopeKey);
      if (!button.isConnected) return;
      button.disabled = false;
      button.textContent = "From tracker";
      if (!res || !res.ok) {
        setError((res && res.error) || "Could not pull a cover from the tracker.");
        return;
      }
      draft.covers[scopeKey] = res.path;
      refreshCoverRow(scopeKey);
    }
    function refreshCoverRow(scopeKey) {
      const scope = coverScopes.find((item) => item.key === scopeKey);
      const previous = coverRows.get(scopeKey);
      if (!scope || !previous || !previous.isConnected) return;
      const next = buildCoverRow(scope, coverUsedKeys.has(eraKey(scope.key)));
      previous.replaceWith(next);
    }
    function buildCoverRow(scope, inPreview = false) {
      const scopeKey = scope.key;
      const path = draft.covers[scopeKey] || "";
      const thumb = el("div", { class: "cover-thumb" }, icon("image"));
      if (path) loadThumb(path, thumb, scopeKey);
      const chooseButton = el("button", {
        class: "button subtle small", type: "button", text: path ? "Change" : "Choose…",
        onclick: () => chooseCover(scopeKey),
      });
      const trackerButton = el("button", {
        class: "button subtle small", type: "button", text: "From tracker",
        title: "Pull this era's cover from the tracker's Art tab",
        onclick: (event) => pullCover(scopeKey, event.currentTarget),
      });
      const removeButton = path
        ? el("button", {
            class: "button ghost-danger small", type: "button", text: "Remove",
            onclick: () => {
              delete draft.covers[scopeKey];
              refreshCoverRow(scopeKey);
            },
          })
        : null;
      const meta = [
        el("span", { class: "cover-era", title: scopeKey, text: scopeKey }),
        el("span", { class: `cover-file${path ? " is-set" : ""}`, title: path || "", text: path ? baseName(path) : "No cover assigned" }),
      ];
      if (inPreview) {
        meta.push(el("span", {
          class: "cover-preview-badge",
          title: "This era is used by a song in the current preview",
          text: "In preview",
        }));
      }
      const row = el("div", { class: "cover-row" },
        thumb,
        el("div", { class: "cover-meta" }, ...meta),
        el("div", { class: "cover-actions" }, trackerButton, chooseButton, removeButton)
      );
      coverRows.set(scopeKey, row);
      return row;
    }
    function renderCoverRows() {
      if (!coverScopes.length) {
        coverScroll.replaceChildren(el("div", { class: "cover-none", text: "No eras loaded yet. Build a preview once and TagDeck will list every era from your trackers here. You can also add [covers] entries in config.toml." }));
        return;
      }
      coverRows.clear();
      const entries = coverScopes.map((scope) => ({ scope, row: null }));
      const usedEntries = entries
        .filter((entry) => coverUsedKeys.has(eraKey(entry.scope.key)))
        .sort((a, b) => (
          String(a.scope.artist || a.scope.tracker_label || "").localeCompare(String(b.scope.artist || b.scope.tracker_label || ""))
          || String(a.scope.era || a.scope.key).localeCompare(String(b.scope.era || b.scope.key))
        ));
      const otherEntries = entries.filter((entry) => !coverUsedKeys.has(eraKey(entry.scope.key)));
      for (const entry of otherEntries) entry.row = buildCoverRow(entry.scope);
      const groups = [];
      if (usedEntries.length) {
        groups.push(el("section", { class: "cover-group is-in-use" },
          el("div", { class: "cover-group-title" },
            el("strong", { text: "In this preview" }),
            el("span", { text: `${usedEntries.length} era${usedEntries.length === 1 ? "" : "s"} from your matched songs` })
          ),
          el("div", { class: "cover-group-rows" }, ...usedEntries.map((entry) => {
            entry.row = buildCoverRow(entry.scope, true);
            return entry.row;
          }))
        ));
      }
      const byArtist = new Map();
      for (const entry of otherEntries) {
        const artist = String(entry.scope.artist || entry.scope.tracker_label || "Custom / other");
        if (!byArtist.has(artist)) byArtist.set(artist, []);
        byArtist.get(artist).push(entry);
      }
      for (const artist of [...byArtist.keys()].sort((a, b) => a.localeCompare(b))) {
        const artistEntries = byArtist.get(artist);
        groups.push(el("section", { class: "cover-artist-block", "aria-label": `${artist} era covers` },
          el("div", { class: "cover-artist-heading" },
            el("span", { class: "cover-artist-kicker", text: "Artist" }),
            el("strong", { text: artist }),
            el("span", { class: "cover-artist-count", text: `${artistEntries.length} era${artistEntries.length === 1 ? "" : "s"}` })
          ),
          el("div", { class: "cover-group-rows" }, ...artistEntries.map((entry) => entry.row))
        ));
      }
      coverScroll.replaceChildren(el("div", { class: "cover-list" }, ...groups));
    }
    renderCoverRows();
    body.append(coverSection);

    // --- Matching
    const toleranceInput = el("input", { id: "settingTolerance", type: "number", min: "0", max: "60", step: "0.5", value: String(draft.length_tolerance_seconds), "aria-label": "Length tolerance in seconds" });
    const thresholdInput = el("input", { id: "settingThreshold", type: "number", min: "0", max: "100", step: "1", value: String(draft.fuzzy_title_threshold), "aria-label": "Fuzzy title minimum score" });
    const clearInput = el("input", { type: "checkbox", "aria-label": "Clear empty mapped fields" });
    clearInput.checked = draft.clear_empty_fields;
    const toggle = el("label", { class: "switch" }, clearInput, el("span", { class: "switch-track" }));
    const matchingSection = el("section", { class: "settings-section" },
      el("h3", { class: "settings-section-title" }, icon("sliders"), el("span", { text: "Matching and blanks" })),
      el("p", { class: "settings-section-desc", text: "Length is the last fallback after exact filename and title matching. Ambiguous results always wait for you." }),
      el("div", { class: "form-row" },
        el("div", {}, el("label", { class: "form-label", for: "settingTolerance", text: "Length tolerance" }), el("span", { class: "form-help", text: "Accept a tracker length within this many seconds." })),
        el("div", { class: "number-field" }, toleranceInput, el("span", { text: "± seconds" }))
      ),
      el("div", { class: "form-row" },
        el("div", {}, el("label", { class: "form-label", for: "settingThreshold", text: "Fuzzy title minimum" }), el("span", { class: "form-help", text: "Higher is stricter. Exact cleaned titles are unaffected." })),
        el("div", { class: "number-field" }, thresholdInput, el("span", { text: "/ 100" }))
      ),
      el("div", { class: "toggle-row" },
        el("div", {},
          el("span", { class: "form-label", text: "Clear mapped tags when the tracker cell is blank" }),
          el("span", { class: "form-help", text: "Off keeps the existing tag. On removes it when a managed template renders empty." })
        ),
        toggle
      )
    );
    body.append(matchingSection);

    // --- Community and tracker support
    const communityLinks = [
      ["Tracker compatibility", "https://github.com/TTVNerdWord/TagDeck/blob/main/docs/TRACKERS.md"],
      ["Report a tracker issue", "https://github.com/TTVNerdWord/TagDeck/issues/new?template=tracker_support.yml"],
      ["Contribute on GitHub", "https://github.com/TTVNerdWord/TagDeck/blob/main/CONTRIBUTING.md"],
    ];
    const communityButtons = communityLinks.map(([label, url]) => el("button", {
      class: "button subtle small", type: "button",
      onclick: async () => {
        setError("");
        const res = await callBridge("open_external", url);
        if (!res || !res.ok) setError((res && res.error) || "Could not open your web browser.");
      },
    }, icon("external"), el("span", { text: label })));
    const communitySection = el("section", { class: "settings-section" },
      el("h3", { class: "settings-section-title" }, icon("link"), el("span", { text: "Tracker support & community" })),
      el("p", { class: "settings-section-desc", text: "TagDeck is tested against a small, verified set of community sheets, not every tracker. A different sheet may use columns or tabs it has not been mapped for yet. Check the compatibility notes, or share the tracker so support can be added." }),
      el("div", { class: "config-buttons" }, ...communityButtons)
    );
    body.append(communitySection);

    // --- Config file
    const openConfigButton = el("button", {
      class: "button subtle small", type: "button",
      onclick: async () => {
        const res = await callBridge("open_config");
        if (!res || !res.ok) setError((res && res.error) || "Could not open config.toml.");
      },
    }, icon("external"), el("span", { text: "Open config file" }));
    const reloadButton = el("button", {
      class: "button subtle small", type: "button",
      onclick: async () => {
        if (busy) return;
        setError("");
        const res = await callBridge("reload_config");
        if (!res || !res.ok) {
          state.stale = !!state.preview;
          updateStatusUi();
          updateApplyBar();
          setError((res && res.error) || "Could not reload config.toml.");
          return;
        }
        state.meta = res.meta;
        state.configError = null;
        state.eras = Array.isArray(res.eras) ? res.eras : state.eras;
        state.coverScopes = mergeCoverScopes(res.cover_scopes || [], coverScopesFromConfigKeys(res.meta));
        dialog.close();
        state.stale = !!state.preview;
        hideError();
        updateControls();
        renderAll();
        showToast("config.toml reloaded");
        if (state.preview) runPreview();
      },
    }, icon("refresh"), el("span", { text: "Reload from disk" }));
    const configSection = el("section", { class: "settings-section" },
      el("h3", { class: "settings-section-title" }, icon("file"), el("span", { text: "Advanced configuration" })),
      el("p", { class: "settings-section-desc", text: "Column mappings, regex extractors, tag templates, and feature separators live in this file. Edits are reloaded when you save or build a preview." }),
      el("div", { class: "config-path-box" }, icon("file"), el("span", { text: meta.config_path })),
      el("div", { class: "config-buttons" }, openConfigButton, reloadButton)
    );
    body.append(configSection);
    body.append(errorBox);

    function setBusy(value) {
      busy = value;
      cancelButton.disabled = value;
      closeButton.disabled = value;
      saveButton.disabled = value;
      reloadButton.disabled = value;
      openConfigButton.disabled = value;
      albumInput.disabled = value;
      albumPresetButtons.querySelectorAll("button").forEach((button) => { button.disabled = value; });
      saveButton.textContent = value ? "Saving…" : "Save & rebuild preview";
    }

    saveButton.addEventListener("click", async () => {
      if (busy) return;
      setError("");
      const tolerance = Number(toleranceInput.value);
      const threshold = Number(thresholdInput.value);
      if (!Number.isFinite(tolerance) || tolerance < 0 || tolerance > 60) {
        setError("Length tolerance must be a number between 0 and 60 seconds.");
        toleranceInput.focus();
        return;
      }
      if (!Number.isFinite(threshold) || threshold < 0 || threshold > 100) {
        setError("Fuzzy title minimum must be a number between 0 and 100.");
        thresholdInput.focus();
        return;
      }
      if (!albumInput.value.trim()) {
        setError("Album template cannot be empty.");
        albumInput.focus();
        return;
      }
      const covers = {};
      for (const [scopeKey, path] of Object.entries(draft.covers)) {
        if (path) covers[scopeKey] = path;
      }
      const payload = {
        length_tolerance_seconds: tolerance,
        fuzzy_title_threshold: threshold,
        clear_empty_fields: clearInput.checked,
        feature_placement: draft.feature_placement,
        album_template: albumInput.value.trim(),
        versions_in_title: draft.versions_in_title,
        covers,
      };
      setBusy(true);
      const res = await callBridge("update_settings", payload);
      if (!dialog.isConnected) return;
      if (!res || !res.ok) {
        setBusy(false);
        setError((res && res.error) || "Could not save settings.");
        return;
      }
      state.meta = res.meta;
      state.configError = null;
      state.coverScopes = mergeCoverScopes(coverScopesFromConfigKeys(res.meta), state.coverScopes);
      dialog.close();
      state.stale = !!state.preview;
      hideError();
      updateControls();
      renderAll();
      showToast("Settings saved");
      if (state.preview) runPreview();
    });

    dialog.showModal();
    setTimeout(() => albumInput.focus(), 50);
  }

  function openBrokenConfigDialog() {
    let busy = false;
    let dialog;
    const errorBox = el("div", { class: "inline-error", role: "alert", text: state.configError || "config.toml could not be loaded." });
    const configPath = (state.meta && state.meta.config_path) || "";
    const closeButton = el("button", { class: "modal-close", type: "button", "aria-label": "Close", onclick: () => { if (!busy) dialog.close(); } }, icon("x"));
    const openButton = el("button", {
      class: "button", type: "button",
      onclick: async () => {
        const res = await callBridge("open_config");
        if (!res || !res.ok) errorBox.textContent = (res && res.error) || "Could not open config.toml.";
      },
    }, icon("external"), el("span", { text: "Open config file" }));
    const reloadButton = el("button", { class: "button primary", type: "button" }, icon("refresh"), el("span", { text: "Reload from disk" }));
    reloadButton.addEventListener("click", async () => {
      if (busy) return;
      busy = true;
      reloadButton.disabled = true;
      closeButton.disabled = true;
      reloadButton.replaceChildren(el("span", { class: "button-spinner" }), el("span", { text: "Reloading…" }));
      const res = await callBridge("reload_config");
      if (!res || !res.ok) {
        busy = false;
        reloadButton.disabled = false;
        closeButton.disabled = false;
        reloadButton.replaceChildren(icon("refresh"), el("span", { text: "Reload from disk" }));
        errorBox.textContent = (res && res.error) || "config.toml still has a problem.";
        return;
      }
      dialog.close();
      applyBootstrap(res);
    });
    const body = el("div", { class: "modal-body" },
      el("p", { class: "confirm-intro", text: "Fix the error in config.toml, save the file, then reload. Settings that depend on the config stay unavailable until it loads." }),
      configPath ? el("div", { class: "config-path-box" }, icon("file"), el("span", { text: configPath })) : null,
      el("div", { class: "config-buttons" }, openButton, reloadButton),
      errorBox
    );
    const footer = el("div", { class: "modal-footer" },
      el("span", { class: "modal-footer-note", text: "TagDeck never writes audio while config.toml is invalid." }),
      el("div", { class: "modal-footer-actions" },
        el("button", { class: "button", type: "button", text: "Close", onclick: () => { if (!busy) dialog.close(); } })
      )
    );
    dialog = el("dialog", { class: "modal", "aria-labelledby": "brokenConfigTitle" },
      modalHeader("Configuration", "config.toml needs attention", "", closeButton), body, footer
    );
    dialog.querySelector("h2").id = "brokenConfigTitle";
    wireDialog(dialog, { canClose: () => !busy });
    dialog.showModal();
  }

  // -------------------------------------------------------------- file pickers

  async function choosePath(method, input, button) {
    if (state.loading || state.manualBusy) return;
    button.disabled = true;
    const res = await callBridge(method, input.value.trim());
    button.disabled = false;
    if (!res || !res.ok) {
      showError("Couldn’t open the file picker", (res && res.error) || "Unknown error.");
      return;
    }
    if (res.path) {
      input.value = res.path;
      onInputsChanged();
    }
  }

  function appendSourceLine(value) {
    const line = String(value || "").trim();
    if (!line) return;
    const lines = sourceLines(els.sourceInput.value);
    if (!lines.includes(line)) lines.push(line);
    els.sourceInput.value = lines.join("\n");
    els.sourceInput.scrollTop = els.sourceInput.scrollHeight;
    onInputsChanged();
  }

  async function chooseCsvFile() {
    if (state.loading || state.manualBusy) return;
    els.browseCsvBtn.disabled = true;
    const res = await callBridge("choose_csv", els.sourceInput.value.trim());
    els.browseCsvBtn.disabled = false;
    if (!res || !res.ok) {
      showError("Couldn’t open the CSV picker", (res && res.error) || "Unknown error.");
      return;
    }
    if (res.path) appendSourceLine(res.path);
  }

  function openArtistGridDialog() {
    if (state.loading || state.manualBusy) return;
    let dialog;
    let timer = null;
    let searchSequence = 0;
    const errorBox = el("div", { class: "inline-error", role: "alert", hidden: true });
    const list = el("div", { class: "artist-list" });
    const searchInput = el("input", {
      type: "search",
      autocomplete: "off",
      spellcheck: "false",
      placeholder: "Search artists or tracker credits…",
      "aria-label": "Search ArtistGrid artists",
    });
    const closeButton = el("button", {
      class: "modal-close", type: "button", "aria-label": "Close ArtistGrid picker",
      onclick: () => dialog.close(),
    }, icon("x"));
    const addedLinks = () => sourceLines(els.sourceInput.value);
    function isArtistAdded(row) {
      if (!row.sheet_url) return false;
      const target = String(row.sheet_url).trim();
      return addedLinks().some((line) => {
        const raw = line.includes(" | ") ? line.split(" | ").slice(1).join(" | ").trim() : line.trim();
        return raw === target;
      });
    }
    function refreshAdded() {
      list.querySelectorAll("button[data-link]").forEach((button) => {
        const row = button._artistRow;
        if (!row) return;
        if (!row.sheet_url) {
          button.textContent = "No Sheet";
          button.disabled = true;
          return;
        }
        const added = isArtistAdded(row);
        button.textContent = added ? "Added" : "Add";
        button.disabled = added;
      });
    }
    function addArtist(row) {
      if (!row.sheet_url) return;
      appendSourceLine(`${row.name} | ${row.sheet_url}`);
      refreshAdded();
      showToast(`${row.name} added. Build the preview when ready.`);
    }
    async function loadArtists() {
      const sequence = ++searchSequence;
      errorBox.hidden = true;
      list.replaceChildren(el("div", { class: "artist-list-message", text: "Loading ArtistGrid artists…" }));
      const res = await callBridge("search_artists", searchInput.value.trim(), 24);
      if (sequence !== searchSequence || !list.isConnected) return;
      if (!res || !res.ok) {
        errorBox.textContent = (res && res.error) || "Could not load ArtistGrid artists.";
        errorBox.hidden = false;
        list.replaceChildren();
        return;
      }
      if (!res.rows.length) {
        list.replaceChildren(el("div", { class: "artist-list-message", text: "No artists match that search. Try a shorter name." }));
        return;
      }
      list.replaceChildren(...res.rows.map((row) => {
        const added = isArtistAdded(row);
        const addButton = el("button", {
          class: "button subtle small artist-add",
          type: "button",
          text: !row.sheet_url ? "No Sheet" : (added ? "Added" : "Add"),
        });
        addButton.dataset.link = row.url || row.name;
        addButton._artistRow = row;
        addButton.disabled = added || !row.sheet_url;
        addButton.addEventListener("click", () => addArtist(row));
        return el("div", { class: "artist-row" },
          el("div", { class: "artist-row-copy" },
            el("div", { class: "artist-name-line" },
              el("strong", { class: "artist-name", text: row.name }),
              row.best ? el("span", { class: "artist-badge", text: "Best" }) : null,
              !row.sheet_url ? el("span", { class: "artist-badge is-external", text: "External" }) : null
            ),
            el("span", { class: "artist-credit", text: row.credit || "ArtistGrid tracker" })
          ),
          addButton
        );
      }));
    }
    searchInput.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(loadArtists, 220);
    });
    searchInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        clearTimeout(timer);
        loadArtists();
      }
    });
    const searchBox = el("label", { class: "artist-search-box" }, icon("search"), searchInput);
    const body = el("div", { class: "modal-body" },
      searchBox,
      errorBox,
      list,
      el("div", { class: "artistgrid-note" }, icon("info"),
        el("span", { text: "ArtistGrid is used only to find trackers here. Added entries become labelled Google Sheet links; TagDeck reads the tabs configured in [tracker].tab_names (Unreleased and Released in the starter config)." })
      )
    );
    const footer = el("div", { class: "modal-footer" },
      el("span", { class: "modal-footer-note", text: "Added trackers appear as labelled Google Sheet links, one per line." }),
      el("div", { class: "modal-footer-actions" },
        el("button", { class: "button primary", type: "button", text: "Done", onclick: () => dialog.close() })
      )
    );
    dialog = el("dialog", { class: "modal artistgrid-dialog", "aria-labelledby": "artistGridTitle" },
      modalHeader("ArtistGrid directory", "Add Sheet trackers from ArtistGrid", "Search artists and add their Google Sheet links. TagDeck reads the tabs configured in config.toml, so you can match a mixed-artist folder.", closeButton),
      body, footer
    );
    dialog.querySelector("h2").id = "artistGridTitle";
    wireDialog(dialog);
    dialog.showModal();
    setTimeout(() => searchInput.focus(), 50);
    loadArtists();
  }

  // ------------------------------------------------------------------- setup

  function bindEvents() {
    els.folderInput.addEventListener("input", onInputsChanged);
    els.sourceInput.addEventListener("input", onInputsChanged);
    els.folderInput.addEventListener("keydown", (event) => { if (event.key === "Enter") runPreview(); });
    els.previewBtn.addEventListener("click", runPreview);
    els.settingsBtn.addEventListener("click", openSettings);
    els.themeBtn.addEventListener("click", toggleTheme);
    els.errorSettingsBtn.addEventListener("click", openSettings);
    els.errorCloseBtn.addEventListener("click", hideError);
    els.browseFolderBtn.addEventListener("click", () => choosePath("choose_folder", els.folderInput, els.browseFolderBtn));
    els.openMusicFolderBtn.addEventListener("click", () => {
      if (state.meta && state.meta.music_dir) openOutputFolder(state.meta.music_dir);
      else showToast("The app music folder is not ready yet.");
    });
    els.browseCsvBtn.addEventListener("click", chooseCsvFile);
    els.artistGridBtn.addEventListener("click", openArtistGridDialog);
    els.applyBtn.addEventListener("click", openConfirmDialog);
    els.convertBtn.addEventListener("click", openConvertDialog);
    els.sendBtn.addEventListener("click", openSendDialog);
    els.searchInput.addEventListener("input", () => {
      state.search = els.searchInput.value;
      refreshTableView();
      updateApplyBar();
      els.tableScroll.scrollTop = 0;
    });
    els.masterCheckbox.addEventListener("change", () => toggleAllVisible(els.masterCheckbox.checked));
    els.warningSummaryBtn.addEventListener("click", () => {
      const open = els.warningSummaryBtn.getAttribute("aria-expanded") === "true";
      els.warningSummaryBtn.setAttribute("aria-expanded", open ? "false" : "true");
      els.warningList.hidden = open;
      const toggle = els.warningSummaryBtn.querySelector(".warning-toggle");
      if (toggle) toggle.textContent = open ? "Details" : "Hide details";
    });
    document.querySelectorAll(".filter-tab").forEach((tab) => {
      tab.addEventListener("click", () => setFilter(tab.dataset.filter));
    });
  }

  function start() {
    const ids = [
      "statusPill", "statusText", "themeBtn", "settingsBtn",
      "folderInput", "browseFolderBtn", "openMusicFolderBtn", "sourceInput", "sourceCountBadge", "browseCsvBtn", "artistGridBtn", "previewBtn", "previewBtnLabel",
      "errorBanner", "errorTitle", "errorMessage", "errorSettingsBtn", "errorCloseBtn",
      "emptyState", "staleNotice", "resultsSection", "warningBanner", "warningSummaryBtn", "warningSummary", "warningList",
      "searchInput", "tableScroll", "trackTableBody", "tableEmpty", "tableEmptyTitle", "tableEmptyText",
      "masterCheckbox", "resultsCount", "tableHint", "inspector", "applyBar", "applyStatus", "applySummary",
      "applyNote", "sendBtn", "convertBtn", "applyBtn", "applyBtnLabel", "modalRoot", "toastRoot",
    ];
    for (const id of ids) els[id] = document.getElementById(id);
    try {
      state.theme = localStorage.getItem("tagdeck-theme") === "dark" ? "dark" : "light";
    } catch (err) {
      state.theme = "light";
    }
    applyTheme(state.theme);
    bindEvents();
    updateSourceBadge();
    renderAll();
    window.addEventListener("pywebviewready", init);
    if (api()) init();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
