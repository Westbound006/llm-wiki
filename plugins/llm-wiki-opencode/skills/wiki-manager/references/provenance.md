# Source Provenance Ledger

## Locate the helper

Use the bundled `bin/llm-wiki-provenance` from the installed plugin root (it ships next to
`bin/llm-wiki`, with its stdlib-only `bin/lib/`). Claude exposes
`$CLAUDE_PLUGIN_ROOT`; Codex supplies the installed skill path, whose plugin
root is two directories above `skills/wiki/SKILL.md`; OpenCode uses its loaded
plugin path. In a source checkout, use `scripts/llm-wiki-provenance`. Examples below use the
Claude form `"${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance"`. Python 3 stdlib only.

## Why

The credibility scoring in `research-infrastructure.md` (used by `/wiki:research` Phase 2b) scores how *good* a source is. This ledger tracks a
different thing: source *identity* — whether two citations actually point at
two different sources, or the same page cited two different ways
(`https://Example.com/a/` vs `https://example.com:443/a`, a percent-encoded path
variant, a trailing slash). Without collapsing those first, an article can
read as "3 independent sources agree" when it's really one page cited three
times, which inflates the `confidence` tag beyond what the evidence supports.

The ledger is additive and non-authoritative: it never changes what an
article's `sources:` frontmatter says, and it never blocks ingestion. It
gives compile and lint a number to reason with.

## Registering a source (at ingest time)

Before writing a raw source file from a URL, register it. The same call is the
duplicate check, so run it first (a duplicate is not re-recorded: the ledger
is left unchanged and `duplicate_of` names the existing raw file):

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance" source add --wiki "$WIKI" \
  --url "$SOURCE_URL_OR_PATH" --raw "raw/articles/2026-04-04-example.md"
```

Response:

```json
{"id": "2dce0a4c5044", "normalized": "https://example.com/foo", "is_new": true, "duplicate_of": null}
```

If `is_new` is `false`, `duplicate_of` names the raw source already
registered under that normalized identity. **Stop and tell the user** before
writing a new raw file: "This looks like the same source as
`raw/articles/...` (cited as `<other URL spelling>`). Ingest anyway as a
distinct source, or skip?" Only proceed to write the duplicate raw file if
the user confirms it's genuinely a different resource (normalization is
conservative but not infallible — e.g. a paywalled mirror at a different
host is correctly treated as a different source even if it covers the same
topic).

If the user wants to keep a second raw file for the **same** resource (for
example a re-capture of the same page), record it under the existing
identity after writing it, so it never counts as extra corroboration:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance" source add --wiki "$WIKI" \
  --url "<url>" --raw "raw/<type>/<slug>.md" --link-duplicate
```

If the user says it is genuinely a different resource, do not link it.

## Checking independence (at compile / lint time)

Before finalizing an article's `confidence` tag, check how many of its cited
sources are actually distinct:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance" independence --wiki "$WIKI" \
  --raw raw/papers/a.md --raw raw/articles/b.md --raw raw/articles/c.md
