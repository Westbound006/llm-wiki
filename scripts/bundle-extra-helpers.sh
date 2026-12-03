#!/usr/bin/env bash
# Copy the stdlib-only Python helpers (transactions, provenance, BM25 retrieval)
# and their shared lib/ into a plugin bin/ directory. Called by the sync scripts.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HELPERS=(llm-wiki-transaction llm-wiki-provenance llm-wiki-retrieve)

for dest in "$@"; do
  mkdir -p "$dest"
  for helper in "${HELPERS[@]}"; do
    cp "$ROOT/scripts/$helper" "$dest/$helper"
    chmod 0755 "$dest/$helper"
  done
  rm -rf "$dest/lib"
  mkdir -p "$dest/lib"
  cp "$ROOT"/scripts/lib/*.py "$dest/lib/"
done
