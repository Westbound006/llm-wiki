"""Stdlib-only BM25 retrieval over a topic wiki's compiled articles.

Derived from wiki/**/*.md into .wiki-index/bm25.json. Never touches
canonical notes -- this is a read derivation, rebuildable at any time from
the articles themselves. Used as an optional fast path for /wiki:query and
/wiki:lint coverage checks on large wikis where Grep-scanning every article
at inference time gets expensive.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
# Rough CJK block ranges (Han, Hiragana, Katakana, Hangul) -- languages that
# don't tokenize on whitespace/punctuation the way _WORD_RE assumes.
_CJK_RE = re.compile(
    r"[一-鿿぀-ゟ゠-ヿ가-힯]+"
)

K1 = 1.5
B = 0.75


def tokenize(text: str) -> list:
    tokens = []
    remainder_start = 0
    for m in _CJK_RE.finditer(text):
        # Tokenize the non-CJK stretch before this run normally.
        tokens.extend(_WORD_RE.findall(text[remainder_start : m.start()].lower()))
        run = m.group(0)
        # Bounded character bigrams -- no dictionary/segmenter available in
        # stdlib, but bigrams let queries overlap documents on shared runs.
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
        remainder_start = m.end()
    tokens.extend(_WORD_RE.findall(text[remainder_start:].lower()))
    return tokens


def _strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4 :]
    return text


def _chunk_paragraphs(text: str) -> list:
    chunks = [c.strip() for c in re.split(r"\n\s*\n", text) if c.strip()]
    return chunks


def build_index(wiki_root: Path, max_query_chars: int = 4000) -> dict:
    wiki_dir = wiki_root / "wiki"
    docs = []
    df = {}

    if wiki_dir.exists():
        for md_path in sorted(wiki_dir.rglob("*.md")):
            if md_path.name == "_index.md":
                continue
            rel_path = str(md_path.relative_to(wiki_root))
            raw_text = md_path.read_text(encoding="utf-8", errors="replace")
            body = _strip_frontmatter(raw_text)
            for i, chunk in enumerate(_chunk_paragraphs(body)):
                tokens = tokenize(chunk)
                if not tokens:
                    continue
                tf = {}
                for t in tokens:
                    tf[t] = tf.get(t, 0) + 1
                for t in tf:
                    df[t] = df.get(t, 0) + 1
                docs.append(
                    {
                        "id": f"{rel_path}#{i}",
                        "path": rel_path,
                        "chunk_index": i,
                        "len": len(tokens),
                        "tf": tf,
                        "snippet": chunk[:240],
                        "mtime": md_path.stat().st_mtime,
                    }
                )

    avgdl = sum(d["len"] for d in docs) / len(docs) if docs else 0.0
    return {
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "k1": K1,
        "b": B,
        "avgdl": avgdl,
        "n_docs": len(docs),
        "df": df,
        "docs": docs,
        "max_query_chars": max_query_chars,
    }


def _index_path(wiki_root: Path) -> Path:
    d = wiki_root / ".wiki-index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "bm25.json"


def save_index(wiki_root: Path, index: dict) -> Path:
    path = _index_path(wiki_root)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(index), encoding="utf-8")
    tmp.replace(path)
    return path


def load_index(wiki_root: Path) -> dict:
    path = _index_path(wiki_root)
    if not path.exists():
        raise FileNotFoundError(
            f"no index at {path}; run 'llm-wiki-retrieve build --wiki {wiki_root}' first"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def check_stale(wiki_root: Path, index: dict) -> list:
    """Return the list of wiki-relative paths that changed since the index
    was built, so callers can decide whether to trust results or rebuild."""
    wiki_dir = wiki_root / "wiki"
    if not wiki_dir.exists():
        return []
    indexed_mtimes = {}
    for d in index["docs"]:
        indexed_mtimes.setdefault(d["path"], d["mtime"])
    stale = set()
    seen_paths = set()
    for md_path in wiki_dir.rglob("*.md"):
        if md_path.name == "_index.md":
            continue
        rel_path = str(md_path.relative_to(wiki_root))
        seen_paths.add(rel_path)
        indexed_mtime = indexed_mtimes.get(rel_path)
        if indexed_mtime is None or md_path.stat().st_mtime > indexed_mtime:
            stale.add(rel_path)
    deleted = set(indexed_mtimes) - seen_paths
    return sorted(stale | deleted)


def query(index: dict, query_text: str, top_k: int = 8) -> dict:
    max_chars = index.get("max_query_chars", 4000)
    if len(query_text) > max_chars:
        raise ValueError(f"query exceeds max_query_chars ({max_chars})")
    if top_k < 1 or top_k > 100:
        raise ValueError("top_k must be between 1 and 100")

    q_tokens = tokenize(query_text)
    if not q_tokens:
        return {"results": []}

    n_docs = index["n_docs"]
    avgdl = index["avgdl"] or 1.0
    df = index["df"]
    k1, b = index["k1"], index["b"]

    scored = []
    for doc in index["docs"]:
        score = 0.0
        for t in set(q_tokens):
            f = doc["tf"].get(t)
            if not f:
                continue
            doc_df = df.get(t, 0)
            if doc_df == 0:
                continue
            idf = math.log(1 + (n_docs - doc_df + 0.5) / (doc_df + 0.5))
            denom = f + k1 * (1 - b + b * doc["len"] / avgdl)
            score += idf * (f * (k1 + 1)) / denom
        if score > 0:
            scored.append((score, doc))

    scored.sort(key=lambda x: x[0], reverse=True)

    # Dedupe by page: keep only the best-scoring chunk per article.
    seen_paths = set()
    results = []
    for score, doc in scored:
        if doc["path"] in seen_paths:
            continue
        seen_paths.add(doc["path"])
        results.append(
            {"path": doc["path"], "score": round(score, 4), "snippet": doc["snippet"]}
        )
        if len(results) >= top_k:
            break

    return {"results": results, "order": "bm25"}
