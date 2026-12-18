/* ChessStatsOBS Web Studio Runtime */
(function () {
  "use strict";

  const VALID_TCS = ["bullet", "blitz", "rapid", "daily"];
  const VALID_VIEWS = ["studio", "gallery", "monitor", "settings"];
  const MODE_DESCS = {
    auto: "Shows only the single time control you played most recently — W-D-L, rating & streaks auto-switch together.",
    combined: "Merges W-D-L, win rate, streaks & form into one combined scoreboard across all selected time controls.",
    separate: "Replaces the combined total with individual side-by-side cards (rating, delta, W-D-L & win rate) per time control.",
  };
  const MODE_NAMES = {
    auto: "Auto-Switch",
    combined: "Combined Total",
    separate: "Separate Breakdown",
  };

  const state = {
    view: "studio",
    presets: [],
    categories: [],
    activePreset: "default_glass",
    config: null,
    configJson: "",
    snapshot: null,
    health: null,
    server: null,
    version: null,
    appVersion: "4.0.0",
    lastMultiMode: "combined",
    failCount: 0,
    shutdownRequested: false,
    lastStudioPreviewUrl: "",
    preview: {
      bg: "bg-checker",
      mock: false,
      fit: true,
    },
    gallery: {
      renderedOnce: false,
      selectedCategory: "All",
      searchQuery: "",
      bg: "bg-checker",
      useMock: true,
    },
  };

  const $ = (id) => document.getElementById(id);

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function showToast(msg, kind = "ok") {
    const toast = $("toast");
    toast.textContent = msg;
    toast.className = "toast show" + (kind === "warn" ? " is-warn" : kind === "error" ? " is-error" : "");
    clearTimeout(window._csToastTimer);
    window._csToastTimer = setTimeout(() => {
      toast.classList.remove("show");
    }, 2600);
  }

  function showConfirmModal({ title, message, confirmLabel = "Confirm", danger = true }) {
    return new Promise((resolve) => {
      const modal = $("confirm-modal");
      const titleEl = $("modal-title");
      const msgEl = $("modal-message");
      const cancelBtn = $("modal-cancel");
      const confirmBtn = $("modal-confirm");

      titleEl.textContent = title;
      msgEl.textContent = message;
      confirmBtn.textContent = confirmLabel;
      confirmBtn.className = "btn " + (danger ? "btn-danger" : "btn-primary");
      modal.classList.remove("hidden");

      function cleanup(result) {
        modal.classList.add("hidden");
        cancelBtn.removeEventListener("click", onCancel);
        confirmBtn.removeEventListener("click", onConfirm);
        modal.removeEventListener("click", onBackdrop);
        document.removeEventListener("keydown", onKey);
        resolve(result);
      }

      function onCancel() { cleanup(false); }
      function onConfirm() { cleanup(true); }
      function onBackdrop(e) { if (e.target === modal) cleanup(false); }
      function onKey(e) { if (e.key === "Escape") cleanup(false); }

      cancelBtn.addEventListener("click", onCancel);
      confirmBtn.addEventListener("click", onConfirm);
      modal.addEventListener("click", onBackdrop);
      document.addEventListener("keydown", onKey);
    });
  }

  async function copyText(text, successMsg) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        showToast(successMsg || ("Copied: " + text));
        return true;
      }
    } catch (_err) {
      // Fall back to textarea copy
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      if (ok) {
        showToast(successMsg || ("Copied: " + text));
        return true;
      }
    } catch (_err) {
      // Ignore
    }
    window.prompt("Copy URL:", text);
    return false;
  }

  function formatDelta(val) {
    const n = Number(val) || 0;
    if (n > 0) return "+" + n;
    if (n < 0) return String(n);
    return "+0";
  }

  function formatLocalSyncTime(isoStr) {
    if (!isoStr) return "Pending";
    try {
      const dt = new Date(isoStr);
      if (Number.isNaN(dt.getTime())) return "Synced";
      return dt.toLocaleTimeString();
    } catch (_err) {
      return "Synced";
    }
  }

  function toDatetimeLocalValue(str) {
    const raw = String(str || "").trim();
    if (!raw) return "";
    const normalized = raw.replace(" ", "T");
    return normalized.slice(0, 16);
  }

  function fromDatetimeLocalValue(val) {
    const raw = String(val || "").trim();
    if (!raw) return "";
    return raw.replace("T", " ").slice(0, 16);
  }

  function formatLocalDateTime(dateObj) {
    const pad = (n) => String(n).padStart(2, "0");
    return (
      dateObj.getFullYear() +
      "-" +
      pad(dateObj.getMonth() + 1) +
      "-" +
      pad(dateObj.getDate()) +
      " " +
      pad(dateObj.getHours()) +
      ":" +
      pad(dateObj.getMinutes())
    );
  }

  function titleCase(str) {
    const s = String(str || "");
    return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
  }

  async function apiPost(path, body = null) {
    const opts = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    };
    if (body !== null) {
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(path, opts);
    let data = {};
    try {
      data = await res.json();
    } catch (_err) {
      data = {};
    }
    if (!res.ok) {
      throw new Error(data.error || ("HTTP " + res.status));
    }
    return data;
  }

  function getInitialView() {
    const p = window.location.pathname.toLowerCase();
    const h = window.location.hash.replace(/^#/, "").toLowerCase();
    if (VALID_VIEWS.includes(h)) return h;
    if (p === "/gallery" || p === "/preview") return "gallery";
    return "studio";
  }

  function switchView(viewName, updateHistory = true) {
    const target = VALID_VIEWS.includes(viewName) ? viewName : "studio";
    state.view = target;

    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-view") === target);
    });

    VALID_VIEWS.forEach((v) => {
      const panel = $("view-" + v);
      if (panel) panel.classList.toggle("hidden", v !== target);
    });

    if (updateHistory) {
      const nextUrl = target === "gallery" ? "/gallery" : "/#" + target;
      try {
        window.history.replaceState(null, "", nextUrl);
      } catch (_err) {
        // Ignore
      }
    }

    if (target === "gallery" && !state.gallery.renderedOnce && state.presets.length > 0) {
      renderGalleryGrid();
    }
  }

  function findPresetInfo(slug) {
    return state.presets.find((p) => p.slug === slug) || state.presets[0] || null;
  }

  function populatePresetSelectors() {
    const studioSelect = $("studio-preset-select");
    const customSelect = $("url-custom-style");
    const prevCustom = customSelect.value;

    clearNode(studioSelect);
    clearNode(customSelect);

    const optDefault = document.createElement("option");
    optDefault.value = "";
    optDefault.textContent = "Use Active";
    customSelect.appendChild(optDefault);

    const grouped = new Map();
    state.presets.forEach((p) => {
      const cat = p.category || "Classic";
      if (!grouped.has(cat)) grouped.set(cat, []);
      grouped.get(cat).push(p);
    });

    grouped.forEach((items, cat) => {
      const groupStudio = document.createElement("optgroup");
      groupStudio.label = cat;
      const groupCustom = document.createElement("optgroup");
      groupCustom.label = cat;

      items.forEach((p) => {
        const opt1 = document.createElement("option");
        opt1.value = p.slug;
        opt1.textContent = p.name;
        groupStudio.appendChild(opt1);

        const opt2 = document.createElement("option");
        opt2.value = p.slug;
        opt2.textContent = p.name;
        groupCustom.appendChild(opt2);
      });

      studioSelect.appendChild(groupStudio);
      customSelect.appendChild(groupCustom);
    });

    if (state.activePreset && document.activeElement !== studioSelect) {
      studioSelect.value = state.activePreset;
    }
    if (prevCustom && state.presets.some((p) => p.slug === prevCustom)) {
      customSelect.value = prevCustom;
    }

    $("nav-preset-count").textContent = String(state.presets.length || 0);
  }

  function updatePresetCardInfo(slug) {
    const info = findPresetInfo(slug);
    if (!info) return;
    $("studio-preset-name").textContent = info.name;
    $("studio-preset-cat").textContent = info.category;
    $("studio-preset-desc").textContent = info.description || "";
    const sel = $("studio-preset-select");
    if (document.activeElement !== sel && sel.value !== info.slug) {
      sel.value = info.slug;
    }
  }

  function refreshStudioPreview(force = false) {
    const params = new URLSearchParams();
    params.set("style", state.activePreset || "default_glass");
    if (state.preview.fit) params.set("fit", "1");
    if (state.preview.mock) params.set("mock", "1");
    if (state.version !== null && state.version !== undefined) {
      params.set("_v", String(state.version));
    }

    const previewUrl = "/overlay?" + params.toString();
    const frame = $("studio-preview-frame");
    if (force || previewUrl !== state.lastStudioPreviewUrl) {
      state.lastStudioPreviewUrl = previewUrl;
      frame.src = previewUrl;
    }

    const openParams = new URLSearchParams();
    openParams.set("style", state.activePreset || "default_glass");
    if (state.preview.mock) openParams.set("mock", "1");
    $("studio-preview-open").href = "/overlay?" + openParams.toString();

    const badge = $("preview-mode-badge");
    badge.textContent = state.preview.mock ? "MOCK" : "LIVE";
    badge.classList.toggle("is-mock", state.preview.mock);

    const stage = $("studio-preview-stage");
    stage.className = "studio-preview-stage " + state.preview.bg;
  }

  function updateObsUrl() {
    const origin = (state.server && state.server.base_url) || window.location.origin;
    const base = origin + "/overlay";
    const useCustom = $("chk-custom-url").checked;
    let finalUrl = base;

    if (useCustom) {
      const params = new URLSearchParams();
      const acc = $("url-custom-account").value;
      const tc = $("url-custom-tc").value;
      const style = $("url-custom-style").value;
      const mode = $("url-custom-mode").value;
      const scaleRaw = $("url-custom-scale").value.trim();

      if (acc) params.set("account", acc);
      if (tc) params.set("tc", tc);
      if (style) params.set("style", style);
      if (mode) params.set("mode", mode);
      if (scaleRaw) {
        const parsed = parseFloat(scaleRaw);
        if (Number.isFinite(parsed) && parsed >= 0.5 && parsed <= 3.0) {
          params.set("scale", String(parsed));
        }
      }
      const qs = params.toString();
      if (qs) finalUrl = base + "?" + qs;
    }

    $("obs-url-input").value = finalUrl;
    $("btn-open-obs-url").href = finalUrl;
  }

  function getSelectedTcsFromConfig(cfg) {
    const filters = (cfg && cfg.filters) || {};
    if (filters.tracking_mode === "single") {
      return [filters.single_tc || "blitz"];
    }
    const list = Array.isArray(filters.time_controls) ? filters.time_controls : ["bullet", "blitz", "rapid"];
    return list.length ? list : ["blitz"];
  }

  function renderAccountsList(cfg, snap) {
    const listEl = $("accounts-list");
    const emptyEl = $("accounts-empty-hint");
    clearNode(listEl);

    const accounts = (cfg && cfg.accounts) || [];
    const liveByUser = new Map();
    ((snap && snap.accounts) || []).forEach((a) => {
      if (a && a.username) liveByUser.set(String(a.username).toLowerCase(), a);
    });

    const hasEnabled = accounts.some((a) => a.enabled);
    emptyEl.classList.toggle("hidden", accounts.length > 0 && hasEnabled);

    accounts.forEach((acc, idx) => {
      const row = document.createElement("div");
      row.className = "account-row" + (acc.enabled ? "" : " is-disabled");

      const switchLbl = document.createElement("label");
      switchLbl.className = "switch-label";
      switchLbl.title = acc.enabled ? "Disable account" : "Enable account";
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = Boolean(acc.enabled);
      chk.addEventListener("change", () => toggleAccountAt(idx));
      const ui = document.createElement("span");
      ui.className = "switch-ui";
      switchLbl.appendChild(chk);
      switchLbl.appendChild(ui);
      row.appendChild(switchLbl);

      const ident = document.createElement("div");
      ident.className = "acc-identity";
      const nameLine = document.createElement("div");
      nameLine.className = "acc-name-line";
      const uname = document.createElement("span");
      uname.textContent = acc.username;
      nameLine.appendChild(uname);
      if (acc.label) {
        const tag = document.createElement("span");
        tag.className = "acc-label-tag";
        tag.textContent = acc.label;
        nameLine.appendChild(tag);
      }
      ident.appendChild(nameLine);
      row.appendChild(ident);

      const statusPill = document.createElement("span");
      statusPill.className = "acc-status-pill";
      const liveInfo = liveByUser.get(String(acc.username).toLowerCase());
      if (!acc.enabled) {
        statusPill.textContent = "Disabled";
      } else if (liveInfo && liveInfo.error) {
        statusPill.textContent = "Error: " + liveInfo.error;
        statusPill.classList.add("is-err");
      } else if (liveInfo && liveInfo.rating > 0) {
        const tc = String(liveInfo.active_tc || "").toUpperCase();
        statusPill.textContent = tc + " " + liveInfo.rating + " (" + formatDelta(liveInfo.rating_change) + ")";
        statusPill.classList.add("is-live");
      } else if (liveInfo) {
        statusPill.textContent = "No games yet";
      } else {
        statusPill.textContent = "Pending sync";
      }
      row.appendChild(statusPill);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "mini-btn";
      removeBtn.textContent = "Remove";
      removeBtn.addEventListener("click", () => removeAccountAt(idx));
      row.appendChild(removeBtn);

      listEl.appendChild(row);
    });
  }

  function syncAccountDropdowns(cfg) {
    const enabled = ((cfg && cfg.accounts) || []).filter((a) => a.enabled);

    // Goal account select
    const goalSel = $("select-goal-account");
    if (document.activeElement !== goalSel) {
      const targetGoalAcc = ((cfg && cfg.goal && cfg.goal.account) || "").trim();
      clearNode(goalSel);
      const autoOpt = document.createElement("option");
      autoOpt.value = "";
      autoOpt.textContent = "Auto (Active Account)";
      goalSel.appendChild(autoOpt);

      enabled.forEach((a) => {
        const opt = document.createElement("option");
        opt.value = a.username;
        opt.textContent = a.label ? a.label + " (" + a.username + ")" : a.username;
        goalSel.appendChild(opt);
      });
      const matched = enabled.find((a) => a.username.toLowerCase() === targetGoalAcc.toLowerCase());
      goalSel.value = matched ? matched.username : "";
    }

    // Custom OBS URL account select
    const urlAccSel = $("url-custom-account");
    const prevUrlAcc = urlAccSel.value;
    clearNode(urlAccSel);
    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = "All Enabled";
    urlAccSel.appendChild(allOpt);
    enabled.forEach((a) => {
      const opt = document.createElement("option");
      opt.value = a.username;
      opt.textContent = a.label ? a.label + " (" + a.username + ")" : a.username;
      urlAccSel.appendChild(opt);
    });
    urlAccSel.value = enabled.some((a) => a.username === prevUrlAcc) ? prevUrlAcc : "";

    // Gallery OBS URL account filter
    const galAccSel = $("gallery-acc-filter");
    const prevGalAcc = galAccSel.value;
    clearNode(galAccSel);
    const galAllOpt = document.createElement("option");
    galAllOpt.value = "";
    galAllOpt.textContent = "Account: All Enabled";
    galAccSel.appendChild(galAllOpt);
    enabled.forEach((a) => {
      const opt = document.createElement("option");
      opt.value = a.username;
      opt.textContent = "Account: " + (a.label || a.username);
      galAccSel.appendChild(opt);
    });
    galAccSel.value = enabled.some((a) => a.username === prevGalAcc) ? prevGalAcc : "";

    // Sidebar account pill
    const pill = $("sidebar-accounts-pill");
    if (!enabled.length) {
      pill.textContent = "No active accounts";
      pill.className = "meta-val accent-gold";
    } else if (enabled.length === 1) {
      pill.textContent = enabled[0].label || enabled[0].username;
      pill.className = "meta-val accent-blue";
    } else {
      const first = enabled[0].label || enabled[0].username;
      pill.textContent = first + " +" + (enabled.length - 1);
      pill.className = "meta-val accent-blue";
    }
  }

  function syncTcAndModeUi(cfg) {
    const filters = (cfg && cfg.filters) || {};
    const selectedTcs = getSelectedTcsFromConfig(cfg);
    if (filters.tracking_mode && filters.tracking_mode !== "single" && MODE_NAMES[filters.tracking_mode]) {
      state.lastMultiMode = filters.tracking_mode;
    }

    document.querySelectorAll("#tc-toggle-group .tc-pill-btn").forEach((btn) => {
      const tc = btn.getAttribute("data-tc");
      btn.classList.toggle("is-active", selectedTcs.includes(tc));
    });

    const isSingle = selectedTcs.length === 1;
    document.querySelectorAll("#multi-mode-group .seg-btn").forEach((btn) => {
      const mode = btn.getAttribute("data-mode");
      btn.disabled = isSingle;
      btn.classList.toggle("is-active", !isSingle && mode === state.lastMultiMode);
    });

    const modeHint = $("mode-hint");
    let modeSummary;
    if (isSingle) {
      const tcTitle = titleCase(selectedTcs[0]);
      modeHint.textContent = "Single time control active: showing " + tcTitle + " only (W-D-L, rating & streaks).";
      modeSummary = tcTitle + " only";
    } else {
      modeHint.textContent = MODE_DESCS[state.lastMultiMode] || "";
      modeSummary = selectedTcs.map(titleCase).join(" + ") + " · " + (MODE_NAMES[state.lastMultiMode] || "Combined Total");
    }

    const ratedOnly = filters.rated_only !== false;
    const standardOnly = filters.standard_only !== false;
    $("chk-rated-only").checked = ratedOnly;
    $("chk-standard-only").checked = standardOnly;

    const fullSummary = [
      modeSummary,
      ratedOnly ? "Rated" : "Rated + Unrated",
      standardOnly ? "Standard" : "All Variants",
    ].join(" · ");

    $("filter-summary").textContent = fullSummary;
    $("studio-active-summary").textContent = fullSummary;
  }

  function syncControlsFromConfig(cfg) {
    if (!cfg) return;
    state.activePreset = cfg.display && cfg.display.preset ? cfg.display.preset : "default_glass";

    const startInput = $("input-start-dt");
    if (document.activeElement !== startInput) {
      startInput.value = toDatetimeLocalValue(cfg.start_datetime);
    }

    syncTcAndModeUi(cfg);
    updatePresetCardInfo(state.activePreset);

    const scaleInput = $("input-scale");
    const scaleVal = Number((cfg.display && cfg.display.scale) || 1.5);
    if (document.activeElement !== scaleInput) {
      scaleInput.value = String(scaleVal);
    }
    $("scale-value-badge").textContent = scaleVal.toFixed(2) + "x";

    const isSeparateMode = Boolean(
      cfg.filters && cfg.filters.tracking_mode === "separate" && getSelectedTcsFromConfig(cfg).length >= 2
    );
    document.querySelectorAll("#section-toggles input[data-display-key]").forEach((chk) => {
      const key = chk.getAttribute("data-display-key");
      if (key === "show_tc_breakdown" && isSeparateMode) {
        chk.checked = true;
        chk.disabled = true;
        if (chk.parentElement) chk.parentElement.title = "Always enabled in Separate Breakdown mode";
      } else {
        chk.disabled = false;
        chk.checked = cfg.display ? cfg.display[key] === true || (key !== "show_tc_breakdown" && cfg.display[key] !== false) : key !== "show_tc_breakdown";
        if (chk.parentElement) chk.parentElement.title = "";
      }
    });

    // Goal controls
    const goal = cfg.goal || {};
    $("chk-goal-enabled").checked = Boolean(goal.enabled);
    if (document.activeElement !== $("input-goal-title")) {
      $("input-goal-title").value = goal.title || "Road to 2000";
    }
    if (document.activeElement !== $("select-goal-tc")) {
      $("select-goal-tc").value = goal.time_control || "blitz";
    }
    if (document.activeElement !== $("input-goal-start")) {
      $("input-goal-start").value = goal.start_rating ? String(goal.start_rating) : "";
    }
    if (document.activeElement !== $("input-goal-target")) {
      $("input-goal-target").value = String(goal.target_rating || 2000);
    }

    // Settings controls
    const api = cfg.api || {};
    if (document.activeElement !== $("input-api-contact")) {
      $("input-api-contact").value = api.contact || "";
    }
    if (document.activeElement !== $("input-poll-interval")) {
      $("input-poll-interval").value = String(api.poll_interval || 15);
    }
    if (document.activeElement !== $("input-port")) {
      $("input-port").value = String(cfg.port || 8001);
    }
    $("chk-auto-open").checked = Boolean(cfg.auto_open_browser);

    syncAccountDropdowns(cfg);
    updateObsUrl();
    updatePortWarning();
    refreshStudioPreview();

    if (state.gallery.renderedOnce) {
      refreshGalleryActiveHighlights();
    }
  }

  function updatePortWarning() {
    if (!state.server || !state.config) return;
    const configured = Number($("input-port").value || state.config.port);
    const activePort = Number(state.server.port);
    const mismatch = Number.isFinite(configured) && configured !== activePort;
    $("port-restart-note").classList.toggle("hidden", !mismatch);
  }

  function renderMonitor(snap, health, serverTime) {
    const p = (snap && snap.primary) || {};
    const wins = Number(p.wins || 0);
    const draws = Number(p.draws || 0);
    const losses = Number(p.losses || 0);
    const total = Number(p.total_games || wins + draws + losses);

    $("mon-record").textContent = wins + "W - " + draws + "D - " + losses + "L";
    const wr = total > 0 ? Number(p.win_rate || 0).toFixed(1).replace(/\.0$/, "") + "%" : "0%";
    $("mon-winrate").textContent = "Win Rate: " + wr + " · " + total + " Game" + (total === 1 ? "" : "s");

    const denom = total > 0 ? total : 1;
    $("mon-bar-win").style.width = (total > 0 ? (wins / denom) * 100 : 0) + "%";
    $("mon-bar-draw").style.width = (total > 0 ? (draws / denom) * 100 : 0) + "%";
    $("mon-bar-loss").style.width = (total > 0 ? (losses / denom) * 100 : 0) + "%";

    const rating = Number(p.rating || 0);
    const rChange = Number(p.rating_change || 0);
    $("mon-rating").textContent = rating > 0 ? String(rating) : "----";
    const deltaEl = $("mon-rating-delta");
    deltaEl.textContent = rating > 0 ? formatDelta(rChange) : "--";
    deltaEl.className = "delta-pill" + (rating > 0 ? (rChange > 0 ? " is-pos" : rChange < 0 ? " is-neg" : "") : "");

    const activeAcc = p.active_account || "No account";
    const activeTc = String(p.active_tc || "").toUpperCase() || "SESSION";
    const monMode = p.tracking_mode || "combined";
    const recordLbl = $("mon-record-label");
    if (monMode === "auto" || monMode === "single") {
      recordLbl.textContent = "Session Record (" + activeTc + " only)";
    } else if (monMode === "separate") {
      recordLbl.textContent = "All Selected Modes Total";
    } else {
      recordLbl.textContent = "Combined Session Record";
    }
    $("mon-active-context").textContent = activeAcc + " · " + activeTc;

    $("mon-peak").textContent = p.session_peak > 0 ? String(p.session_peak) : "----";
    $("mon-perf").textContent =
      "Low: " + (p.session_low > 0 ? p.session_low : "----") +
      " · TPR: " + (p.performance_rating > 0 ? p.performance_rating : "----");

    $("mon-accuracy").textContent =
      p.avg_accuracy !== null && p.avg_accuracy !== undefined
        ? Number(p.avg_accuracy).toFixed(1) + "%"
        : "--";

    const st = p.current_streak || {};
    let streakTxt = "No Streak";
    if (st.count && st.type !== "none") {
      streakTxt = st.count + (st.type === "win" ? "W" : st.type === "loss" ? "L" : "D") + " Streak";
    }
    $("mon-streak").textContent = streakTxt + " · Best " + (p.best_win_streak || 0) + "W";
    $("mon-session-mode").textContent = MODE_NAMES[p.tracking_mode] || titleCase(p.tracking_mode || "combined");

    // Form strip
    const formEl = $("monitor-form-strip");
    clearNode(formEl);
    const formList = Array.isArray(p.recent_form) ? p.recent_form : [];
    if (!formList.length) {
      const empty = document.createElement("span");
      empty.className = "card-sub";
      empty.textContent = "No finished games recorded in the current session window yet.";
      formEl.appendChild(empty);
    } else {
      formList.forEach((item) => {
        const pill = document.createElement("span");
        const out = item && item.outcome ? item.outcome : "draw";
        pill.className = "form-pill " + (out === "win" ? "is-win" : out === "loss" ? "is-loss" : "is-draw");
        const letter = out === "win" ? "W" : out === "loss" ? "L" : "D";
        const tcLabel = item.tc ? String(item.tc).toUpperCase() + " " : "";
        const rtgLabel = item.rating ? " · " + item.rating : "";
        pill.textContent = letter + " " + tcLabel + rtgLabel;
        formEl.appendChild(pill);
      });
    }

    // Per-TC breakdown
    const tcGrid = $("monitor-tc-grid");
    clearNode(tcGrid);
    const tcs = Object.entries((snap && snap.time_controls) || {});
    $("monitor-tc-card").classList.toggle("is-separate-highlight", monMode === "separate" && tcs.length >= 2);
    if (!tcs.length) {
      const empty = document.createElement("span");
      empty.className = "card-sub";
      empty.textContent = "No time controls selected.";
      tcGrid.appendChild(empty);
    } else {
      tcs.forEach(([tc, info]) => {
        const tcW = Number(info.wins || 0);
        const tcD = Number(info.draws || 0);
        const tcL = Number(info.losses || 0);
        const tcTot = tcW + tcD + tcL;
        const tcWr = tcTot > 0 ? Number(info.win_rate !== undefined ? info.win_rate : (tcW / tcTot) * 100).toFixed(0) + "%" : "0%";

        const tile = document.createElement("div");
        tile.className = "breakdown-tile" + (tc === p.active_tc ? " is-active" : "");

        const top = document.createElement("div");
        top.className = "breakdown-top";
        const name = document.createElement("span");
        name.textContent = tc.toUpperCase();
        const chg = document.createElement("span");
        chg.textContent = info.rating > 0 ? formatDelta(info.rating_change) : "--";
        if (info.rating_change > 0) chg.className = "accent-green";
        else if (info.rating_change < 0) chg.style.color = "var(--danger)";
        top.appendChild(name);
        top.appendChild(chg);

        const rtg = document.createElement("div");
        rtg.className = "breakdown-rating mono";
        rtg.textContent = info.rating > 0 ? String(info.rating) : "----";

        const metaRow = document.createElement("div");
        metaRow.className = "breakdown-meta-row";
        const rec = document.createElement("div");
        rec.className = "breakdown-record mono";
        rec.textContent = tcW + "W - " + tcD + "D - " + tcL + "L";
        const wrBadge = document.createElement("span");
        wrBadge.className = "breakdown-wr mono";
        wrBadge.textContent = tcTot > 0 ? tcWr + " WR" : "--";
        metaRow.appendChild(rec);
        metaRow.appendChild(wrBadge);

        const ratio = document.createElement("div");
        ratio.className = "tc-tile-ratio";
        const tcDenom = tcTot > 0 ? tcTot : 1;
        const bw = document.createElement("span");
        bw.className = "tc-tile-bar-w";
        bw.style.width = (tcTot > 0 ? (tcW / tcDenom) * 100 : 0) + "%";
        const bd = document.createElement("span");
        bd.className = "tc-tile-bar-d";
        bd.style.width = (tcTot > 0 ? (tcD / tcDenom) * 100 : 0) + "%";
        const bl = document.createElement("span");
        bl.className = "tc-tile-bar-l";
        bl.style.width = (tcTot > 0 ? (tcL / tcDenom) * 100 : 0) + "%";
        ratio.appendChild(bw);
        ratio.appendChild(bd);
        ratio.appendChild(bl);

        tile.appendChild(top);
        tile.appendChild(rtg);
        tile.appendChild(metaRow);
        tile.appendChild(ratio);
        tcGrid.appendChild(tile);
      });
    }

    // Per-Account breakdown
    const accGrid = $("monitor-accounts-grid");
    clearNode(accGrid);
    const accList = Array.isArray(snap && snap.accounts) ? snap.accounts : [];
    if (!accList.length) {
      const empty = document.createElement("span");
      empty.className = "card-sub";
      empty.textContent = "No enabled accounts yet.";
      accGrid.appendChild(empty);
    } else {
      accList.forEach((acc) => {
        const tile = document.createElement("div");
        tile.className = "breakdown-tile" + (
          acc.username && p.active_account && acc.username.toLowerCase() === p.active_account.toLowerCase()
            ? " is-active"
            : ""
        );
        const top = document.createElement("div");
        top.className = "breakdown-top";
        const name = document.createElement("span");
        name.textContent = acc.display_name || acc.username;
        const tcTag = document.createElement("span");
        tcTag.textContent = String(acc.active_tc || "").toUpperCase();
        top.appendChild(name);
        top.appendChild(tcTag);

        const rtg = document.createElement("div");
        rtg.className = "breakdown-rating mono";
        rtg.textContent = acc.error ? "Error" : (acc.rating > 0 ? String(acc.rating) + " (" + formatDelta(acc.rating_change) + ")" : "----");

        const rec = document.createElement("div");
        rec.className = "breakdown-record mono";
        const stObj = acc.stats || {};
        rec.textContent = acc.error
          ? String(acc.error)
          : (stObj.wins || 0) + "W - " + (stObj.draws || 0) + "D - " + (stObj.losses || 0) + "L";

        tile.appendChild(top);
        tile.appendChild(rtg);
        tile.appendChild(rec);
        accGrid.appendChild(tile);
      });
    }

    // Goal cards (Studio mini preview + Monitor full card)
    const goal = (snap && snap.goal) || {};
    const goalEnabled = Boolean(goal.enabled);
    const pct = Math.max(0, Math.min(100, Number(goal.progress_pct) || 0));
    const goalText = (goal.current_rating > 0 ? goal.current_rating : "----") + " / " + (goal.target_rating || "");

    $("studio-goal-preview").classList.toggle("hidden", !goalEnabled);
    $("studio-goal-preview-text").textContent = goalText;
    $("studio-goal-preview-pct").textContent = Math.round(pct) + "%";
    $("studio-goal-preview-fill").style.width = pct.toFixed(1) + "%";

    $("monitor-goal-card").classList.toggle("hidden", !goalEnabled);
    $("mon-goal-title").textContent = goal.title || "Road to Elo";
    $("mon-goal-sub").textContent =
      goalText + " · " + (goal.reached ? "Goal Reached!" : (goal.remaining || 0) + " Elo to go");
    $("mon-goal-pct").textContent = Math.round(pct) + "%";
    $("mon-goal-fill").style.width = pct.toFixed(1) + "%";

    // Error banner
    const lastErr = health && health.last_error;
    const errBanner = $("monitor-error-banner");
    if (lastErr) {
      errBanner.textContent = "API Notice: " + lastErr;
      errBanner.classList.remove("hidden");
    } else {
      errBanner.classList.add("hidden");
    }

    // Health metrics
    const totalPulls = Number((health && health.requests_total) || 0);
    const fresh200 = Number((health && health.requests_200) || 0);
    const hits304 = Number((health && health.cache_hits_304) || 0);
    const rpm = Number((health && health.requests_last_minute) || 0);
    const localHits = Number((health && health.cache_hits_local) || 0);
    const rlHits = Number((health && health.rate_limit_hits) || 0);
    const rlActive = Boolean(health && health.rate_limited);

    $("mon-m-pulls").textContent = totalPulls + " (" + fresh200 + " fresh · " + hits304 + " unchanged 304)";
    $("mon-m-rpm").textContent = rpm + " / min";
    $("mon-m-local").textContent = localHits + " calls skipped";

    const m429 = $("mon-m-429");
    m429.textContent = rlHits + " (" + (rlActive ? "THROTTLED" : "Clear") + ")";
    m429.style.color = rlActive ? "var(--gold)" : (rlHits > 0 ? "var(--danger)" : "var(--accent)");

    $("mon-m-sync").textContent = formatLocalSyncTime(health && health.last_sync_iso);

    const nowEpoch = Number(serverTime) || (Date.now() / 1000);
    const backoffUntil = health && health.backoff_until;
    const nextPollAt = health && health.next_poll_at;
    let nextTxt = "--";
    if (rlActive && backoffUntil) {
      nextTxt = "Backoff " + Math.max(0, Math.round(Number(backoffUntil) - nowEpoch)) + "s";
    } else if (nextPollAt === null || nextPollAt === undefined) {
      nextTxt = "Checking now...";
    } else {
      nextTxt = "in " + Math.max(0, Math.round(Number(nextPollAt) - nowEpoch)) + "s";
    }
    $("mon-m-next").textContent = nextTxt;
    $("sidebar-next-check").textContent = nextTxt;

    const contactPill = $("monitor-contact-pill");
    const hasContact = Boolean(health && health.has_contact);
    contactPill.textContent = hasContact ? "✓ Contact Set" : "⚠ Contact Recommended";
    contactPill.className = "tos-pill " + (hasContact ? "is-ok" : "is-warn");

    renderTosCompliance(health, state.server);

    // Sidebar status pill
    const status = String((health && health.status) || "idle").toUpperCase();
    const portStr = state.server && state.server.port ? ":" + state.server.port : "";
    $("status-pill-text").textContent = status + (portStr ? " · " + portStr : "");
    const statusPill = $("status-pill");
    statusPill.className = "status-pill " + (
      status === "OK" ? "is-ok" : status === "RATE_LIMITED" ? "is-warn" : status === "ERROR" ? "is-error" : "is-idle"
    );
  }

  function renderTosCompliance(health, server) {
    const h = health || {};
    const hasContact = Boolean(h.has_contact);
    const gap = Number(h.min_request_gap || 0.35);
    const pollInt = Number(h.poll_interval || 15);
    const rpm = Number(h.requests_last_minute || 0);
    const hits304 = Number(h.cache_hits_304 || 0);
    const localHits = Number(h.cache_hits_local || 0);
    const rlHits = Number(h.rate_limit_hits || 0);
    const rlActive = Boolean(h.rate_limited);

    const ua = (server && server.user_agent) || ("ChessStatsOBS/" + (state.appVersion || "4.0.0"));
    $("tos-live-ua").textContent = ua;
    $("tos-live-gap").textContent = "≥ " + gap.toFixed(2) + "s (strictly serial)";
    $("tos-live-poll").textContent = pollInt + "s (min 10s)";
    $("btn-tos-goto-settings").classList.toggle("hidden", hasContact);

    const scorePill = $("tos-compliance-score");
    if (hasContact) {
      scorePill.textContent = "7 / 7 Fulfilled";
      scorePill.className = "tos-score-pill is-ok";
    } else {
      scorePill.textContent = "6 / 7 · Contact Recommended";
      scorePill.className = "tos-score-pill is-warn";
    }

    const rules = [
      {
        title: "1. Identifiable User-Agent Header",
        ok: hasContact,
        statusText: hasContact ? "✓ Fulfilled" : "⚠ Recommended",
        desc: "Every outbound request sends ChessStatsOBS/<version> with your configured email or Chess.com username so Chess.com can identify or contact the operator.",
        meta: hasContact ? "Contact header included on every request" : "Set a contact email or Chess.com username in Settings",
      },
      {
        title: "2. Strict Serial Requests (No Parallel Scraping)",
        ok: true,
        statusText: "✓ Fulfilled",
        desc: "A single request lock ensures only one HTTP call runs at a time, spaced at least " + gap.toFixed(2) + "s apart with a ≥10s minimum poll interval.",
        meta: "Current rate: " + rpm + " req / min (serial lock active)",
      },
      {
        title: "3. Conditional HTTP Caching (ETag / Last-Modified)",
        ok: true,
        statusText: "✓ Fulfilled",
        desc: "Stores ETag and Last-Modified headers per endpoint and sends If-None-Match / If-Modified-Since so unchanged resources return lightweight HTTP 304 responses.",
        meta: hits304 + " conditional 304 cache hit" + (hits304 === 1 ? "" : "s") + " recorded",
      },
      {
        title: "4. Immutable Archive & Local TTL Caching",
        ok: true,
        statusText: "✓ Fulfilled",
        desc: "Historical archive months (>24h past UTC month end) are cached permanently on disk; player profiles use a 6h TTL and archive indexes use a 5m TTL.",
        meta: localHits + " redundant network call" + (localHits === 1 ? "" : "s") + " skipped locally",
      },
      {
        title: "5. Archive Discovery, Lowercase Slugs & 404 Cooldown",
        ok: true,
        statusText: "✓ Fulfilled",
        desc: "Discovers monthly archives via /pub/player/{username}/games/archives with lowercase URL-encoded usernames and applies a 5-minute cooldown after 404/410.",
        meta: "Never guesses or brute-forces monthly archive URLs",
      },
      {
        title: "6. Automatic HTTP 429 / 5xx Backoff & Retry-After",
        ok: !rlActive,
        statusText: rlActive ? "⏳ Backoff Active" : "✓ Fulfilled",
        desc: "Honors Retry-After headers and applies exponential backoff (15s × 2^n up to 300s with jitter) on HTTP 429 or 502/503/504 responses.",
        meta: rlActive ? "Rate-limit backoff currently pausing polls" : (rlHits + " rate-limit event" + (rlHits === 1 ? "" : "s") + " this session"),
      },
      {
        title: "7. Gzip Compression, Keep-Alive & Public Scope",
        ok: true,
        statusText: "✓ Fulfilled",
        desc: "Requests Accept-Encoding: gzip over a single persistent session, reads only public /pub/player endpoints, and remains strictly read-only and unaffiliated.",
        meta: "Public Published-Data API endpoints only",
      },
    ];

    const listEl = $("tos-rules-list");
    clearNode(listEl);
    rules.forEach((rule) => {
      const card = document.createElement("div");
      card.className = "tos-rule-card";

      const head = document.createElement("div");
      head.className = "tos-rule-head";
      const title = document.createElement("span");
      title.className = "tos-rule-title";
      title.textContent = rule.title;
      const status = document.createElement("span");
      status.className = "tos-rule-status " + (rule.ok ? "is-ok" : "is-warn");
      status.textContent = rule.statusText;
      head.appendChild(title);
      head.appendChild(status);

      const desc = document.createElement("p");
      desc.className = "tos-rule-desc";
      desc.textContent = rule.desc;

      const meta = document.createElement("div");
      meta.className = "tos-rule-meta mono";
      meta.textContent = rule.meta;

      card.appendChild(head);
      card.appendChild(desc);
      card.appendChild(meta);
      listEl.appendChild(card);
    });
  }

  function renderServerInfo(server) {
    if (!server) return;
    $("set-studio-url").textContent = server.base_url || window.location.origin;
    $("set-overlay-url").textContent = server.overlay_url || (window.location.origin + "/overlay");
    $("set-data-dir").textContent = server.data_dir || "";
    $("set-custom-dir").textContent = server.custom_presets_dir || "";
    $("btn-stop-server").classList.toggle("hidden", !server.can_shutdown);
  }

  async function saveConfigPatch(patch, toastMsg = "✓ Updated OBS") {
    try {
      const res = await apiPost("/api/config", patch);
      if (res.config) {
        state.config = res.config;
        state.configJson = JSON.stringify(res.config);
      }
      if (res.version !== undefined) {
        state.version = res.version;
      }
      syncControlsFromConfig(state.config);
      if (state.snapshot) {
        renderAccountsList(state.config, state.snapshot);
      }
      if (res.port_restart_required) {
        showToast("Settings saved. Restart terminal launcher to apply new port.", "warn");
      } else if (toastMsg) {
        showToast(toastMsg);
      }
      await pollState();
      return res;
    } catch (err) {
      showToast(err.message || "Failed to update settings", "error");
      return null;
    }
  }

  async function toggleAccountAt(index) {
    if (!state.config || !state.config.accounts[index]) return;
    const nextAccounts = state.config.accounts.map((a, i) => (
      i === index ? { ...a, enabled: !a.enabled } : { ...a }
    ));
    const toggledAcc = nextAccounts[index];
    const patch = { accounts: nextAccounts, trigger_sync: true };
    if (!toggledAcc.enabled && state.config.goal && state.config.goal.account &&
        state.config.goal.account.toLowerCase() === toggledAcc.username.toLowerCase()) {
      patch.goal = { account: "" };
    }
    await saveConfigPatch(patch, toggledAcc.enabled ? "Enabled " + toggledAcc.username : "Disabled " + toggledAcc.username);
  }

  async function removeAccountAt(index) {
    if (!state.config || !state.config.accounts[index]) return;
    const target = state.config.accounts[index];
    const nextAccounts = state.config.accounts.filter((_, i) => i !== index);
    const patch = { accounts: nextAccounts, trigger_sync: true };
    if (state.config.goal && state.config.goal.account &&
        state.config.goal.account.toLowerCase() === target.username.toLowerCase()) {
      patch.goal = { account: "" };
    }
    await saveConfigPatch(patch, "Removed " + target.username);
  }

  async function applyPresetSelection(slug) {
    try {
      const res = await apiPost("/api/preset", { preset: slug });
      state.activePreset = res.preset || slug;
      if (res.version !== undefined) state.version = res.version;
      if (state.config && state.config.display) {
        state.config.display.preset = state.activePreset;
        state.configJson = JSON.stringify(state.config);
      }
      updatePresetCardInfo(state.activePreset);
      refreshStudioPreview(true);
      refreshGalleryActiveHighlights();
      const info = findPresetInfo(state.activePreset);
      showToast("Activated '" + (info ? info.name : state.activePreset) + "' — OBS refreshes automatically!");
    } catch (err) {
      showToast(err.message || "Failed to activate preset", "error");
    }
  }

  // Gallery logic
  function buildGalleryOverlayUrl(slug, forPreview) {
    const params = new URLSearchParams();
    params.set("style", slug);
    const acc = $("gallery-acc-filter").value;
    const tc = $("gallery-tc-filter").value;
    if (acc) params.set("account", acc);
    if (tc) params.set("tc", tc);
    if (forPreview) {
      params.set("preview", "1");
      params.set("fit", "1");
      if (state.gallery.useMock) params.set("mock", "1");
    }
    return "/overlay?" + params.toString();
  }

  function renderGalleryCategories() {
    const catBar = $("gallery-cats");
    clearNode(catBar);
    const cats = ["All", ...new Set(state.presets.map((p) => p.category))];
    cats.forEach((cat) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cat-btn" + (cat === state.gallery.selectedCategory ? " active" : "");
      btn.textContent = cat;
      btn.addEventListener("click", () => {
        state.gallery.selectedCategory = cat;
        renderGalleryCategories();
        renderGalleryGrid();
      });
      catBar.appendChild(btn);
    });
  }

  function refreshGalleryActiveHighlights() {
    document.querySelectorAll("#gallery-grid .gallery-card").forEach((card) => {
      const slug = card.getAttribute("data-slug");
      const isCurrent = slug === state.activePreset;
      card.classList.toggle("is-current", isCurrent);
      const btn = card.querySelector(".js-activate-btn");
      if (btn) {
        btn.className = "btn btn-primary js-activate-btn" + (isCurrent ? " is-active-btn" : "");
        btn.textContent = isCurrent ? "Active in OBS" : "Activate in OBS";
      }
    });
  }

  function renderGalleryGrid() {
    state.gallery.renderedOnce = true;
    const grid = $("gallery-grid");
    clearNode(grid);

    const q = state.gallery.searchQuery.trim().toLowerCase();
    const filtered = state.presets.filter((p) => {
      const catOk = state.gallery.selectedCategory === "All" || p.category === state.gallery.selectedCategory;
      const textOk =
        !q ||
        p.name.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q) ||
        p.category.toLowerCase().includes(q);
      return catOk && textOk;
    });

    $("gallery-count").textContent = filtered.length + " / " + state.presets.length + " Styles";

    filtered.forEach((preset) => {
      const isCurrent = preset.slug === state.activePreset;
      const card = document.createElement("article");
      card.className = "gallery-card" + (isCurrent ? " is-current" : "");
      card.setAttribute("data-slug", preset.slug);

      const stage = document.createElement("div");
      stage.className = "stage-wrap " + state.gallery.bg;
      const iframe = document.createElement("iframe");
      iframe.loading = "lazy";
      iframe.title = preset.name + " preview";
      iframe.src = buildGalleryOverlayUrl(preset.slug, true);
      stage.appendChild(iframe);
      card.appendChild(stage);

      const body = document.createElement("div");
      body.className = "gallery-card-body";

      const head = document.createElement("div");
      head.className = "gallery-card-head";
      const title = document.createElement("h2");
      title.className = "gallery-card-title";
      title.textContent = preset.name;
      const cat = document.createElement("span");
      cat.className = "cat-pill";
      cat.textContent = preset.category;
      head.appendChild(title);
      head.appendChild(cat);
      body.appendChild(head);

      const desc = document.createElement("p");
      desc.className = "gallery-card-desc";
      desc.textContent = preset.description;
      body.appendChild(desc);

      const actions = document.createElement("div");
      actions.className = "gallery-card-actions";

      const activateBtn = document.createElement("button");
      activateBtn.type = "button";
      activateBtn.className = "btn btn-primary js-activate-btn" + (isCurrent ? " is-active-btn" : "");
      activateBtn.textContent = isCurrent ? "Active in OBS" : "Activate in OBS";
      activateBtn.addEventListener("click", () => applyPresetSelection(preset.slug));

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "btn btn-secondary";
      copyBtn.textContent = "Copy OBS URL";
      copyBtn.addEventListener("click", () => {
        const origin = (state.server && state.server.base_url) || window.location.origin;
        copyText(origin + buildGalleryOverlayUrl(preset.slug, false));
      });

      const openLink = document.createElement("a");
      openLink.className = "btn btn-ghost";
      openLink.textContent = "Open";
      openLink.target = "_blank";
      openLink.rel = "noopener";
      openLink.href = buildGalleryOverlayUrl(preset.slug, false);

      actions.appendChild(activateBtn);
      actions.appendChild(copyBtn);
      actions.appendChild(openLink);
      body.appendChild(actions);

      card.appendChild(body);
      grid.appendChild(card);
    });
  }

  async function fetchPresets() {
    const res = await fetch("/api/presets", { cache: "no-store" });
    if (!res.ok) return;
    const data = await res.json();
    state.presets = data.presets || [];
    state.categories = data.categories || [];
    if (data.active_preset) state.activePreset = data.active_preset;
    populatePresetSelectors();
    updatePresetCardInfo(state.activePreset);
    renderGalleryCategories();
    if (state.view === "gallery" || state.gallery.renderedOnce) {
      renderGalleryGrid();
    }
  }

  async function pollState() {
    try {
      const res = await fetch("/api/state?_=" + Date.now(), { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();

      state.failCount = 0;
      state.shutdownRequested = false;
      $("disconnect-banner").classList.add("hidden");

      if (data.app_version) {
        state.appVersion = data.app_version;
        $("brand-version").textContent = "v" + data.app_version;
      }
      state.server = data.server || null;
      state.snapshot = data.snapshot || null;
      state.health = data.health || null;
      state.version = data.version;

      renderServerInfo(state.server);

      const newCfgJson = JSON.stringify(data.config || {});
      if (newCfgJson !== state.configJson) {
        state.config = data.config;
        state.configJson = newCfgJson;
        syncControlsFromConfig(state.config);
      }

      if (state.config && state.snapshot) {
        renderAccountsList(state.config, state.snapshot);
      }
      if (state.snapshot && state.health) {
        renderMonitor(state.snapshot, state.health, data.server_time);
      }
    } catch (_err) {
      state.failCount += 1;
      if (state.failCount >= 2 || state.shutdownRequested) {
        const banner = $("disconnect-banner");
        const text = $("disconnect-text");
        banner.classList.remove("hidden");
        text.textContent = state.shutdownRequested
          ? "Server has stopped. You may close this browser tab."
          : "Connection to local server lost. Attempting to reconnect...";
        $("status-pill").className = "status-pill is-error";
        $("status-pill-text").textContent = state.shutdownRequested ? "STOPPED" : "OFFLINE";
      }
    }
  }

  function commitGoalFields() {
    if (!state.config) return;
    const title = $("input-goal-title").value.trim() || "Road to 2000";
    const startRaw = $("input-goal-start").value.trim();
    const startRating = startRaw ? parseInt(startRaw, 10) : null;
    const targetRaw = parseInt($("input-goal-target").value.trim(), 10);
    const targetRating = Number.isFinite(targetRaw) ? targetRaw : 2000;

    saveConfigPatch({
      goal: {
        enabled: $("chk-goal-enabled").checked,
        title,
        time_control: $("select-goal-tc").value,
        account: $("select-goal-account").value,
        start_rating: Number.isFinite(startRating) && startRating > 0 ? startRating : null,
        target_rating: targetRating,
      },
    }, "✓ Saved Elo goal");
  }

  function applyTcSelection(nextTcs, explicitMode = null) {
    const clean = VALID_TCS.filter((tc) => nextTcs.includes(tc));
    if (!clean.length) return;

    const prevMode = (state.config && state.config.filters && state.config.filters.tracking_mode) || "combined";
    const patch = {};
    if (clean.length === 1) {
      patch.filters = {
        time_controls: clean,
        tracking_mode: "single",
        single_tc: clean[0],
      };
      if (prevMode === "separate") {
        patch.display = { show_tc_breakdown: false };
      }
    } else {
      const mode = explicitMode || state.lastMultiMode || "combined";
      state.lastMultiMode = mode;
      patch.filters = {
        time_controls: clean,
        tracking_mode: mode,
        single_tc: clean[0],
      };
      if (mode === "separate") {
        patch.display = { show_tc_breakdown: true };
      } else if (mode === "combined" || (mode === "auto" && prevMode === "separate")) {
        patch.display = { show_tc_breakdown: false };
      }
    }
    saveConfigPatch(patch);
  }

  async function triggerSyncNow() {
    try {
      await apiPost("/api/refresh");
      showToast("Checking Chess.com...");
      setTimeout(pollState, 400);
    } catch (err) {
      showToast(err.message || "Refresh failed", "error");
    }
  }

  async function openFolder(target) {
    try {
      const res = await apiPost("/api/open-folder", { target });
      if (res.opened) {
        showToast("Opened folder: " + res.path);
      } else {
        showToast("Folder path: " + res.path, "warn");
      }
    } catch (err) {
      showToast(err.message || "Could not open folder", "error");
    }
  }

  function bindEvents() {
    // Navigation
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchView(btn.getAttribute("data-view"));
      });
    });
    $("btn-goto-gallery").addEventListener("click", () => switchView("gallery"));

    // Sidebar actions
    $("btn-sidebar-refresh").addEventListener("click", triggerSyncNow);
    $("btn-sidebar-copy").addEventListener("click", () => {
      copyText($("obs-url-input").value);
    });

    // Accounts
    $("add-account-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const username = $("input-acc-user").value.trim();
      const label = $("input-acc-label").value.trim();
      if (!username) {
        showToast("Please enter a Chess.com username.", "error");
        return;
      }
      const existing = (state.config && state.config.accounts) || [];
      if (existing.some((a) => a.username.toLowerCase() === username.toLowerCase())) {
        showToast("'" + username + "' is already in the account list.", "warn");
        return;
      }
      const next = [...existing, { username, label, enabled: true }];
      const res = await saveConfigPatch({ accounts: next, trigger_sync: true }, "Added " + username);
      if (res) {
        $("input-acc-user").value = "";
        $("input-acc-label").value = "";
      }
    });

    // Session start date/time
    $("btn-apply-start").addEventListener("click", () => {
      const formatted = fromDatetimeLocalValue($("input-start-dt").value);
      if (!formatted) {
        showToast("Please choose a valid start date and time.", "error");
        return;
      }
      saveConfigPatch({ start_datetime: formatted, trigger_sync: true }, "✓ Updated session start");
    });

    $("input-start-dt").addEventListener("change", () => {
      const formatted = fromDatetimeLocalValue($("input-start-dt").value);
      if (formatted) {
        saveConfigPatch({ start_datetime: formatted, trigger_sync: true }, "✓ Updated session start");
      }
    });

    document.querySelectorAll("[data-quick-start]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const kind = btn.getAttribute("data-quick-start");
        const now = new Date();
        let target = new Date(now.getTime());
        if (kind === "today") {
          target.setHours(0, 0, 0, 0);
        } else if (kind === "7d") {
          target.setDate(target.getDate() - 7);
          target.setHours(0, 0, 0, 0);
        } else if (kind === "month") {
          target.setDate(1);
          target.setHours(0, 0, 0, 0);
        }
        const formatted = formatLocalDateTime(target);
        $("input-start-dt").value = toDatetimeLocalValue(formatted);
        saveConfigPatch({ start_datetime: formatted, trigger_sync: true }, "✓ Updated session start");
      });
    });

    // Time Controls & Multi-Mode
    document.querySelectorAll("#tc-toggle-group .tc-pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tc = btn.getAttribute("data-tc");
        const current = getSelectedTcsFromConfig(state.config);
        if (current.includes(tc)) {
          if (current.length <= 1) {
            showToast("Keep at least 1 time control active", "warn");
            return;
          }
          applyTcSelection(current.filter((item) => item !== tc));
        } else {
          applyTcSelection([...current, tc]);
        }
      });
    });

    document.querySelectorAll("[data-tc-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tcs = String(btn.getAttribute("data-tc-preset") || "").split(",").filter(Boolean);
        applyTcSelection(tcs);
      });
    });

    document.querySelectorAll("#multi-mode-group .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const current = getSelectedTcsFromConfig(state.config);
        if (current.length < 2) return;
        const mode = btn.getAttribute("data-mode");
        applyTcSelection(current, mode);
      });
    });

    $("chk-rated-only").addEventListener("change", (e) => {
      saveConfigPatch({ filters: { rated_only: e.target.checked } });
    });

    $("chk-standard-only").addEventListener("change", (e) => {
      saveConfigPatch({ filters: { standard_only: e.target.checked } });
    });

    // Overlay Appearance & Scale
    $("studio-preset-select").addEventListener("change", (e) => {
      if (e.target.value) applyPresetSelection(e.target.value);
    });

    $("input-scale").addEventListener("input", (e) => {
      $("scale-value-badge").textContent = Number(e.target.value).toFixed(2) + "x";
    });

    $("input-scale").addEventListener("change", (e) => {
      saveConfigPatch({ display: { scale: parseFloat(e.target.value) } });
    });

    document.querySelectorAll("#section-toggles input[data-display-key]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const key = chk.getAttribute("data-display-key");
        saveConfigPatch({ display: { [key]: chk.checked } });
      });
    });

    // Goal tracker
    $("chk-goal-enabled").addEventListener("change", (e) => {
      const enabled = e.target.checked;
      const patch = { goal: { enabled } };
      if (enabled) patch.display = { show_goal: true };
      saveConfigPatch(patch);
    });

    $("select-goal-tc").addEventListener("change", (e) => {
      saveConfigPatch({ goal: { time_control: e.target.value } });
    });

    $("select-goal-account").addEventListener("change", (e) => {
      saveConfigPatch({ goal: { account: e.target.value } });
    });

    $("btn-save-goal").addEventListener("click", commitGoalFields);
    ["input-goal-title", "input-goal-start", "input-goal-target"].forEach((id) => {
      const el = $(id);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          commitGoalFields();
          el.blur();
        }
      });
      el.addEventListener("change", commitGoalFields);
    });

    // Studio preview dock controls
    $("studio-preview-bg").addEventListener("change", (e) => {
      state.preview.bg = e.target.value;
      refreshStudioPreview(false);
    });

    $("studio-preview-data").addEventListener("change", (e) => {
      state.preview.mock = e.target.value === "mock";
      refreshStudioPreview(true);
    });

    $("studio-preview-fit").addEventListener("click", () => {
      state.preview.fit = !state.preview.fit;
      const btn = $("studio-preview-fit");
      btn.classList.toggle("is-active", state.preview.fit);
      btn.textContent = state.preview.fit ? "Fit" : "1:1";
      refreshStudioPreview(true);
    });

    // OBS URL controls
    $("btn-copy-obs-url").addEventListener("click", () => copyText($("obs-url-input").value));
    $("chk-custom-url").addEventListener("change", (e) => {
      $("custom-url-panel").classList.toggle("hidden", !e.target.checked);
      updateObsUrl();
    });
    ["url-custom-account", "url-custom-tc", "url-custom-style", "url-custom-mode", "url-custom-scale"].forEach((id) => {
      $(id).addEventListener("input", updateObsUrl);
      $(id).addEventListener("change", updateObsUrl);
    });

    // Gallery controls
    $("gallery-search").addEventListener("input", (e) => {
      state.gallery.searchQuery = e.target.value;
      renderGalleryGrid();
    });
    $("gallery-bg").addEventListener("change", (e) => {
      state.gallery.bg = e.target.value;
      document.querySelectorAll("#gallery-grid .stage-wrap").forEach((el) => {
        el.className = "stage-wrap " + state.gallery.bg;
      });
    });
    $("gallery-data-mode").addEventListener("change", (e) => {
      state.gallery.useMock = e.target.value === "mock";
      renderGalleryGrid();
    });
    $("gallery-tc-filter").addEventListener("change", renderGalleryGrid);
    $("gallery-acc-filter").addEventListener("change", renderGalleryGrid);
    $("btn-gallery-reload").addEventListener("click", async () => {
      await fetchPresets();
      renderGalleryGrid();
      showToast("Reloaded style catalog (" + state.presets.length + " styles)");
    });
    $("btn-gallery-custom-folder").addEventListener("click", () => openFolder("custom_presets"));

    // Monitor refresh & TOS shortcut
    $("btn-monitor-refresh").addEventListener("click", triggerSyncNow);
    $("btn-tos-goto-settings").addEventListener("click", () => {
      switchView("settings");
      const contactInput = $("input-api-contact");
      if (contactInput) contactInput.focus();
    });

    // Settings
    $("input-port").addEventListener("input", updatePortWarning);
    $("chk-auto-open").addEventListener("change", (e) => {
      saveConfigPatch({ auto_open_browser: e.target.checked });
    });

    $("settings-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const pollVal = parseInt($("input-poll-interval").value, 10);
      const portVal = parseInt($("input-port").value, 10);
      saveConfigPatch({
        api: {
          contact: $("input-api-contact").value.trim(),
          poll_interval: Number.isFinite(pollVal) ? pollVal : 15,
        },
        port: Number.isFinite(portVal) ? portVal : 8001,
        auto_open_browser: $("chk-auto-open").checked,
      }, "✓ Settings saved");
    });

    document.querySelectorAll("[data-copy-target]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const el = $(btn.getAttribute("data-copy-target"));
        if (el) copyText(el.textContent);
      });
    });

    $("btn-set-refresh").addEventListener("click", triggerSyncNow);
    $("btn-set-open-data").addEventListener("click", () => openFolder("data"));
    $("btn-set-open-custom").addEventListener("click", () => openFolder("custom_presets"));
    $("btn-open-data-folder").addEventListener("click", () => openFolder("data"));
    $("btn-open-custom-folder").addEventListener("click", () => openFolder("custom_presets"));

    $("btn-clear-cache").addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/cache/clear");
        showToast("Cleared " + res.removed + " cached API file(s) and triggered sync.");
        setTimeout(pollState, 350);
      } catch (err) {
        showToast(err.message || "Failed to clear cache", "error");
      }
    });

    $("btn-reset-settings").addEventListener("click", async () => {
      const ok = await showConfirmModal({
        title: "Reset Settings to Defaults?",
        message: "This clears user_prefs.json, removes configured accounts, and restores all default overlay settings.",
        confirmLabel: "Reset Settings",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await apiPost("/api/config/reset");
        if (res.config) {
          state.config = res.config;
          state.configJson = JSON.stringify(res.config);
        }
        if (res.version !== undefined) state.version = res.version;
        syncControlsFromConfig(state.config);
        if (state.snapshot) renderAccountsList(state.config, state.snapshot);
        showToast("Settings reset to defaults.");
      } catch (err) {
        showToast(err.message || "Failed to reset settings", "error");
      }
    });

    $("btn-stop-server").addEventListener("click", async () => {
      const ok = await showConfirmModal({
        title: "Stop ChessStatsOBS Server?",
        message: "OBS browser sources and this Web Studio will stop receiving updates until you launch the terminal script again.",
        confirmLabel: "Stop Server",
        danger: true,
      });
      if (!ok) return;
      state.shutdownRequested = true;
      try {
        await apiPost("/api/shutdown");
        showToast("Stopping server...", "warn");
        $("disconnect-banner").classList.remove("hidden");
        $("disconnect-text").textContent = "Server is shutting down. You may close this browser tab.";
      } catch (err) {
        state.shutdownRequested = false;
        showToast(err.message || "Shutdown failed", "error");
      }
    });
  }

  async function init() {
    const studioBgEl = $("studio-preview-bg");
    if (studioBgEl && studioBgEl.value) state.preview.bg = studioBgEl.value;
    const studioDataEl = $("studio-preview-data");
    if (studioDataEl) state.preview.mock = studioDataEl.value === "mock";
    const galleryBgEl = $("gallery-bg");
    if (galleryBgEl && galleryBgEl.value) state.gallery.bg = galleryBgEl.value;
    const galleryDataEl = $("gallery-data-mode");
    if (galleryDataEl) state.gallery.useMock = galleryDataEl.value === "mock";
    const studioStage = $("studio-preview-stage");
    if (studioStage) studioStage.className = "studio-preview-stage " + state.preview.bg;

    switchView(getInitialView(), false);
    bindEvents();
    await fetchPresets();
    await pollState();
    setInterval(pollState, 1000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
