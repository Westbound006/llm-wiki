# Local BM25 Retrieval

## Locate the helper

Use the bundled `bin/llm-wiki-retrieve` from the installed plugin root (it ships next to
`bin/llm-wiki`, with its stdlib-only `bin/lib/`). Claude exposes
`$CLAUDE_PLUGIN_ROOT`; Codex supplies the installed skill path, whose plugin
root is two directories above `skills/wiki/SKILL.md`; OpenCode uses its loaded
plugin path. In a source checkout, use `scripts/llm-wiki-retrieve`. Examples below use the
Claude form `"${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-retrieve"`. Python 3 stdlib only.

## Why

`/wiki:query` navigates by reading `_index.md` files and following links —
that works well while a topic wiki is small. As a topic wiki (or the hub
across many topic wikis) grows, "read every index, then read 3-8 candidate
articles" starts costing real tokens on questions the index summaries don't
phrase the same way the question does. `llm-wiki-retrieve` builds a small,
deterministic, stdlib-only BM25 index over `wiki/**/*.md` as a supplementary
fast path — not a replacement for index-based navigation, and not a black
box: it always returns why it thinks something matched (score + snippet).

There is no semantic reranking in this version. Claude-obsidian's design
principle for its own reranker is worth keeping even without implementing
it: never let an optional relevance-scoring layer silently produce results
you can't explain. If reranking is ever added, it must fall back to plain
BM25 order whenever the reranker is unavailable or untrusted, exactly like
this tool already falls back to BM25-only.

## Building the index

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-retrieve" build --wiki "$WIKI"
```

Rebuild after any `compile` run that added or edited articles, or before a
`--deep` query on a wiki that hasn't been rebuilt recently. The index lives
at `<wiki>/.wiki-index/bm25.json` — a derived cache, never treated as
canonical content, safe to delete and rebuild at any time.

## Querying

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-retrieve" query --wiki "$WIKI" "how does self-attention work" --top-k 5
```

Returns up to `top-k` articles (deduped — best-scoring chunk per page, not
per chunk), each with a BM25 score and a snippet from the matched paragraph.
Results also carry a `stale_paths` list: wiki files that changed since the
index was last built. A non-empty list is not an error — the query still
returns its best-effort answer — but treat it as a signal to rebuild before
trusting the result set for anything load-bearing (a `--deep` query, a lint
coverage check).

## Where to use it

- **`/wiki:query --quick`**: run a retrieval query alongside the index scan;
  if a high-scoring result doesn't already appear among the index-navigated
  candidates, surface it as an extra candidate rather than silently dropping
  it.
- **`/wiki:query` (standard/deep)**: use retrieval to widen the candidate set
  before the "3-8 most relevant articles" selection step in
  `references/wiki-structure.md`'s query flow, especially when the question's
  wording doesn't overlap the index summaries.
- **`/wiki:lint` C6 (Coverage)**: retrieval snippets can help spot near-orphan
  articles that share vocabulary with nothing else — informational only, not
  a replacement for the existing link-based orphan check.

## Tokenization

ASCII and most alphabetic scripts tokenize on word boundaries and are
lowercased. CJK runs (Han, Hiragana, Katakana, Hangul) have no whitespace
word boundaries, so they're indexed as bounded character bigrams instead —
no dictionary or segmenter is available in the standard library, but
bigrams let a multi-character query overlap a longer document without one.
