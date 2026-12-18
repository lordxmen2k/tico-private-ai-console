// Copyright 2026 Tico Internet LLC
// SPDX-License-Identifier: Apache-2.0
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);
  const STORAGE_KEY = "tico.console.v02.state";
  const ROUTES = ["check", "need", "models", "check-record", "install", "deployment", "home"];
  const TITLES = {
    check: "Step 1 of 6 — Machine check",
    need: "Step 2 of 6 — What you need",
    models: "Step 3 of 6 — Choose a model",
    "check-record": "Step 4 of 6 — Check record",
    install: "Step 5 of 6 — Install & wire",
    deployment: "Step 6 of 6 — Deployment record",
    home: "Home — after setup",
  };
  const SAMPLE_HOST = "Sample client · Northwind Trading Co. · M-0000 (sample)";

  // ------------------------------------------------------------------ //
  // state
  // ------------------------------------------------------------------ //

  let state = loadState();
  let machinePayload = null;
  let sampleMeta = null;
  let catalogData = null;
  let recordData = null;
  let installData = null;
  let deploymentData = null;
  let feedData = null;
  let currentRoute = "check";
  let machineBusy = false;
  let catalogSeq = 0;
  let modelsDebounce = null;
  let installRun = 0;
  let installTimer = null;
  let installPaused = false;

  function defaultState() {
    return { need: "documents", model: null, context: 8000, installed: false };
  }

  function loadState() {
    const base = defaultState();
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return base;
      const parsed = JSON.parse(raw);
      return {
        need: ["chat", "documents", "fine_tune"].includes(parsed.need) ? parsed.need : base.need,
        model: typeof parsed.model === "string" ? parsed.model : null,
        context: Number.isFinite(parsed.context) ? Math.min(32000, Math.max(2000, Number(parsed.context))) : base.context,
        installed: parsed.installed === true,
      };
    } catch (_err) {
      return base;
    }
  }

  function saveState() {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (_err) {
      // localStorage unavailable — state lives for this page load only
    }
  }

  // ------------------------------------------------------------------ //
  // DOM helpers
  // ------------------------------------------------------------------ //

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function pill(text, kind) {
    return el("span", "pill" + (kind ? " " + kind : ""), text);
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function addRow(parent, label, nodes) {
    parent.appendChild(el("span", "k", label));
    const value = el("span");
    for (const node of nodes) {
      if (typeof node === "string") value.appendChild(document.createTextNode(node));
      else value.appendChild(node);
    }
    parent.appendChild(value);
  }

  function fmtGb(value) {
    if (value === null || value === undefined) return "—";
    if (value >= 100) return Math.round(value).toLocaleString("en-US") + " GB";
    return Number(value).toFixed(1).replace(/\.0$/, "") + " GB";
  }

  function fmtNum(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return Math.abs(number - Math.round(number)) < 0.05 ? String(Math.round(number)) : number.toFixed(1);
  }

  function shortGpuName(name) {
    return String(name || "").replace(/^NVIDIA\s+/i, "").replace(/^GeForce\s+/i, "");
  }

  function bestGpu(gpus) {
    let best = null;
    for (const gpu of gpus || []) {
      if (!best || (gpu.vram_mb || 0) > (best.vram_mb || 0)) best = gpu;
    }
    return best;
  }

  async function api(path) {
    const response = await fetch(path, { cache: "no-store", credentials: "same-origin" });
    if (!response.ok) throw new Error("server answered " + response.status);
    return response.json();
  }

  function setChildren(node, children) {
    clear(node);
    for (const child of children) node.appendChild(child);
    return node;
  }

  function kvRows(parent, rows) {
    for (const [label, nodes] of rows) {
      addRow(parent, label, Array.isArray(nodes) ? nodes : [String(nodes)]);
    }
  }

  // ------------------------------------------------------------------ //
  // topbar / sidebar chrome
  // ------------------------------------------------------------------ //

  function updateMachineChips(machine) {
    const gpu = bestGpu((machine || {}).gpus || []);
    const chip = $("gpuChip");
    const dot = chip.querySelector(".dot");
    if (gpu) {
      $("gpuChipText").textContent = shortGpuName(gpu.name) + " · " + fmtGb(gpu.vram_gb);
      dot.className = "dot";
    } else {
      $("gpuChipText").textContent = "No NVIDIA GPU";
      dot.className = "dot warn";
    }
    if (currentRoute === "check") {
      $("hostChip").textContent = ((machine || {}).hostname || "this machine") + " · this machine";
    } else {
      $("hostChip").textContent = SAMPLE_HOST;
    }
  }

  function updateChrome(route) {
    const sample = route !== "check";
    $("topTitle").textContent = TITLES[route] || TITLES.check;
    $("sampleChip").hidden = !sample;

    if (sample) {
      $("hostChip").textContent = SAMPLE_HOST;
      $("sideMode").textContent = "v0.2 · sample screens";
      const plan = sampleMeta && sampleMeta.plan;
      $("planName").textContent = plan ? plan.tier + " · SAMPLE" : "PRO · SAMPLE";
      $("planRenew").hidden = false;
      $("planRenew").textContent = plan ? "Renews " + plan.renews : "Renews 18 Dec 2027";
      $("planTiny").textContent = "Sample licence — demo only";
    } else {
      $("sideMode").textContent = "v0.2 · live probe on this machine";
      $("planName").textContent = "TICO INTERNET";
      $("planRenew").hidden = true;
      $("planRenew").textContent = "";
      $("planTiny").textContent = "ticointernet.com";
    }

    const done = {
      check: machinePayload !== null,
      need: Boolean(state.need),
      models: Boolean(state.model),
      "check-record": Boolean(state.model),
      install: Boolean(state.installed),
      deployment: Boolean(state.installed),
      home: Boolean(state.installed),
    };
    for (const link of document.querySelectorAll("#nav a.step")) {
      const r = link.dataset.route;
      const n = link.querySelector(".n");
      if (!n.dataset.orig) n.dataset.orig = n.textContent;
      link.classList.toggle("active", r === route);
      link.classList.toggle("done", r !== route && Boolean(done[r]));
      n.textContent = r !== route && done[r] ? "✓" : n.dataset.orig;
    }
  }

  // ------------------------------------------------------------------ //
  // 01 — Machine check (live probe, unchanged behaviour)
  // ------------------------------------------------------------------ //

  function renderMachine(machine, assessment) {
    const os = machine.os || {};
    const cpu = machine.cpu || {};
    const gpus = machine.gpus || [];
    const gpu = bestGpu(gpus);
    const disks = machine.disks || [];
    const runtimes = machine.runtimes || {};

    const facts = $("facts");
    clear(facts);

    addRow(facts, "Operating system", [
      (os.name || "Unknown") + " · " + (os.arch || "unknown") + " ",
      machine.supported ? pill("OK", "ok") : pill("not supported", "bad"),
    ]);

    if (gpu) {
      const name = gpus.length > 1 ? gpus.length + " GPUs — best: " + gpu.name : gpu.name;
      const vram = gpu.vram_mb
        ? Number(gpu.vram_mb).toLocaleString("en-US") + " MB VRAM"
        : "VRAM unknown";
      addRow(facts, "GPU", [name + " · " + vram + " ", pill("OK", "ok")]);
      if (gpu.driver) addRow(facts, "Driver", [gpu.driver + " ", pill("CUDA-capable", "ok")]);
      else addRow(facts, "Driver", ["not reported"]);
    } else {
      addRow(facts, "GPU", ["No NVIDIA GPU found ", pill("CPU only", "warn")]);
    }

    addRow(facts, "CPU", [(cpu.model || "unknown") + " · " + (cpu.logical_cores || 0) + " logical cores"]);
    addRow(facts, "Memory", [machine.memory_gb ? machine.memory_gb + " GB RAM" : "unknown"]);

    if (disks.length) {
      const sorted = disks.slice().sort((a, b) => (b.free_gb || 0) - (a.free_gb || 0));
      const target = sorted[0];
      addRow(facts, "Storage", [
        target.mount + " — " + fmtGb(target.free_gb) + " free of " + fmtGb(target.total_gb) + " ",
        pill("model target", "ok"),
      ]);
      if (sorted.length > 1) {
        addRow(facts, "Other volumes", [
          sorted.slice(1).map((d) => d.mount + " " + fmtGb(d.free_gb) + " free").join(" · "),
        ]);
      }
    } else {
      addRow(facts, "Storage", ["no mounted disk reported"]);
    }

    const runNodes = ["Ollama: " + (runtimes.ollama ? "installed" : "not installed")];
    if (!runtimes.ollama) runNodes.push(" ", pill("we install it at step 5", ""));
    runNodes.push(" · Docker: " + (runtimes.docker ? "detected" : "not found"));
    addRow(facts, "Runtimes", runNodes);

    addRow(
      facts,
      "Probe access",
      machine.elevated
        ? ["ran elevated — nothing was changed "]
        : ["ran as a normal user — no admin, no elevation ", pill("OK", "ok")]
    );

    const when = machine.captured_at ? new Date(machine.captured_at) : null;
    $("probeNote").textContent = when
      ? "Probe ran at " + when.toLocaleTimeString() + " · read-only, nothing written to disk"
      : "Read-only probe · nothing written to disk";

    const label = $("verdictLabel");
    label.textContent = assessment.label || "—";
    label.className =
      "verdict-badge" +
      (assessment.badge_class && assessment.badge_class !== "ok" ? " " + assessment.badge_class : "");
    $("verdictText").textContent = assessment.headline || "";

    const tiles = $("tiles");
    clear(tiles);
    for (const tile of assessment.tiles || []) {
      const box = el("div", "tile");
      box.appendChild(el("b", null, tile.value));
      box.appendChild(el("span", null, tile.label));
      tiles.appendChild(box);
    }

    const lines = $("lines");
    clear(lines);
    for (const row of assessment.lines || []) {
      addRow(lines, row.key, [row.value]);
    }
    $("basisNote").textContent = assessment.basis || "";
  }

  function showMachineError(message) {
    const facts = $("facts");
    clear(facts);
    facts.appendChild(el("span", "facts-error", message));
    $("verdictText").textContent = "Could not read this machine.";
  }

  async function loadMachine() {
    if (machineBusy) return;
    machineBusy = true;
    const button = $("rerun");
    const original = button.textContent;
    button.disabled = true;
    button.textContent = "Probing…";
    $("footNote").textContent = "Reading this machine — read-only";
    try {
      const data = await api("/api/machine");
      machinePayload = data;
      renderMachine(data.machine || {}, data.assessment || {});
      updateMachineChips(data.machine || {});
      $("footNote").textContent = "Read-only · nothing installed or changed";
      $("continueNeed").disabled = false;
    } catch (error) {
      showMachineError("Could not read this machine: " + error.message + ". Is the console server still running?");
      $("footNote").textContent = "Probe failed — nothing was changed";
    } finally {
      button.disabled = false;
      button.textContent = original;
      machineBusy = false;
    }
  }

  // ------------------------------------------------------------------ //
  // 02 — What you need (sample)
  // ------------------------------------------------------------------ //

  const NEED_ICONS = {
    chat: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 5h16v11H9l-5 4z"/></svg>',
    documents: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M6 3h9l4 4v14H6z"/><path d="M9 12h7M9 16h7M9 8h3"/></svg>',
    fine_tune: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg>',
  };

  function updateNeedFoot() {
    const selected = (sampleMeta && sampleMeta.needs || []).find((n) => n.id === state.need);
    const foot = $("needFoot");
    clear(foot);
    if (!selected) {
      foot.textContent = "No need selected";
      $("needContinue").disabled = true;
      return;
    }
    foot.appendChild(document.createTextNode("Selected: "));
    foot.appendChild(el("b", null, selected.title));
    if (selected.id === "fine_tune") {
      foot.appendChild(document.createTextNode(" — hand-off only, not part of this build"));
      $("needContinue").disabled = true;
      $("needContinue").textContent = "Fine-tune is a hand-off";
    } else {
      foot.appendChild(document.createTextNode(
        selected.id === "documents"
          ? " — one folder or a CSV export (sample)"
          : " — one chat window, no documents wired in (sample)"
      ));
      $("needContinue").disabled = false;
      $("needContinue").textContent = "Continue — choose a model";
    }
  }

  async function showNeed() {
    if (!sampleMeta) sampleMeta = await api("/api/needs");
    const cards = $("needCards");
    clear(cards);
    for (const need of sampleMeta.needs) {
      const selected = state.need === need.id;
      const card = el("article", "card pick" + (selected ? " on" : ""));
      card.tabIndex = 0;
      card.setAttribute("role", "button");
      card.setAttribute("aria-pressed", selected ? "true" : "false");

      const top = el("div", "ptop");
      const ico = el("div", "pico");
      ico.innerHTML = NEED_ICONS[need.id] || "";
      top.appendChild(ico);
      if (need.id === "fine_tune") {
        top.appendChild(pill("HAND-OFF", ""));
      } else if (selected) {
        top.appendChild(pill("SELECTED (SAMPLE)", "ok"));
      }
      card.appendChild(top);

      card.appendChild(el("h4", null, need.title));
      card.appendChild(el("p", null, need.summary));
      const ul = el("ul");
      for (const bullet of need.bullets) ul.appendChild(el("li", null, bullet));
      card.appendChild(ul);

      const meta = el("div", "pmeta");
      for (const item of need.meta) {
        const row = el("div", "pm");
        row.appendChild(el("b", null, item.label));
        row.appendChild(el("span", null, item.value));
        meta.appendChild(row);
      }
      card.appendChild(meta);

      const pick = () => {
        state.need = need.id;
        if (need.id === "fine_tune") {
          state.model = null;
          state.installed = false;
        }
        saveState();
        showNeed().catch((err) => showScreenError("needCards", err));
        updateChrome(currentRoute);
      };
      card.addEventListener("click", pick);
      card.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          pick();
        }
      });
      cards.appendChild(card);
    }
    updateNeedFoot();
  }

  // ------------------------------------------------------------------ //
  // 03 — Choose a model (sample)
  // ------------------------------------------------------------------ //

  function updateContextLabel() {
    $("contextLabel").textContent = Number(state.context).toLocaleString("en-US") + " tokens";
  }

  function renderModels() {
    const data = catalogData;
    if (!data) return;
    const rows = $("modelRows");
    clear(rows);

    if (!data.models.length) {
      rows.appendChild(el(
        "div",
        "empty-state",
        data.need === "fine_tune"
          ? "Fine-tuning is a hand-off to Unsloth Studio — not part of this build."
          : "No sample models for this need."
      ));
    }

    let selectedValid = false;
    for (const model of data.models) {
      const fit = model.fit;
      const selectable = fit.verdict !== "wont_fit";
      const isSelected = state.model === model.id && selectable;
      if (isSelected) selectedValid = true;

      const row = el("div", "li" + (isSelected ? " sel" : ""));
      const mname = el("span", "mname");
      mname.appendChild(el("b", null, model.name));
      mname.appendChild(el("span", "tag", model.quant));
      row.appendChild(mname);

      row.appendChild(el("span", "mono", fmtGb(model.size_gb)));

      const fitWrap = el("span", "fit");
      const pillWrap = el("span");
      pillWrap.appendChild(pill(fit.label, fit.pill));
      fitWrap.appendChild(pillWrap);
      fitWrap.appendChild(el("span", "dim", fit.detail));
      row.appendChild(fitWrap);

      row.appendChild(el("span", null, model.licence));
      row.appendChild(el("span", "ok-txt", "✓ " + model.verified));

      const btn = el("button", "btn sm" + (isSelected ? "" : " ghost"), isSelected ? "Selected" : "Choose");
      btn.type = "button";
      if (!selectable || data.need === "fine_tune") {
        btn.disabled = true;
        btn.textContent = isSelected ? "Selected" : "—";
      }
      btn.addEventListener("click", () => {
        state.model = model.id;
        state.installed = false;
        saveState();
        renderModels();
        updateChrome(currentRoute);
      });
      row.appendChild(btn);
      rows.appendChild(row);
    }

    if (state.model && !selectedValid) {
      state.model = null;
      state.installed = false;
      saveState();
    }

    $("fitNote").textContent =
      data.fit_basis + " Headroom " + data.headroom_gb + " GB. Unverified uploads never appear here (sample).";

    $("modelFoot").textContent =
      data.counts.total + " sample models for this need · " + data.counts.runnable +
      " can run on this machine · " + data.counts.wont_fit + " won't fit at " +
      Number(data.context_tokens).toLocaleString("en-US") + " tokens";
    $("modelsContinue").disabled = !state.model;
  }

  async function fetchCatalog() {
    const token = ++catalogSeq;
    const data = await api(
      "/api/catalog?need=" + encodeURIComponent(state.need) +
      "&context=" + encodeURIComponent(state.context)
    );
    if (token !== catalogSeq) return;
    catalogData = data;
    renderModels();
  }

  async function showModels() {
    if (!sampleMeta) sampleMeta = await api("/api/needs");
    const spec = sampleMeta.context;
    const slider = $("contextSlider");
    slider.min = spec.min;
    slider.max = spec.max;
    slider.step = spec.step;
    slider.value = state.context;
    $("headroomPill").textContent = spec.headroom_gb + " GB";
    updateContextLabel();
    await fetchCatalog();
  }

  // ------------------------------------------------------------------ //
  // 04 — Check record (sample)
  // ------------------------------------------------------------------ //

  function renderCheckRecord(data) {
    const main = $("recordMain");
    const side = $("recordSide");
    clear(main);
    clear(side);

    const head = el("div", "rec-head");
    const left = el("div");
    left.appendChild(el("h4", null, data.title));
    const tags = el("div");
    for (const tag of data.tags || []) tags.appendChild(el("span", "tag", tag));
    left.appendChild(tags);
    head.appendChild(left);
    head.appendChild(pill(data.status_label || "✓ VERIFIED (SAMPLE)", "ok"));
    main.appendChild(head);

    const kv = el("div", "kv tight");
    const source = el("span", "mono");
    source.appendChild(document.createTextNode(data.source));
    source.appendChild(el("span", "muted", " (pinned commit, sample)"));
    kvRows(kv, [
      ["Source", [source]],
      ["SHA-256", [el("span", "mono", data.sha256)]],
      ["Format", [data.format]],
      ["Run mode", [data.run_mode]],
      ["Licence", [data.licence]],
      ["Checked", [data.checked_at + " · re-checked " + data.recheck]],
    ]);
    main.appendChild(kv);

    const note = el("div", "note-box");
    note.appendChild(el("b", null, "A check record is evidence, not a guarantee."));
    note.appendChild(document.createTextNode(
      " It says what was inspected, when, and exactly which bytes were hashed — and it is re-checked every week against the feed. (Sample record — not a real verification.)"
    ));
    main.appendChild(note);

    const pins = el("div", "kv tight");
    pins.style.marginTop = "14px";
    const pinValue = document.createDocumentFragment();
    pinValue.appendChild(document.createTextNode("commit "));
    pinValue.appendChild(el("span", "mono", data.commit));
    pinValue.appendChild(document.createTextNode(" and SHA-256 "));
    pinValue.appendChild(el("span", "mono", data.sha256));
    pinValue.appendChild(document.createTextNode(" — the download is refused if either changed (sample)"));
    const pinCell = el("span");
    pinCell.appendChild(pinValue);
    kvRows(pins, [
      ["Install pins", [pinCell]],
      ["Re-check", ["weekly against the sample feed · a mismatch stops the model before you chat with it"]],
      ["Attached to", [data.attached_to]],
    ]);
    main.appendChild(pins);

    side.appendChild(el("h3", null, "What was checked"));
    const checklist = el("ul", "checklist");
    for (const check of data.checks || []) {
      const li = el("li");
      const tick = el("span", "tick", check.passed ? "✓" : "✕");
      if (!check.passed) tick.style.color = "var(--bad)";
      li.appendChild(tick);
      const body = el("span");
      body.appendChild(el("b", null, check.label));
      body.appendChild(el("span", "s", check.detail));
      li.appendChild(body);
      checklist.appendChild(li);
    }
    side.appendChild(checklist);

    if (data.refused && data.refused.length) {
      for (const item of data.refused) {
        const blocked = el("div", "blocked");
        blocked.style.marginTop = "12px";
        blocked.appendChild(el("b", null, item.title));
        blocked.appendChild(el("span", null, item.detail));
        side.appendChild(blocked);
      }
    } else {
      const none = el("div", "note-box");
      none.textContent = "No refused uploads recorded in this sample record.";
      side.appendChild(none);
    }

    const fit = data.fit || {};
    const canInstall = fit.verdict !== "wont_fit";
    $("recordInstall").disabled = !canInstall;
    $("recordInstall").title = canInstall ? "" : "This model does not fit this machine at the chosen context";
    $("recordFoot").textContent =
      "Record ID " + data.id + " · sample record, placeholder content" +
      (canInstall ? "" : " · does not fit this machine at " + Number(data.fit.context_tokens).toLocaleString("en-US") + " tokens");
  }

  async function showCheckRecord() {
    const main = $("recordMain");
    const side = $("recordSide");
    clear(main);
    clear(side);
    if (!state.model) {
      main.appendChild(el("div", "empty-state", "No sample model selected. Go to Choose a model (step 3) and pick one."));
      $("recordFoot").textContent = "No model selected.";
      $("recordInstall").disabled = true;
      return;
    }
    const data = await api(
      "/api/check-record?model=" + encodeURIComponent(state.model) +
      "&context=" + encodeURIComponent(state.context)
    );
    recordData = data;
    renderCheckRecord(data);
  }

  // ------------------------------------------------------------------ //
  // 05 — Install & wire (sample simulation)
  // ------------------------------------------------------------------ //

  function cancelInstall() {
    installRun += 1;
    if (installTimer) {
      clearTimeout(installTimer);
      installTimer = null;
    }
    installPaused = false;
    if ($("pauseInstall")) $("pauseInstall").textContent = "Pause";
  }

  function renderInstall(data) {
    const log = $("installLog");
    clear(log);
    const stepEls = [];
    const times = ["12:41", "12:43", "12:43", "12:44", "12:44", "12:46", "12:47", "12:48"];
    data.steps.forEach((step, index) => {
      const row = el("div", "lrow dimrow");
      const st = el("span", "st", "…");
      const tm = el("span", "tm", "—");
      const label = el("span");
      label.innerHTML = step.label; // local sample data from our own server
      const meta = el("span", "muted small", step.meta);
      row.appendChild(st);
      row.appendChild(tm);
      row.appendChild(label);
      row.appendChild(meta);
      row.dataset.time = times[index] || "12:48";
      log.appendChild(row);
      stepEls.push(row);
    });

    const qs = $("testQuestions");
    clear(qs);
    const qEls = [];
    for (const q of data.test_questions) {
      const card = el("div", "q waiting");
      const top = el("div", "qtop");
      top.appendChild(el("span", "muted", "Your question"));
      top.appendChild(pill("WAITING", ""));
      card.appendChild(top);
      card.appendChild(el("p", null, q.question));
      card.appendChild(el("span", "cite", "↳ waiting for sample index…"));
      qs.appendChild(card);
      qEls.push(card);
    }

    $("questionsTitle").textContent = data.need === "documents"
      ? "First test questions (sample)"
      : "Sample prompts (sample)";
    $("acceptanceNote").textContent = data.acceptance_note;
    $("installBar").style.width = "0%";
    $("finishInstall").disabled = true;
    $("installFoot").textContent = "Sample simulation running — nothing is downloaded or installed";

    const token = ++installRun;
    installPaused = false;
    $("pauseInstall").textContent = "Pause";
    const total = stepEls.length + qEls.length;
    let i = 0;

    function tick() {
      if (token !== installRun || currentRoute !== "install") return;
      if (installPaused) {
        installTimer = setTimeout(tick, 200);
        return;
      }
      if (i < stepEls.length) {
        const row = stepEls[i];
        row.classList.remove("dimrow");
        const st = row.querySelector(".st");
        st.textContent = "✓";
        st.classList.add("ok");
        row.querySelector(".tm").textContent = row.dataset.time;
        i += 1;
      } else if (i < total) {
        const qi = i - stepEls.length;
        const card = qEls[qi];
        const q = data.test_questions[qi];
        card.classList.remove("waiting");
        card.classList.add("done");
        const p = card.querySelector(".qtop .pill");
        p.className = "pill ok";
        p.textContent = "✓ ANSWERED · " + q.seconds + " s (sample)";
        card.querySelector(".cite").textContent = "↳ " + q.answer + " · " + q.citation;
        i += 1;
      }
      const pct = Math.round((i / total) * 100);
      $("installBar").style.width = pct + "%";
      if (i < total) {
        $("installFoot").textContent = "Sample simulation — " + i + " of " + total + " steps shown";
        installTimer = setTimeout(tick, i < stepEls.length ? 550 : 500);
      } else {
        $("installFoot").textContent = "Sample simulation complete — nothing was installed or downloaded";
        $("finishInstall").disabled = false;
      }
    }
    installTimer = setTimeout(tick, 250);
  }

  async function showInstall() {
    cancelInstall();
    const log = $("installLog");
    const qs = $("testQuestions");
    clear(log);
    clear(qs);
    if (!state.model) {
      log.appendChild(el("div", "empty-state", "No sample model selected. Go to Choose a model (step 3) and pick one."));
      $("finishInstall").disabled = true;
      $("installFoot").textContent = "No model selected — sample install not started";
      return;
    }
    const data = await api(
      "/api/install?model=" + encodeURIComponent(state.model) +
      "&need=" + encodeURIComponent(state.need) +
      "&context=" + encodeURIComponent(state.context)
    );
    installData = data;
    if (currentRoute !== "install") return;
    renderInstall(data);
  }

  // ------------------------------------------------------------------ //
  // 06 — Deployment record (sample)
  // ------------------------------------------------------------------ //

  function renderDeployment(data) {
    const doc = $("deploymentDoc");
    const planCard = $("deploymentPlan");
    clear(doc);
    clear(planCard);

    const docTop = el("div", "doc-top");
    docTop.appendChild(el("span", "pname", "TICO"));
    docTop.appendChild(pill(data.acceptance.label, "ok"));
    doc.appendChild(docTop);

    doc.appendChild(el("h4", null, "Private AI Deployment Record"));
    doc.appendChild(el("p", "doc-sub",
      data.client.name + " · machine " + data.client.machine_id + " · " + data.date + " · record " + data.record_id
    ));

    const measured = data.measured;
    const kv = el("div", "kv tight");
    kvRows(kv, [
      ["Model", [data.model.name + " · " + data.model.quant + " · SHA-256 ", el("span", "mono", data.model.sha256)]],
      ["Runtime", [data.runtime]],
      ["Measured here (sample)", [
        "prompt " + fmtNum(measured.prompt_tps) + " t/s · decode " + fmtNum(measured.decode_tps) +
        " t/s (median token) · " + fmtNum(measured.vram_used_gb) + " of " + fmtNum(measured.vram_total_gb) + " GB VRAM",
      ]],
      ["Start-up", [data.startup]],
      ["Your data", [data.data.label]],
      ["Checks", [data.checks_label]],
      ["Licence", [data.model.licence + " — " + data.model.licence_note]],
      ["Rollback", [data.rollback]],
    ]);
    doc.appendChild(kv);

    const h3 = el("h3", null, "Acceptance test — three questions on your data (sample)");
    h3.style.margin = "14px 0 4px";
    doc.appendChild(h3);

    const qa = el("div", "qa");
    for (const q of data.acceptance.questions) {
      const row = el("div", "qarow");
      const text = el("div", "qtext");
      text.appendChild(el("b", null, q.question));
      text.appendChild(el("span", null, "↳ answered: " + q.answer + " · " + q.citation));
      row.appendChild(text);
      row.appendChild(pill("✓ " + q.seconds + " s (sample)", "ok"));
      qa.appendChild(row);
    }
    doc.appendChild(qa);

    const sig = el("div", "sigrow");
    const sig1 = el("div");
    sig1.appendChild(el("b", null, "Installed by"));
    sig1.appendChild(document.createTextNode(data.installed_by));
    const sig2 = el("div");
    sig2.appendChild(el("b", null, "Accepted by"));
    sig2.appendChild(document.createTextNode(data.accepted_by));
    sig.appendChild(sig1);
    sig.appendChild(sig2);
    doc.appendChild(sig);

    // Plan card
    planCard.appendChild(el("h3", null, "Your plan (sample)"));
    const priceRow = el("div", "price-row");
    priceRow.appendChild(el("span", "price", "$" + data.plan.price_usd_month));
    const priceSide = el("span", "muted");
    priceSide.appendChild(document.createTextNode("/ month"));
    priceSide.appendChild(el("br"));
    priceSide.appendChild(document.createTextNode(
      "billed yearly — $" + Number(data.plan.price_usd_year).toLocaleString("en-US") + " (sample)"
    ));
    priceRow.appendChild(priceSide);
    planCard.appendChild(priceRow);

    const priceNote = el("p", "note", "Unlimited questions on this machine — you are not billed per token. The plan pays for the checked feed, advisories, updates and support. (Sample plan.)");
    priceNote.style.margin = "-4px 0 12px";
    planCard.appendChild(priceNote);

    const planKv = el("div", "kv tight");
    planKv.style.marginBottom = "12px";
    kvRows(planKv, [
      ["Plan", [data.plan.label]],
      ["Renews", [data.plan.renews + " (sample)"]],
      ["Licence", [data.plan.status]],
    ]);
    planCard.appendChild(planKv);

    const h3b = el("h3", null, "What the renewal keeps alive");
    h3b.style.marginTop = "4px";
    planCard.appendChild(h3b);
    const list = el("ul", "renew-list");
    for (const item of data.renewal_items) list.appendChild(el("li", null, item));
    planCard.appendChild(list);

    const stop = el("div", "note-box");
    stop.appendChild(el("b", null, "If you stop:"));
    stop.appendChild(document.createTextNode(" the model above keeps working on this machine. The feed, advisories, updates and support stop after a 30-day grace period. (Sample — no licence or subscription exists.)"));
    planCard.appendChild(stop);

    const licPill = pill("SAMPLE LICENCE — NOT A REAL SUBSCRIPTION", "sample");
    licPill.style.marginTop = "10px";
    planCard.appendChild(licPill);

    $("deploymentFoot").textContent =
      "Support included for 30 days (sample) · next weekly check: " + data.next_check;
  }

  async function showDeployment() {
    const doc = $("deploymentDoc");
    const planCard = $("deploymentPlan");
    clear(doc);
    clear(planCard);
    if (!state.model) {
      doc.appendChild(el("div", "empty-state", "No sample deployment yet. Pick a model and run the sample install first."));
      $("deploymentFoot").textContent = "Nothing to show — no model selected.";
      return;
    }
    const data = await api(
      "/api/deployment?model=" + encodeURIComponent(state.model) +
      "&need=" + encodeURIComponent(state.need) +
      "&context=" + encodeURIComponent(state.context)
    );
    deploymentData = data;
    renderDeployment(data);
  }

  // ------------------------------------------------------------------ //
  // 07 — Home & feed (sample)
  // ------------------------------------------------------------------ //

  function renderHome(data) {
    const stats = $("homeStats");
    clear(stats);
    for (const stat of data.stats) {
      const box = el("div", "stat");
      box.appendChild(el("span", null, stat.label));
      box.appendChild(el("b", null, stat.value));
      box.appendChild(el("small", null, stat.sub));
      stats.appendChild(box);
    }

    const feed = $("homeFeed");
    clear(feed);
    for (const item of data.items) {
      const row = el("div", "fitem");
      const body = el("div", "fbody");
      const head = el("div", "fhead");
      head.appendChild(pill(item.label, item.pill));
      head.appendChild(el("b", null, item.title));
      body.appendChild(head);
      body.appendChild(el("span", null, item.body));
      row.appendChild(body);
      if (item.action) {
        const btn = el("button", "btn sm ghost fgo", item.action);
        btn.type = "button";
        if (item.action_route) {
          btn.addEventListener("click", () => {
            location.hash = item.action_route;
          });
        } else {
          btn.disabled = true;
          btn.title = "Sample feed action — not wired in v0.2";
        }
        row.appendChild(btn);
      }
      feed.appendChild(row);
    }

    const machineCard = $("homeMachine");
    clear(machineCard);
    machineCard.appendChild(el("h3", null, "This machine"));

    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "spark");
    svg.setAttribute("viewBox", "0 0 320 44");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    const poly = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
    poly.setAttribute("points", data.sparkline_points);
    poly.setAttribute("fill", "none");
    poly.setAttribute("stroke", "#22d3ee");
    poly.setAttribute("stroke-width", "2");
    poly.setAttribute("stroke-linejoin", "round");
    poly.setAttribute("stroke-linecap", "round");
    svg.appendChild(poly);
    machineCard.appendChild(svg);

    const caption = el("div", "small muted");
    caption.style.margin = "-4px 0 12px";
    caption.style.display = "flex";
    caption.style.justifyContent = "space-between";
    caption.appendChild(el("span", null, data.sparkline_caption));
    const today = el("b", null, data.sparkline_today);
    today.style.color = "var(--text)";
    caption.appendChild(today);
    machineCard.appendChild(caption);

    const m = data.machine;
    const vram = m.vram_gb || 12;
    const used = Math.max(vram - 0.6, 0).toFixed(1).replace(/\.0$/, "");
    const kv = el("div", "kv tight");
    kvRows(kv, [
      ["Model loaded", [m.model_loaded]],
      ["GPU", [m.gpu_name ? shortGpuName(m.gpu_name) + " · " + fmtGb(m.vram_gb) + " (this machine)" : "No NVIDIA GPU detected (this machine)"]],
      ["GPU memory", [used + " / " + vram + " GB (sample)"]],
      ["Last check", [m.last_check]],
      ["Disk free", [m.disk_label]],
      ["Installed", ["18 Dec 2026 (sample) · record DR-SAMPLE-0000"]],
      ["Rollback point", [m.rollback]],
    ]);
    machineCard.appendChild(kv);

    const note = el("div", "note-box");
    note.appendChild(el("b", null, "The weekly check compares the model file on disk with the signed hash."));
    note.appendChild(document.createTextNode(" If it differs, the console stops the model and tells you before you chat with it. (Designed behaviour — sample data in v0.2.)"));
    machineCard.appendChild(note);

    $("homeFoot").textContent =
      "Next weekly feed: " + data.next_feed + " · " + data.verified_models +
      " sample models · " + data.blocked_installed + " blocked models installed";
  }

  async function showHome() {
    const params = new URLSearchParams();
    if (state.model) params.set("model", state.model);
    params.set("need", state.need || "documents");
    params.set("context", String(state.context));
    const data = await api("/api/feed?" + params.toString());
    feedData = data;
    if (!state.model) {
      state.model = data.installed.model_id;
      saveState();
      updateChrome(currentRoute);
    }
    renderHome(data);
  }

  // ------------------------------------------------------------------ //
  // routing
  // ------------------------------------------------------------------ //

  function routeFromHash() {
    const raw = (location.hash || "").replace(/^#\/?/, "").split("?")[0];
    return ROUTES.includes(raw) ? raw : "check";
  }

  function showScreenError(containerId, error) {
    const node = $(containerId);
    if (!node) return;
    clear(node);
    node.appendChild(el("div", "empty-state", "Could not load this sample screen: " + error.message + ". Is the console server still running?"));
  }

  async function handleRoute() {
    const route = routeFromHash();
    currentRoute = route;
    cancelInstall();
    for (const section of document.querySelectorAll(".screen")) {
      section.hidden = section.dataset.screen !== route;
    }
    updateChrome(route);
    if (machinePayload) updateMachineChips(machinePayload.machine || {});

    try {
      if (route === "need") await showNeed();
      else if (route === "models") await showModels();
      else if (route === "check-record") await showCheckRecord();
      else if (route === "install") await showInstall();
      else if (route === "deployment") await showDeployment();
      else if (route === "home") await showHome();
      updateChrome(route);
    } catch (error) {
      const target = {
        need: "needCards",
        models: "modelRows",
        "check-record": "recordMain",
        install: "installLog",
        deployment: "deploymentDoc",
        home: "homeFeed",
      }[route];
      if (target) showScreenError(target, error);
    }
  }

  // ------------------------------------------------------------------ //
  // static events + boot
  // ------------------------------------------------------------------ //

  function bindEvents() {
    $("rerun").addEventListener("click", loadMachine);
    $("continueNeed").addEventListener("click", () => { location.hash = "#/need"; });

    $("needBack").addEventListener("click", () => { location.hash = "#/check"; });
    $("needContinue").addEventListener("click", () => { location.hash = "#/models"; });

    $("modelsBack").addEventListener("click", () => { location.hash = "#/need"; });
    $("modelsContinue").addEventListener("click", () => { location.hash = "#/check-record"; });
    $("contextSlider").addEventListener("input", (ev) => {
      state.context = Number(ev.target.value);
      saveState();
      updateContextLabel();
      clearTimeout(modelsDebounce);
      modelsDebounce = setTimeout(() => {
        fetchCatalog().catch((error) => showScreenError("modelRows", error));
      }, 140);
    });

    $("recordBack").addEventListener("click", () => { location.hash = "#/models"; });
    $("recordInstall").addEventListener("click", () => { location.hash = "#/install"; });

    $("pauseInstall").addEventListener("click", () => {
      if (!$("finishInstall").disabled) return; // simulation already finished
      installPaused = !installPaused;
      $("pauseInstall").textContent = installPaused ? "Resume" : "Pause";
      $("installFoot").textContent = installPaused
        ? "Paused — sample simulation"
        : "Sample simulation running…";
    });
    $("finishInstall").addEventListener("click", () => {
      state.installed = true;
      saveState();
      location.hash = "#/deployment";
    });

    $("exportPdf").addEventListener("click", () => { window.print(); });
    $("openConsole").addEventListener("click", () => { location.hash = "#/home"; });

    window.addEventListener("hashchange", handleRoute);
  }

  async function boot() {
    bindEvents();
    try {
      sampleMeta = await api("/api/needs");
    } catch (_error) {
      sampleMeta = null;
    }
    await loadMachine();
    if (!location.hash) location.hash = "#/check";
    await handleRoute();
  }

  window.addEventListener("DOMContentLoaded", boot);
})();
