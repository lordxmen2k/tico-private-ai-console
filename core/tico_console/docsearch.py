# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.docsearch — local folder indexing and retrieval, stdlib only.

The operator points at a local folder. Only UTF-8 text files are read:

* text formats accepted: .txt .md .markdown .rst .csv .tsv .json .log
* binary formats, unknown formats, binary content (NUL bytes), non-UTF-8 text,
  empty files and files over 2 MB are refused and listed as skipped
* nothing is written into the indexed folder; the index is saved as
  ``index.json`` inside the git-ignored data directory

Retrieval is a small deterministic TF-IDF-style score over whitespace/punctuation
tokens. No network, no embeddings, no third-party libraries.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
from collections import Counter

INDEX_FILE = "index.json"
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
                 max_file_bytes: int = MAX_FILE_BYTES) -> dict:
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
            pieces = chunk_text(text)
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
    """Index ``folder`` and persist it as ``<data_dir>/index.json``."""
    built = index_folder(folder)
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
# Retrieval (deterministic TF-IDF-style score over chunks)
# --------------------------------------------------------------------------- #

def tokenize(text: str) -> list[str]:
    return [
        token for token in _TOKEN_RE.findall(str(text).lower())
        if len(token) >= 2 and token not in STOPWORDS
    ]


def search(index: dict, question: str, top_k: int = DEFAULT_TOP_K) -> dict:
    terms = tokenize(question)
    if not terms:
        return {"ok": False, "error": "The question has no searchable words."}
    chunks = index.get("chunks") if isinstance(index, dict) else None
    if not isinstance(chunks, list) or not chunks:
        return {"ok": False, "error": "No index — index a folder first."}

    documents = []
    for chunk in chunks:
        text = chunk.get("text") if isinstance(chunk, dict) else ""
        counts = Counter(tokenize(text or ""))
        documents.append(counts)
    total = len(chunks)
    unique_terms = sorted(set(terms))
    df = {term: sum(1 for counts in documents if counts.get(term, 0) > 0) for term in unique_terms}

    scored = []
    for position, (chunk, counts) in enumerate(zip(chunks, documents)):
        if not isinstance(chunk, dict):
            continue
        score = 0.0
        matched = 0
        for term in unique_terms:
            tf = counts.get(term, 0)
            if not tf:
                continue
            matched += 1
            idf = math.log(1.0 + total / (1.0 + df[term]))
            score += (1.0 + math.log(tf)) * idf
        if score <= 0:
            continue
        length = max(len(tokenize(chunk.get("text") or "")), 1)
        score = score / math.sqrt(length)
        scored.append((round(score, 4), position, chunk, matched))

    if not scored:
        return {"ok": True, "terms": unique_terms, "hits": []}
    scored.sort(key=lambda item: (-item[0], item[1]))
    hits = []
    for score, _position, chunk, _matched in scored[:max(1, int(top_k))]:
        text = str(chunk.get("text") or "")
        snippet = text[:260] + ("…" if len(text) > 260 else "")
        hits.append({
            "id": str(chunk.get("id") or ""),
            "file": str(chunk.get("file") or ""),
            "chunk": chunk.get("chunk"),
            "start_line": chunk.get("start_line"),
            "end_line": chunk.get("end_line"),
            "score": score,
            "snippet": snippet,
            "text": text,
        })
    return {"ok": True, "terms": unique_terms, "hits": hits}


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