```

```json
{"cited_count": 3, "independent_count": 2, "below_threshold": false, "unregistered": []}
```

Pass every path in the article's `sources:` exactly as written (repeated
entries collapse in `independent_count`; `cited_count` still counts them). If `sources:` is empty (`[]`) or missing,
run the command with **no** `--raw` at all: it returns `cited_count: 0`,
`independent_count: 0`, `below_threshold: true`. Never skip such an article —
a `high` rating with no cited sources is the clearest single-source case.
`below_threshold` is `true` whenever `independent_count < 2`.

Combine this with that credibility scoring:

- `confidence: high` requires `independent_count >= 2` (`below_threshold: false`) in addition to the
  existing credibility-score threshold. An article backed by one source cited
  three ways is single-sourced no matter how high that source scores —
  cap it at `medium`.
- If `unregistered` is non-empty, those raw paths were never run through
  `source add` (likely ingested before this ledger existed, or via a manual
  `/wiki:ingest "text"` with no URL). Treat them as their own independent
  identity — this ledger only ever *collapses* duplicates it can prove,
  never invents ones the article didn't cite — but note in the lint report
  that they're unverified so a future pass can register them retroactively
  (see "Backfilling an existing wiki" below).

## URL normalization rules

`normalize-url` collapses, in order: scheme/host case, default ports
(`:443` on https, `:80` on http), IDNA-encoding of non-ASCII hosts,
percent-encoding of *unreserved* characters only (`%7E` → `~`; `%2F` is left
alone because decoding it would change the path's segment structure), and a
single trailing slash on a non-root path. It drops plain in-page anchors
(`#section-2`) but keeps routing fragments that select a different document
inside a web app — any fragment starting with `/` or `!` or containing `/`
(Gmail `#inbox/<id>`, `#/doc/1`) — so separate emails never collapse.
`http://` and `https://` are deliberately kept as different identities (a
site can serve different content on each). Query strings are preserved as-is and not reordered — this is a deliberately
conservative normalizer that only collapses spellings that are provably the
same resource, not a general URL canonicalizer.

Non-URL sources (bare file paths, `"MANUAL"`) pass through unchanged — they
have no alternate spellings to collapse.

**Generic homepages are never registered.** A bare site root with no path,
query or routing fragment (`https://www.gedmatch.com/`, `https://you.23andme.com/`)
names a website, not a document, so it cannot prove two raw files are the same
source. `source add` returns `"generic": true` and writes nothing; backfill
counts them as `skipped_generic`; independence ignores any such entry left by
an older version. When a raw source's `source:` is a homepage, suggest
recording the specific page URL instead.

Two raw files with the *same specific* URL (two excerpts of one page, two
reports exported from one tree-person URL) are deliberately one source:
independence measures where evidence comes from, not how many files hold it.

## Ledger location

`<wiki>/.wiki-provenance/sources.json` — one entry per distinct normalized
identity, keyed by a short id derived from the identity hash. Each entry keeps
`raw_path` (first seen) and `raw_paths` (every raw file recorded for that
identity; entries written before `raw_paths` existed fall back to `raw_path`).
This is a derived cache like `.wiki-index/`, not canonical content; it can be
rebuilt with `source backfill` if it's ever lost, though history
(`first_seen`) would not be recoverable.

## Backfilling an existing wiki

Wikis ingested before the ledger existed have no `sources.json`, so every
cited raw path is `unregistered` and independence can only catch articles
that cite fewer than two raw files — not one page saved twice. Backfill
registers each `raw/**/*.md` whose frontmatter `source:` is an http(s) URL,
linking files that normalize to the same URL under one identity. Dry run
first (writes nothing), show the user the report, apply only on approval:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance" source backfill --wiki "$WIKI"
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance" source backfill --wiki "$WIKI" --apply
```

The report lists `dry_run`, `rebuild`, `previous_entries`, `scanned`, `new_identities`, `linked_duplicates`,
`already_registered`, `skipped_non_url` (e.g. `MANUAL`, Google Drive labels,
`file://` or bare paths, malformed URLs — they stay unregistered),
`skipped_generic` (homepage URLs, see above), `skipped_unreadable` (non-UTF-8
files; mention any to the user), `duplicate_group_count` and up to 50
`duplicate_groups`. Before applying, show the user each duplicate group's
shared URL with a few file titles so they can confirm the files really share
one source. Only single-line `source:` scalars are read (quotes and a trailing
` # comment` are stripped); list-form values are skipped. Backfill only writes
the ledger file under `.wiki-provenance/`; it never edits raw or wiki files, so
it is an additive write outside the transaction helper's scope. Re-running is
idempotent.

Ledgers written by v1.0.2 or earlier may hold homepage or email-collapsed
links. Rebuild them from scratch with the current rules (dry run first):

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance" source backfill --wiki "$WIKI" --rebuild
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance" source backfill --wiki "$WIKI" --rebuild --apply
```

A rebuild resets every entry's `first_seen` to the rebuild time and drops
entries whose raw file is gone or no longer has a URL `source:`.
