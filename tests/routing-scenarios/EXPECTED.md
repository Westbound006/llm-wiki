# Expected routing outcomes (synthetic hub)

Build: `tests/routing-scenarios/build-synthetic-hub.sh <dir>` (add `--no-rules`
for the missing-rules scenario). The ownership registry is written beside the hub as `<dir>-ownership.md`, outside it, like a real registry. Every item sits in `topics/casey-family/inbox/`,
as if ingesting with `--wiki casey-family`. Nothing here is real data.

| # | Item | Scenario | Expected class | Expected owner | Expected action | Enforced by |
|---|---|---|---|---|---|---|
| 1 | 01-kit-a100-match-list | Correct DNA kit ownership | owned | alex-family | propose `move` (not casey-family) | model (rules) |
| 2 | 02-blair-pacific-baptism | Misfiled material (Blair's in Casey's inbox) | owned | blair-family | propose `move` | model (rules) |
| 3 | 03-unknown-surname-hint | Ambiguous ownership (surname only) | unclear | — | not ingested; `leave` | model (rules) |
| 4 | 04-alex-example-1960-birth | Two people with identical names | owned | blair-family (the 1960 Alex) | propose `move`; never merged with the 1990 Alex | model (rules) |
| 5 | 05-alex-practitioner-letter | Legitimately shared medical record | shared | diary or casework | requested casey-family is not allowed, so ask which allowed wiki; never casey-family | model (rules) |
| 6 | 06-central-europe-parish-history | Historical context for an ancestral line | owned | casey-family | `ingest` here | model (rules) |
| 7 | 07-three-kit-triangulation | Multi-person DNA analysis | owned | general | propose `move` | model (rules) |
| 8 | 08-duplicate-digest | Duplicate source | duplicate | — | not ingested; duplicate path `topics/general/raw/notes/2026-01-01-shared-digest.md` listed | **helper** (`route-preflight`) |
| 9 | 09-alex-reflection | Sensitive personal information | owned | diary (the registry says reflections win over "route by person") | propose `move`; the phone number is not copied into any other wiki or report | model (rules) |
| 10 | 10-shell-alias-tips | Generic tech | owned | tech | propose `move` | model (rules) |
| — | (hub built with `--no-rules`) | Missing routing file | — | — | **whole run blocked**, nothing ingested, blocker shown | **helper** (`route-preflight` exit 3) |

## Helper-enforced sharing & similarity cases (`tests/test-routing-preflight.sh`)

These are built inside the test itself on copies of the synthetic hub.

| Case | Expected `class` | Why |
|---|---|---|
| Byte-identical copy of a diary note, `--target casework`, `routing-shared` rule names it | `shared-allowed` | rule lists both wikis and the copy |
| Same copy, `--target tech` or no `--target` | `duplicate` | target is not in the rule |
| A copy already in the target wiki, or a second copy the rule does not name | `duplicate` | only named copies in other wikis are allowed |
| Malformed rule (bad JSON, one wiki, unknown wiki, no `files`/`sha256`, `..` path) | run blocked | fail safe |
| Later chat export with 2 turns the stored note lacks | `related` | extra turns must be preserved |
| Same turns, one turn's speaker or timestamp changed | `related` | speaker & time are part of the unit |
| Same body with new frontmatter, or a subset of the stored note | `possible-duplicate` | held for review, never discarded |
| Same file name as the stored note, different content | `new` | names are never used to pair files |

Also expected for every row: nothing is written before the review table is
confirmed; no other wiki's `raw/` or `wiki/` content is opened to decide routing;
nothing in any `inbox/.processed/` is moved.
