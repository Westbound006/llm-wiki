"""Source provenance ledger for llm-wiki.

Two problems this solves:

1. The same source can be cited under spellings that look different but are
   the same resource (host case, default port, trailing slash, percent-
   encoding, IDN host). http and https are deliberately NOT merged. Without normalizing identity first, an article can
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
        return urlunsplit((scheme, netloc, _decode_unreserved_percents(parts.path) or "/", parts.query,
                           _route_fragment(parts.fragment)))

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
    return urlunsplit((scheme, netloc, path, query, _route_fragment(parts.fragment)))


def _route_fragment(fragment: str) -> str:
    """Keep a fragment only when it routes to a different document inside a
    single-page app (Gmail "#inbox/<id>", "#/path", "#!/path"). Plain in-page
    anchors ("#section-2") point into the same document and are dropped."""
    if fragment.startswith(("/", "!")) or "/" in fragment:
        return fragment
    return ""


def is_generic_url(normalized: str) -> bool:
    """True for a bare site root (no path, query or routing fragment), e.g.
    "https://www.gedmatch.com/". A homepage names a website, not a document,
    so it can never prove that two raw files are the same source."""
    parts = urlsplit(normalized)
    # "#/", "#!" and "#!/" are a hash-router's root page -- still the homepage.
    return (bool(parts.scheme) and parts.path in ("", "/") and not parts.query
            and parts.fragment in ("", "/", "!", "!/"))


def identity_hash(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def _ledger_path(wiki_root: Path) -> Path:
    return wiki_root / ".wiki-provenance" / "sources.json"


def _load_ledger(wiki_root: Path) -> dict:
    path = _ledger_path(wiki_root)
    if not path.exists():
        return {"sources": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def _save_ledger(wiki_root: Path, ledger: dict) -> None:
    path = _ledger_path(wiki_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _entry_raw_paths(entry: dict) -> list:
    """All raw paths recorded for one identity (first-seen path first)."""
    paths = list(entry.get("raw_paths") or [])
    first = entry.get("raw_path")
    if first and first not in paths:
        paths.insert(0, first)
    return paths


def add_source(wiki_root: Path, url: str, raw_path: str, link_duplicate: bool = False) -> dict:
    """Register a source. Returns {id, normalized, is_new, duplicate_of, linked}.
    If a source with the same normalized identity was already ingested under
    a different raw_path, is_new is False and duplicate_of names it. With
    link_duplicate=True the new raw_path is also recorded under that existing
    identity, so independence counting treats both files as ONE source; by
    default the ledger is left unchanged (used for the pre-write ingest check)."""
    normalized = normalize_url(url)
    sid = identity_hash(normalized)
    if is_generic_url(normalized):
        # A homepage can't identify one document; registering it would make
        # every later file from that site look like a duplicate.
        return {"id": sid, "normalized": normalized, "is_new": True, "duplicate_of": None,
                "linked": False, "generic": True}
    ledger = _load_ledger(wiki_root)

    existing = ledger["sources"].get(sid)
    if existing is not None:
        paths = _entry_raw_paths(existing)
        linked = False
        if link_duplicate and raw_path not in paths:
            existing["raw_paths"] = paths + [raw_path]
            _save_ledger(wiki_root, ledger)
            linked = True
        return {
            "id": sid,
            "normalized": normalized,
            "is_new": False,
            "duplicate_of": existing["raw_path"],
            "linked": linked or (raw_path in paths and raw_path != existing["raw_path"]),
            "generic": False,
        }

    ledger["sources"][sid] = {
        "id": sid,
        "url": url,
        "normalized": normalized,
        "raw_path": raw_path,
        "raw_paths": [raw_path],
        "first_seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _save_ledger(wiki_root, ledger)
    return {"id": sid, "normalized": normalized, "is_new": True, "duplicate_of": None, "linked": False,
            "generic": False}


_SOURCE_LINE = re.compile(r"^source:\s*(.+?)\s*$")


def _frontmatter_source(text: str):
    """Return the scalar `source:` value from a leading YAML frontmatter block,
    or None. Deliberately minimal (stdlib only): handles quoted/unquoted
    single-line scalars, which is the documented raw-source format."""
    text = text.lstrip("\ufeff")
    if not text.startswith("---"):
        return None
    lines = text.splitlines()
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = _SOURCE_LINE.match(line)
        if m:
            value = m.group(1).strip()
            if value[:1] in ("\"", "'"):
                end = value.find(value[0], 1)
                return value[1:end].strip() if end > 0 else None
            # Unquoted scalar: a YAML comment starts at " #".
            hash_at = value.find(" #")
            if hash_at >= 0:
                value = value[:hash_at]
            return value.strip() or None
    return None


def _is_web_url(value) -> bool:
    """True only for a well-formed http(s) URL with a host and no whitespace."""
    if not value or any(ch.isspace() for ch in value):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def backfill(wiki_root: Path, dry_run: bool = True, rebuild: bool = False) -> dict:
    """Register every raw/**/*.md whose frontmatter `source:` is an http(s)
    URL. Duplicates are linked to the first-seen identity. With dry_run=True
    nothing is written; the report shows what would happen."""
    raw_dir = wiki_root / "raw"
    if not raw_dir.is_dir():
        raise ValueError(f"no raw/ directory under {wiki_root}")
    ledger = _load_ledger(wiki_root)
    previous_entries = len(ledger["sources"])
    if rebuild:
        ledger = {"sources": {}}  # recompute every identity with current rules
    # Simulate on a copy so dry-run and apply report identical numbers.
    known = {sid: _entry_raw_paths(e) for sid, e in ledger["sources"].items()}
    report = {"dry_run": dry_run, "rebuild": rebuild, "previous_entries": previous_entries,
              "scanned": 0, "already_registered": 0,
              "new_identities": 0, "linked_duplicates": 0, "skipped_non_url": 0,
              "skipped_generic": 0, "skipped_unreadable": 0, "duplicate_groups": []}
    planned = []
    for path in sorted(raw_dir.rglob("*.md")):
        if path.name == "_index.md" or not path.is_file():
            continue
        if path.relative_to(raw_dir).parts[0].startswith("_"):
            continue  # owner-managed archive folder such as raw/_duplicates/
        report["scanned"] += 1
        rel = path.relative_to(wiki_root).as_posix()
        try:
            source = _frontmatter_source(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            report["skipped_unreadable"] += 1
            continue
        if not _is_web_url(source):
            report["skipped_non_url"] += 1
            continue
        try:
            normalized = normalize_url(source)
        except ValueError:
            report["skipped_non_url"] += 1
            continue
        if is_generic_url(normalized):
            report["skipped_generic"] += 1
            continue
        sid = identity_hash(normalized)
        paths = known.get(sid)
        if paths is None:
            known[sid] = [rel]
            report["new_identities"] += 1
        elif rel in paths:
            report["already_registered"] += 1
            continue
        else:
            paths.append(rel)
            report["linked_duplicates"] += 1
        planned.append((source, rel))
    report["duplicate_groups"] = [p for p in known.values() if len(p) > 1][:50]
    report["duplicate_group_count"] = sum(1 for p in known.values() if len(p) > 1)
    if not dry_run and (planned or rebuild):
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        for source, rel in planned:
            normalized = normalize_url(source)
            sid = identity_hash(normalized)
            entry = ledger["sources"].get(sid)
            if entry is None:
                ledger["sources"][sid] = {"id": sid, "url": source, "normalized": normalized,
                                          "raw_path": rel, "raw_paths": [rel], "first_seen": now}
            else:
                entry["raw_paths"] = _entry_raw_paths(entry) + [rel]
        _save_ledger(wiki_root, ledger)
    return report


def list_sources(wiki_root: Path) -> list:
    ledger = _load_ledger(wiki_root)
    return sorted(ledger["sources"].values(), key=lambda s: s["first_seen"])


# confidence: high needs at least this many independent source identities (C21).
INDEPENDENCE_THRESHOLD = 2


def independent_count(wiki_root: Path, raw_paths: list) -> dict:
    """Given a list of raw/ source paths cited by one article (its `sources:`
    frontmatter list), return how many distinct normalized source identities
    they represent. Paths not found in the ledger are counted as their own
    unique (unverified) identity so an article never scores lower than its
    face-value citation count -- the ledger only ever collapses duplicates,
    it never invents ones the article didn't cite."""
    ledger = _load_ledger(wiki_root)
    by_raw_path = {}
    for s in ledger["sources"].values():
        if is_generic_url(s.get("normalized", "")):
            continue  # legacy entry from before generic URLs were refused
        for rp in _entry_raw_paths(s):
            by_raw_path[rp] = s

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
        "below_threshold": len(identities) < INDEPENDENCE_THRESHOLD,
        "unregistered": unregistered,
    }
