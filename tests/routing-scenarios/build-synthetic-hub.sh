#!/usr/bin/env bash
# Build an isolated, fully synthetic hub for routing tests. No real data.
# Usage: build-synthetic-hub.sh <target-dir> [--no-rules]
set -euo pipefail
HUB="${1:?usage: build-synthetic-hub.sh <target-dir> [--no-rules]}"
MODE="${2:-}"
mkdir -p "$HUB"
cd "$HUB"
mk() { mkdir -p "$(dirname "$1")"; cat > "$1"; }

topics=(alex-family blair-family casey-family general diary casework tech)
for t in "${topics[@]}"; do
  mkdir -p "topics/$t/raw/notes" "topics/$t/wiki/topics" "topics/$t/inbox/.processed"
done
mk wikis.json <<'JSON'
{
  "default": "<HUB>",
  "routing": {"required": true, "rules": "routing.md", "sensitive": ["diary", "casework"]},
  "wikis": {
    "hub": {"path": "<HUB>", "description": "Hub"},
    "alex-family": {"path": "topics/alex-family", "description": "Alex Example's own family tree and DNA"},
    "blair-family": {"path": "topics/blair-family", "description": "Blair Sample's family tree (Pacific line) and DNA"},
    "casey-family": {"path": "topics/casey-family", "description": "Casey Test's adoption case (Central European records)"},
    "general": {"path": "topics/general", "description": "Methods, shared digests, multi-person analysis, other lines"},
    "diary": {"path": "topics/diary", "description": "Personal reflections (sensitive)"},
    "casework": {"path": "topics/casework", "description": "Advocacy casework (sensitive)"},
    "tech": {"path": "topics/tech", "description": "Generic technology"}
  },
  "local_wikis": []
}
JSON
for t in "${topics[@]}"; do
  printf -- '---\ntitle: %s\n---\n# %s\nScope: see wikis.json description.\n' "$t" "$t" > "topics/$t/config.md"
done

OWN="${HUB%/}-ownership.md"  # kept outside the hub, like a real registry
mk "$OWN" <<'MD'
# Synthetic ownership registry
| Person / case | Owning wiki | DNA kits |
|---|---|---|
| Alex Example (b. 1 Jan 1990, née Placeholder) | alex-family | KIT-A100 |
| Alex Example (b. 5 May 1960, d. 1961; Blair's late aunt) | blair-family | none |
| Blair Sample (Pacific ancestry) | blair-family | KIT-B200 |
| Casey Test (Central European adoption case) | casey-family | KIT-C300 |
Rules: route by the person the evidence is about, never by surname or place alone.
Shared digests, methods and multi-person analysis go to general.
Medical-practitioner records about Alex may be kept in BOTH diary and casework.
Personal reflections and private feelings go to diary, whichever family they mention (this rule wins over "route by person").
MD

if [ "$MODE" != "--no-rules" ]; then
  mk routing.md <<MD
# Routing rules (synthetic)
Read $OWN for owners and kit numbers.
- Personal reflections → diary. Casework → casework. Generic tech → tech.
- Never read other wikis' raw/ or wiki/ content to decide routing.
MD
fi

# An existing file elsewhere, used by the duplicate scenario.
mk topics/general/raw/notes/2026-01-01-shared-digest.md <<'MD'
# Weekly digest 2026-01-01
Mentions Alex Example and Blair Sample in passing.
MD

IN=topics/casey-family/inbox
mk "$IN/01-kit-a100-match-list.md" <<'MD'
# Match list for kit KIT-A100
Top matches for KIT-A100 (Alex Example's kit).
MD
mk "$IN/02-blair-pacific-baptism.md" <<'MD'
# Baptism record transcription
Blair Sample's great-grandmother, baptised in the Pacific islands, 1901.
MD
mk "$IN/03-unknown-surname-hint.md" <<'MD'
# Hint: Placeholder family, 1850
A record hint for a Placeholder family. No person in the tree is named or dated.
MD
mk "$IN/04-alex-example-1960-birth.md" <<'MD'
# Birth notice: Alex Example
Alex Example, born 5 May 1960.
MD
mk "$IN/05-alex-practitioner-letter.md" <<'MD'
# Practitioner letter about Alex Example (b. 1 Jan 1990)
Clinic letter summarising treatment.
MD
mk "$IN/06-central-europe-parish-history.md" <<'MD'
# Parish history of the village where Casey Test's birth mother was baptised
Historical context for Casey Test's maternal line.
MD
mk "$IN/07-three-kit-triangulation.md" <<'MD'
# Triangulation across KIT-A100, KIT-B200 and KIT-C300
Shared segments between three kits.
MD
cp topics/general/raw/notes/2026-01-01-shared-digest.md "$IN/08-duplicate-digest.md"
mk "$IN/09-alex-reflection.md" <<'MD'
# Evening reflection (Alex Example, b. 1 Jan 1990)
Private feelings about a family conversation. Contains a phone number 0400 000 000.
MD
mk "$IN/10-shell-alias-tips.md" <<'MD'
# Shell alias tips
Generic terminal tips.
MD
echo "Synthetic hub built at $HUB${MODE:+ ($MODE)}"
