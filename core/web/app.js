// Copyright 2026 Tico Internet LLC
// SPDX-License-Identifier: Apache-2.0
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);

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

  function fmtGb(value) {
    if (value === null || value === undefined) return "—";
    if (value >= 100) return Math.round(value).toLocaleString("en-US") + " GB";
    return value.toFixed(1).replace(/\.0$/, "") + " GB";
  }

  function shortGpuName(name) {
    return String(name || "").replace(/^NVIDIA\s+/i, "").replace(/^GeForce\s+/i, "");
  }

  // Appends label + value cells to a .kv grid. `nodes` may mix strings and elements.
  function addRow(parent, label, nodes) {
    parent.appendChild(el("span", "k", label));
    const value = el("span");
    for (const node of nodes) {
      if (typeof node === "string") value.appendChild(document.createTextNode(node));
      else value.appendChild(node);
    }
    parent.appendChild(value);
  }

  function bestGpu(gpus) {
    let best = null;
    for (const gpu of gpus || []) {
      if (!best || (gpu.vram_mb || 0) > (best.vram_mb || 0)) best = gpu;
    }
    return best;
  }

  function render(machine, assessment) {
    const os = machine.os || {};
    const cpu = machine.cpu || {};
    const gpus = machine.gpus || [];
    const gpu = bestGpu(gpus);
    const disks = machine.disks || [];
    const runtimes = machine.runtimes || {};

    // Topbar chips
    if (gpu) {
      $("gpuChipText").textContent = shortGpuName(gpu.name) + " · " + fmtGb(gpu.vram_gb);
      $("gpuChip").querySelector(".dot").className = "dot";
    } else {
      $("gpuChipText").textContent = "No NVIDIA GPU";
      $("gpuChip").querySelector(".dot").className = "dot warn";
    }
    $("hostChip").textContent = (machine.hostname || "this machine") + " · this machine";

    // What we found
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
      if (gpu.driver) {
        addRow(facts, "Driver", [gpu.driver + " ", pill("CUDA-capable", "ok")]);
      } else {
        addRow(facts, "Driver", ["not reported"]);
      }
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

    // Readiness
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

  function showError(message) {
    const facts = $("facts");
    clear(facts);
    facts.appendChild(el("span", "facts-error", message));
    $("verdictText").textContent = "Could not read this machine.";
  }

  let busy = false;

  async function load() {
    if (busy) return;
    busy = true;
    const button = $("rerun");
    const original = button.textContent;
    button.disabled = true;
    button.textContent = "Probing…";
    $("footNote").textContent = "Reading this machine — read-only";
    try {
      const response = await fetch("/api/machine", { cache: "no-store" });
      if (!response.ok) throw new Error("server answered " + response.status);
      const data = await response.json();
      render(data.machine || {}, data.assessment || {});
      $("footNote").textContent = "Read-only · nothing installed or changed";
    } catch (error) {
      showError("Could not read this machine: " + error.message + ". Is the console server still running?");
      $("footNote").textContent = "Probe failed — nothing was changed";
    } finally {
      button.disabled = false;
      button.textContent = original;
      busy = false;
    }
  }

  window.addEventListener("DOMContentLoaded", () => {
    $("rerun").addEventListener("click", load);
    load();
  });
})();
