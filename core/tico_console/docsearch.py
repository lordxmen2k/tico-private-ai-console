# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.docsearch — local folder indexing and retrieval, stdlib only.

The operator points at a local folder. Only UTF-8 text files are read:

* text formats accepted: .txt .md .markdown .rst .csv .tsv .json .log
* binary formats, unknown formats, binary content (NUL bytes), non-UTF-8 text,
  empty files and files over the size limit (default 2 MB) are refused and
  listed as skipped
* nothing is written into the indexed folder; the index is saved as
  ``index.json`` inside the git-ignored data directory

Retrieval is BM25 (a normalized BM25 term score with length saturation) plus a
phrase boost for adjacent query-word pairs, over whitespace/punctuation tokens.
Limits and weights are read from ``<data_dir>/docsearch.json`` when present,
otherwise the defaults below apply. A chunk scoring below ``min_score`` is not
returned; when no chunk reaches the threshold the result says ``no_support``
and the caller must not answer from an empty context. No network, no
embeddings, no third-party libraries.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
from collections import Counter

INDEX_FILE = "index.json"
SEARCH_CONFIG_FILE = "docsearch.json"
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".log"}
BINARY_EXTENSIONS = {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".odt",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff",
    ".zip", ".gz", ".bz2", ".xz", ".7z", ".rar", ".tar", ".tgz",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".gguf", ".safetensors", ".pt",
    ".pth", ".onnx", ".pickle", ".pkl", ".npy", ".npz",
    ".mp3", ".mp4", ".wav", ".flac", ".ogg", ".avi", ".mov", ".mkv", ".webm",
    ".sqlite", ".db", ".class", ".jar", ".woff", ".woff2", ".ttf",
}
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv"}
CHUNK_CHARS = 900
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILES = 500
DEFAULT_TOP_K = 4
BM25_K1 = 1.5
BM25_B = 0.75
PHRASE_BOOST = 0.5
MIN_SCORE = 0.15

CONFIG_DEFAULTS = {
    "top_k": DEFAULT_TOP_K,
    "bm25_k1": BM25_K1,
    "bm25_b": BM25_B,
    "phrase_boost": PHRASE_BOOST,
    "min_score": MIN_SCORE,
    "chunk_chars": CHUNK_CHARS,
    "max_file_bytes": MAX_FILE_BYTES,
    "max_files": MAX_FILES,
}

# key -> (kind, minimum, maximum)
_CONFIG_LIMITS = {
    "top_k": ("int", 1, 20),
    "bm25_k1": ("float", 0.0, 5.0),
    "bm25_b": ("float", 0.0, 1.0),
    "phrase_boost": ("float", 0.0, 5.0),
    "min_score": ("float", 0.0, 10.0),
    "chunk_chars": ("int", 40, 20000),
    "max_file_bytes": ("int", 1024, 100 * 1024 * 1024),
    "max_files": ("int", 1, 100000),
}

