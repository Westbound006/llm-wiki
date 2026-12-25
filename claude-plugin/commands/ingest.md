---
description: "Ingest source material into an active wiki. Accepts URLs, file paths, PDFs, freeform text, or processes the inbox. Supports tweets via Grok MCP."
argument-hint: "<url|filepath|\"text\"> [--type articles|papers|repos|notes|data] [--raw-subdir <path>] [--title \"Title\"] [--inbox] [--wiki <name>] [--local] [--auto-classify] [--new-topic <name>] [--project <slug>] [--include-archived] [--relocate [--wiki <name>] [<raw-note>…]]"
allowed-tools: Read, Write, Edit, Glob, Grep, Bash(ls:*), Bash(wc:*), Bash(date:*), Bash(mv:*), Bash(mkdir:*), Bash(basename:*), Bash(file:*), Bash(curl:*), Bash(mktemp:*), Bash(rm:*), Bash(pdftotext:*), Bash(python3:*), Bash(${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance:*), WebFetch, WebSearch
---

## Your task

**Resolve the wiki.** Do NOT search the filesystem or read reference files — follow these steps:
1. Read `$HOME/.config/llm-wiki/config.json`. If it has `hub_path`, expand leading `~` only (not tildes in `com~apple~CloudDocs`) and prefer that path; use `resolved_path` only as a fallback cache when the expanded `hub_path` is unavailable and `resolved_path` is initialized. If config has only `resolved_path`, use it. If the configured path can be statted but reading `wikis.json` or listing `topics/` fails with `Operation not permitted`, stop and ask the user to grant Full Disk Access/iCloud Drive access to the launcher; do not fall back to `~/wiki` or `resolved_path`. Do not write machine-specific `resolved_path` into shared configs.
2. If no config → read `$HOME/wiki/_index.md`. If it exists → HUB = `$HOME/wiki`. If nothing found, ask the user where to create the wiki.
3. **Wiki location** (first match): `--local` → `.wiki/` in CWD; `--wiki <name>` → `HUB/wikis.json` lookup with portable path resolution (`<HUB>`, `~`, absolute, or HUB-relative); if the registry path is stale, fall back to `HUB/topics/<name>`; CWD has `.wiki/` → use it; else → HUB.
4. Read `<wiki>/_index.md` to verify. If missing and `--new-topic <name>` is set → create the topic wiki (see below). If missing and no `--new-topic` → stop with "No wiki found. Use `--new-topic <name>` to create one, or run `/wiki init` first."

Read the ingestion protocol at `skills/wiki-manager/references/ingestion.md` and the structure spec at `skills/wiki-manager/references/wiki-structure.md`. Then ingest source material.

### Collection handoff

If the user is trying to import a bounded upstream corpus rather than one source
item, stop and hand off to `/wiki:ingest-collection` with the same wiki flags.
Signals include: "import wiki", "mirror wiki", "bulk ingest", "ingest
collection", "ingest repo", "import repo", "split CSV into messages", "Wayback
snapshots", MediaWiki dumps (`.xml`, `.xml.bz2`, `.xml.gz`), MediaWiki
`api.php`, CDX API URLs, or a GitHub/GitLab repo plus words like "all", "docs",
"BIPs", "wiki", or "collection".

Do not reduce a collection to the repository README or one fetched web page.
Collection imports need a manifest plus one raw child source per upstream
page/spec/proposal.

### Inventory and dataset awareness

If the user asks to "track", "watch", "keep inventory", "candidate", "queue",
or "decide later" instead of ingesting now, stop and hand off to
`/wiki:inventory`. A durable candidate record is better than ingesting a source
the user has not accepted.

If the source is a large dataset, archive, compressed dump, database, or
query-oriented corpus, stop and hand off to `/wiki:dataset` or
`/wiki:ingest-collection` as appropriate. Do not squeeze large data into
`raw/data/` because it is technically readable.

After a successful ingest, check active inventory records by title/source when
cheap. If a matching record exists, report the suggested linkage and status
change (`sources:` add raw path, maybe status `ingested`) instead of silently
leaving the tracking state stale.

### Archive awareness

Do not ingest into archived topic wikis by default. If `--wiki <name>` resolves
to `status: archived` or a path under `topics/.archive/`, stop and ask the user
to restore it with `/wiki:archive restore <name>` or rerun with
`--include-archived`. If the user explicitly includes archived content, write
only inside that archived topic path and keep the topic archived.

### `--new-topic` branch

When `--new-topic` is set, override the standard resolution:
1. Derive a slug from the topic name: lowercase, hyphens, no special chars, max 40 chars
2. If HUB doesn't exist, create it (wikis.json + _index.md + log.md + topics/)
3. Create the new topic wiki at `HUB/topics/<slug>/` following the full init protocol (directory structure, .obsidian/, empty _index.md files, config.md, log.md)
4. Register in `HUB/wikis.json` using a portable relative path (`topics/<slug>`) and update hub `_index.md`
5. Target this new wiki for ingestion

### `--project <slug>` flag

**--project <slug>**: Tag the ingested source with `project: <slug>` frontmatter. The raw file still lands in the normal `raw/<type>/` location (sources are shared across projects by design). The project tagging propagates later when sources are compiled into wiki articles. See `references/projects.md`.

If `--project <slug>` is set, verify the project exists at `<wiki-root>/output/projects/<slug>/WHY.md`. If not, fail early: `Project "<slug>" does not exist. Create it first with /wiki:project new <slug> "goal".`

There is no ambient project focus — pass `--project` explicitly when you want project scope. The focus-session mechanism (`.wiki-session.json`) was removed in the v0.2 projects simplification; see `references/projects.md` § "Focus" for the rationale.

### Parse $ARGUMENTS

- **--new-topic <name>**: Create a new topic wiki and ingest the source into it. Works from any directory. Derives the wiki slug from the name (e.g., "knives" → `knives`, "machine learning" → `machine-learning`).
- **--inbox**: Process all files in the wiki's `inbox/` directory. Every processed file is moved to `inbox/.processed/` — never deleted, unconditionally, no flag needed.
- **--type**: Force source type (articles, papers, repos, notes, data). Default: auto-detect.
- **--raw-subdir <path>**: Place the source in an optional namespace below its
  type, such as `--type articles --raw-subdir news/daily`. Reject absolute
  paths, `.`/`..`, hidden segments, and paths whose first segment repeats or
  changes the type. Create `_index.md` in every new namespace directory. The
  source frontmatter `type` remains the top-level raw type.
- **--title**: Override extracted title
- **--auto-classify**: For single items, classify into the best-matching topic wiki instead of requiring `--wiki`. Always active for `--inbox` when no `--wiki` is set.
- **--include-archived**: Explicitly allow ingestion into an archived target
  wiki. Not used for auto-classification.
- **--relocate**: Do not ingest. Find notes that were already ingested into the wrong topic wiki and move approved ones to their owning wiki. Follow `skills/wiki-manager/references/relocation.md` (read-only scan, review table, hash-verified hub transaction, verify). With `--wiki <name>`, scan that topic; with raw note paths, scan only those.
- **Source**: Everything else — URL (starts with http), file path (contains / or .), or quoted freeform text

### If --inbox

Follow the inbox processing protocol from `references/ingestion.md`:

1. Scan `inbox/` for files (exclude `.processed/` and hidden files)
2. If empty, report: "Inbox is empty. Drop files into `<wiki-path>/inbox/` and run again."
3. Process each file according to its type
4. Move each processed file to `inbox/.processed/`. Always a move, never a delete, no flag required — the original stays recoverable there if extraction or classification was wrong.
5. Update all indexes
6. Report summary
7. If 5+ items processed, suggest compilation

### If URL source

1. Detect X.com/Twitter URLs (`x.com/*/status/*` or `twitter.com/*/status/*`):
   - **Grok MCP** (preferred): Check for `mcp__grok__*` tools. If available, use to fetch tweet. See [ask-grok-mcp](https://github.com/nvk/ask-grok-mcp).
   - **FxTwitter**: Rewrite URL → `https://api.fxtwitter.com/user/status/ID`, WebFetch for JSON.
   - **VxTwitter**: Rewrite URL → `https://api.vxtwitter.com/user/status/ID`, WebFetch for JSON.
   - **Direct WebFetch**: Last resort, often blocked by login wall.
   - Full fallback chain details in `references/ingestion.md`.
   - Type: notes (unless overridden)

2. Detect GitHub URLs (`github.com/*`):
   - Use WebFetch with repo-specific extraction prompt
   - Type: repos (unless overridden)

3. Detect PDF URLs (`.pdf` extension or PDF content type):
   - Download to a temporary file
   - Extract to markdown with the PDF file ingestion flow in `references/ingestion.md`
   - Type: papers by default, unless overridden or clearly a legal/regulatory article

4. All other URLs:
   - Use WebFetch to extract article content
   - Auto-detect type from URL patterns (arxiv → papers, etc.)

### If file path source

1. Read the file
2. Auto-detect type from extension and content
3. For `.pdf`, extract to markdown. Try `pdftotext -layout` only if it works;
   otherwise create a temporary Python venv and use a PDF library such as
   `pypdf` or `pymupdf`. If the PDF is image-only and no OCR path is available,
   write a metadata stub with `extraction_status: ocr-needed`.
4. For structured data (.json, .csv), describe schema + sample for a single
   data source. If the user wants per-message markdown, hand off to
   `/wiki:ingest-collection --adapter csv-messages`.

### If quoted text source

1. Use the text as-is
2. Type: notes (unless overridden)
3. Derive title from first sentence if --title not provided

### Hub routing rules (`HUB/routing.md`, optional)

`HUB/routing.md` holds the owner's routing rules. It should contain routing
decisions only and point to the files that define ownership (for example a
person-and-kit registry) rather than copying them. Routing is **required**
when `HUB/wikis.json` contains `"routing": {"required": true}`; otherwise it
applies only when the file exists.

**Preflight (enforced by the helper, run before reading any item):**

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki" route-preflight --hub "$HUB" --target <wiki> <inbox files…>
```

Pass `--target` with the wiki the items are meant for (the `--wiki` value, or
the owning wiki once routing has decided it; rerun the preflight for that
wiki before ingesting if it changed). It checks that `wikis.json` is valid,
that the rules file (if present, or if required) is a readable, non-empty
file, that every file the rules reference is readable, that any
`routing-shared` rules are well formed, and that each item is readable. It
then gives every item a `class`:

| `class` | Meaning | What happens |
|---|---|---|
| `duplicate` | A byte-identical copy exists under `HUB/topics/` (or in the same batch) and no sharing rule allows it next to `--target` | Not ingested; review table default `leave` |
| `possible-duplicate` | Not byte-identical, but every text unit of the item is already in an existing raw or inbox file (same text with new frontmatter, or a subset) | Not ingested; review table default `leave`; never deleted or archived on this signal alone |
| `shared-allowed` | Its only identical copies are ones a `routing-shared` rule allows alongside `--target` | May be ingested into `--target`; record it as deliberate sharing (below) |
| `related` | Overlaps an existing file but has units the existing file lacks (`units_only_in_item` > 0) | Not a duplicate: preserve it. Ingest normally if routing allows, and record the overlap (below) |
| `new` | None of the above | Normal routing |

Each item also says whether it was `screened` for similarity. Items that
could not be screened (binary, not UTF-8 or UTF-16 text, or over 5 MB) show
`"screened": false` and a `not_screened_reason`; put that reason in the
review table, because a `new` class for them means only "no exact copy".
For large batches pass the paths with `--items-from <file>` (one path per
line) so every item is compared with every other in one run.

It prints paths, hashes and counts only, never content; for topics listed in
`"routing": {"sensitive": [...]}` it withholds file names and shows only the
topic and folder.

**Similarity is a screening signal, not proof.** The screen compares text in
turn or paragraph units (frontmatter removed, case and spacing normalised; a
line starting with a timestamp, `Speaker:` label or heading starts a new
unit, so speaker and timestamp stay part of the unit). It never pairs files
by name. A changed speaker, timestamp or wording makes a unit differ, so the
item counts as `related`, never as a duplicate. Treat each `similar` entry
as a reason to look, and keep differences in timestamps, speakers,
attachments and source metadata. Never discard a later export because it
resembles an earlier one, and record the basis for every duplicate decision
in the log.

**Sharing a note between wikis on purpose.** The owner allows specific
copies in several wikis with a fenced block in `routing.md`:

````markdown
```routing-shared
[
  {"id": "practitioner-letters",
   "wikis": ["diary", "casework"],
   "files": ["raw/notes/*-practitioner-letter.md"],
   "sha256": []}
]
```
````

The fence must start at the beginning of a line as ```` ```routing-shared ````
and close with ```` ``` ```` on its own line; any other `routing-shared`
fence blocks routing. `wikis` names two or more topics from `wikis.json`.
`files` holds topic-relative paths or globs that name the existing copies
(`*` matches within one folder level only, and the file-name part may not be
wildcards alone, so `raw/*/*` is refused), `sha256` holds
exact file hashes, and a rule needs at least one of the two. A copy is
accepted only when it is byte-identical, sits in one of the rule's wikis,
`--target` is another of them, and the rule names that copy. Every other
identical copy is still a duplicate. A malformed block blocks routing. When
a `shared-allowed` item is ingested, add `shared_rule: <id>` and
`shared_with: [<wiki>, …]` to its raw frontmatter and log
`shared copy (rule <id>)` in the target wiki's `log.md`. For a `related`
item, add `related_sources:` with the paths the preflight listed (names
withheld for sensitive topics stay withheld) and mention the overlap
counts in the log.

- Exit code **3** / `"status": "blocked"` → **stop. Ingest nothing**, show the
  blockers, and ask the owner to fix them. Never fall back to guessing from
  `config.md` scopes when routing is required or the rules file exists.
- **Any other failure of the preflight itself** (helper missing, Python
  missing, a traceback, a non-zero exit other than 3, or output that is not
  JSON) → treat exactly as blocked.
- An item whose `class` is `duplicate` or `possible-duplicate` → **do not
  ingest it**. List it in the review table with the locations and the
  preflight's verdict, default choice `leave`.

What the preflight does **not** check (so the model must still apply the
rules): references written other than as `~/…` or absolute paths (wrap paths
containing spaces in backticks); whether the rules are complete or consistent;
whether two similar files are really the same evidence (the unit screen
only flags candidates; binary files such as PDFs and images get only the
byte-identical check; the provenance ledger in step 2 of "For all sources"
covers URL duplicates); whether the owner's `routing-shared` rules are the
right ones; and URL or freeform-text items, which are not files.

**Applying the rules (followed by the model, not enforced by code):**

- Read `HUB/routing.md` in full and every file it references. These take
  precedence over `config.md` scope lines.
- **Read only what routing needs:** the item itself, the rules files, and each
  candidate topic wiki's `config.md` scope lines. Do not open other topic
  wikis' `raw/`, `wiki/` or `inbox/` content to decide routing. Owner privacy
  rules (for example a rule that some wikis must never enter a git repository
  with a remote) still apply in full.
- Classify every item as **owned** (rules clearly give one owning wiki),
  **shared** (rules explicitly allow the item in a named set of wikis), or
  **unclear** (the rules do not cover it, two rules conflict and the rules do
  not say which wins, or identity is uncertain, e.g. two people with the same
  name and no distinguishing date).
- **Unclear items are never ingested.** They stay untouched in the inbox and go
  in the review table with the reason. Do not ingest first and correct later.

### Scope guard and review table

Applies to every hub ingest when routing is active, with or without `--wiki`.
It does not apply to `--local` (a single project-local wiki with no hub
routing).
Before writing anything, show one table:
`| # | Title | Requested wiki | → Owning wiki | Class | Reason |`, where Class
is owned / shared / unclear / duplicate / possible-duplicate / related. Then ask once, accepting one answer
for all rows or a choice per row number:

- `ingest` — ingest the row into its owning wiki. For `shared`, ingest into
  the requested wiki only if it is one of the allowed wikis; otherwise ask the
  owner which allowed wiki to use. Not offered for `unclear` or `duplicate`
  rows until the owner names the target wiki; a duplicate then still goes
  through the provenance duplicate prompt in "For all sources" step 2.
  `possible-duplicate` rows are treated like `duplicate` rows.
- `move` — for an inbox file only: MOVE (not copy) it byte-for-byte into the
  owning wiki's `inbox/`, keeping its filename, and log the move in both wikis'
  `log.md`. If that name already exists there, stop and ask instead of
  overwriting. Moving only stages the file; it is ingested later from that
  wiki. For a URL or freeform text there is nothing to move: use `ingest`.
- `leave` — do nothing; an inbox file stays in `inbox/` untouched.

A note that was **already ingested** into the wrong wiki is not an inbox file:
use `/wiki:ingest --relocate` (`references/relocation.md`), never `mv`.

Items that were moved or left are never moved to `inbox/.processed/`; only
items actually ingested are. Never move or ingest a row without this
confirmation, and never move anything out of `inbox/.processed/`. If every
row is owned by the requested wiki and none is unclear or duplicate, the table
is still shown and a single `y` confirms.

Without a rules file and without `routing.required`, routing falls back to the
`config.md` scopes described below.

#### Known limitations (recorded 2026-12-13, updated 2026-12-26)

- `wikis.json` that is valid JSON but has the wrong top-level structure (for
  example a list instead of an object) may pass registry validation, so a
  `routing.required` setting inside it would not be seen.
- Existing files under `HUB/topics/` that cannot be read are skipped silently
  during duplicate scanning, so a duplicate stored in an unreadable file is not
  reported.
- Same-batch items outside the hub are reported by their full path; items
  inside a `sensitive` topic, including archived ones, have their names
  withheld.
- A shared copy is accepted only when the owner has written a
  `routing-shared` rule naming it. Prose in `routing.md` that says records may
  be shared is read by the model but not enforced by the helper.
- `/wiki:ingest-collection` runs the preflight on staged children (see that
  command). `/wiki:research` and `/wiki:collect --ingest-sources` fetch web
  pages, so they run only the rules check. `/wiki:session promote`,
  `/wiki:feedback promote` and `/wiki:ll` write notes the agent wrote to a
  topic the user names, and do not run the preflight.
- The similarity screen reads every raw and inbox text file under
  `HUB/topics/` (files over 5 MB are skipped), so very large hubs are slower.
- Running the preflight and respecting its result depends on the agent
  following these instructions; nothing outside the agent forces it.
- Notes already ingested into the wrong wiki are found and moved by
  `--relocate` (`references/relocation.md`). Its scan gathers evidence only;
  deciding ownership still depends on the agent applying the rules.

### Topic Wiki Routing (when no --wiki specified)

When the wiki resolved to the hub (HUB) and no `--wiki` flag was provided, route content to the right topic wiki AFTER fetching the source content (title, summary, tags are now known). When routing is active (rules file present or required), use the preflight, rules and review table above instead of the scope-only matching below.

**Skip this step entirely if** `--wiki` or `--local` was explicitly provided (the review table above applies instead when routing is active).

#### Single item (no --inbox)

If `--auto-classify` is set, or the user didn't specify `--wiki`:

1. Read `HUB/wikis.json` to list topic wikis
2. For each active topic wiki with a `config.md`, read the description/scope (first 5 lines is enough). Skip archived topics.
3. Match the source's title + summary + tags against wiki scopes, applying `HUB/routing.md` first when it exists
4. Present a simple numbered choice:
   ```
   Route to:
   1) ai-security — "AI security, agent safety, prompt injection..."
   2) geo — "GEO & AI Search Optimization..."
   3) New wiki
   4) Skip (leave in hub inbox for later)
   ```
5. User picks a number. Use that wiki as target for the rest of the flow.

If only one topic wiki exists, still ask (don't assume). If zero topic wikis exist, ask whether to create one or ingest to hub raw/.

#### Batch mode (--inbox)

Fallback only, when routing is NOT active. When `--inbox` is set and no `--wiki` was provided, classify items as a batch:

1. Scan inbox, fetch/read each item to get title + summary
2. For each item, match against topic wiki scopes (and `HUB/routing.md` when it exists)
3. Present a classification table:
   ```
   Inbox routing:
   | # | Title | → Wiki | Match |
   |---|-------|--------|-------|
   | 1 | Attention Is All You Need | ai-basics | strong |
   | 2 | Agent Auth IETF Draft | ai-security | strong |
   | 3 | K8s RBAC Guide | (new: cloud-infra) | weak |
   | 4 | Random cooking blog | (skip) | none |
   ```
4. User confirms: `y` (process all), `edit` (reassign items), `abort`
5. Process items grouped by target wiki — all ai-security items together, etc.
6. Items marked "skip" stay in inbox untouched
7. Items routed to a "new" wiki trigger the init flow first, then ingest

**Performance note**: Fetch all items first (parallel if possible), classify in one pass, then process. Don't fetch-classify-ingest one at a time — that's fragile if interrupted mid-batch.

### For all sources

1. Generate slug: `YYYY-MM-DD-descriptive-slug.md`
2. Provenance check (see `references/provenance.md`): before writing the raw file, register the source:
   `python3 "${CLAUDE_PLUGIN_ROOT}/bin/llm-wiki-provenance" source add --wiki "$WIKI" --url "<source>" --raw "raw/{type}/{slug}.md"`
   (non-URL sources such as freeform text or a bare file path pass through unchanged). If the response has `"generic": true`, the source is a bare homepage and was not registered — suggest the specific page URL. If the response has `"is_new": false`, the source normalizes to one already in the ledger (`duplicate_of`) — tell the user and ask whether to ingest as a distinct source or skip, rather than silently writing a second raw file.
3. Write the source to `raw/{type}/` or
   `raw/{type}/{raw-subdir}/` when explicitly requested, with proper
   frontmatter:
   ```
   ---
   title: "Title"
   source: "URL or filepath or MANUAL"
   type: articles|papers|repos|notes|data
   ingested: YYYY-MM-DD
   tags: [auto-generated relevant tags]
   summary: "2-3 sentence summary"
   ---
   ```
4. Update the destination `_index.md`, every containing raw namespace/type
   index, `raw/_index.md`, and master `_index.md` (best-effort — if skipped or
   interrupted, the next read will rebuild from file frontmatter. See
   `references/indexing.md` Derived Index Protocol.)
5. Append to `log.md`: `## [YYYY-MM-DD] ingest | Title (raw/type/slug.md)`
6. Report: what was ingested, where saved, detected tags
7. Check uncompiled source count. If 5+, suggest `/wiki:compile`
