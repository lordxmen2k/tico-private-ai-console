# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.product — static product options shared by every data source.

These are the console's own options and copy (the three jobs a client can pick
from, the context-length limits). They are not client data, measurements or
fixtures: the data-source label on the screens says so.
"""

from __future__ import annotations

SOURCE_LABELS = {
    "local": "Local data · console/data",
    "fixture": "Synthetic fixture · sample_data.py (placeholder)",
    "probe": "Live probe · this machine (read-only)",
    "static": "Static console options · product copy",
}

CONTEXT = {
    "min": 2000,
    "max": 32000,
    "default": 8000,
    "step": 1000,
    "headroom_gb": 1.5,
}

NEEDS = [
    {
        "id": "chat",
        "title": "Chat",
        "badge": "",
        "badge_class": "",
        "summary": (
            "A private assistant for writing, summarising and questions. "
            "Answers stay on this machine."
        ),
        "bullets": [
            "One model, one chat window",
            "No documents wired in",
            "Fastest to set up",
        ],
        "meta": [
            {"label": "Best for", "value": "One person asking questions, drafting and summarising"},
            {"label": "Model that fits", "value": "7B–14B on the GPU — 30–50 t/s (estimate)"},
            {"label": "Typical setup", "value": "About 10 minutes after the model is on disk"},
            {"label": "Data touched", "value": "None — no folder is read or indexed"},
        ],
        "continue_enabled": True,
    },
    {
        "id": "documents",
        "title": "Ask my documents & spreadsheets",
        "badge": "SELECTED",
        "badge_class": "ok",
        "summary": (
            "Ask your own files — sales CSVs, contracts, policies. Every answer cites "
            "the file and the row or page."
        ),
        "bullets": [
            "Read-only access to one folder or CSV export",
            "Up to ~200 files / 1,000 pages",
            "Cited answers, tested on your questions",
        ],
        "meta": [
            {"label": "Best for", "value": "Sales data, policies and contracts — answers with a citation you can check"},
            {"label": "Model that fits", "value": "Largest you can run — 35B streamed from disk (estimate)"},
            {"label": "Typical setup", "value": "About 25 minutes for 200 files / 1,000 pages"},
            {"label": "Data touched", "value": "Read-only on one folder or a CSV export"},
        ],
        "continue_enabled": True,
    },
    {
        "id": "fine_tune",
        "title": "Fine-tune on my data",
        "badge": "HAND-OFF",
        "badge_class": "",
        "summary": (
            "Train the model on your own examples. We verify and prepare the base model, "
            "hand off to FineTuneKit Studio for training, and bring the result back."
        ),
        "bullets": [
            "Needs a larger GPU and a clean dataset",
            "Training runs in FineTuneKit Studio (free)",
            "Not part of this first build",
        ],
        "meta": [
            {"label": "Best for", "value": "Your own examples into a smaller, specialised model"},
            {"label": "Hardware needed", "value": "24 GB+ GPU, or a rented GPU — not this machine"},
            {"label": "Runs in", "value": "FineTuneKit Studio (free) — we verify the base model and bring the result back"},
            {"label": "Status", "value": "Hand-off — not part of this first build"},
        ],
        "continue_enabled": False,
    },
]