STOPWORDS = {
    "a", "about", "after", "again", "all", "also", "am", "an", "and", "any",
    "are", "as", "at", "be", "because", "been", "before", "being", "between",
    "both", "but", "by", "can", "could", "did", "do", "does", "doing", "done",
    "each", "for", "from", "had", "has", "have", "having", "he", "her", "here",
    "hers", "him", "his", "how", "i", "if", "in", "into", "is", "it", "its",
    "just", "me", "more", "most", "my", "no", "nor", "not", "of", "off", "on",
    "once", "only", "or", "other", "our", "ours", "out", "over", "own", "same",
    "she", "should", "so", "some", "such", "than", "that", "the", "their",
    "theirs", "them", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "under", "up", "very", "was", "we", "were", "what",
    "when", "where", "which", "while", "who", "whom", "why", "will", "with",
    "would", "you", "your", "yours",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


# --------------------------------------------------------------------------- #
# Search configuration (read from the data directory, validated, defaults kept)
# --------------------------------------------------------------------------- #

def _config_label(config: dict) -> str:
    source = (
        f"config console/data/{SEARCH_CONFIG_FILE}"
        if config.get("source") == SEARCH_CONFIG_FILE
        else "config defaults"
    )
    return (
        f"BM25 (k1={config['bm25_k1']:g}, b={config['bm25_b']:g}) · "
        f"phrase boost {config['phrase_boost']:g} · "
        f"min score {config['min_score']:g} · top {config['top_k']} · {source}"
    )


def _check_value(kind: str, value, low, high):
    """Return ``(ok, coerced_value)`` for one configured limit."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False, None
    if not math.isfinite(value):
        return False, None
    if kind == "int":
        if isinstance(value, float):
            if not value.is_integer():
                return False, None
            value = int(value)
        if value < low or value > high:
            return False, None
        return True, int(value)
    value = float(value)
    if value < low or value > high:
        return False, None
    return True, value


def load_search_config(data_dir: str) -> dict:
    """Load ``<data_dir>/docsearch.json`` with defaults and validation.

    Invalid values never raise: each bad key is reported in ``warnings`` and the
    default is kept. An unreadable or malformed file is reported in
    ``config_error`` and the defaults are used.
    """
    config = dict(CONFIG_DEFAULTS)
    config["source"] = "defaults"
    config["config_file"] = SEARCH_CONFIG_FILE
    config["warnings"] = []
    config["config_error"] = None
    path = os.path.join(data_dir or "", SEARCH_CONFIG_FILE)

    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, ValueError, UnicodeDecodeError) as error:
            config["config_error"] = (
                f"Could not read console/data/{SEARCH_CONFIG_FILE}: {error} — "
                "using default retrieval limits."
            )
        else:
            if not isinstance(raw, dict):
                config["config_error"] = (
                    f"console/data/{SEARCH_CONFIG_FILE} must contain a JSON object — "
                    "using default retrieval limits."
                )
            else:
                config["source"] = SEARCH_CONFIG_FILE
                for key in sorted(raw):
                    if key not in CONFIG_DEFAULTS:
                        config["warnings"].append(
                            f"Ignored unknown key '{key}' in console/data/{SEARCH_CONFIG_FILE}."
                        )
                        continue
                    kind, low, high = _CONFIG_LIMITS[key]
                    ok, value = _check_value(kind, raw[key], low, high)
                    if ok:
                        config[key] = value
                    else:
                        config["warnings"].append(
                            f"Ignored invalid {key}={raw[key]!r} in "
                            f"console/data/{SEARCH_CONFIG_FILE} — using default "
                            f"{CONFIG_DEFAULTS[key]}."
                        )
    config["label"] = _config_label(config)
    return config


def config_public(config: dict) -> dict:
    """UI-friendly view of the resolved retrieval limits, in effect."""
    return {
        "top_k": config["top_k"],
        "bm25_k1": config["bm25_k1"],
        "bm25_b": config["bm25_b"],
        "phrase_boost": config["phrase_boost"],
        "min_score": config["min_score"],
        "chunk_chars": config["chunk_chars"],
        "max_file_bytes": config["max_file_bytes"],
        "max_files": config["max_files"],
        "source": config["source"],
        "config_file": config["config_file"],
        "warnings": list(config["warnings"]),
        "config_error": config["config_error"],
        "label": config["label"],
        "defaults": dict(CONFIG_DEFAULTS),
    }


def _resolve_limits(config: dict | None) -> dict:
    limits = dict(CONFIG_DEFAULTS)
    if isinstance(config, dict):
        for key in CONFIG_DEFAULTS:
            if key in config:
                limits[key] = config[key]
    return limits


# --------------------------------------------------------------------------- #
# Chunking + indexing
# --------------------------------------------------------------------------- #

def chunk_text(text: str, chunk_chars: int = CHUNK_CHARS) -> list[dict]:
    """Split text into line-aligned chunks of at most ``chunk_chars`` characters."""
    chunks: list[dict] = []
    current: list[str] = []
    current_chars = 0
    start_line = None
    end_line = None

    def flush() -> None:
        nonlocal current, current_chars, start_line, end_line
        if current:
            chunks.append({
                "text": "\n".join(current),
                "start_line": start_line,
                "end_line": end_line,
            })
        current = []
        current_chars = 0
        start_line = None
        end_line = None

    for line_no, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.rstrip()
        if not line.strip():
            continue
        if len(line) > chunk_chars:
            flush()
            for pos in range(0, len(line), chunk_chars):
                piece = line[pos:pos + chunk_chars]
                chunks.append({"text": piece, "start_line": line_no, "end_line": line_no})
            continue
        if current and current_chars + len(line) + 1 > chunk_chars:
            flush()
        if not current:
            start_line = line_no
        current.append(line)
        current_chars += len(line) + 1
        end_line = line_no
    flush()
    return chunks


def resolve_folder(data_dir: str, folder: str) -> str:
    raw = str(folder).strip().strip('"')
    candidate = os.path.expanduser(raw)
    if not os.path.isabs(candidate):
        candidate = os.path.join(data_dir, candidate)
    return os.path.abspath(candidate)


def index_folder(folder: str, max_files: int = MAX_FILES,
                 max_file_bytes: int = MAX_FILE_BYTES,
                 chunk_chars: int = CHUNK_CHARS) -> dict:
    """Read a folder read-only and return indexed files, skipped files and chunks."""
    root = os.path.abspath(os.path.expanduser(str(folder)))
    if not os.path.isdir(root):
        return {"ok": False, "error": f"Folder not found or not a directory: {folder}"}

    indexed: list[dict] = []
    skipped: list[dict] = []
    chunks: list[dict] = []
    inspected = 0
    limit_note_added = False
    per_file_chunks: Counter = Counter()
    sequence = 0
    total_chars = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if inspected >= max_files:
                if not limit_note_added:
                    skipped.append({
                        "file": "(remaining files)",
                        "reason": f"file limit {max_files} reached — remaining files were not inspected",
                    })
                    limit_note_added = True
                break
            inspected += 1
            if os.path.islink(full):
                skipped.append({"file": rel, "reason": "symlink skipped"})
                continue
            ext = os.path.splitext(name)[1].lower()
            try:
                size = os.path.getsize(full)
            except OSError as error:
                skipped.append({"file": rel, "reason": f"could not read: {error}"})
                continue
            if ext in BINARY_EXTENSIONS:
                skipped.append({"file": rel, "reason": "binary format refused"})
                continue
            if ext not in TEXT_EXTENSIONS:
                skipped.append({"file": rel, "reason": "unknown format refused"})
                continue
            if size == 0:
                skipped.append({"file": rel, "reason": "empty file"})
                continue
            if size > max_file_bytes:
                skipped.append({
                    "file": rel,
                    "reason": f"too large ({size:,} bytes; limit {max_file_bytes:,})",
                })
                continue
            try:
                with open(full, "rb") as handle:
                    raw = handle.read()
            except OSError as error:
                skipped.append({"file": rel, "reason": f"could not read: {error}"})
                continue
            if b"\x00" in raw:
                skipped.append({"file": rel, "reason": "binary content refused (NUL bytes)"})
                continue
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                skipped.append({"file": rel, "reason": "not UTF-8 text"})
                continue
            pieces = chunk_text(text, chunk_chars=chunk_chars)
            if not pieces:
                skipped.append({"file": rel, "reason": "no indexable text"})
                continue
            for piece in pieces:
                sequence += 1
                per_file_chunks[rel] += 1
                chunks.append({
                    "id": f"c{sequence}",
                    "file": rel,
                    "chunk": per_file_chunks[rel],
                    "start_line": piece["start_line"],
                    "end_line": piece["end_line"],
                    "chars": len(piece["text"]),
                    "text": piece["text"],
                })
            indexed.append({
                "file": rel,
                "bytes": size,
                "chars": len(text),
                "chunks": len(pieces),
            })
            total_chars += len(text)
        if limit_note_added:
            break

    return {
        "ok": True,
        "folder": root,
        "indexed": indexed,
        "skipped": skipped,
        "chunks": chunks,
        "stats": {
            "files_indexed": len(indexed),
            "files_skipped": len(skipped),
            "chunks": len(chunks),
            "chars": total_chars,
            "limit_bytes": max_file_bytes,
            "chunk_chars": chunk_chars,
            "max_files": max_files,
        },
    }


# --------------------------------------------------------------------------- #
# Index persistence (stored in the data directory only)
# --------------------------------------------------------------------------- #

def _stamp() -> tuple[str, str]:
    now = datetime.datetime.now().astimezone()
    return now.isoformat(timespec="seconds"), now.strftime("%d %b %Y, %H:%M:%S (local)")


def save_index(data_dir: str, index: dict) -> str:
    path = os.path.join(data_dir, INDEX_FILE)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(index, handle, indent=2)
    return path


def load_index(data_dir: str) -> dict | None:
    path = os.path.join(data_dir, INDEX_FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            obj = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("chunks"), list):
        return None
    return obj


def build_index(data_dir: str, folder: str, folder_label: str) -> dict:
    """Index ``folder`` using the configured limits and persist ``index.json``."""
    config = load_search_config(data_dir)
    built = index_folder(
        folder,
        max_files=config["max_files"],
        max_file_bytes=config["max_file_bytes"],
        chunk_chars=config["chunk_chars"],
    )
    if not built["ok"]:
        return built
    iso, label = _stamp()
    index = {
        "version": 1,
        "folder": built["folder"],
        "folder_label": folder_label,
        "indexed_at": iso,
        "indexed_at_label": label,
        "indexed": built["indexed"],
        "skipped": built["skipped"],
        "chunks": built["chunks"],
        "limits": {
            "chunk_chars": config["chunk_chars"],
            "max_file_bytes": config["max_file_bytes"],
            "max_files": config["max_files"],
        },
    }
    save_index(data_dir, index)
    return {**built, "folder_label": folder_label, "indexed_at": iso, "indexed_at_label": label}


def index_summary(index: dict | None) -> dict | None:
    if not isinstance(index, dict):
        return None
    indexed = index.get("indexed") if isinstance(index.get("indexed"), list) else []
    skipped = index.get("skipped") if isinstance(index.get("skipped"), list) else []
    chunks = index.get("chunks") if isinstance(index.get("chunks"), list) else []
    return {
        "folder": index.get("folder_label") or index.get("folder") or "",
        "root": index.get("folder") or "",
        "indexed_at": index.get("indexed_at"),
        "indexed_at_label": index.get("indexed_at_label"),
        "files": len(indexed),
        "chunks": len(chunks),
        "chars": sum(item.get("chars", 0) for item in indexed if isinstance(item, dict)),
        "indexed": indexed,
        "skipped": skipped,
        "skipped_count": len(skipped),
    }


# --------------------------------------------------------------------------- #
# Retrieval: BM25 + phrase boost, thresholded (stdlib only)
# --------------------------------------------------------------------------- #

def tokenize(text: str) -> list[str]:
    return [
        token for token in _TOKEN_RE.findall(str(text).lower())
        if len(token) >= 2 and token not in STOPWORDS
    ]


def search(index: dict, question: str, top_k: int | None = None,
           config: dict | None = None, min_score: float | None = None) -> dict:
    """Score chunks with BM25 + phrase boost.

    Per unique query term the normalized BM25 term score is
    ``(idf / idf_max) * tf / (tf + k1 * (1 - b + b * dl / avgdl))`` averaged over
    the unique query terms. Adjacent query-word pairs found next to each other in
    a chunk multiply the score by ``1 + phrase_boost * fraction_matched``. Chunks
    below ``min_score`` are not returned; when the best chunk is below it, the
    result is ``no_support`` with no hits.
    """
    terms = tokenize(question)
    if not terms:
        return {"ok": False, "error": "The question has no searchable words."}
    chunks = index.get("chunks") if isinstance(index, dict) else None
    if not isinstance(chunks, list) or not chunks:
        return {"ok": False, "error": "No index — index a folder first."}

    limits = _resolve_limits(config)
    k1 = float(limits["bm25_k1"])
    b = float(limits["bm25_b"])
    phrase_boost = float(limits["phrase_boost"])
    threshold = float(limits["min_score"] if min_score is None else min_score)
    limit_k = int(limits["top_k"] if top_k is None else top_k)
    limit_k = max(1, limit_k)

    rows = []
    for position, chunk in enumerate(chunks):
        if not isinstance(chunk, dict):
            continue
        tokens = tokenize(chunk.get("text") or "")
        rows.append((position, chunk, tokens, Counter(tokens)))
    if not rows:
        return {"ok": False, "error": "No index — index a folder first."}

    total = len(rows)
    unique_terms = sorted(set(terms))
    df = {
        term: sum(1 for _pos, _chunk, _tokens, counts in rows if counts.get(term, 0) > 0)
        for term in unique_terms
    }
    avgdl = sum(max(len(tokens), 1) for _p, _c, tokens, _n in rows) / max(total, 1)
    avgdl = max(avgdl, 1.0)
    idf_max = math.log(1.0 + (total - 1 + 0.5) / 1.5)
    if idf_max <= 0:
        idf_max = 1.0

    def idf(term: str) -> float:
        return math.log(1.0 + (total - df[term] + 0.5) / (df[term] + 0.5))

    bigrams = list(zip(terms, terms[1:]))
    scored = []
    for position, chunk, tokens, counts in rows:
        dl = max(len(tokens), 1)
        norm = 1.0 - b + b * (dl / avgdl)
        raw = 0.0
        for term in unique_terms:
            tf = counts.get(term, 0)
            if not tf:
                continue
            saturation = tf / (tf + k1 * norm) if (tf + k1 * norm) > 0 else 0.0
            raw += (idf(term) / idf_max) * saturation
        bm25_raw = raw / len(unique_terms)
        phrase_hits = 0
        if bigrams:
            pairs = list(zip(tokens, tokens[1:]))
            phrase_hits = sum(1 for pair in pairs if pair in set(bigrams))
        phrase_fraction = min(1.0, phrase_hits / len(bigrams)) if bigrams else 0.0
        score = bm25_raw * (1.0 + phrase_boost * phrase_fraction)
        if score > 0:
            scored.append({
                "score": score,
                "position": position,
                "chunk": chunk,
                "bm25": round(bm25_raw, 4),
                "phrase_hits": phrase_hits,
            })

    best = max((item["score"] for item in scored), default=0.0)
    best_score = round(best, 4)
    if not scored or best < threshold:
        return {
            "ok": True,
            "terms": unique_terms,
            "hits": [],
            "best_score": best_score,
            "min_score": threshold,
            "no_support": True,
        }

    scored.sort(key=lambda item: (-item["score"], item["position"]))
    hits = []
    for item in scored:
        if item["score"] < threshold:
            continue
        if len(hits) >= limit_k:
            break
        chunk = item["chunk"]
        text = str(chunk.get("text") or "")
        snippet = text[:260] + ("…" if len(text) > 260 else "")
        hits.append({
            "id": str(chunk.get("id") or ""),
            "file": str(chunk.get("file") or ""),
            "chunk": chunk.get("chunk"),
            "start_line": chunk.get("start_line"),
            "end_line": chunk.get("end_line"),
            "score": round(item["score"], 4),
            "bm25": item["bm25"],
            "phrase_hits": item["phrase_hits"],
            "snippet": snippet,
            "text": text,
        })
    return {
        "ok": True,
        "terms": unique_terms,
        "hits": hits,
        "best_score": best_score,
        "min_score": threshold,
        "no_support": False,
    }


def citations_from_hits(hits: list[dict]) -> list[dict]:
    return [
        {
            "marker": position + 1,
            "id": hit["id"],
            "file": hit["file"],
            "chunk": hit.get("chunk"),
            "start_line": hit.get("start_line"),
            "end_line": hit.get("end_line"),
            "score": hit.get("score"),
            "snippet": hit.get("snippet") or "",
        }
        for position, hit in enumerate(hits)
    ]


def build_rag_messages(question: str, hits: list[dict]) -> list[dict]:
    """Build the chat messages sent to the runtime: sources first, then the question."""
    system = (
        "You answer questions using only the numbered sources supplied in the user "
        "message. Cite every source you use with its marker, for example [1]. "
        "If the sources do not contain the answer, say so plainly and do not guess."
    )
    if hits:
        blocks = []
        for position, hit in enumerate(hits, 1):
            lines = ""
            if hit.get("start_line") is not None:
                lines = f" (lines {hit['start_line']}-{hit['end_line']})"
            blocks.append(f"[{position}] {hit['file']}{lines}:\n{hit['text']}")
        sources = "\n\n".join(blocks)
    else:
        sources = "(No matching chunks were found in the index.)"
    user = f"Sources:\n{sources}\n\nQuestion: {question}\nAnswer with citations:"
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
