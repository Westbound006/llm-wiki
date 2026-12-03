"""Source provenance ledger for llm-wiki.

Two problems this solves:

1. The same source can be cited under spellings that look different but are
   the same resource (http vs https, default port, trailing slash, percent-
   encoding, IDN host). Without normalizing identity first, an article can
   look "corroborated by 3 sources" when it's really the same page cited
   three ways.

2. Nothing currently counts *independent* sources per article. credibility-
   scoring.md scores source quality; this ledger tracks source *identity* and
   lets compile/lint ask "how many distinct sources actually back this
   article's confidence tag?"

Ledger lives at <wiki>/.wiki-provenance/sources.json, keyed by a short id
derived from the normalized identity so re-adding the same source is a no-op.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

_DEFAULT_PORTS = {"http": "80", "https": "443"}

_UNRESERVED = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)
_PCT_RE = re.compile(r"%([0-9A-Fa-f]{2})")


def _decode_unreserved_percents(s: str) -> str:
    """Decode only percent-triples that represent RFC 3986 unreserved
    characters (e.g. %7E -> ~). Leaves everything else -- including %2F,
    which is structurally a different path than a literal / -- untouched
    (but canonicalized to uppercase hex) so we never collapse two distinct
    resource paths into one identity."""

    def repl(m: "re.Match[str]") -> str:
        byte = int(m.group(1), 16)
        ch = chr(byte)
        return ch if ch in _UNRESERVED else "%" + m.group(1).upper()

    return _PCT_RE.sub(repl, s)


def normalize_url(url: str) -> str:
    """Collapse spellings that identify the same resource. Non-URL strings
    (bare file paths, "MANUAL") are returned unchanged after whitespace trim
    -- they have no alternate spellings to collapse."""
    url = url.strip()
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return url  # not a URL (file path, "MANUAL", etc.)

    scheme = parts.scheme.lower()

    host = parts.hostname or ""
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        host = host.lower()
    else:
        host = host.lower()

    try:
        port = parts.port
    except ValueError:
        # Malformed/out-of-range port (e.g. ":99999"). We can't safely
        # collapse this against a default port, but a bad port shouldn't
        # crash ingestion -- fall back to the raw authority string as-is.
        netloc = parts.netloc.lower()
        return urlunsplit((scheme, netloc, _decode_unreserved_percents(parts.path) or "/", parts.query, ""))

    netloc = host
    if port is not None and str(port) != _DEFAULT_PORTS.get(scheme):
        netloc = f"{host}:{port}"

    # Collapse percent-encoding of unreserved characters only (e.g. %7Euser
    # -> ~user); reserved-character encodings like %2F are left alone since
    # decoding those would change the path's segment structure.
    path = _decode_unreserved_percents(parts.path)
    if path == "":
        path = "/"
    elif path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    query = parts.query  # order-preserving; not sorted to avoid changing semantics
    return urlunsplit((scheme, netloc, path, query, ""))  # fragment dropped


def identity_hash(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def _ledger_path(wiki_root: Path) -> Path:
    d = wiki_root / ".wiki-provenance"
    d.mkdir(parents=True, exist_ok=True)
    return d / "sources.json"


def _load_ledger(wiki_root: Path) -> dict:
    path = _ledger_path(wiki_root)
    if not path.exists():
        return {"sources": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def _save_ledger(wiki_root: Path, ledger: dict) -> None:
    path = _ledger_path(wiki_root)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def add_source(wiki_root: Path, url: str, raw_path: str) -> dict:
    """Register a source. Returns {id, normalized, is_new, duplicate_of}.
    If a source with the same normalized identity was already ingested under
    a different raw_path, is_new is False and duplicate_of names it."""
    normalized = normalize_url(url)
    sid = identity_hash(normalized)
    ledger = _load_ledger(wiki_root)

    existing = ledger["sources"].get(sid)
    if existing is not None:
        return {
            "id": sid,
            "normalized": normalized,
            "is_new": False,
            "duplicate_of": existing["raw_path"],
        }

    ledger["sources"][sid] = {
        "id": sid,
        "url": url,
        "normalized": normalized,
        "raw_path": raw_path,
        "first_seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _save_ledger(wiki_root, ledger)
    return {"id": sid, "normalized": normalized, "is_new": True, "duplicate_of": None}


def list_sources(wiki_root: Path) -> list:
    ledger = _load_ledger(wiki_root)
    return sorted(ledger["sources"].values(), key=lambda s: s["first_seen"])


def independent_count(wiki_root: Path, raw_paths: list) -> dict:
    """Given a list of raw/ source paths cited by one article (its `sources:`
    frontmatter list), return how many distinct normalized source identities
    they represent. Paths not found in the ledger are counted as their own
    unique (unverified) identity so an article never scores lower than its
    face-value citation count -- the ledger only ever collapses duplicates,
    it never invents ones the article didn't cite."""
    ledger = _load_ledger(wiki_root)
    by_raw_path = {s["raw_path"]: s for s in ledger["sources"].values()}

    identities = set()
    unregistered = []
    for raw_path in raw_paths:
        source = by_raw_path.get(raw_path)
        if source is None:
            identities.add(f"unregistered:{raw_path}")
            unregistered.append(raw_path)
        else:
            identities.add(source["id"])

    return {
        "cited_count": len(raw_paths),
        "independent_count": len(identities),
        "unregistered": unregistered,
    }
