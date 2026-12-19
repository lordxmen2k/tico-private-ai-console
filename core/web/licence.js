/* Copyright 2026 Tico Internet LLC
   SPDX-License-Identifier: Apache-2.0 */
/* Tico Private AI Console — standalone licence page logic (offline verify API). */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  async function fetchLicence(path, options) {
    const response = await fetch(path, {
      cache: "no-store",
      credentials: "same-origin",
      ...(options || {}),
    });
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    if (!payload) throw new Error("server answered " + response.status);
    return payload;
  }

  function setText(id, value) {
    const node = $(id);
    if (node) node.textContent = value == null || value === "" ? "—" : String(value);
  }

  function setChip(licensed) {
    const dot = $("licenceDot");
    const text = $("licenceChipText");
    if (dot) {
      dot.classList.toggle("bad", !licensed);
      dot.classList.toggle("ok", licensed);
    }
    if (text) text.textContent = licensed ? "Licensed" : "Not licensed";
  }

  function render(state) {
    const licensed = Boolean(state && state.licensed);
    const licence = (state && state.licence) || null;
    setChip(licensed);

    const banner = $("licenceBanner");
    if (banner) {
      banner.classList.toggle("ok", licensed);
      banner.classList.toggle("bad", !licensed);
      if (licensed) {
        banner.textContent = "Licensed for this machine — " + (state.reason || "valid licence file.");
      } else {
        banner.textContent = "Not licensed — " + (state.reason || "no valid licence for this machine.") +
          " Every other screen and API route is refused until this machine has a valid licence.";
      }
    }

    setText("licStatus", licensed ? "Licensed" : "Not licensed");
    setText("licReason", state && state.reason);
    setText("licId", licence && licence.licence_id);
    setText("licCustomer", licence && licence.customer);
    setText("licLine", licence && licence.version_line);
    if (licence) {
      const term = licence.perpetual
        ? "Perpetual for version line " + licence.version_line
        : "Yearly — expires " + (licence.expiry_date || "unknown");
      setText("licTerm", term);
    } else {
      setText("licTerm", null);
    }
    setText("licIssued", licence && licence.issue_date);
    setText("licIssuer", licence && licence.issuer_key_id);
    setText("licConsoleVersion", state && state.console_version);
    setText("licBinding", state && state.binding_label);
    const weaker = Boolean(state && state.weaker_binding);
    setText("licWeaker", weaker ? "Yes — weaker binding" : "No");
    const weakerNote = $("weakerNote");
    if (weakerNote) weakerNote.hidden = !weaker;
    setText("machineCode", state && state.machine_code);
    const back = $("licenceBack");
    if (back) back.hidden = !licensed;
  }

  function renderError(error) {
    setChip(false);
    const banner = $("licenceBanner");
    if (banner) {
      banner.classList.add("bad");
      banner.classList.remove("ok");
      banner.textContent = "Could not read the licence status from this console (" + error.message + ").";
    }
    setText("licStatus", "Unavailable");
    setText("licReason", error.message);
  }

  async function load(force) {
    const note = $("licenceCheckNote");
    if (note && force) note.textContent = "Checking the licence file and this machine now…";
    try {
      const path = "/api/licence";
      let state;
      if (force) {
        state = await fetchLicence("/api/licence/check", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        });
      } else {
        state = await fetchLicence(path);
      }
      render(state);
      if (note) {
        note.textContent = force
          ? "Checked just now: Ed25519 signature, machine binding, version line and expiry."
          : "Verification is local: Ed25519 signature, machine binding, version line and expiry.";
      }
    } catch (error) {
      renderError(error);
    }
  }

  async function copyMachineCode() {
    const code = $("machineCode") ? $("machineCode").textContent : "";
    const hint = $("copyHint");
    if (!code || code === "—") return;
    try {
      await navigator.clipboard.writeText(code);
      if (hint) hint.textContent = "Machine code copied.";
    } catch (error) {
      if (hint) hint.textContent = "Could not copy automatically — select the code and copy it manually.";
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    const checkButton = $("licenceCheckNow");
    if (checkButton) checkButton.addEventListener("click", function () { load(true); });
    const copyButton = $("copyMachineCode");
    if (copyButton) copyButton.addEventListener("click", copyMachineCode);
    load(false);
  });
})();
