---
description: "Run health checks on the wiki. Find broken links, missing indexes, stale content, inconsistencies, and suggest improvements."
argument-hint: "[--fix] [--deep] [--wiki <name>] [--local]"
allowed-tools: Read, Write, Edit, Glob, Grep, Bash(ls:*), Bash(wc:*), Bash(date:*), Bash(python3:*), WebSearch
---

## Your task

First, check if a wiki exists by trying to read `~/wiki/_index.md` (global) and `.wiki/_index.md` (local).

Read the linting rules at `skills/wiki-manager/references/linting.md`. Then run health checks on the wiki.

### Resolve wiki location

1. `--local` → `.wiki/`
2. `--wiki <name>` → look up in `~/wiki/wikis.json`
3. Current directory has `.wiki/` → use it
4. Otherwise → `~/wiki/`

If wiki does not exist, stop: "No wiki found. Run `/wiki init` first."

### Parse $ARGUMENTS

- **--fix**: Automatically fix issues found (default: report only)
- **--deep**: Also use WebSearch to fact-check claims and find missing information

### Run Checks

Execute checks from `references/linting.md` in order:

#### 1. C1: Structure (Critical)
Verify all required directories and `_index.md` files exist.

#### 2. C2: Frontmatter (Critical/Warning)
Read each `.md` file's frontmatter. Check required fields exist and have valid values.

#### 3. C3: Index Consistency (Warning)
Compare actual directory contents against `_index.md` entries. Verify statistics match.

#### 4. C4: Link Integrity (Warning)
For each wiki article, extract all markdown links. Verify each resolves to an existing file. Check bidirectional "See Also" links.

#### 5. C5: Tag Hygiene (Warning)
Collect all tags across all files. Find near-duplicates. Check consistency between files and indexes.

#### 6. C6: Coverage (Suggestion)
Check that every raw source is referenced by at least one wiki article. Find orphan articles with no incoming links.

#### 7. C7: Source Independence (Warning, requires the provenance ledger)
For each `confidence: high` article, check independent source count via `scripts/llm-wiki-provenance` (see `references/provenance.md`). Flag any that are single-sourced.

#### 8. C8: Deep Checks (only if --deep)
Use WebSearch to spot-check key claims. Identify stale content. Suggest new connections and articles.

### If --fix

Read `skills/wiki-manager/references/operation-transactions.md` before fixing anything — auto-fixes edit or delete files that already exist, so they go through a transaction, not raw `Write`/`Edit`.

1. For each fixable issue, compute the fix from the rules table in `references/linting.md`. Read each target file's current content and hash it (`sha256`) as the change's `expected_sha256`.
2. Batch every fix for this lint run into one `llm-wiki.transaction.v1` bundle with `operation_type: "lint-fix"`.
3. Inspect the bundle: `python3 "$CLAUDE_PLUGIN_ROOT/scripts/llm-wiki-transaction" inspect bundle.json --wiki "$WIKI"`. If any change reports `CONTENT_HASH_MISMATCH`, re-read that file, recompute the fix, and rebuild the bundle before proceeding.
4. Apply: `python3 "$CLAUDE_PLUGIN_ROOT/scripts/llm-wiki-transaction" apply bundle.json --wiki "$WIKI" --approved-plan-sha256 "<hash from inspect>"`.
5. Report the `changed_paths` from the apply result as what was fixed.

IMPORTANT: Only auto-fix issues that have clear, unambiguous fixes (missing index entries, broken stats, etc.). Do NOT auto-fix content quality issues or rewrite articles.

### Report

Present the lint report in the format specified in `references/linting.md`. Update master `_index.md` with "Last lint" date. Append to `log.md`: `## [YYYY-MM-DD] lint | N checks, N critical, N warnings, N suggestions, N auto-fixed`
