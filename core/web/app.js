// Copyright 2026 Tico Internet LLC
// SPDX-License-Identifier: Apache-2.0
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);
  const STORAGE_KEY = "tico.console.v03.state";
  const ROUTES = [
    "check", "need", "models", "check-record", "install", "deployment", "home",
    "chat", "documents", "benchmark", "acceptance", "settings", "ledger", "boundary",
  ];
  const TITLES = {
    check: "Step 1 of 6 — Machine check",
    need: "Step 2 of 6 — What you need",
    models: "Step 3 of 6 — Choose a model",
    "check-record": "Step 4 of 6 — Check record",
    install: "Step 5 of 6 — Install & wire",
    deployment: "Step 6 of 6 — Deployment record",
    home: "Home — after setup",
    chat: "Local runtime — Chat",
    documents: "Local runtime — Document search",
    benchmark: "Local runtime — Speed measurement",
    acceptance: "Local runtime — Acceptance test",
    settings: "Settings — model providers",
    ledger: "Records — Model licence ledger",
    boundary: "Records — Boundary proof",
  };
  const BANNERS = {
    check: "bannerCheck",
    need: "bannerNeed",
    models: "bannerModels",
    "check-record": "bannerRecord",
    install: "bannerInstall",
    deployment: "bannerDeployment",
    home: "bannerHome",
    chat: "bannerChat",
    documents: "bannerDocs",
    benchmark: "bannerBench",
    acceptance: "bannerAccept",
    settings: "bannerSettings",
    ledger: "bannerLedger",
    boundary: "bannerBoundary",
  };
  const SAMPLE_HOST = "Sample client · Northwind Trading Co. · M-0000 (sample)";

  // ------------------------------------------------------------------ //
  // state
  // ------------------------------------------------------------------ //

  let state = loadState();
  let machinePayload = null;
  let needsData = null;
  let catalogData = null;
  let recordData = null;
  let installData = null;
  let deploymentData = null;
  let watchData = null;
  let currentRoute = "check";
  let appMode = "fixture";
  let appVersion = "";
  let machineBusy = false;
  let catalogSeq = 0;
  let modelsDebounce = null;
  let installRun = 0;
  let installTimer = null;
  let installPaused = false;
  const screenSource = {};
  let runtimeData = null;
  let chatStatus = null;
  let chatMessages = [];
  let chatBusy = false;
  let docsStatus = null;
  let docsBusy = false;
  let benchStatus = null;
  let benchBusy = false;
  let acceptStatus = null;
  let acceptBusy = false;
  let providersData = null;
  let providersBusy = false;
  let runtimeControlData = null;
  let runtimeControlBusy = false;
  let ledgerData = null;
  let boundaryData = null;
  let boundaryAcceptBusy = false;

  function defaultState() {
    return { need: "documents", model: null, context: 8000, installed: false, file: null };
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
        file: typeof parsed.file === "string" && parsed.file ? parsed.file : null,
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

  function recordScope(data) {
    if (!data) return null;
    if (data.probe_scope && data.probe_scope.kind) return data.probe_scope;
    if (data.scope && data.scope.kind) return data.scope;
    if (data.machine && data.machine.scope && data.machine.scope.kind) return data.machine.scope;
    if (data.assessment && data.assessment.scope && data.assessment.scope.kind) {
      return data.assessment.scope;
    }
    return null;
  }

  function containerScope(data) {
    const scope = recordScope(data);
    return Boolean(scope && scope.kind === "container");
  }

  function scopeWarningText(scope) {
    return (scope && scope.warning) ||
      "These facts describe the container, not the host machine. Machine ID, GPU, " +
      "storage, runtimes, CPU and memory are the container's view; the readiness " +
      "verdict and advice apply to the container only.";
  }

  function appendScopeWarning(parent, data) {
    if (!containerScope(data)) return null;
    const box = el("div", "note-box warn-note scope-warning");
    box.appendChild(el("b", null, "CONTAINER SCOPE —"));
    box.appendChild(document.createTextNode(" " + scopeWarningText(recordScope(data))));
    parent.appendChild(box);
    return box;
  }

  const RUNTIME_NOT_CONFIGURED_TEXT =
    "Runtime detection is not configured in this build — the console uses the runtime named in console/data/runtime.json.";

  const OS_UPDATE_PILL = {
    pending: "warn",
    none: "ok",
    unavailable: "acc",
    unsupported: "acc",
  };
  const RUNTIME_CONTROL_PILL = {
    running: "ok",
    stopped: "acc",
  };

  function osUpdatesSummaryText(updates) {
    if (!updates || typeof updates !== "object") return "not checked";
    if (typeof updates.summary === "string" && updates.summary) return updates.summary;
    return "not checked";
  }

  function renderOsUpdates(updates) {
    const node = $("osUpdates");
    if (!node) return;
    clear(node);
    if (!updates || typeof updates !== "object") {
      node.hidden = true;
      return;
    }
    node.hidden = false;
    const head = el("div", "os-updates-head");
    head.appendChild(el("b", null, osUpdatesSummaryText(updates)));
    head.appendChild(pill(
      updates.state_label || String(updates.state || "").toUpperCase(),
      OS_UPDATE_PILL[updates.state] || "acc"
    ));
    node.appendChild(head);
    if (updates.state === "pending" || updates.state === "none") {
      if (updates.source) {
        node.appendChild(el("div", "small dim",
          "Source: " + updates.source + (updates.checked_at ? " · checked " + updates.checked_at : "")));
      }
    } else {
      const parts = [];
      if (updates.reason) parts.push("Reason: " + updates.reason);
      if (updates.source) parts.push("Source: " + updates.source);
      if (parts.length) node.appendChild(el("div", "small dim", parts.join(" · ")));
    }
    if (Array.isArray(updates.packages) && updates.packages.length) {
      node.appendChild(el("div", "small", "Pending: " + updates.packages.join(", ")));
    }
    if (updates.list_command) {
      node.appendChild(el("div", "cmd-label", "Admin command — list pending updates:"));
      node.appendChild(el("pre", "cmd-block", updates.list_command));
    }
    if (updates.install_command) {
      node.appendChild(el("div", "cmd-label", "Admin command — install updates (run it yourself):"));
      node.appendChild(el("pre", "cmd-block", updates.install_command));
    }
    if (updates.list_command || updates.install_command) {
      node.appendChild(el("div", "small dim",
        "The console only checks — it never installs updates, needs no admin rights and never reboots."));
    }
  }

  function runtimeDetectionText(data) {
    const direct = data && data.runtime_detection;
    const fromMachine = data && data.machine ? data.machine.runtime_detection : null;
    const detection = direct || fromMachine;
    if (detection && typeof detection.message === "string" && detection.message) {
      return detection.message;
    }
    return RUNTIME_NOT_CONFIGURED_TEXT;
  }

  function fmtGb(value) {
    if (value === null || value === undefined) return "—";
    if (value >= 100) return Math.round(value).toLocaleString("en-US") + " GB";
    if (value > 0 && value < 1) return Math.max(1, Math.round(Number(value) * 1024)) + " MB";
    return Number(value).toFixed(1).replace(/\.0$/, "") + " GB";
  }

  function fmtNum(value) {
    if (value === null || value === undefined) return "—";
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return Math.abs(number - Math.round(number)) < 0.05 ? String(Math.round(number)) : number.toFixed(1);
  }

  function shortGpuName(name) {
    return String(name || "").trim();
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

  async function apiPost(path, body) {
    const response = await fetch(path, {
      method: "POST",
      cache: "no-store",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    let payload = null;
    try {
      payload = await response.json();
    } catch (_err) {
      payload = null;
    }
    if (!response.ok || !payload) {
      const message = (payload && (payload.error || payload.error_code)) || ("server answered " + response.status);
      const error = new Error(message);
      error.payload = payload;
      error.status = response.status;
      throw error;
    }
    return payload;
  }

  async function apiStream(path, body, onEvent) {
    const response = await fetch(path, {
      method: "POST",
      cache: "no-store",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    const type = (response.headers.get("Content-Type") || "").toLowerCase();
    if (!response.ok || type.indexOf("application/json") >= 0) {
      let payload = null;
      try {
        payload = await response.json();
      } catch (_err) {
        payload = null;
      }
      return { ok: false, status: response.status, payload: payload };
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let sawDone = false;
    let sawError = null;
    const emit = (line) => {
      const trimmed = line.trim();
      if (!trimmed) return;
      let event;
      try {
        event = JSON.parse(trimmed);
      } catch (_err) {
        return;
      }
      if (event.type === "done") sawDone = true;
      if (event.type === "error") sawError = event.error || "runtime error";
      if (onEvent) onEvent(event);
    };
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      let index;
      while ((index = buffer.indexOf("\n")) >= 0) {
        emit(buffer.slice(0, index));
        buffer = buffer.slice(index + 1);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) emit(buffer);
    return { ok: sawDone && !sawError, status: response.status, error: sawError };
  }

  function fmtMaybe(value) {
    if (value === null || value === undefined) return "—";
    return String(value);
  }

  function answerMinWords(value) {
    const count = Number(value);
    return Number.isFinite(count) && count > 0 ? count : 3;
  }

  function groundingState(item) {
    const q = item || {};
    if (q.marker_only === true || q.answer_status === "marker_only") return "marker_only";
    if (q.grounded === false) return "ungrounded";
    return "grounded";
  }

  function markerOnlyText(minWords) {
    return "MARKER ONLY — no answer text. Fewer than " + answerMinWords(minWords) +
      " words of prose remain after the [n] markers are removed, so the console does not count it " +
      "as an answer. The check is for prose plus a citation, not whether the cited passage really supports the answer.";
  }

  function fmtBytes(value) {
    const size = Number(value);
    if (!Number.isFinite(size)) return "—";
    if (size < 1024) return size + " B";
    if (size < 1024 * 1024) return (size / 1024).toFixed(1) + " KB";
    return (size / (1024 * 1024)).toFixed(1) + " MB";
  }

  function runtimeParams() {
    const params = new URLSearchParams();
    if (state.model) params.set("model", state.model);
    params.set("need", state.need || "documents");
    params.set("context", String(state.context));
    if (state.file) params.set("file", state.file);
    return params;
  }

  function updateRuntimeChip(data) {
    const chip = $("runtimeChip");
    const text = $("runtimeChipText");
    if (!chip || !text) return;
    const configured = Boolean(data && data.configured);
    chip.className = "chip " + (configured ? "src-runtime" : "src-noruntime");
    if (configured) {
      text.textContent = "Runtime · " + (data.host_label || "loopback") + " · " + (data.runtime_model || "model");
    } else {
      text.textContent = "No runtime configured";
    }
  }

  function renderRuntimeNote(node, data, allowed) {
    if (!node) return;
    const parts = [];
    if (!data.configured) {
      parts.push(data.runtime_notice || "No runtime configured — create console/data/runtime.json with a loopback base_url and a model id.");
      if (data.mode === "fixture" && data.error) parts.push(data.error);
    } else if (!allowed && (data.refusal || data.error)) {
      parts.push(data.refusal || data.error);
    }
    if (!parts.length) {
      node.hidden = true;
      clear(node);
      return;
    }
    node.hidden = false;
    clear(node);
    node.appendChild(el("b", null, data.configured ? "Not available —" : "Runtime —"));
    node.appendChild(document.createTextNode(" " + parts.join(" ")));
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

  // v0.5 — keyed authentication block (HMAC-SHA256), not a public signature.
  function renderAuthPanel(parent, data, key) {
    const auth = data && data.authentication;
    if (!auth) return null;
    const box = el("div", "auth-block");
    const head = el("div", "auth-head");
    const authenticated = auth.status === "authenticated";
    head.appendChild(el("b", null, "Record authentication"));
    head.appendChild(pill(authenticated ? "AUTHENTICATED" : "UNAUTHENTICATED", authenticated ? "ok" : "warn"));
    box.appendChild(head);
    box.appendChild(el("div", "auth-label",
      auth.label || "Keyed authentication (HMAC-SHA256), not a public signature"));
    if (authenticated) {
      const kv = el("div", "kv tight");
      kvRows(kv, [
        ["Scheme", [auth.scheme || "HMAC-SHA256"]],
        ["Tag", [el("span", "mono auth-tag", auth.tag || "—")]],
        ["Key source", [
          auth.key_source === "environment"
            ? "environment variable TICO_CONSOLE_RECORD_KEY"
            : "console/data/record-key.txt (git-ignored)",
        ]],
      ]);
      box.appendChild(kv);
    } else {
      box.appendChild(el("div", "small dim",
        auth.reason || "No authentication tag — this record was never authenticated."));
    }
    box.appendChild(el("div", "small dim",
      auth.note || "Keyed authentication (HMAC-SHA256), not a public signature. Anyone holding the record key can produce a valid tag."));

    const actions = el("div", "auth-actions");
    const verifyBtn = el("button", "btn sm", "Verify tag");
    verifyBtn.type = "button";
    const saveBtn = el("button", "btn sm ghost", "Save JSON");
    saveBtn.type = "button";
    const result = el("div", "small auth-result");
    verifyBtn.addEventListener("click", async () => {
      verifyBtn.disabled = true;
      result.className = "small auth-result";
      result.textContent = "Recomputing the HMAC-SHA256 tag over the canonical record…";
      try {
        const payload = await apiPost("/api/verify-record", { record: data });
        if (payload.status === "match") {
          result.className = "small auth-result ok-text";
          result.textContent = "✓ Tag match — the record content matches its HMAC-SHA256 tag (" +
            (payload.key_source === "environment" ? "environment" : "file") + " key).";
        } else if (payload.status === "mismatch") {
          result.className = "small auth-result bad-text";
          result.textContent = "✕ Tag mismatch — " +
            (payload.reason || "the record was edited after it was authenticated, or it was authenticated with a different key.");
        } else {
          result.className = "small auth-result warn-text";
          result.textContent = "UNAUTHENTICATED — " + (payload.reason || "no valid tag to verify.");
        }
      } catch (error) {
        result.className = "small auth-result bad-text";
        result.textContent = "Could not verify — " + error.message;
      } finally {
        verifyBtn.disabled = false;
      }
    });
    saveBtn.addEventListener("click", () => {
      try {
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "tico-" + (key || "record") + "-" + (data.record_id || data.id || "record") + ".json";
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        result.className = "small auth-result";
        result.textContent = "Saved a JSON copy — edit it by hand, then press Verify tag to test tamper detection.";
      } catch (_err) {
        result.textContent = "Could not save the JSON copy in this browser.";
      }
    });
    actions.appendChild(verifyBtn);
    actions.appendChild(saveBtn);
    box.appendChild(actions);
    box.appendChild(result);
    parent.appendChild(box);
    return box;
  }

  // ------------------------------------------------------------------ //
  // data-source labels (every screen states its source)
  // ------------------------------------------------------------------ //

  function setBanner(route, payload, localText) {
    const banner = $(BANNERS[route]);
    if (!banner) return;
    const kind = (payload && payload.data_source) || "static";
    const label = (payload && payload.data_source_label) || "";
    screenSource[route] = { kind, label };
    banner.className = "source-banner " + kind;
    clear(banner);
    let head = "STATIC OPTIONS";
    let body = "console product copy — not client data.";
    if (kind === "probe") {
      if (containerScope(payload)) {
        head = "LIVE PROBE · CONTAINER";
        body = "read-only facts read from this container just now — container scope, not the host machine. No fixture data on this screen.";
      } else {
        head = "LIVE PROBE";
        body = "read-only facts read from this machine just now. No fixture data on this screen.";
      }
    } else if (kind === "fixture") {
      head = "SYNTHETIC FIXTURE";
      body = (payload && payload.notice) || "placeholder content — not real data.";
    } else if (kind === "local") {
      head = "REAL LOCAL DATA";
      body = localText || (payload && payload.notice) || "computed from the files in console/data on this machine.";
    }
    banner.appendChild(el("b", null, head));
    banner.appendChild(document.createTextNode(" — " + body));
    if (currentRoute === route) updateSourceChip();
  }

  function updateSourceChip() {
    const info = screenSource[currentRoute] || { kind: "static", label: "reading data source…" };
    const chip = $("sourceChip");
    if (chip) chip.className = "chip src-" + info.kind;
    if ($("sourceChipText")) $("sourceChipText").textContent = info.label || "data source";
  }

  // ------------------------------------------------------------------ //
  // topbar / sidebar chrome
  // ------------------------------------------------------------------ //

  function updateMachineChips(machine) {
    const gpu = bestGpu((machine || {}).gpus || []);
    const inContainer = Boolean(machine && machine.scope && machine.scope.kind === "container");
    const chip = $("gpuChip");
    const dot = chip.querySelector(".dot");
    if (gpu) {
      $("gpuChipText").textContent = shortGpuName(gpu.name) + " · " + fmtGb(gpu.vram_gb) +
        (inContainer ? " · container" : "");
      dot.className = "dot";
    } else {
      $("gpuChipText").textContent = inContainer ? "No GPU in container" : "No GPU detected";
      dot.className = "dot warn";
    }
  }

  function updateChrome(route) {
    $("topTitle").textContent = TITLES[route] || TITLES.check;
    updateSourceChip();

    const host = machinePayload && machinePayload.machine ? machinePayload.machine.hostname : "";
    const inContainer = containerScope(machinePayload);
    if (inContainer) {
      $("hostChip").textContent = (host || "container") + " · container";
    } else if (appMode === "local") {
      $("hostChip").textContent = (host || "this machine") + " · local data";
    } else if (route === "check") {
      $("hostChip").textContent = (host || "this machine") + " · this machine";
    } else {
      $("hostChip").textContent = SAMPLE_HOST;
    }

    const versionLabel = appVersion ? "v" + appVersion : "version unknown";
    if (appMode === "local") {
      $("sideMode").textContent = versionLabel + " · self-contained · local data (console/data)";
    } else if (appMode === "fixture") {
      $("sideMode").textContent = versionLabel + " · self-contained · synthetic fixture (placeholder)";
    } else {
      $("sideMode").textContent = versionLabel + " · reading…";
    }

    const done = {
      check: machinePayload !== null,
      need: Boolean(state.need),
      models: Boolean(state.model),
      "check-record": Boolean(state.model),
      install: Boolean(state.installed),
      deployment: Boolean(state.installed),
      home: Boolean(state.installed),
      chat: Boolean(state.installed),
      documents: Boolean(state.installed),
      benchmark: Boolean(state.installed),
      acceptance: Boolean(state.installed),
      settings: false,
      ledger: false,
      boundary: false,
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
  // 01 — Machine check (live probe)
  // ------------------------------------------------------------------ //

  function renderMachine(machine, assessment) {
    const os = machine.os || {};
    const cpu = machine.cpu || {};
    const gpus = machine.gpus || [];
    const gpu = bestGpu(gpus);
    const disks = machine.disks || [];
    const scope = recordScope({ machine: machine, assessment: assessment });
    const inContainer = Boolean(scope && scope.kind === "container");
    const scopeBanner = $("scopeBanner");
    if (scopeBanner) {
      if (inContainer) {
        scopeBanner.hidden = false;
        clear(scopeBanner);
        scopeBanner.appendChild(el("b", null, "CONTAINER SCOPE —"));
        scopeBanner.appendChild(document.createTextNode(" " + scopeWarningText(scope)));
      } else {
        scopeBanner.hidden = true;
        clear(scopeBanner);
      }
    }

    const facts = $("facts");
    clear(facts);

    const machineIdNodes = [machine.hostname || "unknown"];
    if (inContainer) machineIdNodes.push(pill("container view", "warn"));
    addRow(facts, "Machine ID", machineIdNodes);

    addRow(facts, "Operating system", [
      (os.name || "Unknown") + " · " + (os.arch || "unknown") + " ",
      machine.supported ? pill("OK", "ok") : pill("not supported", "bad"),
    ]);

    if (gpu) {
      const name = gpus.length > 1 ? gpus.length + " GPUs — best: " + gpu.name : gpu.name;
      const vram = gpu.vram_mb
        ? Number(gpu.vram_mb).toLocaleString("en-US") + " MB VRAM"
        : "VRAM unknown";
      const gpuNodes = [name + " · " + vram + " ", pill("OK", "ok")];
      if (inContainer) gpuNodes.push(pill("container view", "warn"));
      addRow(facts, "GPU", gpuNodes);
      if (gpu.driver) {
        const driverNodes = [gpu.driver + " ", pill("GPU driver present", "ok")];
        if (inContainer) driverNodes.push(pill("container view", "warn"));
        addRow(facts, "Driver", driverNodes);
      } else {
        addRow(facts, "Driver", ["not reported"]);
      }
    } else {
      const gpuNodes = [
        inContainer ? "No GPU detected in container " : "No GPU detected ",
        pill("CPU only", "warn"),
      ];
      if (inContainer) gpuNodes.push(pill("container view", "warn"));
      addRow(facts, "GPU", gpuNodes);
    }

    const cpuNodes = [(cpu.model || "unknown") + " · " + (cpu.logical_cores || 0) + " logical cores"];
    if (inContainer) cpuNodes.push(pill("container view", "warn"));
    addRow(facts, "CPU", cpuNodes);

    const memoryNodes = [machine.memory_gb ? machine.memory_gb + " GB RAM" : "unknown"];
    if (inContainer) memoryNodes.push(pill("container view", "warn"));
    addRow(facts, "Memory", memoryNodes);

    if (disks.length) {
      const sorted = disks.slice().sort((a, b) => (b.free_gb || 0) - (a.free_gb || 0));
      const target = sorted[0];
      const storageNodes = [
        target.mount + " — " + fmtGb(target.free_gb) + " free of " + fmtGb(target.total_gb) + " ",
        pill("model target", "ok"),
      ];
      if (inContainer) storageNodes.push(pill("container view", "warn"));
      addRow(facts, "Storage", storageNodes);
      if (sorted.length > 1) {
        addRow(facts, "Other volumes", [
          sorted.slice(1).map((d) => d.mount + " " + fmtGb(d.free_gb) + " free").join(" · "),
        ]);
      }
    } else {
      addRow(facts, "Storage", [inContainer ? "no mounted disk reported (container view)" : "no mounted disk reported"]);
    }

    const runtimeNodes = [runtimeDetectionText(machine)];
    if (inContainer) runtimeNodes.push(pill("container view", "warn"));
    addRow(facts, "Runtimes", runtimeNodes);

    const updates = machine.os_updates || null;
    if (updates) {
      const updateNodes = [
        osUpdatesSummaryText(updates) + " ",
        pill(updates.state_label || String(updates.state || "").toUpperCase(), OS_UPDATE_PILL[updates.state] || "acc"),
      ];
      addRow(facts, "OS security updates", updateNodes);
    } else {
      addRow(facts, "OS security updates", ["not checked"]);
    }
    renderOsUpdates(updates);

    addRow(
      facts,
      "Probe access",
      machine.elevated
        ? ["ran elevated — nothing was changed "]
        : ["ran as a normal user — no admin, no elevation ", pill("OK", "ok")]
    );

    const when = machine.captured_at ? new Date(machine.captured_at) : null;
    $("probeNote").textContent = when
      ? "Probe ran at " + when.toLocaleTimeString() + " · read-only, nothing written to disk" +
        (inContainer ? " · container scope — not the host machine" : "")
      : "Read-only probe · nothing written to disk" +
        (inContainer ? " · container scope — not the host machine" : "");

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
      if (data.mode) appMode = data.mode;
      renderMachine(data.machine || {}, data.assessment || {});
      updateMachineChips(data.machine || {});
      setBanner("check", data);
      $("footNote").textContent = "Read-only · nothing installed or changed";
      $("continueNeed").disabled = false;
      updateChrome(currentRoute);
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
  // 02 — What you need
  // ------------------------------------------------------------------ //

  const NEED_ICONS = {
    chat: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 5h16v11H9l-5 4z"/></svg>',
    documents: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M6 3h9l4 4v14H6z"/><path d="M9 12h7M9 16h7M9 8h3"/></svg>',
    fine_tune: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg>',
  };

  function updateNeedFoot() {
    const selected = ((needsData && needsData.needs) || []).find((n) => n.id === state.need);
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
          ? " — one folder or a CSV export"
          : " — one chat window, no documents wired in"
      ));
      $("needContinue").disabled = false;
      $("needContinue").textContent = "Continue — choose a model";
    }
  }

  async function ensureNeeds() {
    if (!needsData) {
      needsData = await api("/api/needs");
      if (needsData.mode) appMode = needsData.mode;
    }
    return needsData;
  }

  async function showNeed() {
    await ensureNeeds();
    setBanner(
      "need",
      needsData,
      "options are static product copy; no plan is configured and no fixture data is shown on this screen."
    );
    const cards = $("needCards");
    clear(cards);
    for (const need of needsData.needs) {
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
        top.appendChild(pill("SELECTED", "ok"));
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
  // 03 — Choose a model
  // ------------------------------------------------------------------ //

  function updateContextLabel() {
    $("contextLabel").textContent = Number(state.context).toLocaleString("en-US") + " tokens";
  }

  function renderModels() {
    const data = catalogData;
    if (!data) return;
    const rows = $("modelRows");
    clear(rows);

    if (data.config_error) {
      rows.appendChild(el("div", "empty-state", "Catalogue error: " + data.config_error));
    } else if (!data.models.length) {
      rows.appendChild(el(
        "div",
        "empty-state",
        data.need === "fine_tune"
          ? "Fine-tuning is a hand-off to FineTuneKit Studio — not part of this build."
          : "No models in the catalogue for this need."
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
      const verifiedText = model.verified || "—";
      row.appendChild(el(
        "span",
        model.sample ? "ok-txt" : "muted small",
        (model.sample ? "✓ " : "") + verifiedText
      ));

      const btn = el("button", "btn sm" + (isSelected ? "" : " ghost"), isSelected ? "Selected" : "Choose");
      btn.type = "button";
      if (!selectable || data.need === "fine_tune") {
        btn.disabled = true;
        btn.textContent = isSelected ? "Selected" : "—";
      }
      btn.addEventListener("click", () => {
        state.model = model.id;
        state.installed = false;
        state.file = null;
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
      state.file = null;
      saveState();
    }

    $("fitNote").textContent =
      data.fit_basis + " Headroom " + data.headroom_gb + " GB." +
      (data.mode === "fixture"
        ? " Unverified uploads never appear here (sample)."
        : " Unverified files never appear here.");

    $("modelFoot").textContent =
      data.counts.total + (data.mode === "fixture" ? " sample models" : " local models") +
      " for this need · " + data.counts.runnable +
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
    if (data.mode) appMode = data.mode;
    setBanner(
      "models",
      data,
      "catalogue and pins read from console/data; fit is computed from this machine's live probe."
    );
    renderModels();
    renderRemoteCatalogs(data);
    updateChrome(currentRoute);
  }

  // ------------------------------------------------------------------ //
  // remote catalogs + Settings (model providers)
  // ------------------------------------------------------------------ //

  const PROVIDER_STATUS_LABELS = {
    ok: "LIVE CATALOG",
    disabled: "DISABLED",
    local_runtime: "LOCAL RUNTIME",
    never_fetched: "NOT FETCHED",
    unreachable: "UNREACHABLE",
    timeout: "TIMEOUT",
    rate_limited: "RATE LIMITED",
    auth_error: "AUTH FAILED",
    malformed: "MALFORMED RESPONSE",
    http_error: "HTTP ERROR",
    redirect: "REDIRECT REFUSED",
    token_missing: "TOKEN NOT CONFIGURED",
    config_error: "CONFIG ERROR",
  };

  function providerStatusPill(status) {
    const label = PROVIDER_STATUS_LABELS[status] || String(status || "UNKNOWN").toUpperCase();
    if (status === "ok") return pill(label, "ok");
    if (status === "disabled" || status === "local_runtime") return pill(label, "");
    if (status === "never_fetched") return pill(label, "acc");
    return pill(label, "warn");
  }

  function providerAuthLine(provider) {
    const auth = (provider && provider.auth) || {};
    if (!auth.type || auth.type === "none") {
      return "No authentication configured (auth.type: none).";
    }
    let source = "no token source";
    if (auth.source && auth.source.indexOf("env:") === 0) {
      source = "environment variable " + (auth.token_env || auth.source.slice(4));
    } else if (auth.source === "file") {
      source = "file " + (auth.token_file || "(path not set)");
    }
    return "Bearer token — " + source + " — " + (auth.token_configured ? "configured" : "not configured");
  }

  function providerStatusText(provider) {
    const parts = [];
    if (provider.status_message) parts.push(provider.status_message);
    if (provider.status === "ok" && provider.fetched_at) {
      parts.push("Last fetched " + provider.fetched_at + (provider.age_text ? " (" + provider.age_text + ")" : ""));
    } else if (provider.status !== "ok" && provider.status !== "never_fetched") {
      if (provider.fetched_at) {
        parts.push("Last good list fetched " + provider.fetched_at + (provider.age_text ? " (" + provider.age_text + ")" : ""));
      } else if (provider.enabled) {
        parts.push("No cached list yet.");
      }
      if (provider.last_attempt_at) parts.push("Last attempt " + provider.last_attempt_at);
    }
    return parts.join(" ");
  }

  function renderRemoteCatalogs(data) {
    const rows = $("remoteRows");
    const providersBox = $("remoteProviders");
    const note = $("remoteNote");
    if (!rows || !providersBox) return;
    clear(rows);
    clear(providersBox);
    const remote = (data && data.remote_catalogs) || null;
    const providers = (remote && remote.providers) || [];
    const models = (remote && remote.models) || [];
    const remoteEnabled = providers.some((p) => p.enabled);
    const refreshBtn = $("refreshProviders");
    if (refreshBtn) refreshBtn.disabled = !remoteEnabled || providersBusy;

    if (remote && remote.config_error) {
      providersBox.appendChild(el("div", "empty-state", "Provider configuration error: " + remote.config_error));
    }
    if (remote && remote.cache_error) {
      providersBox.appendChild(el("div", "empty-state", remote.cache_error));
    }
    if (!providers.length) {
      rows.appendChild(el("div", "empty-state",
        "No remote catalog providers are configured. Local models above are unchanged; configure providers in Settings (console/data/providers.json)."));
      if (note) {
        note.textContent = "Remote catalog entries are informational: selecting one downloads nothing and the console keeps using the model named in console/data/runtime.json.";
      }
      return;
    }

    for (const provider of providers) {
      const row = el("div", "provider-row");
      const head = el("div", "provider-head");
      head.appendChild(el("b", null, provider.label));
      head.appendChild(providerStatusPill(provider.status));
      head.appendChild(el("span", "small dim", provider.enabled ? "enabled" : "disabled"));
      row.appendChild(head);
      const detail = providerStatusText(provider);
      if (detail) row.appendChild(el("div", "small dim", detail));
      row.appendChild(el("div", "small dim", providerAuthLine(provider)));
      providersBox.appendChild(row);
    }

    if (!models.length) {
      rows.appendChild(el("div", "empty-state",
        remoteEnabled
          ? "No remote catalog entries cached yet — press Refresh catalogs."
          : "No enabled remote catalog provider — no request is made."));
    }
    for (const model of models) {
      const row = el("div", "li remote");
      const mname = el("span", "mname");
      mname.appendChild(el("b", null, model.name || model.id));
      if (model.provider) mname.appendChild(el("span", "tag", model.provider));
      row.appendChild(mname);
      row.appendChild(el("span", "muted small", model.pipeline_tag || "—"));
      row.appendChild(el("span", "fit", "Remote catalog — not fitted to this machine"));
      row.appendChild(el("span", "muted small", "Not checked"));
      row.appendChild(el("span", "muted small", "Not downloaded"));
      const installBtn = el("button", "btn sm ghost", "Not installed");
      installBtn.type = "button";
      installBtn.disabled = true;
      row.appendChild(installBtn);
      rows.appendChild(row);
    }
    if (note) {
      note.textContent = (remote && remote.notice) ||
        "Remote catalog entries are informational: selecting one downloads nothing and the console keeps using the model named in console/data/runtime.json.";
    }
  }

  async function refreshProviders(providerLabel) {
    if (providersBusy) return;
    providersBusy = true;
    for (const id of ["refreshProviders", "refreshAllProviders"]) {
      const btn = $(id);
      if (btn) btn.disabled = true;
    }
    if ($("providersStatus") && currentRoute === "settings") {
      $("providersStatus").textContent = "Refreshing " + (providerLabel || "enabled catalogs") + "…";
    }
    if ($("remoteNote") && currentRoute === "models") {
      $("remoteNote").textContent = "Refreshing remote catalogs — reading the provider's read-only catalog…";
    }
    try {
      const body = providerLabel ? { provider: providerLabel } : {};
      const result = await apiPost("/api/providers/refresh", body);
      providersData = result;
      if (catalogData && result.remote_catalogs) {
        catalogData.remote_catalogs = result.remote_catalogs;
      }
      if (currentRoute === "models" && catalogData) renderRemoteCatalogs(catalogData);
      if (currentRoute === "settings") renderSettings(result);
      if ($("providersStatus") && currentRoute === "settings") {
        const refreshed = result.refreshed || [];
        if (!refreshed.length) {
          $("providersStatus").textContent = result.message || "No enabled remote catalog providers — no request was made.";
        } else {
          const okCount = refreshed.filter((item) => item.status === "ok").length;
          $("providersStatus").textContent = "Refreshed " + refreshed.length + " provider" +
            (refreshed.length === 1 ? "" : "s") + " — " + okCount + " ok, " +
            (refreshed.length - okCount) + " with an error.";
        }
      }
    } catch (error) {
      const payload = error.payload || {};
      const message = payload.error || error.message || "refresh failed";
      if ($("remoteNote") && currentRoute === "models") {
        $("remoteNote").textContent = "Refresh failed — " + message;
      }
      if ($("providersStatus") && currentRoute === "settings") {
        $("providersStatus").textContent = "Refresh failed — " + message;
      }
    } finally {
      providersBusy = false;
      const refreshBtn = $("refreshProviders");
      if (refreshBtn) {
        refreshBtn.disabled = !(catalogData && catalogData.remote_catalogs &&
          (catalogData.remote_catalogs.providers || []).some((p) => p.enabled));
      }
      const allBtn = $("refreshAllProviders");
      if (allBtn) {
        allBtn.disabled = !(providersData && (providersData.providers || []).some(
          (p) => p.enabled && p.kind === "remote_catalog"
        ));
      }
      const providerList = $("providersList");
      if (providerList && currentRoute === "settings") {
        for (const btn of providerList.querySelectorAll("button")) btn.disabled = false;
      }
    }
  }

  async function showModels() {
    await ensureNeeds();
    const spec = needsData.context;
    const slider = $("contextSlider");
    slider.min = spec.min;
    slider.max = spec.max;
    slider.step = spec.step;
    slider.value = state.context;
    $("headroomPill").textContent = spec.headroom_gb + " GB";
    updateContextLabel();
    await fetchCatalog();
    const remote = catalogData && catalogData.remote_catalogs;
    if (remote && (remote.providers || []).some((p) => p.enabled)) {
      // Fetch on demand in the background: the cached list is already shown.
      refreshProviders().catch((error) => {
        if ($("remoteNote")) $("remoteNote").textContent = "Refresh failed — " + error.message;
      });
    }
  }

  function renderSettings(data) {
    const list = $("providersList");
    const note = $("providersNote");
    const statusLine = $("providersStatus");
    if (!list) return;
    clear(list);
    const providers = (data && data.providers) || [];
    const errors = (data && data.config_errors) || [];
    if (data && data.config_error) {
      list.appendChild(el("div", "empty-state", "Provider configuration error: " + data.config_error));
    }
    if (data && data.cache_error) {
      list.appendChild(el("div", "empty-state", data.cache_error));
    }
    for (const problem of errors) {
      list.appendChild(el("div", "empty-state", "Skipped provider entry — " + problem));
    }
    if (!providers.length) {
      list.appendChild(el("div", "empty-state",
        "No providers are configured. Copy console/providers.example.json to the git-ignored console/data/providers.json, set your own label and base URL, and enable a provider there — every provider ships disabled."));
    }
    for (const provider of providers) {
      const row = el("div", "provider-row");
      const head = el("div", "provider-head");
      head.appendChild(el("b", null, provider.label));
      head.appendChild(providerStatusPill(provider.status));
      head.appendChild(el("span", "tag", provider.kind === "remote_catalog" ? "REMOTE CATALOG" : "LOCAL RUNTIME"));
      head.appendChild(el("span", "small dim", provider.enabled ? "enabled" : "disabled"));
      if (provider.enabled && provider.kind === "remote_catalog") {
        const btn = el("button", "btn sm ghost", "Refresh");
        btn.type = "button";
        btn.disabled = providersBusy;
        btn.addEventListener("click", () => {
          refreshProviders(provider.label).catch(() => {});
        });
        head.appendChild(btn);
      }
      row.appendChild(head);
      const kv = el("div", "kv tight");
      kvRows(kv, [
        ["Base URL", [provider.base_url || "—"]],
        ["Models path", [
          provider.kind === "remote_catalog"
            ? (provider.models_path || "/v1/models")
            : "local runtime — not fetched over the network",
        ]],
        ["Authentication", [providerAuthLine(provider)]],
        ["Status", [provider.status_message || "—"]],
        ["Cached models", [
          provider.kind === "remote_catalog" && provider.enabled
            ? (provider.model_count
              ? provider.model_count + " cached" + (provider.fetched_at ? " · fetched " + provider.fetched_at : "")
              : "none cached yet")
            : "—",
        ]],
      ]);
      row.appendChild(kv);
      list.appendChild(row);
    }
    if (note) note.textContent = (data && data.notice) || "";
    const anyEnabled = providers.some((p) => p.enabled && p.kind === "remote_catalog");
    const allBtn = $("refreshAllProviders");
    if (allBtn) allBtn.disabled = !anyEnabled || providersBusy;
    if (statusLine) {
      const enabledCount = providers.filter((p) => p.enabled).length;
      statusLine.textContent = providers.length
        ? providers.length + " provider" + (providers.length === 1 ? "" : "s") + " configured · " +
          enabledCount + " enabled · " +
          (anyEnabled ? "remote catalogs refresh on demand" : "no outbound request is made")
        : "No providers configured — no outbound request is made.";
    }
  }

  async function showSettings() {
    const data = await api("/api/providers");
    providersData = data;
    if (data.mode) appMode = data.mode;
    setBanner(
      "settings",
      data,
      "provider configuration read from the git-ignored console/data/providers.json; token values are never shown and never leave this machine except as a bearer header to the provider host."
    );
    renderSettings(data);
    updateChrome("settings");
  }

  // ------------------------------------------------------------------ //
  // 04 — Check record
  // ------------------------------------------------------------------ //

  function renderCheckRecord(data) {
    const main = $("recordMain");
    const side = $("recordSide");
    clear(main);
    clear(side);

    const verified = data.verified === undefined
      ? (data.status ? data.status === "verified" : true)
      : Boolean(data.verified);

    const head = el("div", "rec-head");
    const left = el("div");
    left.appendChild(el("h4", null, data.title));
    const tags = el("div");
    for (const tag of data.tags || []) tags.appendChild(el("span", "tag", tag));
    left.appendChild(tags);
    head.appendChild(left);
    head.appendChild(pill(
      data.status_label || (verified ? "✓ VERIFIED" : "✕ NOT VERIFIED"),
      verified ? "ok" : "bad"
    ));
    main.appendChild(head);
    appendScopeWarning(main, data);

    const kv = el("div", "kv tight");
    const sourceNode = el("span", "mono", data.source);
    const rows = [
      ["Source", [sourceNode]],
      ["SHA-256", [el("span", "mono", data.sha256 || "— (not computed)")]],
    ];
    if (!data.sample) {
      rows.push(["Expected pin", [el("span", "mono", data.expected_sha256 || "none in pins.json")]]);
    }
    const checkedLine = data.checked_at_label
      ? data.checked_at_label + " · " + data.recheck
      : data.checked_at + " · re-checked " + data.recheck;
    rows.push(
      ["Format", [data.format]],
      ["Run mode", [data.run_mode]],
      ["Runtime detection", [runtimeDetectionText(data)]],
      ["OS security updates", [osUpdatesSummaryText(data.os_updates)]],
      ["Licence", [data.licence]],
      ["Checked", [checkedLine]]
    );
    kvRows(kv, rows);
    main.appendChild(kv);

    const note = el("div", "note-box");
    note.appendChild(el("b", null, "A check record is evidence, not a guarantee."));
    note.appendChild(document.createTextNode(" " + (data.note || "")));
    main.appendChild(note);

    const pins = el("div", "kv tight");
    pins.style.marginTop = "14px";
    if (data.sample) {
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
    } else {
      const pinValue = document.createDocumentFragment();
      pinValue.appendChild(document.createTextNode("SHA-256 "));
      pinValue.appendChild(el("span", "mono", data.expected_sha256 || "—"));
      pinValue.appendChild(document.createTextNode(" in pins.json — the file is refused if the hash, size or format differs"));
      const pinCell = el("span");
      pinCell.appendChild(pinValue);
      kvRows(pins, [
        ["Install pins", [pinCell]],
        ["Re-check", [data.recheck]],
        ["Attached to", [data.attached_to]],
      ]);
    }
    main.appendChild(pins);
    renderAuthPanel(main, data, "check-record");

    side.appendChild(el("h3", null, "What was checked"));
    const checklist = el("ul", "checklist");
    for (const check of data.checks || []) {
      const li = el("li");
      const tick = el("span", "tick" + (check.passed ? "" : " bad"), check.passed ? "✓" : "✕");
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
    } else if (data.sample) {
      const none = el("div", "note-box");
      none.textContent = "No refused uploads recorded in this sample record.";
      side.appendChild(none);
    }

    const fit = data.fit || {};
    const canInstall = data.install_allowed === undefined
      ? fit.verdict !== "wont_fit"
      : Boolean(data.install_allowed);
    $("recordInstall").disabled = !canInstall;
    $("recordInstall").title = canInstall ? "" : (data.refusal_reason || "This model cannot be installed on this machine");
    $("recordFoot").textContent =
      "Record ID " + data.id +
      (data.sample
        ? " · sample record, placeholder content"
        : " · local data · " + (data.status_label || data.status)) +
      (canInstall
        ? ""
        : " · " + (data.refusal_reason || ("does not fit this machine at " + Number(fit.context_tokens).toLocaleString("en-US") + " tokens")));
  }

  async function showCheckRecord() {
    const main = $("recordMain");
    const side = $("recordSide");
    clear(main);
    clear(side);
    if (!state.model) {
      main.appendChild(el("div", "empty-state", "No model selected. Go to Choose a model (step 3) and pick one."));
      $("recordFoot").textContent = "No model selected.";
      $("recordInstall").disabled = true;
      return;
    }
    let url = "/api/check-record?model=" + encodeURIComponent(state.model) +
      "&context=" + encodeURIComponent(state.context);
    if (state.file) url += "&file=" + encodeURIComponent(state.file);
    const data = await api(url);
    recordData = data;
    if (data.mode) appMode = data.mode;
    setBanner(
      "check-record",
      data,
      "check record computed from the actual file on disk against the pinned SHA-256 in console/data/pins.json."
    );
    renderCheckRecord(data);
  }

  // ------------------------------------------------------------------ //
  // 05 — Install & wire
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

  function setInstallNote(headline, body, bad) {
    const note = $("installNote");
    clear(note);
    note.className = "note-box" + (bad ? " bad-note" : "");
    note.appendChild(el("b", null, headline));
    if (body) note.appendChild(document.createTextNode(" " + body));
  }

  function renderInstall(data) {
    // Fixture-mode sample simulation (animated, placeholder content).
    $("installVerify").hidden = true;
    $("installBarWrap").hidden = false;
    $("pauseInstall").hidden = false;
    $("acceptanceNote").hidden = false;
    $("acceptanceNote").textContent = data.acceptance_note;
    setInstallNote("Sample simulation only.", "No file is downloaded, hashed or installed in fixture mode.", false);

    const log = $("installLog");
    clear(log);
    const stepEls = [];
    const times = ["12:41", "12:43", "12:43", "12:44", "12:44", "12:46", "12:47", "12:48"];
    data.steps.forEach((step, index) => {
      const row = el("div", "lrow dimrow");
      const st = el("span", "st", "…");
      const tm = el("span", "tm", "—");
      const label = el("span");
      label.innerHTML = step.label; // fixture text from our own server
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

  function renderLocalInstall(data) {
    $("installVerify").hidden = false;
    $("installBarWrap").hidden = true;
    $("pauseInstall").hidden = true;
    $("acceptanceNote").hidden = true;

    const input = $("fileInput");
    if (document.activeElement !== input) input.value = state.file || "";
    input.placeholder = data.expected_file || "models/…";
    $("verifyHint").textContent =
      "Expected file: " + (data.expected_file || "—") +
      " · pins: console/data/pins.json · nothing is downloaded";

    const log = $("installLog");
    clear(log);
    for (const step of data.steps || []) {
      const row = el("div", "lrow" + (step.passed === null ? " dimrow" : ""));
      const st = el(
        "span",
        "st" + (step.passed === true ? " ok" : step.passed === false ? " bad" : ""),
        step.passed === true ? "✓" : step.passed === false ? "✕" : "…"
      );
      row.appendChild(st);
      row.appendChild(el("span", "tm", step.passed === null ? "—" : "✓"));
      row.appendChild(el("span", null, step.label));
      row.appendChild(el("span", "muted small", step.meta || ""));
      log.appendChild(row);
    }

    const qs = $("testQuestions");
    clear(qs);
    $("questionsTitle").textContent = "First test questions";
    qs.appendChild(el(
      "div",
      "note-box",
      data.awaiting_file
        ? "Point at a model file above, then choose Verify file. Nothing is downloaded or installed."
        : (data.acceptance_note || "No acceptance test is run from this screen — use the Local runtime screens.")
    ));

    if (data.awaiting_file) {
      setInstallNote("No file selected.", data.install_note, false);
      $("installFoot").textContent = "No file selected — nothing is downloaded";
    } else if (data.install_allowed) {
      setInstallNote("Verified.", "The file on disk matches its expected-hash pin. Nothing was downloaded or installed.", false);
      $("installFoot").textContent = "File verified · nothing was downloaded";
    } else {
      setInstallNote("REFUSED.", data.refusal_reason || "The file was not verified.", true);
      $("installFoot").textContent = "REFUSED — " + (data.refusal_reason || "not verified");
    }
    $("finishInstall").disabled = !data.install_allowed;
  }

  async function showInstall() {
    cancelInstall();
    const log = $("installLog");
    const qs = $("testQuestions");
    clear(log);
    clear(qs);
    $("acceptanceNote").hidden = false;
    if (!state.model) {
      $("installVerify").hidden = true;
      log.appendChild(el("div", "empty-state", "No model selected. Go to Choose a model (step 3) and pick one."));
      $("finishInstall").disabled = true;
      $("installFoot").textContent = "No model selected — nothing to verify";
      return;
    }
    let url = "/api/install?model=" + encodeURIComponent(state.model) +
      "&need=" + encodeURIComponent(state.need) +
      "&context=" + encodeURIComponent(state.context);
    if (state.file) url += "&file=" + encodeURIComponent(state.file);
    const data = await api(url);
    installData = data;
    if (data.mode) appMode = data.mode;
    if (currentRoute !== "install") return;
    setBanner(
      "install",
      data,
      "verifies a file you point at against console/data/pins.json; nothing is downloaded."
    );
    if (data.mode === "fixture") renderInstall(data);
    else renderLocalInstall(data);
  }

  // ------------------------------------------------------------------ //
  // 06 — Deployment record
  // ------------------------------------------------------------------ //

  function renderPackageCard(card, pkg, sample) {
    clear(card);
    const info = pkg || {};
    card.appendChild(el("h3", null, sample ? "Package (sample)" : "Package (local)"));
    card.appendChild(el("p", "note",
      "One self-contained Enterprise package. Nothing expires and every 1.x update is included. Offline machine-bound licence: the console verifies a signed licence file on this machine and serves only the licence page until one is valid. No Tico server is needed for any feature and nothing is sent anywhere."));
    const kv = el("div", "kv tight");
    kvRows(kv, [
      ["Package", [info.label || "Enterprise package — self-contained"]],
      ["Updates", [info.updates || "1.x updates included"]],
      ["Expires", [info.expires_label || "Nothing expires"]],
      ["Runs on", ["This machine only — no server dependency"]],
    ]);
    card.appendChild(kv);
    const p = pill(sample ? "SELF-CONTAINED PACKAGE — SAMPLE" : "SELF-CONTAINED PACKAGE", sample ? "sample" : "ok");
    p.style.marginTop = "10px";
    card.appendChild(p);
  }

  function renderDeploymentBlocked(data) {
    const doc = $("deploymentDoc");
    const packageCard = $("deploymentPackage");
    clear(doc);
    clear(packageCard);

    const docTop = el("div", "doc-top");
    docTop.appendChild(el("span", "pname", "TICO"));
    docTop.appendChild(pill("NOT VERIFIED", "bad"));
    doc.appendChild(docTop);
    doc.appendChild(el("h4", null, "Deployment record — not created"));
    appendScopeWarning(doc, data);

    const blocked = el("div", "blocked");
    blocked.style.marginTop = "8px";
    blocked.appendChild(el("b", null, "REFUSED — no verified file"));
    blocked.appendChild(el("span", null, data.blocked_reason || "The model file is not verified."));
    doc.appendChild(blocked);

    const note = el("div", "note-box");
    note.textContent =
      "A deployment record is only built from a verified file. Return to Install & wire (step 5), " +
      "point at the model file and verify it against its expected-hash pin.";
    doc.appendChild(note);

    const rkv = el("div", "kv tight");
    rkv.style.marginTop = "10px";
    const rrows = [["Runtime detection", [runtimeDetectionText(data)]]];
    if (data.recheck) rrows.push(["Latest re-check", [data.recheck.label || "—"]]);
    kvRows(rkv, rrows);
    doc.appendChild(rkv);

    renderPackageCard(packageCard, data.package, false);

    $("deploymentFoot").textContent = "No verified file — no deployment record exists.";
  }

  function renderDeploymentLocal(data) {
    const doc = $("deploymentDoc");
    const packageCard = $("deploymentPackage");
    clear(doc);
    clear(packageCard);

    const docTop = el("div", "doc-top");
    docTop.appendChild(el("span", "pname", "TICO"));
    docTop.appendChild(pill("UNSIGNED", "warn"));
    doc.appendChild(docTop);

    doc.appendChild(el("h4", null, "Private AI Deployment Record"));
    const localContainer = containerScope(data);
    doc.appendChild(el("p", "doc-sub",
      data.client.name + " · machine " + data.client.machine_id +
      (localContainer ? " (container view)" : "") +
      " · " + data.date + " · record " + data.record_id
    ));
    appendScopeWarning(doc, data);

    const measured = data.measured || {};
    const recheck = data.recheck || {};
    const recheckValue = el("span");
    recheckValue.appendChild(document.createTextNode(
      recheck.label || "No re-check recorded — run python -m tico_console --recheck"));
    if (recheck.run && !recheck.ok && Array.isArray(recheck.results)) {
      for (const entry of recheck.results) {
        if (entry.ok) continue;
        recheckValue.appendChild(el("span", "recheck-fail",
          (entry.status || "failed").toUpperCase() + " " + (entry.model_id || "") +
          " — " + (entry.reason || "failed re-check")));
      }
    }
    const kv = el("div", "kv tight");
    kvRows(kv, [
      ["Model", [data.model.name + " · " + data.model.quant + " · SHA-256 ", el("span", "mono", data.model.sha256)]],
      ["Expected pin", [el("span", "mono", data.model.expected_sha256 || "—")]],
      ["Runtime", [data.runtime]],
      ["Runtime detection", [runtimeDetectionText(data)]],
      ["OS security updates", [osUpdatesSummaryText(data.os_updates)]],
      ["Measured here", [measured.label || "Not measured"]],
      ["Start-up", [data.startup]],
      ["Your data", [data.data.label]],
      ["Checks", [data.checks_label]],
      ["Latest re-check", [recheckValue]],
      ["Licence", [data.model.licence + (data.model.licence_note ? " — " + data.model.licence_note : "")]],
      ["Rollback", [data.rollback]],
    ]);
    doc.appendChild(kv);

    const h3 = el("h3", null, "Acceptance test");
    h3.style.margin = "14px 0 4px";
    doc.appendChild(h3);
    const acceptance = data.acceptance || {};
    const accStatus = acceptance.status || "not_run";
    const accHead = el("div", "doc-top");
    accHead.style.marginBottom = "6px";
    accHead.appendChild(pill(
      acceptance.label || "NOT RUN",
      accStatus === "recorded" ? "ok" : accStatus === "incomplete" ? "bad" : "warn"
    ));
    if (acceptance.run_at_label) {
      accHead.appendChild(el("span", "small dim", "run " + acceptance.run_at_label));
    }
    doc.appendChild(accHead);
    if (acceptance.questions && acceptance.questions.length) {
      const qa = el("div", "qa");
      for (const q of acceptance.questions) {
        const row = el("div", "qarow");
        const text = el("div", "qtext");
        text.appendChild(el("b", null, (q.n ? q.n + ". " : "") + q.question));
        if (q.error) {
          text.appendChild(el("span", "a-error", (q.no_support ? "" : "Failed: ") + q.error));
          row.appendChild(text);
          row.appendChild(pill(q.no_support ? "NO SUPPORT" : "✕ failed", q.no_support ? "warn" : "bad"));
          qa.appendChild(row);
          continue;
        }
        text.appendChild(el("span", null, "↳ " + (q.answer || "")));
        const gstate = groundingState(q);
        if (gstate === "marker_only") {
          text.appendChild(el("span", "a-error ungrounded", markerOnlyText(acceptance.min_answer_words)));
        } else if (gstate === "ungrounded") {
          text.appendChild(el("span", "a-error ungrounded",
            "UNGROUNDED — the answer cited no retrieved chunk (no [n] marker)."));
        }
        const cites = q.citations || [];
        const markers = q.cited_markers || [];
        if (cites.length) {
          for (const cite of cites) {
            const used = markers.includes(cite.marker);
            text.appendChild(el("span", "a-meta",
              "[" + cite.marker + "] " + cite.file + " · lines " + cite.start_line + "–" + cite.end_line +
              " · " + (used ? "cited in answer" : "sent, not cited")
            ));
          }
        } else {
          text.appendChild(el("span", "a-meta", "No indexed chunk matched this question."));
        }
        text.appendChild(el("span", "a-meta",
          "TTFT " + fmtMaybe(q.ttft_ms) + " ms · total " + fmtMaybe(q.total_ms) + " ms" +
          (q.decode_tps !== null && q.decode_tps !== undefined ? " · decode " + fmtNum(q.decode_tps) + " t/s" : "") +
          (q.completion_tokens !== null && q.completion_tokens !== undefined ? " · " + q.completion_tokens + " tokens" : "") +
          " · reviewer decision: " + (q.reviewer_decision === "not_recorded" ? "not recorded" : fmtMaybe(q.reviewer_decision))
        ));
        row.appendChild(text);
        if (gstate === "marker_only") row.appendChild(pill("MARKER ONLY", "warn"));
        else if (gstate === "ungrounded") row.appendChild(pill("UNGROUNDED", "warn"));
        row.appendChild(pill(
          (gstate === "grounded" ? "✓ " : "") +
          (q.seconds !== null && q.seconds !== undefined ? q.seconds + " s" : "answered"),
          gstate === "grounded" ? "ok" : "warn"
        ));
        qa.appendChild(row);
      }
      doc.appendChild(qa);
    } else {
      const none = el("div", "note-box");
      none.textContent = acceptance.note || "No acceptance test was run.";
      doc.appendChild(none);
    }
    if (acceptance.note && acceptance.questions && acceptance.questions.length) {
      const accNote = el("div", "note-box");
      accNote.textContent = acceptance.note;
      doc.appendChild(accNote);
    }

    const sigNote = el("div", "note-box");
    sigNote.appendChild(el("b", null, "Unsigned."));
    sigNote.appendChild(document.createTextNode(" " + ((data.signature && data.signature.note) || "This record is unsigned.")));
    doc.appendChild(sigNote);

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

    renderAuthPanel(doc, data, "deployment");

    renderPackageCard(packageCard, data.package, false);

    const authState = data.authentication && data.authentication.status === "authenticated"
      ? "keyed authentication on (HMAC-SHA256), not a public signature"
      : "UNAUTHENTICATED — no record key configured";
    $("deploymentFoot").textContent =
      "Unsigned local record · " + authState + " · " +
      (data.next_check ? "next watch check " + data.next_check : "self-contained package — nothing expires");
  }

  function renderDeployment(data) {
    // Fixture-mode sample deployment record.
    const doc = $("deploymentDoc");
    const packageCard = $("deploymentPackage");
    clear(doc);
    clear(packageCard);

    const docTop = el("div", "doc-top");
    docTop.appendChild(el("span", "pname", "TICO"));
    docTop.appendChild(pill(data.acceptance.label, "ok"));
    doc.appendChild(docTop);

    doc.appendChild(el("h4", null, "Private AI Deployment Record"));
    const fixtureContainer = containerScope(data);
    doc.appendChild(el("p", "doc-sub",
      data.client.name + " · machine " + data.client.machine_id +
      (fixtureContainer ? " (container view)" : "") +
      " · " + data.date + " · record " + data.record_id
    ));
    appendScopeWarning(doc, data);

    const measured = data.measured;
    const kv = el("div", "kv tight");
    kvRows(kv, [
      ["Model", [data.model.name + " · " + data.model.quant + " · SHA-256 ", el("span", "mono", data.model.sha256)]],
      ["Runtime", [data.runtime]],
      ["Runtime detection", [runtimeDetectionText(data)]],
      ["OS security updates", [osUpdatesSummaryText(data.os_updates)]],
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

    renderAuthPanel(doc, data, "deployment");

    renderPackageCard(packageCard, data.package, true);

    $("deploymentFoot").textContent =
      "Self-contained package — nothing expires (sample) · nothing to renew";
  }

  async function showDeployment() {
    const doc = $("deploymentDoc");
    const packageCard = $("deploymentPackage");
    clear(doc);
    clear(packageCard);
    setChildren(doc, []);
    if (!state.model) {
      doc.appendChild(el("div", "empty-state", "No deployment yet. Pick a model and verify its file first."));
      clear(packageCard);
      $("deploymentFoot").textContent = "Nothing to show — no model selected.";
      return;
    }
    let url = "/api/deployment?model=" + encodeURIComponent(state.model) +
      "&need=" + encodeURIComponent(state.need) +
      "&context=" + encodeURIComponent(state.context);
    if (state.file) url += "&file=" + encodeURIComponent(state.file);
    const data = await api(url);
    deploymentData = data;
    if (data.mode) appMode = data.mode;
    setBanner(
      "deployment",
      data,
      data.blocked
        ? "not a deployment record yet — the file is not verified."
        : "built from the verified file hash, the verification time and this machine's live probe. Unsigned."
    );
    if (data.blocked) renderDeploymentBlocked(data);
    else if (data.sample) renderDeployment(data);
    else renderDeploymentLocal(data);
  }

  // ------------------------------------------------------------------ //
  // 07 — Home: local status + Security & model watch
  // ------------------------------------------------------------------ //

  const WATCH_STATE_PILL = {
    ok: "ok",
    warn: "warn",
    bad: "bad",
    error: "bad",
    off: "acc",
    not_configured: "acc",
    unavailable: "acc",
  };
  const WATCH_CHECK_ORDER = ["integrity", "load_safety", "advisories", "source_status", "suggestions", "os_updates"];

  function renderWatch(watch) {
    const checksNode = $("watchChecks");
    const statusNode = $("watchStatus");
    const noteNode = $("watchNote");
    if (!checksNode || !statusNode || !noteNode) return;
    clear(checksNode);
    clear(noteNode);
    const data = watch || {};
    const result = data.result || null;
    const networkOff = data.network_checks !== "on";
    const scheduler = data.scheduler || {};
    let statusText;
    if (data.sample) {
      statusText = "SAMPLE — fixture mode; no local file was read and nothing was sent anywhere.";
    } else if (result && result.checked_at_label) {
      statusText = "Last check " + result.checked_at_label +
        " (" + (result.trigger || "manual") + ") · next " +
        (result.next_check_at_label || "not scheduled");
      if (scheduler.active && scheduler.interval_minutes) {
        statusText += " · scheduled every " + scheduler.interval_minutes + " min";
      }
    } else if (scheduler.last_error) {
      statusText = "Watch not run: " + scheduler.last_error;
    } else {
      statusText = "Not run yet — press Check now to run the local checks.";
    }
    statusNode.textContent = statusText;

    noteNode.appendChild(el("b", null, networkOff ? "Network checks are off." : "Network checks are on."));
    noteNode.appendChild(document.createTextNode(
      " " + (data.network_message || "") +
      " Results are stored locally in console/data/watch-result.json with timestamps; nothing is sent anywhere — no email, webhook or push."
    ));
    if (scheduler && scheduler.last_error && result) {
      noteNode.appendChild(document.createTextNode(" Scheduler note: " + scheduler.last_error));
    }

    const checks = (result && result.checks) || {};
    let rendered = 0;
    for (const key of WATCH_CHECK_ORDER) {
      const check = checks[key];
      if (!check) continue;
      rendered += 1;
      const box = el("div", "watch-check");
      const head = el("div", "watch-head");
      head.appendChild(el("b", null, check.title || key));
      head.appendChild(pill(
        check.state_label || String(check.state || "").toUpperCase(),
        WATCH_STATE_PILL[check.state] || "acc"
      ));
      box.appendChild(head);
      box.appendChild(el("div", "watch-summary", check.summary || ""));
      const isnot = el("div", "watch-isnot");
      isnot.appendChild(el("b", null, "It is: "));
      isnot.appendChild(document.createTextNode(check.is || ""));
      isnot.appendChild(el("br"));
      isnot.appendChild(el("b", null, "It is not: "));
      isnot.appendChild(document.createTextNode(check.is_not || ""));
      box.appendChild(isnot);
      const items = Array.isArray(check.items) ? check.items : [];
      if (items.length) {
        const list = el("ul", "watch-items");
        for (const item of items.slice(0, 6)) {
          const text = item && (item.text || item.model_id || item.runtime || "");
          if (text) list.appendChild(el("li", null, text));
        }
        box.appendChild(list);
      }
      checksNode.appendChild(box);
    }
    if (!rendered) {
      checksNode.appendChild(el("div", "empty-state", "No watch result yet — press Check now."));
    }
  }

  function renderRuntimeControl(data) {
    const pillNode = $("runtimeControlPill");
    const facts = $("runtimeControlFacts");
    const noteNode = $("runtimeControlNote");
    const btns = $("runtimeControlBtns");
    const startBtn = $("runtimeStartBtn");
    const stopBtn = $("runtimeStopBtn");
    const stateText = $("runtimeControlStateText");
    if (!pillNode || !facts || !noteNode || !btns || !startBtn || !stopBtn) return;
    const d = data || {};
    pillNode.textContent = d.running ? "RUNNING" : "STOPPED";
    pillNode.className = "pill " + (RUNTIME_CONTROL_PILL[d.running ? "running" : "stopped"] || "acc");
    if (stateText) {
      if (d.sample || d.error_code === "fixture_mode") {
        stateText.textContent = "Local mode required — synthetic fixture mode has no runtime to start or stop.";
      } else if (d.configured) {
        stateText.textContent = "Started and stopped from this console — only the process it started is stopped.";
      } else {
        stateText.textContent = "Managed outside this console — state only, no start or stop buttons.";
      }
    }
    clear(facts);
    addRow(facts, "State", [d.running ? "Running" : "Stopped"]);
    if (d.runtime_configured) {
      addRow(facts, "Endpoint", [
        (d.endpoint_label || "loopback") +
        (d.endpoint_reachable ? " — answering" : " — not answering") +
        (d.endpoint_detail ? " (" + d.endpoint_detail + ")" : ""),
      ]);
    } else {
      addRow(facts, "Endpoint", [d.runtime_notice || "No runtime configured"]);
    }
    if (d.process) {
      addRow(facts, "Process", [
        "PID " + d.process.pid + " — started by this console" +
        (d.process.started_at_label ? " at " + d.process.started_at_label : ""),
      ]);
    } else {
      addRow(facts, "Process", [
        d.endpoint_reachable
          ? "not started by this console — it is never stopped from here"
          : "none started by this console",
      ]);
    }
    addRow(facts, "Managed by", [d.manager || "outside this console"]);
    addRow(facts, "Control file", ["console/data/" + (d.control_file || "runtime-control.json")]);
    clear(noteNode);
    noteNode.appendChild(el("b", null,
      (d.sample || d.error_code === "fixture_mode")
        ? "Fixture mode."
        : (d.configured ? "Console-managed runtime." : "No start command configured.")));
    noteNode.appendChild(document.createTextNode(" " + (d.manager_note || d.notice || "")));
    if (d.config_error) noteNode.appendChild(document.createTextNode(" Config error: " + d.config_error));

    const showStart = Boolean(d.configured);
    const showStop = Boolean(d.can_stop);
    startBtn.hidden = !showStart;
    startBtn.disabled = runtimeControlBusy || !d.can_start;
    stopBtn.hidden = !showStop;
    stopBtn.disabled = runtimeControlBusy || !d.can_stop;
    btns.hidden = !(showStart || showStop);
  }

  async function loadRuntimeControl() {
    try {
      const data = await api("/api/runtime/control");
      runtimeControlData = data;
      if (data.mode) appMode = data.mode;
      renderRuntimeControl(data);
    } catch (error) {
      renderRuntimeControl({
        running: false,
        configured: false,
        can_stop: false,
        manager: "outside this console",
        manager_note: "Could not read runtime control state: " + error.message,
      });
    }
  }

  async function runRuntimeControlAction(action) {
    if (runtimeControlBusy) return;
    runtimeControlBusy = true;
    renderRuntimeControl(runtimeControlData || {});
    let failure = null;
    try {
      await apiPost("/api/runtime/" + action, {});
    } catch (error) {
      failure = error.message;
    } finally {
      runtimeControlBusy = false;
      try {
        const data = await api("/api/runtime/control");
        runtimeControlData = data;
        renderRuntimeControl(data);
      } catch (error) {
        failure = failure || error.message;
      }
      if (failure) {
        const noteNode = $("runtimeControlNote");
        if (noteNode) noteNode.appendChild(el("div", "small", "Action failed — " + failure));
      }
    }
  }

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

    $("homeGreeting").textContent = data.sample
      ? "Good afternoon — everything is running on this machine (sample)"
      : "Local status for this machine";

    renderWatch(data.watch || watchData);

    const feed = $("homeFeed");
    clear(feed);
    if (!data.items || !data.items.length) {
      const empty = data.empty_state || { title: "No notifications", body: "Run the watch to check this machine." };
      const box = el("div", "empty-feed");
      box.appendChild(el("b", null, empty.title));
      box.appendChild(el("span", null, empty.body));
      feed.appendChild(box);
    } else {
      for (const item of data.items) {
        const row = el("div", "fitem");
        const body = el("div", "fbody");
        const head = el("div", "fhead");
        head.appendChild(pill(item.label, item.pill));
        head.appendChild(el("b", null, item.title));
        body.appendChild(head);
        body.appendChild(el("span", null, item.body));
        if (item.at_label) body.appendChild(el("span", "fmeta", item.at_label));
        row.appendChild(body);
        feed.appendChild(row);
      }
    }

    const machineCard = $("homeMachine");
    clear(machineCard);
    const homeContainer = containerScope(data);
    machineCard.appendChild(el("h3", null, homeContainer ? "This container (not the host)" : "This machine"));
    if (homeContainer) appendScopeWarning(machineCard, data);

    if (data.sparkline_points) {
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
    } else {
      const histNote = el("div", "note-box");
      histNote.style.marginTop = "0";
      histNote.textContent = data.sparkline_caption || "No speed history recorded.";
      machineCard.appendChild(histNote);
    }

    const m = data.machine || {};
    const gpuText = m.gpu_name
      ? shortGpuName(m.gpu_name) + " · " + fmtGb(m.vram_gb) + (homeContainer ? " (container view)" : " (this machine)")
      : (homeContainer ? "No GPU detected (container view)" : "No GPU detected (this machine)");
    const kv = el("div", "kv tight");
    kvRows(kv, [
      ["Model loaded", [m.model_loaded || "not tracked"]],
      ["GPU", [gpuText]],
      ["GPU memory", [m.gpu_memory_label || "—"]],
      ["Last check", [m.last_check || "—"]],
      ["Disk free", [m.disk_label || "—"]],
      ["Installed", [m.installed_label || "—"]],
      ["Rollback point", [m.rollback || "—"]],
    ]);
    machineCard.appendChild(kv);

    const note = el("div", "note-box");
    if (data.sample) {
      note.appendChild(el("b", null, "The Security & model watch checks the model file on disk and reports its format header."));
      note.appendChild(document.createTextNode(" If the hash differs from the pin, the file is refused before it can be installed. (Designed behaviour — sample data.)"));
    } else {
      note.appendChild(el("b", null, "The watch compares the model file on disk with the SHA-256 pin in console/data/pins.json and reports its format header."));
      note.appendChild(document.createTextNode(" If it differs, the file is refused before it can be installed. The watch runs on this machine and nothing is sent anywhere."));
    }
    machineCard.appendChild(note);

    $("homeFoot").textContent = data.footer || "Self-contained package — nothing expires.";
  }

  async function showHome() {
    const params = new URLSearchParams();
    if (state.model) params.set("model", state.model);
    params.set("need", state.need || "documents");
    params.set("context", String(state.context));
    const data = await api("/api/home?" + params.toString());
    watchData = data.watch || null;
    if (data.mode) appMode = data.mode;
    if (!state.model && data.installed && data.installed.model_id) {
      state.model = data.installed.model_id;
      saveState();
      updateChrome(currentRoute);
    }
    setBanner("home", data, "local status from this machine and the latest watch result; nothing expires and nothing is sent anywhere.");
    if (currentRoute === "home") renderHome(data);
    await loadRuntimeControl();
  }

  async function runWatchCheck() {
    const button = $("watchCheckNow");
    if (!button) return;
    button.disabled = true;
    const statusNode = $("watchStatus");
    if (statusNode) statusNode.textContent = "Running checks on this machine…";
    try {
      await apiPost("/api/watch/check", {});
      const watch = await api("/api/watch");
      watchData = watch;
      await showHome();
    } catch (error) {
      if (statusNode) statusNode.textContent = "Check failed — " + error.message;
    } finally {
      button.disabled = false;
    }
  }

  // ------------------------------------------------------------------ //
  // 08 — Local runtime: Chat
  // ------------------------------------------------------------------ //

  function chatMetaText(fields) {
    const f = fields || {};
    const parts = [];
    if (f.ttft_ms !== null && f.ttft_ms !== undefined) parts.push("TTFT " + f.ttft_ms + " ms");
    if (f.total_ms !== null && f.total_ms !== undefined) parts.push("total " + f.total_ms + " ms");
    if (f.decode_tps !== null && f.decode_tps !== undefined) parts.push("decode " + fmtNum(f.decode_tps) + " t/s");
    if (f.completion_tokens !== null && f.completion_tokens !== undefined) parts.push(f.completion_tokens + " tokens");
    if (f.finish_reason) parts.push("finish " + f.finish_reason);
    return parts.join(" · ");
  }

  function renderChatLog() {
    const log = $("chatLog");
    clear(log);
    if (!chatMessages.length) {
      let text = "No runtime configured — create console/data/runtime.json with a loopback base_url and a model id.";
      if (chatStatus && chatStatus.allowed) {
        text = "No messages yet. Ask the verified model — the question goes only to the loopback runtime at " +
          (chatStatus.host_label || "127.0.0.1") + " and the reply streams here as it arrives.";
      } else if (chatStatus) {
        text = chatStatus.refusal || chatStatus.runtime_notice || text;
      }
      log.appendChild(el("div", "empty-state", text));
      return;
    }
    for (const msg of chatMessages) {
      const node = el("div", "msg " + msg.role);
      if (msg.role === "error") {
        node.appendChild(el("span", "msg-meta", "problem"));
      } else if (msg.role === "assistant") {
        node.appendChild(el("span", "msg-meta", "runtime · " + (msg.host || (chatStatus && chatStatus.host_label) || "loopback")));
      }
      const body = el("div", "msg-body", msg.text || (msg.streaming ? "…" : ""));
      node.appendChild(body);
      msg.bodyEl = body;
      if (msg.meta) {
        const metaNode = el("span", "msg-meta msg-meta-ok", msg.meta);
        node.appendChild(metaNode);
        msg.metaEl = metaNode;
      }
      log.appendChild(node);
    }
    log.scrollTop = log.scrollHeight;
  }

  function renderChatSide(data) {
    const side = $("chatSide");
    clear(side);
    side.appendChild(el("h3", null, "What this chat is tied to"));
    const record = data.record;
    const kv = el("div", "kv tight");
    const rows = [];
    if (record) {
      rows.push(["Model", [record.model_name + " · " + record.quant]]);
      rows.push(["File", [el("span", "mono", record.file_name)]]);
      rows.push(["SHA-256", [el("span", "mono", record.sha256)]]);
      rows.push(["Verified", [record.verified_at_label + " · record " + record.record_id]]);
      rows.push(["Runtime model", [el("span", "mono", record.runtime_model || "—")]]);
      rows.push(["Host", [(record.host_label || "—") + " (loopback only)"]]);
    } else {
      rows.push(["Verified model", [state.model ? "not verified" : "no model selected"]]);
    }
    rows.push(["Allowed hosts", [
      (data.allowed_hosts || ["127.0.0.1", "::1", "localhost"]).join(", ") + " — any other host is refused",
    ]]);
    kvRows(kv, rows);
    side.appendChild(kv);
    const note = el("div", "note-box");
    if (record) {
      note.appendChild(el("b", null, "Tied to the verified file."));
      note.appendChild(document.createTextNode(
        " The check record above is the hash verified on disk; a changed file is refused before chat. " +
        "Requests go only to " + (record.host_label || "127.0.0.1") + ", no API key is sent, and no retry is attempted on failure."
      ));
    } else {
      note.appendChild(el("b", null, "No verified model."));
      note.appendChild(document.createTextNode(
        " " + (data.refusal || data.runtime_notice || "Verify a model file in Install & wire first.")
      ));
    }
    side.appendChild(note);
  }

  async function showChat() {
    const data = await api("/api/chat?" + runtimeParams().toString());
    chatStatus = data;
    if (data.mode) appMode = data.mode;
    updateRuntimeChip(data);
    setBanner("chat", data,
      data.configured
        ? "questions go only to the loopback runtime configured in console/data/runtime.json; the answer streams from it. No retry, no telemetry."
        : "no runtime configured — nothing is sent anywhere and nothing is invented.");
    renderRuntimeNote($("chatRuntimeNote"), data, data.allowed);
    const allowed = Boolean(data.allowed);
    $("chatInput").disabled = !allowed;
    $("chatSend").disabled = !allowed || chatBusy;
    $("chatHint").textContent = allowed
      ? "Loopback runtime at " + (data.host_label || "127.0.0.1") + " · model " + (data.runtime_model || "—") +
        " · replies stream as they arrive · no retries · no history stored"
      : (data.refusal || data.runtime_notice || "No runtime configured — create console/data/runtime.json with a loopback base_url and a model id.");
    $("chatFoot").textContent = data.configured
      ? "Runtime on loopback at " + (data.host_label || "127.0.0.1") + " · model " + (data.runtime_model || "—") +
        " · the conversation lives in this page only"
      : "No runtime configured — no request can be sent.";
    renderChatSide(data);
    renderChatLog();
    updateChrome(currentRoute);
  }

  async function sendChat() {
    if (chatBusy) return;
    if (!chatStatus || !chatStatus.allowed) return;
    const input = $("chatInput");
    const question = input.value.trim();
    if (!question) {
      $("chatHint").textContent = "Type a question first.";
      return;
    }
    const history = chatMessages
      .filter((m) => m.role === "user" || m.role === "assistant")
      .slice(-16)
      .map((m) => ({ role: m.role, content: m.text }));
    chatMessages.push({ role: "user", text: question });
    const assistant = { role: "assistant", text: "", streaming: true, meta: "", host: chatStatus.host_label };
    chatMessages.push(assistant);
    input.value = "";
    renderChatLog();
    chatBusy = true;
    $("chatSend").disabled = true;
    $("chatSend").textContent = "…";
    $("chatHint").textContent = "Waiting for the loopback runtime — the answer streams here as it arrives; no retry.";
    let doneFields = null;
    let streamError = null;
    const paint = () => {
      if (assistant.bodyEl) assistant.bodyEl.textContent = assistant.text || "…";
      const log = $("chatLog");
      log.scrollTop = log.scrollHeight;
    };
    try {
      const result = await apiStream("/api/chat", {
        model: state.model,
        need: state.need,
        context: state.context,
        file: state.file,
        question: question,
        messages: history,
      }, (event) => {
        if (event.type === "delta" && typeof event.text === "string") {
          assistant.text += event.text;
          paint();
        } else if (event.type === "done") {
          doneFields = event;
        } else if (event.type === "error") {
          streamError = event.error || "runtime error";
        } else if (event.type === "meta") {
          if (event.host_label) assistant.host = event.host_label;
        }
      });
      if (!result.ok) {
        const payload = result.payload || null;
        const message = (payload && (payload.error || payload.refusal)) || result.error || streamError || "the stream ended without a reply";
        assistant.role = "error";
        assistant.text = "Could not get an answer — " + message + " (no retry was made)";
        assistant.meta = "";
        assistant.streaming = false;
        renderChatLog();
        $("chatHint").textContent = "Failed — " + message + " (no retry was made).";
      } else {
        if (!assistant.text) assistant.text = "(empty answer)";
        assistant.streaming = false;
        assistant.meta = chatMetaText(doneFields || {});
        renderChatLog();
        $("chatHint").textContent = "Answered — " + assistant.text.length + " characters" +
          (assistant.meta ? " · " + assistant.meta : "") +
          " · nothing is stored outside this page.";
      }
    } catch (error) {
      assistant.role = "error";
      assistant.text = "Could not get an answer — " + error.message + " (no retry was made)";
      assistant.meta = "";
      assistant.streaming = false;
      renderChatLog();
      $("chatHint").textContent = "Failed — " + error.message + " (no retry was made).";
    } finally {
      chatBusy = false;
      $("chatSend").disabled = !(chatStatus && chatStatus.allowed);
      $("chatSend").textContent = "Send";
    }
  }

  function clearChat() {
    if (chatBusy) return;
    chatMessages = [];
    renderChatLog();
    if (chatStatus && chatStatus.allowed) {
      $("chatHint").textContent = "Loopback runtime at " + (chatStatus.host_label || "127.0.0.1") + " · model " +
        (chatStatus.runtime_model || "—") + " · replies stream as they arrive · no retries · no history stored";
    }
  }

  // ------------------------------------------------------------------ //
  // 09 — Local runtime: Document search
  // ------------------------------------------------------------------ //

  function renderIndexPanel(data) {
    const box = $("docsIndexResult");
    clear(box);
    const index = data && data.index;
    if (!index) {
      box.appendChild(el("div", "empty-state",
        "No folder indexed yet. Type a folder path above (relative to the console data directory, or absolute) and choose Index folder. " +
        "Only UTF-8 text files are indexed; binary and unknown formats are skipped and listed."
      ));
      $("docsFoot").textContent = "No folder indexed yet.";
      return;
    }
    box.appendChild(el("div", "docs-section-title",
      "Index · " + (index.folder || "—") + " · " + (index.indexed_at_label || index.indexed_at || "") +
      " · " + fmtMaybe(index.files) + " files · " + fmtMaybe(index.chunks) + " chunks · " + fmtMaybe(index.chars) + " chars"
    ));
    if (data && data.search_config) {
      const cfg = data.search_config;
      box.appendChild(el("div", "small dim", "Retrieval — " + (cfg.label || "BM25 + phrase boost")));
      for (const warning of cfg.warnings || []) {
        box.appendChild(el("div", "small", "Config warning: " + warning));
      }
      if (cfg.config_error) {
        box.appendChild(el("div", "small", "Config error: " + cfg.config_error));
      }
    }
    const indexed = index.indexed || [];
    box.appendChild(el("div", "docs-section-title", "Indexed (" + indexed.length + ")"));
    if (!indexed.length) {
      box.appendChild(el("div", "small dim", "No text files were indexed from this folder."));
    }
    for (const item of indexed) {
      const row = el("div", "docs-row");
      row.appendChild(el("span", "fname", item.file));
      row.appendChild(el("span", "meta",
        fmtBytes(item.bytes) + " · " + fmtMaybe(item.chars) + " chars · " + fmtMaybe(item.chunks) + " chunk" + (item.chunks === 1 ? "" : "s")
      ));
      box.appendChild(row);
    }
    const skipped = index.skipped || [];
    box.appendChild(el("div", "docs-section-title", "Skipped (" + skipped.length + ")"));
    if (!skipped.length) {
      box.appendChild(el("div", "small dim", "Nothing was skipped."));
    }
    for (const item of skipped) {
      const row = el("div", "docs-row skip");
      row.appendChild(el("span", "fname", item.file));
      row.appendChild(el("span", "meta", item.reason || "skipped"));
      box.appendChild(row);
    }
    $("docsFoot").textContent =
      "Indexed " + fmtMaybe(index.files) + " files · " + fmtMaybe(index.chunks) + " chunks from " + (index.folder || "—") +
      " · " + fmtMaybe(index.skipped_count !== undefined ? index.skipped_count : skipped.length) + " skipped · local, read-only";
  }

  function renderDocsNote(data) {
    const note = $("docsRuntimeNote");
    if (!note) return;
    if (data.configured && data.mode !== "fixture") {
      note.hidden = true;
      clear(note);
      return;
    }
    note.hidden = false;
    clear(note);
    note.appendChild(el("b", null, data.configured ? "Not available —" : "Runtime —"));
    note.appendChild(document.createTextNode(" " + (
      data.runtime_notice || "No runtime configured — create console/data/runtime.json with a loopback base_url and a model id."
    )));
    if (data.mode === "fixture" && data.error) note.appendChild(document.createTextNode(" " + data.error));
  }

  function updateDocsAskState() {
    const data = docsStatus;
    const ask = $("docsAsk");
    const hint = $("docsAskHint");
    if (!data) {
      ask.disabled = true;
      return;
    }
    if (data.ask_allowed) {
      ask.disabled = docsBusy;
      const cfg = data.search_config;
      hint.textContent = "Ready — retrieval: " + (cfg && cfg.label ? cfg.label : "BM25 + phrase boost") +
        " · chunks below the minimum score are refused as no supporting passage (nothing is sent to the runtime) · answers that cite no chunk are marked UNGROUNDED; answers that are only [n] markers with fewer than " +
        answerMinWords(data.min_answer_words) + " words of prose are marked MARKER ONLY — the console checks for prose plus a citation, not whether the cited passage really supports the answer.";
    } else {
      ask.disabled = true;
      hint.textContent = "Not ready — " + (data.ask_refusal || "the runtime, model or index is not ready.");
    }
  }

  async function showDocuments() {
    if (!docsStatus) {
      const box = $("docsIndexResult");
      clear(box);
      box.appendChild(el("div", "empty-state", "Reading the local index…"));
    }
    const data = await api("/api/documents?" + runtimeParams().toString());
    docsStatus = data;
    if (data.mode) appMode = data.mode;
    updateRuntimeChip(data);
    setBanner("documents", data,
      "the index is built locally from the folder you point at; questions go only to the configured loopback runtime; citations are the chunks sent with the prompt.");
    renderDocsNote(data);
    if (document.activeElement !== $("docsFolderInput") && data.index && data.index.folder) {
      $("docsFolderInput").value = data.index.folder;
    }
    renderIndexPanel(data);
    updateDocsAskState();
    updateChrome(currentRoute);
  }

  async function indexDocuments() {
    if (docsBusy) return;
    const folder = $("docsFolderInput").value.trim();
    if (!folder) {
      $("docsFoot").textContent = "Enter a folder path to index.";
      return;
    }
    docsBusy = true;
    const btn = $("docsIndexBtn");
    btn.disabled = true;
    btn.textContent = "Indexing…";
    try {
      const data = await apiPost("/api/documents/index", { folder: folder });
      const stats = data.stats || {};
      renderIndexPanel({
        index: data.index || {
          folder: data.folder_label,
          root: "",
          indexed: data.indexed || [],
          skipped: data.skipped || [],
          files: (data.indexed || []).length,
          chunks: stats.chunks,
          chars: stats.chars,
          skipped_count: (data.skipped || []).length,
          indexed_at: data.indexed_at,
          indexed_at_label: data.indexed_at_label,
        },
      });
      try {
        docsStatus = await api("/api/documents?" + runtimeParams().toString());
        if (docsStatus.mode) appMode = docsStatus.mode;
        updateRuntimeChip(docsStatus);
        renderDocsNote(docsStatus);
      } catch (_refreshErr) {
        // the fresh index panel above is already shown; status refresh is best-effort
      }
    } catch (error) {
      const payload = error.payload || {};
      const message = payload.error || payload.refusal || error.message || "could not index the folder";
      const box = $("docsIndexResult");
      clear(box);
      const note = el("div", "note-box bad-note");
      note.appendChild(el("b", null, "Folder refused —"));
      note.appendChild(document.createTextNode(" " + message));
      box.appendChild(note);
      $("docsFoot").textContent = "Index not changed — " + message;
    } finally {
      docsBusy = false;
      btn.disabled = false;
      btn.textContent = "Index folder";
      updateDocsAskState();
    }
  }

  function renderCitations(parent, citations, citedMarkers, fields) {
    clear(parent);
    const rate = fields ? chatMetaText(fields) : "";
    if (rate) parent.appendChild(el("div", "small dim", "Timing — " + rate));
    const list = citations || [];
    if (!list.length) {
      parent.appendChild(el("div", "small dim", "No indexed chunk matched this question — nothing was sent as a citation."));
      return;
    }
    parent.appendChild(el("div", "docs-section-title", "Citations — chunks sent with the question"));
    const wrap = el("div", "cite-list");
    for (const cite of list) {
      const item = el("div", "cite-item");
      const head = el("div", "cite-head");
      head.appendChild(el("span", "marker", "[" + cite.marker + "]"));
      head.appendChild(el("b", null, cite.file));
      head.appendChild(el("span", "small dim",
        "lines " + fmtMaybe(cite.start_line) + "–" + fmtMaybe(cite.end_line) + " · chunk " + fmtMaybe(cite.chunk)
      ));
      head.appendChild(el("span", "score", "score " + fmtMaybe(cite.score)));
      const used = (citedMarkers || []).includes(cite.marker);
      head.appendChild(pill(used ? "cited in answer" : "sent, not cited", used ? "ok" : ""));
      item.appendChild(head);
      item.appendChild(el("div", "cite-snippet", cite.snippet || ""));
      wrap.appendChild(item);
    }
    parent.appendChild(wrap);
  }

  async function askDocuments() {
    if (docsBusy) return;
    const question = $("docsQuestion").value.trim();
    if (!question) {
      $("docsAskHint").textContent = "Type a question about the indexed files first.";
      return;
    }
    if (!docsStatus || !docsStatus.ask_allowed) return;
    docsBusy = true;
    const btn = $("docsAsk");
    btn.disabled = true;
    btn.textContent = "Asking…";
    const answerBox = $("docsAnswer");
    const citesBox = $("docsCitations");
    clear(answerBox);
    clear(citesBox);
    answerBox.textContent = "Waiting for the runtime…";
    $("docsAskHint").textContent = "Sending the matching chunks and the question to the loopback runtime…";
    let answerText = "";
    let metaInfo = null;
    try {
      const result = await apiStream("/api/documents/ask", {
        model: state.model,
        need: state.need,
        context: state.context,
        file: state.file,
        question: question,
      }, (event) => {
        if (event.type === "meta") {
          metaInfo = event;
          answerBox.textContent = "";
        } else if (event.type === "delta" && typeof event.text === "string") {
          answerText += event.text;
          answerBox.textContent = answerText;
        } else if (event.type === "error") {
          metaInfo = Object.assign({}, metaInfo || {}, { streamError: event.error || "runtime error" });
        } else if (event.type === "done") {
          metaInfo = Object.assign({}, metaInfo || {}, { done: event });
        }
      });
      if (!result.ok) {
        const payload = result.payload || {};
        if (payload.error_code === "no_support" || payload.no_support) {
          clear(answerBox);
          const box = el("div", "note-box warn-note");
          box.appendChild(el("b", null, "No supporting passage was found."));
          box.appendChild(document.createTextNode(
            " The best chunk score is " + fmtMaybe(payload.best_score) + ", below the minimum " +
            fmtMaybe(payload.min_score) + ". Nothing was sent to the runtime — no answer was attempted."));
          answerBox.appendChild(box);
          renderCitations(citesBox, [], [], null);
          $("docsAskHint").textContent = "Not answered — no supporting passage was found (best score " +
            fmtMaybe(payload.best_score) + " < minimum " + fmtMaybe(payload.min_score) +
            ") · nothing was sent to the runtime.";
        } else {
          const message = payload.error || payload.refusal || result.error || (metaInfo && metaInfo.streamError) || ("server answered " + result.status);
          clear(answerBox);
          const box = el("div", "note-box bad-note");
          box.appendChild(el("b", null, "No answer —"));
          box.appendChild(document.createTextNode(" " + message + " (no retry was made)."));
          answerBox.appendChild(box);
          clear(citesBox);
          $("docsAskHint").textContent = "Failed — " + message + " (no retry was made).";
        }
      } else {
        clear(answerBox);
        answerBox.textContent = answerText || "(empty answer)";
        const cites = (metaInfo && metaInfo.citations) || [];
        const done = (metaInfo && metaInfo.done) || {};
        const markers = Array.isArray(done.cited_markers)
          ? done.cited_markers
          : cites
            .filter((cite) => answerText.indexOf("[" + cite.marker + "]") >= 0)
            .map((cite) => cite.marker);
        const markerOnly = done.marker_only === true || done.answer_status === "marker_only";
        const ungrounded = !markerOnly && done.grounded === false;
        if (markerOnly) {
          const notice = el("div", "note-box warn-note");
          notice.appendChild(el("b", null, "MARKER ONLY —"));
          notice.appendChild(document.createTextNode(" " + markerOnlyText(done.min_answer_words)));
          answerBox.appendChild(document.createTextNode("\n"));
          answerBox.appendChild(notice);
        } else if (ungrounded) {
          const notice = el("div", "note-box warn-note");
          notice.appendChild(el("b", null, "UNGROUNDED —"));
          notice.appendChild(document.createTextNode(
            " the answer cited no retrieved chunk (no [n] marker in the answer). Treat it as unsupported by the indexed documents."));
          answerBox.appendChild(document.createTextNode("\n"));
          answerBox.appendChild(notice);
        }
        renderCitations(citesBox, cites, markers, done);
        const noMatches = Boolean(metaInfo && metaInfo.no_matches);
        const citeNote = markerOnly
          ? "MARKER ONLY — no answer text (fewer than " + answerMinWords(done.min_answer_words) + " words of prose after [n] markers are removed)"
          : ungrounded
            ? "UNGROUNDED — the answer cited no retrieved chunk"
            : noMatches
              ? "No indexed chunk matched this question."
              : cites.length + " chunk" + (cites.length === 1 ? "" : "s") + " sent from " +
                (metaInfo && metaInfo.index_folder ? metaInfo.index_folder : "the index") +
                " (" + fmtMaybe(metaInfo && metaInfo.index_chunks) + " chunks indexed) · " +
                markers.length + " cited in the answer";
        $("docsAskHint").textContent = "Answered in " + fmtMaybe(done.total_ms) + " ms · " + citeNote +
          " · best score " + fmtMaybe(done.best_score) + " (min " + fmtMaybe(done.min_score) + ") · no retry was made.";
      }
    } catch (error) {
      clear(answerBox);
      const box = el("div", "note-box bad-note");
      box.appendChild(el("b", null, "No answer —"));
      box.appendChild(document.createTextNode(" " + error.message + " (no retry was made)."));
      answerBox.appendChild(box);
      clear(citesBox);
      $("docsAskHint").textContent = "Failed — " + error.message + " (no retry was made).";
    } finally {
      docsBusy = false;
      btn.textContent = "Ask";
      const resultHint = $("docsAskHint").textContent;
      updateDocsAskState();
      if (resultHint) $("docsAskHint").textContent = resultHint;
    }
  }

  // ------------------------------------------------------------------ //
  // 10 — Local runtime: Speed measurement
  // ------------------------------------------------------------------ //

  function renderBenchRuns(result) {
    const box = $("benchResults");
    clear(box);
    if (!result || !result.measured) {
      box.appendChild(el("div", "empty-state",
        "No benchmark run yet for this model. Choose Run benchmark to send a fixed prompt three times to the configured loopback runtime and record the real timings."
      ));
      return;
    }
    box.appendChild(el("div", "docs-section-title", "Prompt sent to every run"));
    const promptBox = el("div", "cite-snippet", result.prompt || "");
    box.appendChild(promptBox);
    box.appendChild(el("div", "docs-section-title", "Runs (" + (result.runs || []).length + ")"));
    const table = el("table", "bench-table");
    const thead = el("thead");
    const hr = el("tr");
    for (const label of ["Run", "TTFT ms", "Total ms", "Prompt tok", "Completion tok", "Decode t/s", "Overall t/s", "Chars"]) {
      hr.appendChild(el("th", null, label));
    }
    thead.appendChild(hr);
    table.appendChild(thead);
    const tbody = el("tbody");
    for (const run of result.runs || []) {
      const row = el("tr");
      row.appendChild(el("td", null, fmtMaybe(run.run)));
      row.appendChild(el("td", null, fmtMaybe(run.ttft_ms)));
      row.appendChild(el("td", null, fmtMaybe(run.total_ms)));
      row.appendChild(el("td", null, fmtMaybe(run.prompt_tokens)));
      row.appendChild(el("td", null, fmtMaybe(run.completion_tokens)));
      row.appendChild(el("td", null, run.decode_tps !== null && run.decode_tps !== undefined ? fmtNum(run.decode_tps) : "—"));
      row.appendChild(el("td", null, run.overall_tps !== null && run.overall_tps !== undefined ? fmtNum(run.overall_tps) : "—"));
      row.appendChild(el("td", null, fmtMaybe(run.characters)));
      tbody.appendChild(row);
    }
    table.appendChild(tbody);
    box.appendChild(table);
    if (result.note) {
      const note = el("div", "note-box");
      note.textContent = result.note;
      box.appendChild(note);
    }
  }

  function renderBenchSummary(data) {
    const side = $("benchSummary");
    clear(side);
    side.appendChild(el("h3", null, "Measured result"));
    const result = data.result;
    if (!result || !result.measured) {
      side.appendChild(el("p", "note", data.label || "Not measured — no benchmark has been run for this model."));
      side.appendChild(el("p", "note",
        "A speed figure appears here only after a benchmark has actually run against the configured loopback runtime."
      ));
      return;
    }
    const summary = result.summary || {};
    const kv = el("div", "kv tight");
    kvRows(kv, [
      ["Result", [result.label || "Measured on this machine"]],
      ["Measured at", [result.measured_at_label || "—"]],
      ["Decode t/s (median)", [summary.decode_tps_median !== null && summary.decode_tps_median !== undefined ? fmtNum(summary.decode_tps_median) + " t/s" : "not reported"]],
      ["Overall t/s (median)", [summary.overall_tps_median !== null && summary.overall_tps_median !== undefined ? fmtNum(summary.overall_tps_median) + " t/s" : "not reported"]],
      ["TTFT ms (median)", [fmtMaybe(summary.ttft_ms_median)]],
      ["Total ms (median)", [fmtMaybe(summary.total_ms_median)]],
      ["Completion tokens (median)", [fmtMaybe(summary.completion_tokens_median)]],
      ["Runs", [fmtMaybe(summary.runs)]],
      ["Token source", [summary.token_source || "—"]],
      ["Model", [
        ((result.model && result.model.model_name) || "—") + " · SHA-256 ",
        el("span", "mono", (result.model && result.model.sha256) || "—"),
      ]],
      ["Runtime", [
        ((result.runtime && result.runtime.host_label) || "—") + " · model " +
        ((result.runtime && result.runtime.runtime_model) || "—"),
      ]],
    ]);
    side.appendChild(kv);
    const note = el("div", "note-box");
    note.textContent = "Measured timings only — nothing is estimated. Saved to console/data/benchmark.json for this model.";
    side.appendChild(note);
  }

  async function showBenchmark() {
    const data = await api("/api/benchmark?" + runtimeParams().toString());
    benchStatus = data;
    if (data.mode) appMode = data.mode;
    updateRuntimeChip(data);
    setBanner("benchmark", data,
      "timings are measured with a monotonic clock around real requests to the loopback runtime; token counts come from the runtime's usage report.");
    renderRuntimeNote($("benchRuntimeNote"), data, data.allowed);
    $("benchRun").disabled = !data.allowed || benchBusy;
    $("benchStatus").textContent = data.allowed
      ? "Ready — fixed prompt, 3 runs, at most 64 tokens each, against " + (data.host_label || "127.0.0.1") +
        " (" + (data.runtime_model || "—") + ")."
      : (data.refusal || data.runtime_notice || "Not ready.");
    renderBenchRuns(data.result);
    renderBenchSummary(data);
    if (!data.result) $("benchFoot").textContent = "Not measured — no benchmark has been run for this model.";
    else $("benchFoot").textContent = (data.label || "Measured on this machine") +
      (data.result.measured_at_label ? " · " + data.result.measured_at_label : "");
    updateChrome(currentRoute);
  }

  async function runBenchmark() {
    if (benchBusy) return;
    if (!benchStatus || !benchStatus.allowed) return;
    benchBusy = true;
    const btn = $("benchRun");
    btn.disabled = true;
    btn.textContent = "Running 3 runs…";
    $("benchStatus").textContent = "Running 3 real requests against the loopback runtime — failures are reported, not retried.";
    try {
      const data = await apiPost("/api/benchmark", {
        model: state.model,
        need: state.need,
        context: state.context,
        file: state.file,
      });
      benchStatus = Object.assign({}, benchStatus || {}, {
        measured: true,
        result: data,
        label: data.label,
        allowed: true,
        refusal: null,
      });
      renderBenchRuns(data);
      renderBenchSummary(benchStatus);
      $("benchFoot").textContent = (data.label || "Measured on this machine") +
        (data.measured_at_label ? " · " + data.measured_at_label : "");
      $("benchStatus").textContent = "Benchmark complete — " + (data.label || "measured");
      try {
        const fresh = await api("/api/benchmark?" + runtimeParams().toString());
        benchStatus = fresh;
        updateRuntimeChip(fresh);
      } catch (_refreshErr) {
        // the measured result above is already shown; status refresh is best-effort
      }
    } catch (error) {
      const payload = error.payload || {};
      const message = payload.error || payload.refusal || error.message || "the benchmark failed";
      $("benchStatus").textContent = "No measurement recorded — " + message + " (no retry was made).";
      if (!benchStatus || !benchStatus.result) {
        $("benchFoot").textContent = "Not measured — the benchmark did not complete.";
      }
    } finally {
      benchBusy = false;
      btn.textContent = "Run benchmark — 3 runs";
      btn.disabled = !(benchStatus && benchStatus.allowed);
    }
  }

  // ------------------------------------------------------------------ //
  // 11 — Local runtime: Acceptance test
  // ------------------------------------------------------------------ //

  function renderAcceptSide(data) {
    const side = $("acceptSide");
    clear(side);
    side.appendChild(el("h3", null, "Before the test"));
    const list = el("ul", "readiness");
    const addTick = (ok, title, detail) => {
      const li = el("li");
      li.appendChild(el("span", "tick" + (ok ? "" : " bad"), ok ? "✓" : "✕"));
      const body = el("span");
      body.appendChild(el("b", null, title));
      body.appendChild(el("span", null, detail));
      li.appendChild(body);
      list.appendChild(li);
    };
    addTick(Boolean(data.configured), "Runtime configured",
      data.configured
        ? "Loopback at " + (data.host_label || "127.0.0.1") + " · model " + (data.runtime_model || "—")
        : (data.runtime_notice || "No runtime configured.")
    );
    const record = data.record;
    addTick(Boolean(data.model_verified), "Model file verified",
      record
        ? record.model_name + " · " + record.quant + " · SHA-256 " + record.sha256 + " · verified " + record.verified_at_label
        : (data.model_refusal || "No verified model file — verify it in Install & wire.")
    );
    const index = data.index || {};
    addTick(Boolean(index.ready), "Document index ready",
      index.ready
        ? index.files + " files · " + index.chunks + " chunks from " + (index.folder || "the index")
        : "No folder indexed yet — index one in Document search."
    );
    side.appendChild(list);
    const note = el("div", "note-box");
    note.appendChild(el("b", null, "The console does not judge the answers."));
    note.appendChild(document.createTextNode(
      " Each question is asked once; answers, cited chunks and timings are recorded as they occurred. " +
      "An answer citing no retrieved chunk is marked UNGROUNDED; an answer that is only [n] markers with fewer than " +
      answerMinWords(data.min_answer_words) + " words of prose is marked MARKER ONLY — no answer text. " +
      "The console checks for prose plus a citation, not whether the cited passage really supports the answer. " +
      "A question whose best chunk scores below " +
      "the retrieval minimum is recorded as no supporting passage found and nothing is sent to the runtime. " +
      "The reviewer decision is recorded as \"not recorded\". The deployment record is unsigned in the public-key " +
      "sense and carries keyed authentication (HMAC-SHA256) when a record key is configured — not a public signature."
    ));
    side.appendChild(note);
    if (data.result) {
      const head = el("h3", null, "Last recorded run");
      head.style.marginTop = "14px";
      side.appendChild(head);
      const r = data.result;
      const kv = el("div", "kv tight");
      kvRows(kv, [
        ["Status", [r.status_label || r.status || "—"]],
        ["Run at", [r.run_at_label || "—"]],
        ["Index", [
          r.index ? r.index.files + " files · " + r.index.chunks + " chunks from " + (r.index.folder || "—") : "—",
        ]],
        ["Runtime", [
          ((r.runtime && r.runtime.host_label) || "—") + " · model " + ((r.runtime && r.runtime.runtime_model) || "—"),
        ]],
        ["Reviewer decision", ["not recorded — the console does not judge correctness"]],
      ]);
      side.appendChild(kv);
      const foot = el("div", "note-box");
      foot.textContent = "Saved to console/data/acceptance.json and written into the deployment record. The record is unsigned; with a record key it carries keyed authentication (HMAC-SHA256).";
      side.appendChild(foot);
    }
  }

  function renderAcceptResult(result) {
    const box = $("acceptResults");
    clear(box);
    if (!result || !result.questions || !result.questions.length) {
      box.appendChild(el("div", "empty-state",
        "No acceptance test has been run for this model. Enter three questions above and choose Run acceptance test."
      ));
      return;
    }
    box.appendChild(el("div", "docs-section-title",
      (result.status_label || "—") + (result.run_at_label ? " · " + result.run_at_label : "")
    ));
    for (const q of result.questions) {
      const gstate = q.error ? null : groundingState(q);
      const flagged = gstate === "ungrounded" || gstate === "marker_only";
      const block = el("div", "accept-block" + (q.error ? " bad" : (flagged ? " warn" : "")));
      const top = el("div", "bench-top");
      top.appendChild(el("span", "a-q", "Question " + fmtMaybe(q.n)));
      top.appendChild(pill(
        q.error
          ? (q.no_support ? "NO SUPPORT" : "✕ FAILED")
          : (gstate === "marker_only"
            ? "MARKER ONLY"
            : gstate === "ungrounded"
              ? "UNGROUNDED"
              : "✓ " + (q.seconds !== null && q.seconds !== undefined ? q.seconds + " s" : "answered")),
        q.error ? (q.no_support ? "warn" : "bad") : (flagged ? "warn" : "ok")
      ));
      block.appendChild(top);
      block.appendChild(el("div", "a-q", q.question || ""));
      if (q.error) {
        block.appendChild(el("div", "a-error",
          q.no_support ? q.error : "Recorded error: " + q.error + " — not retried."));
      } else {
        block.appendChild(el("div", "a-text", q.answer || "(empty answer)"));
        if (gstate === "marker_only") {
          block.appendChild(el("div", "a-error ungrounded",
            markerOnlyText(result.min_answer_words) + " Recorded as marker only — no answer text."));
        } else if (gstate === "ungrounded") {
          block.appendChild(el("div", "a-error ungrounded",
            "UNGROUNDED — the answer cited no retrieved chunk (no [n] marker in the answer). Recorded as ungrounded."));
        }
        const cites = q.citations || [];
        const markers = q.cited_markers || [];
        if (cites.length) {
          for (const cite of cites) {
            const used = markers.includes(cite.marker);
            block.appendChild(el("div", "a-meta",
              "[" + cite.marker + "] " + cite.file + " · lines " + fmtMaybe(cite.start_line) + "–" + fmtMaybe(cite.end_line) +
              " · " + (used ? "cited in answer" : "sent, not cited")
            ));
          }
        } else {
          block.appendChild(el("div", "a-meta", "No indexed chunk matched this question — the prompt said so."));
        }
        block.appendChild(el("div", "a-meta",
          "TTFT " + fmtMaybe(q.ttft_ms) + " ms · total " + fmtMaybe(q.total_ms) + " ms" +
          (q.completion_tokens !== null && q.completion_tokens !== undefined ? " · " + q.completion_tokens + " tokens" : "") +
          (q.decode_tps !== null && q.decode_tps !== undefined ? " · decode " + fmtNum(q.decode_tps) + " t/s" : "") +
          " · answered " + fmtMaybe(q.answered_at_label) +
          " · reviewer decision: " + (q.reviewer_decision === "not_recorded" ? "not recorded" : fmtMaybe(q.reviewer_decision))
        ));
      }
      box.appendChild(block);
    }
    if (result.note) {
      const note = el("div", "note-box");
      note.textContent = result.note;
      box.appendChild(note);
    }
  }

  async function showAcceptance() {
    const data = await api("/api/acceptance?" + runtimeParams().toString());
    acceptStatus = data;
    if (data.mode) appMode = data.mode;
    updateRuntimeChip(data);
    setBanner("acceptance", data,
      "three questions answered by the configured loopback runtime from the indexed chunks; answers citing no retrieved chunk are marked UNGROUNDED, answers that are only [n] markers with fewer than " +
      answerMinWords(data.min_answer_words) + " words of prose are marked MARKER ONLY — no answer text — the console checks for prose plus a citation, not whether the cited passage really supports the answer; questions with no supporting passage are not sent; results are saved to console/data/acceptance.json and written into the deployment record.");
    const note = $("acceptRuntimeNote");
    if (!data.configured || data.mode === "fixture") {
      note.hidden = false;
      clear(note);
      note.appendChild(el("b", null, data.configured ? "Not available —" : "Runtime —"));
      note.appendChild(document.createTextNode(" " + (
        data.runtime_notice || "No runtime configured — create console/data/runtime.json with a loopback base_url and a model id."
      )));
      if (data.mode === "fixture" && data.error) note.appendChild(document.createTextNode(" " + data.error));
    } else if (!data.ready) {
      note.hidden = false;
      clear(note);
      note.appendChild(el("b", null, "Not ready —"));
      note.appendChild(document.createTextNode(" " + (data.not_ready_reason || "the runtime, model or index is not ready.")));
    } else {
      note.hidden = true;
      clear(note);
    }
    $("acceptRun").disabled = !data.ready || acceptBusy;
    $("acceptStatusText").textContent = data.ready
      ? "Ready — model verified, index ready, 3 questions."
      : "Not ready — " + (data.not_ready_reason || "waiting for the runtime, model and index.");
    const inputs = [$("acceptQ1"), $("acceptQ2"), $("acceptQ3")];
    const saved = data.result && Array.isArray(data.result.questions) ? data.result.questions : [];
    inputs.forEach((input, index) => {
      if (document.activeElement !== input && input.value === "" && saved[index] && saved[index].question) {
        input.value = saved[index].question;
      }
    });
    renderAcceptResult(data.result);
    renderAcceptSide(data);
    $("acceptFoot").textContent = data.result
      ? (data.result.status_label || "RECORDED") +
        (data.result.run_at_label ? " — run at " + data.result.run_at_label : "") +
        " · written into the deployment record (unsigned; keyed authentication when a record key is set)"
      : "NOT RUN — no acceptance test has been run for this model.";
    updateChrome(currentRoute);
  }

  async function runAcceptance() {
    if (acceptBusy) return;
    const questions = [$("acceptQ1").value.trim(), $("acceptQ2").value.trim(), $("acceptQ3").value.trim()];
    if (questions.some((q) => !q)) {
      $("acceptStatusText").textContent = "Enter all three questions before running the test.";
      return;
    }
    if (!acceptStatus || !acceptStatus.ready) return;
    acceptBusy = true;
    const btn = $("acceptRun");
    btn.disabled = true;
    btn.textContent = "Running 3 questions…";
    $("acceptStatusText").textContent = "Running — each question is asked once; failures are recorded, not retried.";
    try {
      const data = await apiPost("/api/acceptance", {
        model: state.model,
        need: state.need,
        context: state.context,
        file: state.file,
        questions: questions,
      });
      acceptStatus = Object.assign({}, acceptStatus || {}, { result: data });
      renderAcceptResult(data);
      renderAcceptSide(acceptStatus);
      const qs = data.questions || [];
      const failed = qs.filter((q) => q.error).length;
      const markerOnlyCount = qs.filter((q) => !q.error && groundingState(q) === "marker_only").length;
      const ungroundedCount = qs.filter((q) => !q.error && groundingState(q) === "ungrounded").length;
      const reasons = [];
      if (failed) reasons.push(failed + " question(s) failed");
      if (markerOnlyCount) reasons.push(markerOnlyCount + " marker only — no answer text");
      if (ungroundedCount) reasons.push(ungroundedCount + " ungrounded");
      $("acceptStatusText").textContent = data.ok
        ? "Recorded — three answers with prose, citations and timings."
        : "Recorded incomplete — " +
          (reasons.length ? reasons.join(", ") : "not every question was answered with prose that carries a citation") +
          "; no retry was made.";
      $("acceptFoot").textContent = (data.status_label || "RECORDED") +
        (data.run_at_label ? " — run at " + data.run_at_label : "") +
        " · written into the deployment record (unsigned; keyed authentication when a record key is set)";
      try {
        const fresh = await api("/api/acceptance?" + runtimeParams().toString());
        acceptStatus = fresh;
        updateRuntimeChip(fresh);
      } catch (_refreshErr) {
        // the recorded result above is already shown; status refresh is best-effort
      }
    } catch (error) {
      const payload = error.payload || {};
      const message = payload.error || payload.refusal || error.message || "the acceptance test failed";
      $("acceptStatusText").textContent = "Not recorded — " + message + " (no retry was made).";
    } finally {
      acceptBusy = false;
      btn.textContent = "Run acceptance test";
      btn.disabled = !(acceptStatus && acceptStatus.ready);
    }
  }

  // ------------------------------------------------------------------ //
  // Records — model licence ledger
  // ------------------------------------------------------------------ //

  function renderLedger(data) {
    const summaryNode = $("ledgerSummary");
    const modelsNode = $("ledgerModels");
    const providersNode = $("ledgerProviders");
    clear(modelsNode);
    clear(providersNode);
    const s = data.summary || {};
    let summary = (s.total || 0) + " model file(s) in the catalogue · " +
      (s.restricts || 0) + " recorded as restricting commercial use · " +
      (s.does_not_restrict || 0) + " recorded as not restricting · " +
      (s.not_recorded || 0) + " not recorded" +
      (s.missing_files ? " · " + s.missing_files + " file(s) missing on disk" : "") + ".";
    const ownerFile = data.owner_file || {};
    if (ownerFile.note) summary += " " + ownerFile.note;
    if (ownerFile.error) summary += " " + ownerFile.error;
    summaryNode.textContent = summary;

    const models = data.models || [];
    if (!models.length) {
      modelsNode.appendChild(el("div", "empty-state",
        data.catalogue_error || "No model file is listed in console/data/catalogue.json."));
    }
    for (const model of models) {
      const card = el("div", "ledger-model");
      const head = el("div", "ledger-head");
      const name = el("div");
      name.appendChild(el("b", null, model.name + " · " + model.quant));
      name.appendChild(el("div", "small dim mono", model.id));
      head.appendChild(name);
      const kind = model.restriction === "restricts" ? "bad"
        : (model.restriction === "does_not_restrict" ? "ok" : "warn");
      const pillText = model.restriction === "restricts" ? "RESTRICTS COMMERCIAL USE"
        : (model.restriction === "does_not_restrict" ? "RECORDED: NO RESTRICTION" : "NOT RECORDED");
      head.appendChild(pill(pillText, kind));
      card.appendChild(head);

      const shaNodes = [el("span", "mono", model.sha256 || "— not computed")];
      if (model.sha256_matches_pin === true) shaNodes.push(" — matches the pin in pins.json");
      else if (model.sha256_matches_pin === false) shaNodes.push(" — DOES NOT match the pin in pins.json");
      const kv = el("div", "kv tight");
      kvRows(kv, [
        ["File", [model.file + (model.file_exists ? "" : " (missing on disk)")]],
        ["Size", [model.size_label || "—"]],
        ["SHA-256", shaNodes],
        ["Expected pin", [el("span", "mono", model.sha256_pin || "none in pins.json")]],
        ["Format", [model.format_detail || model.format || "—"]],
        ["Where it came from", [model.source_label || "—"]],
        ["Added", [model.added_at_label
          ? model.added_at_label + " (" + (model.added_at_source || "file modification time") + ")"
          : "— not available (file missing on disk)"]],
        ["Licence name", [model.licence_name || "Not stated"]],
        ["Terms (as recorded)", [model.terms || "— not recorded"]],
        ["Commercial use", [model.restriction_label || "Not recorded"]],
        ["Recorded by", [model.licence_source || "—"]],
      ]);
      card.appendChild(kv);
      modelsNode.appendChild(card);
    }

    const statements = data.provider_statements || {};
    const statementRows = statements.models || [];
    if (!(statements.providers || []).length) {
      providersNode.appendChild(el("div", "empty-state",
        "No provider is enabled — no provider-reported licence is shown."));
    } else if (!statementRows.length) {
      providersNode.appendChild(el("div", "empty-state",
        "A provider is enabled but no catalog is cached yet — press Refresh catalogs on the Models or Settings screen."));
    } else {
      const list = el("div", "ledger-statements");
      for (const row of statementRows) {
        const item = el("div", "ledger-statement");
        item.appendChild(el("b", null, row.model_id));
        item.appendChild(el("div", "small dim", row.provider + " — " + row.statement_label));
        item.appendChild(el("div", null, "Licence reported: " + (row.licence || "not stated")));
        list.appendChild(item);
      }
      providersNode.appendChild(list);
    }
    if (statements.notice) providersNode.appendChild(el("div", "list-note", statements.notice));
    $("ledgerFoot").textContent = data.disclaimer || "";
  }

  async function showLedger() {
    const data = await api("/api/licence-ledger");
    ledgerData = data;
    if (data.mode) appMode = data.mode;
    setBanner("ledger", data,
      "local inventory computed from console/data (catalogue.json, pins.json, model-licences.json and the model files on disk); the console does not fetch or interpret licence terms and nothing here is legal advice.");
    renderLedger(data);
    updateChrome("ledger");
  }

  // ------------------------------------------------------------------ //
  // Records — boundary proof
  // ------------------------------------------------------------------ //

  function renderBoundary(data) {
    const never = $("boundaryNever");
    const leaves = $("boundaryLeaves");
    clear(never);
    clear(leaves);
    const statements = data.statements || {};
    for (const text of statements.never_leaves || []) never.appendChild(el("li", null, text));
    for (const text of statements.leaves || []) leaves.appendChild(el("li", null, text));
    $("boundaryNote").textContent = statements.note || "";

    const providers = data.providers || {};
    let summary = (data.total_entries || 0) + " outbound request(s) logged · " +
      (data.destinations || []).length + " destination(s) · " +
      (providers.enabled || 0) + " provider(s) enabled";
    if (providers.enabled_labels && providers.enabled_labels.length) {
      summary += " (" + providers.enabled_labels.join(", ") + ")";
    }
    if (data.malformed_lines) summary += " · " + data.malformed_lines + " unreadable log line(s)";
    if (data.log_error) summary += " " + data.log_error;
    $("boundarySummary").textContent = summary + ".";

    const dests = $("boundaryDestinations");
    clear(dests);
    const destinations = data.destinations || [];
    if (!destinations.length) {
      dests.appendChild(el("div", "empty-state",
        "No outbound destination has been contacted — the egress log is empty."));
    }
    for (const dest of destinations) {
      const card = el("div", "ledger-model");
      const head = el("div", "ledger-head");
      head.appendChild(el("b", null, dest.host));
      head.appendChild(pill(dest.count + " request(s)", "acc"));
      card.appendChild(head);
      const kv = el("div", "kv tight");
      kvRows(kv, [
        ["Scheme", [dest.scheme || "https"]],
        ["Purposes", [(dest.purposes || []).join(", ") || "—"]],
        ["Providers", [(dest.providers || []).join(", ") || "—"]],
        ["First / last", [(dest.first_at_label || dest.first_at) + " → " + (dest.last_at_label || dest.last_at)]],
        ["Last request", [dest.last_method + " " + dest.scheme + " " + dest.host + dest.last_path]],
        ["Last outcome", [dest.last_outcome + (dest.last_http_status ? " (HTTP " + dest.last_http_status + ")" : "")]],
      ]);
      card.appendChild(kv);
      dests.appendChild(card);
    }

    const recentNode = $("boundaryRecent");
    const recent = data.recent || [];
    recentNode.textContent = recent.length
      ? "Most recent requests (newest first): " + recent.map((item) =>
        (item.time_label || item.time) + " · " + item.method + " " + item.host + item.path +
        " · " + (item.purpose_label || item.purpose) + " · " + item.outcome +
        (item.http_status ? " (HTTP " + item.http_status + ")" : "")
      ).join(" | ")
      : "";
    $("boundaryFoot").textContent =
      "Egress log: console/data/" + (data.log_file || "egress-log.jsonl") +
      (data.log_present ? " (present)" : " (empty — no outbound request has been made)") + ".";
  }

  async function showBoundary() {
    const data = await api("/api/boundary");
    boundaryData = data;
    if (data.mode) appMode = data.mode;
    setBanner("boundary", data,
      "read from the local append-only egress log (console/data/egress-log.jsonl) and console/data/providers.json; nothing is sent anywhere by this screen.");
    renderBoundary(data);
    const inputs = [$("boundaryQ1"), $("boundaryQ2"), $("boundaryQ3")];
    const source = [$("acceptQ1"), $("acceptQ2"), $("acceptQ3")];
    inputs.forEach((input, index) => {
      if (input.value === "" && source[index] && source[index].value.trim()) {
        input.value = source[index].value.trim();
      }
    });
    const providers = data.providers || {};
    $("boundaryAcceptStatus").textContent = providers.config_error
      ? "Provider configuration could not be read — " + providers.config_error
      : providers.enabled
        ? providers.enabled + " provider(s) enabled — disable them in console/data/providers.json to run the no-network test."
        : "All providers are disabled — ready to run the no-network test.";
    updateChrome("boundary");
  }

  async function runBoundaryAcceptance() {
    if (boundaryAcceptBusy) return;
    const questions = [
      $("boundaryQ1").value.trim(), $("boundaryQ2").value.trim(), $("boundaryQ3").value.trim(),
    ];
    if (questions.some((q) => !q)) {
      $("boundaryAcceptStatus").textContent = "Enter all three questions before running the test.";
      return;
    }
    if (!state.model) {
      $("boundaryAcceptStatus").textContent = "No model selected — pick a model and verify its file first.";
      return;
    }
    boundaryAcceptBusy = true;
    const btn = $("boundaryAcceptRun");
    btn.disabled = true;
    btn.textContent = "Running 3 questions…";
    $("boundaryAcceptStatus").textContent =
      "Running with every provider disabled — checking the egress log before and after.";
    try {
      const data = await apiPost("/api/boundary/acceptance", {
        model: state.model,
        need: state.need,
        context: state.context,
        file: state.file,
        questions: questions,
      });
      const noNet = data.no_network || {};
      const head = data.ok
        ? "RECORDED"
        : "INCOMPLETE — not every question was answered with prose that carries a citation";
      $("boundaryAcceptResult").textContent = head +
        " · providers enabled: " + (noNet.providers_enabled === undefined ? 0 : noNet.providers_enabled) +
        " · outbound requests during the run: " + (noNet.outbound_requests === undefined ? "?" : noNet.outbound_requests) +
        " (" + (noNet.verified
          ? "verified — the egress log did not grow"
          : "NOT verified — the egress log grew during the run") + "). " + (noNet.note || "");
      $("boundaryAcceptStatus").textContent = data.ok
        ? "Recorded — three answers with prose, citations and timings; no outbound request was made."
        : "Recorded incomplete — see the result below; no retry was made.";
      try {
        const fresh = await api("/api/boundary");
        boundaryData = fresh;
        setBanner("boundary", fresh,
          "read from the local append-only egress log (console/data/egress-log.jsonl) and console/data/providers.json; nothing is sent anywhere by this screen.");
        renderBoundary(fresh);
      } catch (_refreshErr) {
        // the result above is already shown; refresh is best-effort
      }
    } catch (error) {
      const payload = error.payload || {};
      const message = payload.error || payload.refusal || error.message || "the acceptance test failed";
      $("boundaryAcceptResult").textContent = "Refused — " + message;
      $("boundaryAcceptStatus").textContent = "Not recorded — " + message;
    } finally {
      boundaryAcceptBusy = false;
      btn.textContent = "Run acceptance test with all providers disabled";
      btn.disabled = false;
    }
  }

  function downloadProofPack() {
    if (!state.model) {
      $("deploymentFoot").textContent = "No model selected — nothing to pack.";
      return;
    }
    window.location.assign("/api/proof-pack?" + runtimeParams().toString());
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
    node.appendChild(el("div", "empty-state", "Could not load this screen: " + error.message + ". Is the console server still running?"));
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
      else if (route === "chat") await showChat();
      else if (route === "documents") await showDocuments();
      else if (route === "benchmark") await showBenchmark();
      else if (route === "acceptance") await showAcceptance();
      else if (route === "settings") await showSettings();
      else if (route === "ledger") await showLedger();
      else if (route === "boundary") await showBoundary();
      updateChrome(route);
    } catch (error) {
      const target = {
        need: "needCards",
        models: "modelRows",
        "check-record": "recordMain",
        install: "installLog",
        deployment: "deploymentDoc",
        home: "homeFeed",
        chat: "chatLog",
        documents: "docsIndexResult",
        benchmark: "benchResults",
        acceptance: "acceptResults",
        settings: "providersList",
        ledger: "ledgerModels",
        boundary: "boundaryDestinations",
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

    const runVerify = () => {
      const value = $("fileInput").value.trim();
      state.file = value || null;
      state.installed = false;
      saveState();
      showInstall().catch((error) => showScreenError("installLog", error));
    };
    $("verifyFile").addEventListener("click", runVerify);
    $("fileInput").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        runVerify();
      }
    });

    $("pauseInstall").addEventListener("click", () => {
      if (!$("finishInstall").disabled) return; // simulation already finished
      if ($("pauseInstall").hidden) return;
      installPaused = !installPaused;
      $("pauseInstall").textContent = installPaused ? "Resume" : "Pause";
      $("installFoot").textContent = installPaused
        ? "Paused — sample simulation"
        : "Sample simulation running…";
    });
    $("finishInstall").addEventListener("click", () => {
      if ($("finishInstall").disabled) return;
      state.installed = true;
      saveState();
      location.hash = "#/deployment";
    });

    $("proofPackBtn").addEventListener("click", downloadProofPack);
    $("exportPdf").addEventListener("click", () => { window.print(); });
    $("openConsole").addEventListener("click", () => { location.hash = "#/home"; });

    $("watchCheckNow").addEventListener("click", () => {
      runWatchCheck().catch((error) => showScreenError("homeFeed", error));
    });
    $("runtimeStartBtn").addEventListener("click", () => {
      runRuntimeControlAction("start").catch((error) => showScreenError("homeFeed", error));
    });
    $("runtimeStopBtn").addEventListener("click", () => {
      runRuntimeControlAction("stop").catch((error) => showScreenError("homeFeed", error));
    });
    $("homeChat").addEventListener("click", () => { location.hash = "#/chat"; });

    $("chatSend").addEventListener("click", () => { sendChat().catch((error) => {
      chatMessages.push({ role: "error", text: "Could not get an answer — " + error.message });
      renderChatLog();
    }); });
    $("chatInput").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        $("chatSend").click();
      }
    });
    $("chatClear").addEventListener("click", clearChat);

    $("docsIndexBtn").addEventListener("click", () => {
      indexDocuments().catch((error) => showScreenError("docsIndexResult", error));
    });
    $("docsFolderInput").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        $("docsIndexBtn").click();
      }
    });
    $("docsAsk").addEventListener("click", () => {
      askDocuments().catch((error) => showScreenError("docsAnswer", error));
    });
    $("docsQuestion").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        $("docsAsk").click();
      }
    });
    $("docsOpenChat").addEventListener("click", () => { location.hash = "#/chat"; });

    $("benchRun").addEventListener("click", () => {
      runBenchmark().catch((error) => showScreenError("benchResults", error));
    });
    $("benchOpenDeploy").addEventListener("click", () => { location.hash = "#/deployment"; });

    $("acceptRun").addEventListener("click", () => {
      runAcceptance().catch((error) => showScreenError("acceptResults", error));
    });
    $("acceptOpenDeploy").addEventListener("click", () => { location.hash = "#/deployment"; });
    $("boundaryAcceptRun").addEventListener("click", () => {
      runBoundaryAcceptance().catch((error) => showScreenError("boundaryDestinations", error));
    });

    $("refreshProviders").addEventListener("click", () => {
      refreshProviders().catch((error) => {
        if ($("remoteNote")) $("remoteNote").textContent = "Refresh failed — " + error.message;
      });
    });
    $("refreshAllProviders").addEventListener("click", () => {
      refreshProviders().catch((error) => {
        if ($("providersStatus")) $("providersStatus").textContent = "Refresh failed — " + error.message;
      });
    });

    window.addEventListener("hashchange", handleRoute);
  }

  async function boot() {
    bindEvents();
    try {
      const health = await api("/api/health");
      appVersion = health && health.version ? String(health.version) : "";
    } catch (_error) {
      appVersion = "";
    }
    try {
      needsData = await api("/api/needs");
      if (needsData.mode) appMode = needsData.mode;
    } catch (_error) {
      needsData = null;
      appMode = "unknown";
    }
    try {
      runtimeData = await api("/api/runtime");
      if (runtimeData.mode) appMode = runtimeData.mode;
      updateRuntimeChip(runtimeData);
    } catch (_error) {
      runtimeData = null;
      updateRuntimeChip(null);
    }
    await loadMachine();
    if (!location.hash) location.hash = "#/check";
    await handleRoute();
  }

  window.addEventListener("DOMContentLoaded", boot);
})();
