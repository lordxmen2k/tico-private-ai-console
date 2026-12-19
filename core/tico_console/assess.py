# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.assess — readiness assessment from machine facts.

Pure function: takes the dict produced by :func:`probe.collect_machine` and
returns the verdict plus the copy shown on the Machine check screen. No I/O.

All speed ranges are planning estimates for a hardware class, not
measurements — the install step measures the real machine (``measured=False``).
The thresholds are product rules, kept simple and documented in README.md.
"""

from __future__ import annotations

from .probe import scope_from_machine

READY_MIN_VRAM_MB = 6000          # below this a GPU cannot serve useful models
READY_MEDIUM_VRAM_MB = 10000      # 10 GB+: 7B-14B fully on GPU
READY_LARGE_VRAM_MB = 16000       # 16 GB+: 14B-32B fully on GPU
PARTIAL_MIN_VRAM_MB = 4000        # 4-6 GB: small models only
CPU_ONLY_MIN_RAM_GB = 16          # no usable GPU: 16 GB+ RAM runs small models on CPU

BASIS = (
    "Planning estimates for this hardware class — not a measurement. "
    "The install step measures your machine."
)

_VERDICT_CLASS = {"ready": "ok", "partial": "warn", "not_ready": "bad", "unsupported": "muted"}

_TIERS = {
    "large": {
        "headline": (
            "This machine runs 14B–32B models fully on the GPU. Larger "
            "mixture-of-experts models run by streaming from disk."
        ),
        "lines": [
            ("Chat", "14B–32B models fully on the GPU · replies feel instant"),
            ("Ask your documents", "up to 1,000 pages indexed locally · answers in a few seconds"),
            ("Streamed models", "larger mixture-of-experts models read from disk"),
            ("Fine-tuning", "small LoRA runs fit at 24 GB+ — hand off to FineTuneKit Studio"),
        ],
    },
    "medium": {
        "headline": (
            "This machine runs 7B–14B models fully on the GPU at roughly 30–50 tokens/s. "
            "27B–35B mixture-of-experts models run by streaming from disk at roughly "
            "12–35 tokens/s."
        ),
        "lines": [
            ("Chat", "7B–14B models fully on the GPU · about 30–50 tokens/s"),
            ("Ask your documents", "up to 200 files / 1,000 pages indexed locally · answers in 2–4 s"),
            ("Streamed models", "27B–35B mixture-of-experts read from disk · 12–35 tokens/s on a 12 GB card"),
            ("Fine-tuning", "not on this GPU — needs 24 GB+ · hand-off option only"),
        ],
    },
    "small": {
        "headline": (
            "This machine runs 4B–8B models fully on the GPU. 14B models fit with "
            "partial offload; larger mixture-of-experts models stream from disk."
        ),
        "lines": [
            ("Chat", "4B–8B models fully on the GPU"),
            ("Ask your documents", "up to 200 files / 1,000 pages indexed locally"),
            ("Larger models", "14B fits with partial offload · larger mixture-of-experts stream from disk"),
            ("Fine-tuning", "not on this GPU — needs 24 GB+ · hand-off option only"),
        ],
    },
    "small_gpu": {
        "headline": (
            "This machine runs 3B–8B models on the GPU at short context. Larger "
            "models run partially on the CPU or stream from disk — noticeably slower."
        ),
        "lines": [
            ("Chat", "3B–8B models on the GPU at short context"),
            ("Ask your documents", "small document sets (tens of files)"),
            ("Larger models", "run on the CPU or stream from disk — noticeably slower"),
            ("Fine-tuning", "not on this GPU"),
        ],
    },
    "cpu": {
        "headline": (
            "No usable GPU was found. Models run on the CPU: 3B–8B models "
            "work with 16 GB+ of system memory, but answers are slow."
        ),
        "lines": [
            ("Chat", "small models (3B–8B) run on the CPU — slow but private"),
            ("Ask your documents", "possible for small sets · indexing takes longer"),
            ("Upgrade", "a GPU with 8 GB+ VRAM makes this dramatically faster"),
            ("Fine-tuning", "not on the CPU"),
        ],
    },
    "unsupported": {
        "headline": (
            "This operating system is not supported in this build — the console "
            "reads Contoso OS and OpenOS machines only."
        ),
        "lines": [],
    },
    "not_ready": {
        "headline": (
            "This machine does not meet the minimum for local AI: a GPU "
            "with 6 GB+ of VRAM, or 16 GB+ of system memory to run on the CPU."
        ),
        "lines": [
            ("Minimum", "GPU with 6 GB+ VRAM, or 16 GB+ of system memory"),
        ],
    },
}


def _fmt_gpu_gb(vram_mb: int | None) -> str:
    gb = (vram_mb or 0) / 1024
    if gb <= 0:
        return "none"
    if gb >= 4:
        return f"{round(gb):,} GB"
    return f"{gb:.1f} GB"


def _mount_label(mount: str) -> str:
    """``D:\\`` -> ``D:``; ``/`` stays ``/``."""
    if len(mount) >= 2 and mount[1] == ":":
        return mount[:2]
    return mount


def _tiles(ram_gb: float, vram_mb: int, target: dict | None,
           container: bool = False) -> list[dict]:
    suffix = " · container view" if container else ""
    tiles = [
        {"value": _fmt_gpu_gb(vram_mb) if vram_mb else "none",
         "label": "GPU memory" + suffix},
        {"value": f"{round(ram_gb):,} GB" if ram_gb else "—",
         "label": "System RAM" + suffix},
    ]
    if target is not None:
        tiles.append({
            "value": f"{round(target.get('free_gb') or 0):,} GB",
            "label": f"Free disk on {_mount_label(str(target.get('mount', '?')))}{suffix}",
        })
    else:
        tiles.append({"value": "—", "label": "Free disk" + suffix})
    return tiles


def _container_headline(text: str) -> str:
    rewritten = str(text or "").replace("This machine", "This container").replace(
        "this machine", "this container"
    )
    return (
        "Container only — " + rewritten +
        " These facts describe the container, not the host machine."
    )


def _container_lines(lines) -> list[tuple[str, str]]:
    """Scope every advice line to the container; never advise a hardware upgrade."""
    out: list[tuple[str, str]] = []
    for key, value in lines:
        if key.lower() == "upgrade":
            out.append((
                "Hardware note",
                "Not assessed from inside the container — check the host's GPU "
                "before any hardware decision (container only)",
            ))
        else:
            out.append((key, value + " — container only"))
    out.append((
        "Scope",
        "Applies to the container only — machine ID, GPU, storage, CPU, memory and "
        "runtimes are the container's view, not the host machine.",
    ))
    return out


def assess(machine: dict) -> dict:
    """Turn a machine snapshot into the Machine check verdict and copy."""
    machine = machine or {}
    scope = scope_from_machine(machine)
    in_container = scope["kind"] == "container"
    gpus = machine.get("gpus") or []
    best_gpu = max(gpus, key=lambda g: g.get("vram_mb") or 0) if gpus else None
    vram_mb = int((best_gpu or {}).get("vram_mb") or 0)
    ram_gb = float(machine.get("memory_gb") or 0.0)
    disks = machine.get("disks") or []
    target = max(disks, key=lambda d: d.get("free_gb") or 0) if disks else None
    supported = machine.get("supported") is True

    if not supported:
        verdict, tier = "unsupported", "unsupported"
    elif vram_mb >= READY_LARGE_VRAM_MB:
        verdict, tier = "ready", "large"
    elif vram_mb >= READY_MEDIUM_VRAM_MB:
        verdict, tier = "ready", "medium"
    elif vram_mb >= READY_MIN_VRAM_MB:
        verdict, tier = "ready", "small"
    elif vram_mb >= PARTIAL_MIN_VRAM_MB:
        verdict, tier = "partial", "small_gpu"
    elif ram_gb >= CPU_ONLY_MIN_RAM_GB:
        verdict, tier = "partial", "cpu"
    else:
        verdict, tier = "not_ready", "not_ready"

    copy = _TIERS[tier]
    label = {
        "ready": "READY",
        "partial": "PARTIAL",
        "not_ready": "NOT READY",
        "unsupported": "UNSUPPORTED",
    }[verdict]
    headline = copy["headline"]
    line_pairs = list(copy["lines"])
    basis = BASIS
    if in_container:
        label = label + " · CONTAINER ONLY"
        headline = _container_headline(headline)
        line_pairs = _container_lines(line_pairs)
        basis = (
            "Container only — " + BASIS +
            " These facts describe the container, not the host machine."
        )
    return {
        "verdict": verdict,
        "label": label,
        "badge_class": _VERDICT_CLASS[verdict],
        "tier": tier,
        "headline": headline,
        "tiles": _tiles(ram_gb, vram_mb, target, container=in_container),
        "lines": [{"key": k, "value": v} for k, v in line_pairs],
        "basis": basis,
        "scope": scope,
        "scope_warning": scope["warning"],
        "measured": False,
    }
