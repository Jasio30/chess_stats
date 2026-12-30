/* Shared live overlay runtime for ChessStatsOBS v4.0 */
(function () {
  "use strict";

  const params = new URLSearchParams(window.location.search);
  const isPreview = params.get("preview") === "1";
  const isFitMode = params.get("fit") === "1";
  const isMock = params.get("mock") === "1";
  const qAccount = params.get("account") || "";
  const qTc = params.get("tc") || "";
  const qMode = params.get("mode") || "";
  const qScale = params.get("scale");

  if (isFitMode) {
    document.documentElement.classList.add("cs-fit-mode");
  }

  function parseBoolParam(key) {
    if (!params.has(key)) return null;
    const val = (params.get(key) || "").toLowerCase();
    return val === "1" || val === "true" || val === "yes";
  }

  const sectionOverrides = {
    header: parseBoolParam("show_header"),
    streak: parseBoolParam("show_streak"),
    form: parseBoolParam("show_form"),
    tc: parseBoolParam("show_tc"),
    goal: parseBoolParam("show_goal"),
    accuracy: parseBoolParam("show_accuracy"),
    winrate: parseBoolParam("show_winrate"),
    updated: parseBoolParam("show_updated"),
    flash: parseBoolParam("show_flash"),
  };

  let currentVersion = null;
  let lastGameId = null;
  let initialized = false;
  let activeScale = 1.5;
  const tweenFrames = new Map();
  const numericValues = new Map();

  const TC_LABELS = {
    bullet: "BULLET",
    blitz: "BLITZ",
    rapid: "RAPID",
    daily: "DAILY",
  };

  const TC_ICONS = {
    bullet: "⚡",
    blitz: "🔥",
    rapid: "⏱",
    daily: "☀",
  };

  function queryElements(selector) {
    return Array.from(document.querySelectorAll(selector));
  }

  function animateInteger(el, key, targetVal, durationMs) {
    const target = Number.isFinite(Number(targetVal)) ? Math.round(Number(targetVal)) : 0;
    const prev = numericValues.has(key) ? numericValues.get(key) : target;
    numericValues.set(key, target);

    if (isPreview || !initialized || prev === target || durationMs <= 0) {
      el.textContent = String(target);
      return;
    }

    if (tweenFrames.has(key)) {
      cancelAnimationFrame(tweenFrames.get(key));
    }

    const startTime = performance.now();
    const diff = target - prev;

    function tick(now) {
      const progress = Math.min(1, (now - startTime) / durationMs);
      const eased = 1 - Math.pow(1 - progress, 3);
      const val = Math.round(prev + diff * eased);
      el.textContent = String(val);
      if (progress < 1) {
        tweenFrames.set(key, requestAnimationFrame(tick));
      } else {
        el.textContent = String(target);
        tweenFrames.delete(key);
      }
    }

    tweenFrames.set(key, requestAnimationFrame(tick));
  }

  function formatDelta(delta) {
    const num = Number(delta) || 0;
    if (num > 0) return "+" + num;
    if (num < 0) return String(num);
    return "+0";
  }

  function deltaClass(delta) {
    const num = Number(delta) || 0;
    if (num > 0) return "cs-pos";
    if (num < 0) return "cs-neg";
    return "cs-neu";
  }

  function formatStreak(streak) {
    if (!streak || !streak.count || streak.type === "none") {
      return "No Streak";
    }
    if (streak.type === "win") return "🔥 " + streak.count + "W Streak";
    if (streak.type === "loss") return "❄️ " + streak.count + "L Streak";
    return "🤝 " + streak.count + "D Streak";
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function renderForm(container, formList) {
    clearNode(container);
    const list = Array.isArray(formList) ? formList : [];
    if (!list.length) {
      const empty = document.createElement("span");
      empty.className = "cs-neu";
      empty.style.fontSize = "11px";
      empty.textContent = "No games yet";
      container.appendChild(empty);
      return;
    }
    list.forEach(function (item) {
      const dot = document.createElement("span");
      const out = item && item.outcome ? item.outcome : "draw";
      dot.className =
        "cs-dot " +
        (out === "win" ? "cs-dot-win" : out === "loss" ? "cs-dot-loss" : "cs-dot-draw");
      dot.title =
        (item.tc ? String(item.tc).toUpperCase() + " • " : "") +
        out.toUpperCase() +
        (item.rating ? " (" + item.rating + ")" : "");
      dot.textContent = out === "win" ? "W" : out === "loss" ? "L" : "D";
      container.appendChild(dot);
    });
  }

  function getPrimaryHeadlineBlocks(rootEl) {
    if (!rootEl) return [];
    const anchors = Array.from(
      rootEl.querySelectorAll(
        '[data-cs="wins"], [data-cs="draws"], [data-cs="losses"], [data-cs="rating"], [data-cs="ratio-win"], #wins, #draws, #losses, #rating, #bar-win'
      )
    );
    const seen = new Set();
    const blocks = [];
    anchors.forEach(function (anchor) {
      let cur = anchor;
      let candidate = null;
      while (cur && cur !== rootEl) {
        if (
          cur.hasAttribute("data-cs-section") ||
          cur.querySelector(
            '[data-cs-section="header"], [data-cs-section="tc"], [data-cs-section="goal"], [data-cs-section="accounts"]'
          )
        ) {
          break;
        }
        candidate = cur;
        cur = cur.parentElement;
      }
      if (candidate && !seen.has(candidate)) {
        seen.add(candidate);
        blocks.push(candidate);
      }
    });
    return blocks;
  }

  function renderTcBreakdown(container, timeControls, activeTc, isSeparate) {
    clearNode(container);
    const entries = Object.entries(timeControls || {});
    if (!entries.length) return;

    entries.forEach(function (pair) {
      const tc = pair[0];
      const info = pair[1] || {};
      const wins = Number(info.wins || 0);
      const draws = Number(info.draws || 0);
      const losses = Number(info.losses || 0);
      const total = wins + draws + losses;

      if (isSeparate) {
        const card = document.createElement("div");
        card.className = "cs-tc-pill cs-tc-card" + (tc === activeTc ? " is-active" : "");

        const head = document.createElement("div");
        head.className = "cs-tc-card-head";

        const titleWrap = document.createElement("span");
        titleWrap.className = "cs-tc-card-title";
        const icon = document.createElement("span");
        icon.textContent = TC_ICONS[tc] || "•";
        titleWrap.appendChild(icon);
        const name = document.createElement("span");
        name.className = "cs-tc-name";
        name.textContent = TC_LABELS[tc] || tc.toUpperCase();
        titleWrap.appendChild(name);
        head.appendChild(titleWrap);

        if (tc === activeTc) {
          const liveDot = document.createElement("span");
          liveDot.className = "cs-tc-live-dot";
          liveDot.title = "Most recently active time control";
          head.appendChild(liveDot);
        }
        card.appendChild(head);

        const rtgRow = document.createElement("div");
        rtgRow.className = "cs-tc-card-rtg";
        const rtg = document.createElement("span");
        rtg.className = "cs-tc-rtg";
        rtg.textContent = info.rating > 0 ? String(info.rating) : "----";
        rtgRow.appendChild(rtg);

        const chg = Number(info.rating_change || 0);
        if (info.rating > 0) {
          const dEl = document.createElement("span");
          dEl.className = "cs-tc-delta " + deltaClass(chg);
          dEl.textContent = formatDelta(chg);
          rtgRow.appendChild(dEl);
        }
        card.appendChild(rtgRow);

        const wdlRow = document.createElement("div");
        wdlRow.className = "cs-tc-card-wdl";

        const recWrap = document.createElement("span");
        recWrap.className = "cs-tc-record";
        const wEl = document.createElement("span");
        wEl.className = "cs-tc-w";
        wEl.textContent = wins + "W";
        const dSep1 = document.createTextNode(" ");
        const dEl = document.createElement("span");
        dEl.className = "cs-tc-d";
        dEl.textContent = draws + "D";
        const dSep2 = document.createTextNode(" ");
        const lEl = document.createElement("span");
        lEl.className = "cs-tc-l";
        lEl.textContent = losses + "L";
        recWrap.appendChild(wEl);
        recWrap.appendChild(dSep1);
        recWrap.appendChild(dEl);
        recWrap.appendChild(dSep2);
        recWrap.appendChild(lEl);
        wdlRow.appendChild(recWrap);

        if (total > 0) {
          const wrVal = info.win_rate !== undefined ? Number(info.win_rate) : (wins / total) * 100;
          const wrEl = document.createElement("span");
          wrEl.className = "cs-tc-wr";
          wrEl.textContent = wrVal.toFixed(0) + "%";
          wdlRow.appendChild(wrEl);
        }
        card.appendChild(wdlRow);

        const ratio = document.createElement("div");
        ratio.className = "cs-tc-ratio";
        const denom = total > 0 ? total : 1;
        const barW = document.createElement("span");
        barW.className = "cs-tc-bar-w";
        barW.style.width = (total > 0 ? (wins / denom) * 100 : 0) + "%";
        const barD = document.createElement("span");
        barD.className = "cs-tc-bar-d";
        barD.style.width = (total > 0 ? (draws / denom) * 100 : 0) + "%";
        const barL = document.createElement("span");
        barL.className = "cs-tc-bar-l";
        barL.style.width = (total > 0 ? (losses / denom) * 100 : 0) + "%";
        ratio.appendChild(barW);
        ratio.appendChild(barD);
        ratio.appendChild(barL);
        card.appendChild(ratio);

        container.appendChild(card);
        return;
      }

      const pill = document.createElement("div");
      pill.className = "cs-tc-pill" + (tc === activeTc ? " is-active" : "");

      const icon = document.createElement("span");
      icon.textContent = TC_ICONS[tc] || "•";
      pill.appendChild(icon);

      const name = document.createElement("span");
      name.className = "cs-tc-name";
      name.textContent = TC_LABELS[tc] || tc.toUpperCase();
      pill.appendChild(name);

      const rtg = document.createElement("span");
      rtg.className = "cs-tc-rtg";
      rtg.textContent = info.rating > 0 ? String(info.rating) : "----";
      pill.appendChild(rtg);

      const chg = Number(info.rating_change || 0);
      if (info.rating > 0) {
        const dEl = document.createElement("span");
        dEl.className = "cs-tc-delta " + deltaClass(chg);
        dEl.textContent = "(" + formatDelta(chg) + ")";
        pill.appendChild(dEl);
      }

      const rec = document.createElement("span");
      rec.className = "cs-tc-record";
      rec.textContent = wins + "-" + draws + "-" + losses;
      pill.appendChild(rec);

      container.appendChild(pill);
    });
  }

  function renderAccountsBreakdown(container, accounts, activeAccount) {
    clearNode(container);
    const list = Array.isArray(accounts) ? accounts : [];
    if (list.length <= 1) return;

    list.forEach(function (acc) {
      const pill = document.createElement("div");
      pill.className =
        "cs-acc-pill" +
        (acc.username && acc.username.toLowerCase() === (activeAccount || "").toLowerCase()
          ? " is-active"
          : "");

      const name = document.createElement("span");
      name.style.fontWeight = "700";
      name.textContent = acc.display_name || acc.username;
      pill.appendChild(name);

      const st = acc.stats || {};
      const rec = document.createElement("span");
      rec.className = "cs-num";
      rec.textContent =
        (st.wins || 0) + "-" + (st.draws || 0) + "-" + (st.losses || 0);
      pill.appendChild(rec);

      if (acc.rating > 0) {
        const r = document.createElement("span");
        r.className = "cs-num " + deltaClass(acc.rating_change);
        r.textContent = String(acc.rating);
        pill.appendChild(r);
      }

      container.appendChild(pill);
    });
  }

  function syncStageBounds() {
    const stage = document.querySelector(".cs-stage");
    if (!stage) return;
    const natW = stage.offsetWidth;
    const natH = stage.offsetHeight;
    if (natW <= 0 || natH <= 0) return;

    if (isFitMode) {
      const fitScale = Math.max(
        0.2,
        Math.min(1.05, (window.innerWidth - 16) / natW, (window.innerHeight - 16) / natH)
      );
      const offsetX = Math.max(0, Math.floor((window.innerWidth - natW * fitScale) / 2));
      const offsetY = Math.max(0, Math.floor((window.innerHeight - natH * fitScale) / 2));
      document.documentElement.style.setProperty("--cs-scale", fitScale.toFixed(4));
      stage.style.position = "absolute";
      stage.style.left = offsetX + "px";
      stage.style.top = offsetY + "px";
      document.body.style.minWidth = "";
      document.body.style.minHeight = "";
    } else {
      stage.style.position = "";
      stage.style.left = "";
      stage.style.top = "";
      document.body.style.minWidth = Math.ceil(natW * activeScale) + "px";
      document.body.style.minHeight = Math.ceil(natH * activeScale) + "px";
    }
  }

  function applyScale(data) {
    let scale = null;
    if (qScale !== null) {
      const parsed = parseFloat(qScale);
      if (Number.isFinite(parsed) && parsed > 0) scale = parsed;
    } else if (data && data.display && data.display.scale) {
      const parsed = parseFloat(data.display.scale);
      if (Number.isFinite(parsed) && parsed > 0) scale = parsed;
    }
    if (scale !== null) {
      activeScale = scale;
      if (!isFitMode) {
        document.documentElement.style.setProperty("--cs-scale", String(scale));
      }
    }
    syncStageBounds();
  }

  function applySectionVisibility(data) {
    const disp = (data && data.display) || {};
    const mode = (data && data.session && data.session.tracking_mode) || "";
    const goalEnabled = Boolean(data && data.goal && data.goal.enabled);
    const hasMultiAcc = Array.isArray(data && data.accounts) && data.accounts.length > 1;
    const tcCount = Object.keys((data && data.time_controls) || {}).length;
    const isSeparate = mode === "separate" && tcCount >= 2;

    const map = {
      header: sectionOverrides.header !== null ? sectionOverrides.header : disp.show_header !== false,
      streak: sectionOverrides.streak !== null ? sectionOverrides.streak : disp.show_streak !== false,
      form: sectionOverrides.form !== null ? sectionOverrides.form : disp.show_form !== false,
      tc:
        (sectionOverrides.tc !== null
          ? sectionOverrides.tc
          : isSeparate || disp.show_tc_breakdown === true) &&
        tcCount > 0,
      goal:
        (sectionOverrides.goal !== null ? sectionOverrides.goal : disp.show_goal !== false) &&
        goalEnabled,
      accuracy:
        sectionOverrides.accuracy !== null
          ? sectionOverrides.accuracy
          : !isSeparate && disp.show_accuracy !== false,
      winrate:
        sectionOverrides.winrate !== null
          ? sectionOverrides.winrate
          : !isSeparate && disp.show_winrate !== false,
      updated:
        sectionOverrides.updated !== null ? sectionOverrides.updated : disp.show_updated !== false,
      accounts: hasMultiAcc,
    };

    Object.entries(map).forEach(function (entry) {
      const section = entry[0];
      const visible = Boolean(entry[1]);
      queryElements('[data-cs-section="' + section + '"]').forEach(function (el) {
        el.classList.toggle("cs-hidden", !visible);
      });
    });

    queryElements("[data-cs-group]").forEach(function (group) {
      const children = Array.from(group.querySelectorAll("[data-cs-section]"));
      if (children.length > 0) {
        const allHidden = children.every(function (child) {
          return child.classList.contains("cs-hidden");
        });
        group.classList.toggle("cs-hidden", allHidden);
      }
    });
  }

  function triggerFlash(outcome) {
    const root = document.querySelector("[data-cs-root]");
    if (!root || !outcome) return;
    const cls =
      outcome === "win"
        ? "cs-flash-win"
        : outcome === "loss"
        ? "cs-flash-loss"
        : "cs-flash-draw";
    root.classList.remove("cs-flash-win", "cs-flash-loss", "cs-flash-draw");
    void root.offsetWidth;
    root.classList.add(cls);
    setTimeout(function () {
      root.classList.remove(cls);
    }, 1200);
  }

  function setDeltaText(el, chg, rating) {
    el.classList.remove("cs-pos", "cs-neg", "cs-neu", "chg-pos", "chg-neg", "change-pos", "change-neg", "change-neu");
    if (!rating || rating <= 0) {
      el.textContent = "";
      return;
    }
    const val = Number(chg) || 0;
    const wrap = el.getAttribute("data-cs-wrap") || "";
    const hideZero = el.getAttribute("data-cs-hide-zero") === "1";
    if (val === 0 && hideZero) {
      el.textContent = "";
      return;
    }
    let text = formatDelta(val);
    if (wrap === "parens") text = "(" + text + ")";
    else if (wrap === "brackets") text = "[" + text + "]";
    else if (wrap === "arrows") text = val > 0 ? "↑" + val : val < 0 ? "↓" + Math.abs(val) : "—";
    el.textContent = text;
    if (val > 0) {
      el.classList.add("cs-pos", "chg-pos", "change-pos");
    } else if (val < 0) {
      el.classList.add("cs-neg", "chg-neg", "change-neg");
    } else {
      el.classList.add("cs-neu", "change-neu");
    }
  }

  function renderSnapshot(data) {
    if (!data || !data.primary) return;

    const mode = (data.session && data.session.tracking_mode) || "combined";
    const tcCount = Object.keys((data && data.time_controls) || {}).length;
    const isSeparate = mode === "separate" && tcCount >= 2;
    const isCombinedMulti = mode === "combined" && tcCount >= 2;

    const disp = (data && data.display) || {};
    const flashEnabled =
      sectionOverrides.flash !== null ? sectionOverrides.flash : disp.show_flash !== false;

    const rootEl = document.querySelector("[data-cs-root]");
    if (rootEl) {
      rootEl.classList.toggle("cs-mode-separate", isSeparate);
      rootEl.classList.toggle("cs-mode-combined", isCombinedMulti);
      rootEl.classList.toggle("cs-mode-auto", mode === "auto");
      rootEl.classList.toggle("cs-no-flash", !flashEnabled);
      getPrimaryHeadlineBlocks(rootEl).forEach(function (block) {
        block.classList.toggle("cs-sep-hidden", isSeparate);
      });
    }

    applyScale(data);
    applySectionVisibility(data);

    const p = data.primary;
    const wins = Number(p.wins || 0);
    const draws = Number(p.draws || 0);
    const losses = Number(p.losses || 0);
    const total = Number(p.total_games || wins + draws + losses);
    const rating = Number(p.rating || 0);
    const rChange = Number(p.rating_change || 0);

    // Core counts
    queryElements('[data-cs="wins"], #wins').forEach(function (el, idx) {
      animateInteger(el, "wins:" + idx, wins, 450);
    });
    queryElements('[data-cs="draws"], #draws').forEach(function (el, idx) {
      animateInteger(el, "draws:" + idx, draws, 450);
    });
    queryElements('[data-cs="losses"], #losses').forEach(function (el, idx) {
      animateInteger(el, "losses:" + idx, losses, 450);
    });
    queryElements('[data-cs="total"]').forEach(function (el) {
      el.textContent = String(total);
    });

    // Rating and delta
    queryElements('[data-cs="rating"], #rating').forEach(function (el, idx) {
      if (rating > 0) {
        animateInteger(el, "rating:" + idx, rating, 450);
      } else {
        numericValues.set("rating:" + idx, 0);
        el.textContent = "----";
      }
    });
    queryElements('[data-cs="rating-change"], #rating-change').forEach(function (el) {
      setDeltaText(el, rChange, rating);
    });

    // Account & Mode metadata
    const accounts = Array.isArray(data.accounts) ? data.accounts : [];
    let accountDisplay = "No Account";
    let accountTitle = "";
    if (accounts.length === 1) {
      accountDisplay = accounts[0].display_name || accounts[0].username;
      accountTitle = accounts[0].title || "";
    } else if (accounts.length > 1) {
      const activeAccObj = accounts.find(function (a) {
        return a.username && p.active_account && a.username.toLowerCase() === p.active_account.toLowerCase();
      });
      accountDisplay = accounts.map(function (a) { return a.display_name || a.username; }).join(" + ");
      accountTitle = activeAccObj && activeAccObj.title ? activeAccObj.title : "";
    }
    queryElements('[data-cs="account-name"]').forEach(function (el) {
      el.textContent = accountDisplay;
    });
    queryElements('[data-cs="account-title"]').forEach(function (el) {
      el.textContent = accountTitle;
      el.classList.toggle("cs-hidden", !accountTitle);
    });
    queryElements('[data-cs="active-tc"]').forEach(function (el) {
      if (isSeparate) {
        el.textContent = "SEPARATE";
      } else if (isCombinedMulti) {
        el.textContent = "ALL · " + (TC_LABELS[p.active_tc] || "SESSION");
      } else {
        el.textContent = TC_LABELS[p.active_tc] || String(p.active_tc || "SESSION").toUpperCase();
      }
    });
    queryElements('[data-cs="mode-badge"]').forEach(function (el) {
      el.textContent = String(p.tracking_mode || "combined").toUpperCase();
    });

    // Winrate, accuracy, performance, peak
    queryElements('[data-cs="winrate"]').forEach(function (el) {
      el.textContent = total > 0 ? Number(p.win_rate || 0).toFixed(1).replace(/\.0$/, "") + "%" : "0%";
    });
    queryElements('[data-cs="accuracy"]').forEach(function (el) {
      el.textContent = p.avg_accuracy !== null && p.avg_accuracy !== undefined
        ? Number(p.avg_accuracy).toFixed(1) + "%"
        : "--";
    });
    queryElements('[data-cs="perf-rating"]').forEach(function (el) {
      el.textContent = p.performance_rating > 0 ? String(p.performance_rating) : "----";
    });
    queryElements('[data-cs="peak-rating"]').forEach(function (el) {
      el.textContent = p.session_peak > 0 ? String(p.session_peak) : "----";
    });

    // Streaks
    queryElements('[data-cs="streak"]').forEach(function (el) {
      el.textContent = formatStreak(p.current_streak);
    });
    queryElements('[data-cs="best-streak"]').forEach(function (el) {
      el.textContent = "Best " + (p.best_win_streak || 0) + "W";
    });

    // Ratio bar widths
    const barTotal = total > 0 ? total : 1;
    queryElements('[data-cs="ratio-win"], #bar-win').forEach(function (el) {
      el.style.width = (total > 0 ? (wins / barTotal) * 100 : 0) + "%";
    });
    queryElements('[data-cs="ratio-draw"], #bar-draw').forEach(function (el) {
      el.style.width = (total > 0 ? (draws / barTotal) * 100 : 0) + "%";
    });
    queryElements('[data-cs="ratio-loss"], #bar-loss').forEach(function (el) {
      el.style.width = (total > 0 ? (losses / barTotal) * 100 : 0) + "%";
    });

    // Sub-widgets
    queryElements('[data-cs="form"]').forEach(function (el) {
      renderForm(el, p.recent_form);
    });
    queryElements('[data-cs="tc-breakdown"]').forEach(function (el) {
      renderTcBreakdown(el, data.time_controls, p.active_tc, isSeparate);
    });
    queryElements('[data-cs="accounts-breakdown"]').forEach(function (el) {
      renderAccountsBreakdown(el, accounts, p.active_account);
    });

    // Goal widget
    const goal = data.goal || {};
    const rawPct = Number(goal.progress_pct);
    const goalPct = Math.max(0, Math.min(100, Number.isFinite(rawPct) ? rawPct : 0));
    queryElements('[data-cs="goal-title"]').forEach(function (el) {
      el.textContent = goal.title || "Elo Goal";
    });
    queryElements('[data-cs="goal-numbers"]').forEach(function (el) {
      el.textContent = (goal.current_rating > 0 ? goal.current_rating : "----") + " / " + (goal.target_rating || "");
    });
    queryElements('[data-cs="goal-remaining"]').forEach(function (el) {
      el.textContent = goal.reached ? "Goal Reached!" : (goal.remaining || 0) + " to go";
    });
    queryElements('[data-cs="goal-pct"]').forEach(function (el) {
      el.textContent = Math.round(goalPct) + "%";
    });
    queryElements('[data-cs="goal-fill"]').forEach(function (el) {
      el.style.width = goalPct.toFixed(1) + "%";
      el.setAttribute("aria-valuenow", String(Math.round(goalPct)));
    });

    // Updated clock
    queryElements('[data-cs="updated"], #updated').forEach(function (el) {
      el.textContent = data.mock ? "PREVIEW DATA" : new Date().toLocaleTimeString();
    });

    // Flash on newly completed live game (never on mock polls or when disabled)
    if (!data.mock && flashEnabled && initialized && p.last_game_id && p.last_game_id !== lastGameId) {
      triggerFlash(p.last_outcome);
    }
    if (p.last_game_id) {
      lastGameId = p.last_game_id;
    }

    initialized = true;
    if (typeof window.onChessStatsUpdate === "function") {
      try {
        window.onChessStatsUpdate(data);
      } catch (err) {
        console.error("Preset hook error:", err);
      }
    }
    syncStageBounds();
    requestAnimationFrame(syncStageBounds);
  }

  async function fetchStats() {
    try {
      const apiParams = new URLSearchParams();
      if (qAccount) apiParams.set("account", qAccount);
      if (qTc) apiParams.set("tc", qTc);
      if (qMode) apiParams.set("mode", qMode);
      if (isMock) apiParams.set("mock", "1");
      apiParams.set("_", String(Date.now()));
      const res = await fetch("/api/stats?" + apiParams.toString(), { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      renderSnapshot(data);
    } catch (err) {
      console.error("Failed to fetch stats:", err);
    }
  }

  async function checkVersion() {
    if (isPreview) return;
    try {
      const res = await fetch("/api/version?_=" + Date.now(), { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      if (currentVersion === null) {
        currentVersion = data.version;
      } else if (data.version !== undefined && currentVersion !== data.version) {
        window.location.reload();
      }
    } catch (err) {
      // Ignore transient local connection errors
    }
  }

  function start() {
    const stage = document.querySelector(".cs-stage");
    if (stage && typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(syncStageBounds);
      ro.observe(stage);
    }
    window.addEventListener("resize", syncStageBounds);
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(syncStageBounds);
    }
    syncStageBounds();
    fetchStats();
    if (!isPreview) {
      checkVersion();
      setInterval(fetchStats, 2000);
      setInterval(checkVersion, 2000);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
