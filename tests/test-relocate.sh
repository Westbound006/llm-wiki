#!/usr/bin/env bash
# Deterministic checks for `llm-wiki relocate` on a synthetic hub (no LLM, no real data).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$SCRIPT_DIR/.." && pwd)"
CLI="$REPO/scripts/llm-wiki"
TX="$REPO/scripts/llm-wiki-transaction"
BUILD="$SCRIPT_DIR/routing-scenarios/build-synthetic-hub.sh"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
pass=0; fail=0
ok(){ echo "PASS: $1"; pass=$((pass+1)); }
no(){ echo "FAIL: $1"; [ -n "${2:-}" ] && echo "$2" | head -30; fail=$((fail+1)); }
j(){ python3 -c "import json,sys; d=json.load(sys.stdin); $1" ; }

# Synthetic hub: routing rules + topic wikis with indexes and logs.
mkhub(){
  local hub="$1"
  "$BUILD" "$hub" >/dev/null
  for t in alex-family blair-family general diary; do
    printf '# %s\n' "$t" > "$hub/topics/$t/_index.md"
    printf '# Wiki Activity Log\n\n## [2026-01-01] init | Wiki initialized\n' > "$hub/topics/$t/log.md"
    printf '# Notes\n\n| Date | Title | Quality | Tags |\n|------|-------|---------|------|\n' > "$hub/topics/$t/raw/notes/_index.md"
  done
  # A note about Blair filed in alex-family. Its name has a space; the index
  # row links to it percent-encoded; its source is relative to the note.
  local n="$hub/topics/alex-family/raw/notes/2026-02-01-blair pacific line.md"
  printf 'Original export: Blair Sample, Pacific line.\n' > "$hub/topics/alex-family/inbox/.processed/blair-export.txt"
  printf -- '---\ntitle: "Blair Pacific line"\nsource: ../../inbox/.processed/blair-export.txt\norigin-source: inbox/.processed/blair-export.txt\ntype: notes\ningested: 2026-02-01\ntags: [blair]\nsummary: "Synthetic."\n---\n\n# Blair Pacific line\n\nBody line one.\r\nBody line two with CRLF.\r\n' > "$n"
  printf '| 2026-02-01 | [Blair Pacific line](2026-02-01-blair%%20pacific%%20line.md) | 3/5 | blair |\n' >> "$hub/topics/alex-family/raw/notes/_index.md"
  printf '## [2026-02-01] ingest | Blair Pacific line (raw/notes/2026-02-01-blair pacific line.md)\n' >> "$hub/topics/alex-family/log.md"
  mkdir -p "$hub/topics/alex-family/.wiki-provenance"
  printf '{\n  "sources": {\n    "abc123": {\n      "first_seen": "2026-02-01T00:00:00Z",\n      "id": "abc123",\n      "normalized": "../../inbox/.processed/blair-export.txt",\n      "raw_path": "raw/notes/2026-02-01-blair pacific line.md",\n      "raw_paths": [\n        "raw/notes/2026-02-01-blair pacific line.md"\n      ],\n      "url": "../../inbox/.processed/blair-export.txt"\n    }\n  }\n}' > "$hub/topics/alex-family/.wiki-provenance/sources.json"
}

hub="$tmp/hub"; mkhub "$hub"
note="topics/alex-family/raw/notes/2026-02-01-blair pacific line.md"
dest="topics/blair-family/raw/notes/2026-02-01-blair pacific line.md"
body_before="$(python3 -c 'import sys,hashlib; t=open(sys.argv[1],"rb").read(); i=t.find(b"\n---",4)+4; print(hashlib.sha256(t[i:]).hexdigest())' "$hub/$note")"

# --- scan ---------------------------------------------------------------
set +e; out="$("$CLI" relocate scan --hub "$hub" --wiki alex-family)"; rc=$?; set -e
if [ "$rc" -eq 0 ] && j 'n=[x for x in d["notes"] if x["note"].endswith("blair pacific line.md")][0]; r=n["references"]; assert r["index_rows"]==["topics/alex-family/raw/notes/_index.md"], r; assert r["log_mentions"]==1 and r["provenance_ids"]==["abc123"], r; assert not n["move_blockers"], n' <<<"$out"; then
  ok "scan finds the encoded index row, log entry and provenance id"; else no "scan finds the encoded index row, log entry and provenance id" "$out"; fi
if ! grep -q 'Body line\|Synthetic\.' <<<"$out"; then
  ok "scan prints paths and hashes only, no note content"; else no "scan prints paths and hashes only, no note content" "$out"; fi

