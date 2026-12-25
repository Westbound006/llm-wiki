# Relocating Ingested Notes Between Topic Wikis

Use this when a raw note was **already ingested** into the wrong topic wiki and
must move to the wiki that owns it under `HUB/routing.md`. For files still in an
inbox, use the ingest review table's `move` action instead. Lint C11 only fixes
placement inside one wiki and never moves anything between wikis.

## Locate the helpers

`bin/llm-wiki` (the `relocate` subcommand) and `bin/llm-wiki-transaction` ship
in the installed plugin root. In a source checkout use `scripts/llm-wiki` and
`scripts/llm-wiki-transaction`. Examples use the Claude form
`"${CLAUDE_PLUGIN_ROOT}/bin/..."`. Python 3 stdlib only.

## What is enforced by code, and what is not

| Enforced by the helper | Depends on the agent following this file |
|---|---|
| Routing preflight must pass (same blockers as ingest); a copy approved by a `routing-shared` rule is never moved | Deciding which wiki owns a note, from `routing.md` and the files it names |
| Body bytes unchanged (checked at plan and at verify) | Holding unclear notes instead of moving them |
| Never overwrites: a same-name file at the destination stops the plan | Showing the review table and getting the owner's choice |
| Refuses a note that is still cited (`sources:` in any topic, Markdown links in any topic, wiki-links and raw `source:` fields in its own topic) | Deciding what to do with those citations (that is a research change); references the checker cannot see, such as plain-text mentions |
| One bundle rooted at HUB, so both wikis change in one approved, journaled transaction | Running `verify` after `apply` and reporting the result |
| Index links are matched decoded (`%20`, `<...>`, link titles) so an encoded row is not "missing"; only single-link rows of the note's own wiki are moved, any other index line blocks the plan | Reading only what routing needs |
| Holds a note whose body has relative links or wiki-links that would stop resolving (the body is never edited) | Deciding whether that breakage is acceptable (`--accept-broken-links`) |

## Workflow

### 1. Scan (read-only)

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki" relocate scan --hub "$HUB" --wiki <topic>
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki" relocate scan --hub "$HUB" topics/<topic>/raw/notes/<file>.md
```

It prints paths and hashes only, never note content. Exit 3 means routing is
blocked: stop, as for ingest. Per note it reports:

- `references`: compiled articles/records citing the note (`cited_by`), body
  links (`linked_from`), raw notes naming it as their source (`source_of`),
  index rows, log mentions and provenance ids.
- `source_refs`: whether `source:` / `origin-source:` are paths, whether they
  resolve now, and which topic they point into.
- `same_name_elsewhere` with `match`: `identical`, `same-body` (frontmatter
  differs) or `different`; and `identical_elsewhere` (same bytes, other name).
  Copies in other topics listed as `routing.sensitive` are shown without file
  names. The scanned topic's own note paths are shown, because the plan needs
  them. If routing is blocked (including a malformed `sensitive` list), no
  notes or names are reported at all.
- `shared`: the `routing-shared` rule in `routing.md` that approves this exact
  copy in its current wiki (and `shared_rule` on an identical copy elsewhere).
  Such a note is deliberately shared, not misplaced: classify it `shared`.
- `move_blockers`: references that a move would break.

### 2. Classify (agent, read-only)

Read `HUB/routing.md` and every file it references, then each candidate note's
frontmatter (title, tags, summary). Open the body only when the frontmatter
cannot settle ownership. Do not read other wikis' content to decide. Route by
who or what the evidence is about, never by surname, place or file name alone.

Show one table and ask once (one answer for all rows, or per row number):

`| # | Note | Current wiki | → Owning wiki | Class | Reason | Cited by | Destination clash |`

Class is `misplaced` (rules clearly give another owner), `shared` (rules allow
it in this wiki too: leave it), `correct`, or `unclear`. **Unclear notes are
held, never moved.** Actions: `relocate` (misplaced rows only), `leave`.

### 3. Plan (writes only the bundle)

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki" relocate plan --hub "$HUB" \
  topics/<from>/raw/notes/<file>.md --to <owning-topic>
```

The bundle goes to `HUB/.wiki-transactions/plans/` (or `--out`). It contains:
`create` of the note in the owning wiki, `delete` of the old copy, the folder
index rows moved, one `relocate` line appended to each wiki's `log.md` (older
log lines are history and stay), and the provenance ledger entry moved. The
processed inbox original stays where it is.

**Source paths.** A relative `source:` or `origin-source:` would resolve from
the new folder to a different file and lint would warn. The plan rewrites each
one so it names the **same file** from the new folder (for example
`../../../<from>/inbox/.processed/<file>`), checks that it resolves, and
`verify` re-checks the target's hash. Absolute, `~/`, `file://` and URL values
are untouched. A value that did not resolve before the move is left unchanged
and listed as a warning for review. A rewritten path that points into another
topic is reported, because it breaks if that wiki is later archived or renamed.
UTF-8 BOMs and CRLF line endings are kept byte for byte. A bare relative path
containing spaces is rewritten when it names a real file. A note whose
permissions are stricter than 0644 is flagged: the transaction writer creates
files as 0644, so re-apply the stricter mode after the move.

**Blocked plans (exit 3, nothing written):**

| Code | Meaning | What to do |
|---|---|---|
| `ROUTING_BLOCKED` | Preflight failed | Fix the routing blockers first |
| `SHARED_COPY` | A `routing-shared` rule approves this copy where it is | Leave it; change `routing.md` first if the approval is wrong |
| `REFERENCED` | Articles, records, outputs, raw notes, links, wiki-links or a multi-link index line still point at it | Show the citing files; the owner decides (recompile, remove the citation, or leave the note) |
| `OUTGOING_LINKS` | Relative links or wiki-links in the body would stop resolving | Hold; or `--accept-broken-links` after the owner agrees (listed as a warning) |
| `DEST_EXISTS_IDENTICAL` | Same name, same bytes at the destination | `--use-existing` keeps that copy and removes this one; or `--as <name>` |
| `DEST_EXISTS_SAME_BODY` | Same name and body, different frontmatter (fields named) | Hold; merge frontmatter by hand or keep both with `--as <name>` |
| `DEST_EXISTS_DIFFERENT` | Same name, different body | Hold; keep both with `--as <name>`. Never overwrite |

### 4. Inspect, approve, apply

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-transaction" inspect <bundle> --wiki "$HUB"
```

The approval hash is the `approval_sha256` field of the JSON that `inspect`
prints on **stdout**. There is no separate approve command. Show the owner the
plan summary and that hash; after approval:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-transaction" apply <bundle> --wiki "$HUB" \
  --approved-plan-sha256 <approval_sha256>
```

Pass `--wiki "$HUB"` (the hub, not a topic): the bundle's paths start with
`topics/`. If `inspect` reports `"ok": false`, do not apply; rebuild the plan.

### 5. Verify

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki" relocate verify <bundle> --hub "$HUB"
```

Checks: old copy gone, new copy present, body hash unchanged, rewritten source
paths resolve to the same file, destination index lists the note (decoded link
match), source indexes no longer do. Exit 1 on any failed check. Then run the
read-only `llm-wiki lint` on both wikis (never `--fix` on a live vault); index
totals are not recounted by the move.
