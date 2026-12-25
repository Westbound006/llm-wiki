# Operation Transactions

## Locate the helper

Use the bundled `bin/llm-wiki-transaction` from the installed plugin root (it ships next to
`bin/llm-wiki`, with its stdlib-only `bin/lib/`). Claude exposes
`$CLAUDE_PLUGIN_ROOT`; Codex supplies the installed skill path, whose plugin
root is two directories above `skills/wiki/SKILL.md`; OpenCode uses its loaded
plugin path. In a source checkout, use `scripts/llm-wiki-transaction`. Examples below use the
Claude form `"${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-transaction"`. Python 3 stdlib only.

## Why

Most wiki writes (ingest, compile new articles) are purely additive: nothing
existing is edited or removed, so a failed or interrupted write just leaves a
partial addition to clean up. A smaller set of operations can overwrite or
delete content that already exists — `lint --fix`, the Structural Guardian's
hub-integrity auto-fixes, and any future retract/fix-style command. For those,
the risk isn't "did it work" but "did it silently do the wrong thing to
existing content." Route mutations in that category through
`scripts/llm-wiki-transaction` instead of raw `Write`/`Edit`/`Bash rm`.

Purely additive writes (new raw sources, new wiki articles, new index rows)
do not need this — the transaction core exists to protect content that
already exists on disk, not to wrap every file write in ceremony.

## When to use a transaction

Use one whenever an operation will **edit or delete a file that already
exists**, especially when the operation runs with `--fix`, `--full`, or any
other flag that acts on multiple files without per-file confirmation:

- `/wiki:lint --fix` — auto-fixing indexes, tags, frontmatter
- Structural Guardian auto-fixes (see `wiki-structure.md` and `SKILL.md`) —
  in particular deleting hub-level trap directories
- Any future command that deletes a raw source or rewrites a compiled article

Do not use one for a single fresh `Write` of a brand-new file — `create`-only
bundles are supported but are rarely worth the ceremony for one file.

## The bundle format

```json
{
  "schema": "llm-wiki.transaction.v1",
  "operation_type": "lint-fix",
  "reason": "free text, optional but recommended for anything destructive",
  "changes": [
    {
      "path": "wiki/concepts/foo.md",
      "mode": "edit",
      "expected_sha256": "<sha256 of the file's current content>",
      "content": "<complete new file content>"
    },
    {
      "path": "raw/notes/stale.md",
      "mode": "delete",
      "expected_sha256": "<sha256 of the file's current content>"
    },
    {
      "path": "wiki/topics/new-topic.md",
      "mode": "create",
      "content": "<complete new file content>"
    }
  ]
}
```

Rules:

- `path` is always wiki-relative (relative to the resolved wiki root — hub,
  topic wiki, or `.wiki/`), never absolute, never containing `..`.
- `edit` and `delete` require `expected_sha256` — the SHA-256 of the file's
  *current* bytes. This is the precondition: if the file has changed since
  you read it, the transaction refuses to touch it rather than clobber a
  concurrent change.
- `create` and `edit` require `content` — the complete new file, not a diff.
- One bundle may batch multiple files (e.g. a `lint --fix` pass that touches
  five index files) — either all changes apply, or none do.

## The lifecycle

```bash
# 1. Build the bundle (read current files, compute expected_sha256, write bundle.json)

# 2. Inspect: validates every precondition, never writes anything.
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-transaction" inspect bundle.json --wiki "$WIKI"
# -> {"ok": true, "approval_sha256": "<hash>", "changes": [...]}

# 3. Review the inspect output (and the diff between old/new content) before applying.

# 4. Apply, passing back the exact approval_sha256 from inspect.
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-transaction" apply bundle.json --wiki "$WIKI" \
  --approved-plan-sha256 "<hash>"
```

**Where the approval hash comes from.** `inspect` prints one JSON object on
stdout; its `approval_sha256` field is the hash to approve and pass to `apply`.
It is printed even when `"ok": false` (exit 3), but then the plan must not be
applied: fix the reported changes and inspect again. There is no separate
approve command. Errors that stop `inspect` before validation (bad schema,
empty plan, missing bundle) go to stderr with a `code` and no hash.

`apply` re-verifies the plan hash and every file precondition immediately
before writing (closing the race between inspect and apply), writes a journal
entry to `<wiki>/.wiki-transactions/<op_id>.json` marked `pending` *before*
touching any file, then applies every change atomically (temp file + rename)
and marks the journal `applied`. Applying the identical bundle twice is a
no-op — the plan hash doubles as the operation id.

If a session is interrupted mid-apply, run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-transaction" recover --wiki "$WIKI"
```

This finds `pending` journal entries and finishes them idempotently (skipping
any file that was already written before the interruption).

## Changes that span two topic wikis

A bundle is confined to the root passed as `--wiki`. For a change that touches
two topic wikis (for example relocating an ingested note, see
`relocation.md`), root the bundle at the hub: paths start with
`topics/<slug>/`, the journal is written to `HUB/.wiki-transactions/`, and both
wikis change under one approval hash. Do not split such a change into two
bundles applied separately.

## What this does not do

This is a lighter-weight mechanism than a full database transaction log. It
does not create a Git checkpoint by itself — commit the working tree
separately if you want one. It does not handle concurrent writers to the same
wiki from two different sessions; the hash precondition will catch and refuse
a stale write, but it will not merge them.