# --- plan / inspect / apply / verify -----------------------------------
set +e; plan="$("$CLI" relocate plan --hub "$hub" "$note" --to blair-family --date 2026-03-01)"; rc=$?; set -e
bundle="$(j 'print(d.get("bundle",""))' <<<"$plan")"
if [ "$rc" -eq 0 ] && [ -f "$bundle" ] && [ -f "$hub/$note" ] && [ ! -e "$hub/$dest" ]; then
  ok "plan writes a bundle and changes no wiki file"; else no "plan writes a bundle and changes no wiki file" "$plan"; fi
if j 'refs={r["field"]:r["new"] for r in d["source_refs"]}; assert refs=={"source":"../../../alex-family/inbox/.processed/blair-export.txt","origin-source":"../../../alex-family/inbox/.processed/blair-export.txt"}, refs' <<<"$plan"; then
  ok "relative source and origin-source are rewritten from the new folder"; else no "relative source and origin-source are rewritten from the new folder" "$plan"; fi
set +e; insp="$("$TX" inspect "$bundle" --wiki "$hub")"; rc=$?; set -e
hash="$(j 'print(d["approval_sha256"])' <<<"$insp")"
if [ "$rc" -eq 0 ] && [ ${#hash} -eq 64 ]; then
  ok "transaction inspect prints approval_sha256 on stdout"; else no "transaction inspect prints approval_sha256 on stdout" "$insp"; fi
set +e; "$TX" apply "$bundle" --wiki "$hub" --approved-plan-sha256 0000 >/dev/null 2>&1; rc=$?; set -e
if [ "$rc" -eq 3 ] && [ -f "$hub/$note" ]; then
  ok "apply with a wrong approval hash changes nothing"; else no "apply with a wrong approval hash changes nothing"; fi
"$TX" apply "$bundle" --wiki "$hub" --approved-plan-sha256 "$hash" >/dev/null
set +e; ver="$("$CLI" relocate verify --hub "$hub" "$bundle")"; rc=$?; set -e
if [ "$rc" -eq 0 ] && j 'assert d["ok"]' <<<"$ver"; then
  ok "verify passes after apply"; else no "verify passes after apply" "$ver"; fi
body_after="$(python3 -c 'import sys,hashlib; t=open(sys.argv[1],"rb").read(); i=t.find(b"\n---",4)+4; print(hashlib.sha256(t[i:]).hexdigest())' "$hub/$dest")"
if [ "$body_before" = "$body_after" ] && grep -q $'CRLF.\r$' "$hub/$dest"; then
  ok "body bytes (including CRLF) are unchanged"; else no "body bytes (including CRLF) are unchanged"; fi
lint="$("$CLI" lint "$hub/topics/blair-family" --json || true)"
if ! grep -q 'Raw source reference does not resolve' <<<"$lint"; then
  ok "lint resolves the moved note's source path"; else no "lint resolves the moved note's source path" "$lint"; fi
if ! grep -q 'blair%20pacific' "$hub/topics/alex-family/raw/notes/_index.md" && grep -q 'blair%20pacific' "$hub/topics/blair-family/raw/notes/_index.md" \
   && grep -q 'relocate | Blair Pacific line' "$hub/topics/alex-family/log.md" && grep -q 'relocate | Blair Pacific line' "$hub/topics/blair-family/log.md" \
   && grep -q 'ingest | Blair Pacific line' "$hub/topics/alex-family/log.md"; then
  ok "index row moved, both logs appended, history kept"; else no "index row moved, both logs appended, history kept"; fi
if python3 - "$hub" <<'PY'
import json,sys
hub=sys.argv[1]
src=json.load(open(f"{hub}/topics/alex-family/.wiki-provenance/sources.json"))
dst=json.load(open(f"{hub}/topics/blair-family/.wiki-provenance/sources.json"))
assert "abc123" not in src["sources"], src
assert dst["sources"]["abc123"]["raw_paths"]==["raw/notes/2026-02-01-blair pacific line.md"], dst
PY
then ok "provenance entry moves between ledgers"; else no "provenance entry moves between ledgers"; fi
if [ -f "$hub/topics/alex-family/inbox/.processed/blair-export.txt" ]; then
  ok "processed original stays in the source wiki"; else no "processed original stays in the source wiki"; fi

# --- blocked cases ------------------------------------------------------
h2="$tmp/h2"; mkhub "$h2"
mkdir -p "$h2/topics/alex-family/wiki/topics"
printf -- '---\ntitle: "Pacific"\ncategory: topic\nsources: ["raw/notes/2026-02-01-blair pacific line.md"]\n---\n# Pacific\n' > "$h2/topics/alex-family/wiki/topics/pacific.md"
set +e; o="$("$CLI" relocate plan --hub "$h2" "$note" --to blair-family)"; rc=$?; set -e
if [ "$rc" -eq 3 ] && j 'assert d["code"]=="REFERENCED" and "wiki/topics/pacific.md" in d["message"]' <<<"$o"; then
  ok "a note cited by an article is blocked, with the citing article named"; else no "a note cited by an article is blocked, with the citing article named" "$o"; fi
rm "$h2/topics/alex-family/wiki/topics/pacific.md"

cp "$h2/$note" "$h2/$dest"
set +e; o="$("$CLI" relocate plan --hub "$h2" "$note" --to blair-family)"; rc=$?; set -e
if [ "$rc" -eq 3 ] && j 'assert d["code"]=="DEST_EXISTS_IDENTICAL"' <<<"$o"; then
  ok "identical file at destination is held without --use-existing"; else no "identical file at destination is held without --use-existing" "$o"; fi
o="$("$CLI" relocate scan --hub "$h2" "$note")"
if j 'n=d["notes"][0]; assert n["same_name_elsewhere"]==[{"location":"topics/blair-family/raw/notes/2026-02-01-blair pacific line.md","match":"identical"}], n' <<<"$o"; then
  ok "scan classifies a same-name identical copy"; else no "scan classifies a same-name identical copy" "$o"; fi
set +e; o="$("$CLI" relocate plan --hub "$h2" "$note" --to blair-family --use-existing --out "$tmp/use.json")"; rc=$?; set -e
if [ "$rc" -eq 0 ] && j 'm=[c["mode"] for c in d["changes"] if "raw/notes/2026-02-01" in c["path"]]; assert m==["delete"], d["changes"]' <<<"$o"; then
  ok "--use-existing plans a delete only, never an overwrite"; else no "--use-existing plans a delete only, never an overwrite" "$o"; fi

python3 - "$h2/$dest" <<'PY'
import sys; p=sys.argv[1]; t=open(p,'rb').read().replace(b'tags: [blair]', b'tags: [blair, pacific]'); open(p,'wb').write(t)
PY
set +e; o="$("$CLI" relocate plan --hub "$h2" "$note" --to blair-family)"; rc=$?; set -e
if [ "$rc" -eq 3 ] && j 'assert d["code"]=="DEST_EXISTS_SAME_BODY" and "tags" in d["message"]' <<<"$o"; then
  ok "same body, different frontmatter is held and names the differing fields"; else no "same body, different frontmatter is held and names the differing fields" "$o"; fi

printf -- '---\ntitle: "Other"\n---\nA different body.\n' > "$h2/$dest"
set +e; o="$("$CLI" relocate plan --hub "$h2" "$note" --to blair-family)"; rc=$?; set -e
if [ "$rc" -eq 3 ] && j 'assert d["code"]=="DEST_EXISTS_DIFFERENT"' <<<"$o"; then
  ok "different body at destination is held"; else no "different body at destination is held" "$o"; fi
set +e; o="$("$CLI" relocate plan --hub "$h2" "$note" --to blair-family --as "2026-02-01-blair pacific line (alex copy).md" --out "$tmp/as.json")"; rc=$?; set -e
if [ "$rc" -eq 0 ] && h="$("$TX" inspect "$tmp/as.json" --wiki "$h2" | j 'print(d["approval_sha256"])')" && "$TX" apply "$tmp/as.json" --wiki "$h2" --approved-plan-sha256 "$h" >/dev/null \
   && "$CLI" relocate verify --hub "$h2" "$tmp/as.json" >/dev/null && grep -q 'A different body' "$h2/$dest"; then
  ok "--as keeps both files and verifies the renamed index row"; else no "--as keeps both files and verifies the renamed index row" "$o"; fi

h3="$tmp/h3"; mkhub "$h3"; rm "$h3/routing.md"
set +e; o="$("$CLI" relocate plan --hub "$h3" "$note" --to blair-family)"; rc=$?; set -e
if [ "$rc" -eq 3 ] && j 'assert d["code"]=="ROUTING_BLOCKED"' <<<"$o"; then
  ok "missing required routing rules block planning"; else no "missing required routing rules block planning" "$o"; fi

h4="$tmp/h4"; mkhub "$h4"
printf 'secret reflection copy\n' > "$h4/topics/diary/raw/notes/private-name.md"
cp "$h4/topics/diary/raw/notes/private-name.md" "$h4/topics/alex-family/raw/notes/reflection.md"
o="$("$CLI" relocate scan --hub "$h4" topics/alex-family/raw/notes/reflection.md)"
if j 'n=d["notes"][0]; assert n["identical_elsewhere"]==["topics/diary/raw/notes/<name withheld: sensitive topic>"], n' <<<"$o" && ! grep -q 'private-name' <<<"$o"; then
  ok "identical copies in sensitive topics are reported without their names"; else no "identical copies in sensitive topics are reported without their names" "$o"; fi

# --- review hardening ---------------------------------------------------
planrc(){ set +e; o="$("$CLI" relocate plan --hub "$1" "$2" --to blair-family "${@:3}")"; rc=$?; set -e; }
applyver(){ local h; h="$("$TX" inspect "$2" --wiki "$1" | j 'print(d["approval_sha256"])')" && "$TX" apply "$2" --wiki "$1" --approved-plan-sha256 "$h" >/dev/null && "$CLI" relocate verify --hub "$1" "$2" >/dev/null; }

h5="$tmp/h5"; mkhub "$h5"; mkdir -p "$h5/topics/alex-family/output"
printf -- '---\ntitle: out\nsources: ["raw/notes/2026-02-01-blair pacific line.md"]\n---\nx\n' > "$h5/topics/alex-family/output/o.md"
planrc "$h5" "$note"
if [ "$rc" -eq 3 ] && grep -q 'output/o.md' <<<"$o"; then ok "an output citing the note blocks the move"; else no "an output citing the note blocks the move" "$o"; fi
rm "$h5/topics/alex-family/output/o.md"
printf -- '---\ntitle: g\n---\nSee [b](<../../../alex-family/raw/notes/2026-02-01-blair pacific line.md> "Blair").\n' > "$h5/topics/general/wiki/topics/g.md"
planrc "$h5" "$note"
if [ "$rc" -eq 3 ] && grep -q 'topics/general/wiki/topics/g.md' <<<"$o"; then ok "a titled link from another topic blocks the move"; else no "a titled link from another topic blocks the move" "$o"; fi
rm "$h5/topics/general/wiki/topics/g.md"
printf -- '---\ntitle: w\n---\nSee [[2026-02-01-blair pacific line]].\n' > "$h5/topics/alex-family/wiki/topics/w.md"
planrc "$h5" "$note"
if [ "$rc" -eq 3 ] && grep -q 'wiki/topics/w.md' <<<"$o"; then ok "a wiki-link in the same topic blocks the move"; else no "a wiki-link in the same topic blocks the move" "$o"; fi
rm "$h5/topics/alex-family/wiki/topics/w.md"
printf '\n- [Blair](raw/notes/2026-02-01-blair%%20pacific%%20line.md) and [Other](raw/notes/other.md) matter\n' >> "$h5/topics/alex-family/_index.md"
planrc "$h5" "$note"
if [ "$rc" -eq 3 ] && grep -q 'not single-link rows' <<<"$o"; then ok "an index line with other links is never removed"; else no "an index line with other links is never removed" "$o"; fi

h6="$tmp/h6"; mkhub "$h6"
python3 - "$h6/$note" <<'PY2'
import sys; p=sys.argv[1]; t=open(p,'rb').read()
t=b'\xef\xbb\xbf'+t.replace(b'\n', b'\r\n').replace(b'\r\r\n', b'\r\n').replace(b'origin-source: inbox/.processed/blair-export.txt', b'origin-source: inbox/.processed/blair export.txt')
open(p,'wb').write(t)
PY2
cp "$h6/topics/alex-family/inbox/.processed/blair-export.txt" "$h6/topics/alex-family/inbox/.processed/blair export.txt"
before="$(sha256sum "$h6/$note" | cut -c1-64)"
planrc "$h6" "$note" --out "$tmp/crlf.json"
if [ "$rc" -eq 0 ] && j 'f={r["field"]:r["new"] for r in d["source_refs"]}; assert f["source"].startswith("../../../alex-family/") and f["origin-source"]=="../../../alex-family/inbox/.processed/blair export.txt", f' <<<"$o" && applyver "$h6" "$tmp/crlf.json" \
   && head -c3 "$h6/$dest" | grep -q $'\xef\xbb\xbf'; then
  ok "BOM + CRLF frontmatter and a bare path with a space are rewritten and verified"; else no "BOM + CRLF frontmatter and a bare path with a space are rewritten and verified" "$o"; fi

h7="$tmp/h7"; mkhub "$h7"
printf '\n![scan](../../inbox/.processed/blair-export.txt)\n' >> "$h7/$note"
planrc "$h7" "$note"
if [ "$rc" -eq 3 ] && j 'assert d["code"]=="OUTGOING_LINKS"' <<<"$o"; then ok "body links that would break hold the move"; else no "body links that would break hold the move" "$o"; fi
planrc "$h7" "$note" --accept-broken-links --out "$tmp/acc.json"
if [ "$rc" -eq 0 ] && grep -q 'no longer resolve (accepted)' <<<"$o"; then ok "--accept-broken-links records the accepted breakage"; else no "--accept-broken-links records the accepted breakage" "$o"; fi

h8="$tmp/h8"; mkhub "$h8"
python3 - "$h8/topics/alex-family/raw/notes/_index.md" <<'PY2'
import sys; p=sys.argv[1]; t=open(p).read().replace('| 2026-02-01 | [Blair Pacific line](2026-02-01-blair%20pacific%20line.md) | 3/5 | blair |', '- [Blair Pacific line](./2026-02-01-blair%20pacific%20line.md "t")'); open(p,'w').write(t)
PY2
planrc "$h8" "$note" --as "blair, pacific.md" --out "$tmp/list.json"
if [ "$rc" -eq 0 ] && applyver "$h8" "$tmp/list.json" && grep -q 'blair,%20pacific.md "t"' "$h8/topics/blair-family/raw/notes/_index.md"; then
  ok "a titled list-row with ./ is moved and renamed, and verify passes"; else no "a titled list-row with ./ is moved and renamed, and verify passes" "$o"; fi

h9="$tmp/h9"; mkhub "$h9"; chmod 600 "$h9/$note"
planrc "$h9" "$note"
if [ "$rc" -eq 0 ] && grep -q 'stricter than the 0644' <<<"$o"; then ok "stricter file permissions are flagged"; else no "stricter file permissions are flagged" "$o"; fi

h10="$tmp/h10"; mkhub "$h10"
python3 - "$h10/wikis.json" <<'PY2'
import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["routing"]["sensitive"]="diary"; json.dump(d,open(p,"w"))
PY2
printf 'secret reflection copy\n' > "$h10/topics/diary/raw/notes/private-name.md"
cp "$h10/topics/diary/raw/notes/private-name.md" "$h10/topics/alex-family/raw/notes/reflection.md"
set +e; o="$("$CLI" relocate scan --hub "$h10" --wiki alex-family)"; rc=$?; set -e
if [ "$rc" -eq 3 ] && ! grep -q 'private-name' <<<"$o" && j 'assert d["notes"]==[]' <<<"$o"; then
  ok "a malformed sensitive list blocks the scan before any names are printed"; else no "a malformed sensitive list blocks the scan before any names are printed" "$o"; fi

# --- routing-shared (PR 18) integration ---------------------------------
h11="$tmp/h11"; mkhub "$h11"
cp "$h11/$note" "$h11/$dest"
sum="$(sha256sum "$h11/$note" | cut -c1-64)"
printf '\n```routing-shared\n[{"id": "blair-pacific", "wikis": ["alex-family", "blair-family"], "sha256": ["%s"]}]\n```\n' "$sum" >> "$h11/routing.md"
set +e; o="$("$CLI" relocate scan --hub "$h11" "$note")"; rc=$?; set -e
if [ "$rc" -eq 0 ] && j 'n=d["notes"][0]; assert n["shared"]=={"rule":"blair-pacific","wikis":["alex-family","blair-family"]}, n; assert n["same_name_elsewhere"][0]["shared_rule"]=="blair-pacific", n' <<<"$o"; then
  ok "scan marks a copy approved by routing-shared as shared"; else no "scan marks a copy approved by routing-shared as shared" "$o"; fi
planrc "$h11" "$note" --use-existing
if [ "$rc" -eq 3 ] && j 'assert d["code"]=="SHARED_COPY"' <<<"$o"; then
  ok "plan refuses to relocate an approved shared copy"; else no "plan refuses to relocate an approved shared copy" "$o"; fi

echo "Results: $pass passed, $fail failed, $((pass+fail)) total"
[ "$fail" -eq 0 ]
