#!/usr/bin/env bash
# Deterministic checks for routing preflight on a synthetic hub (no LLM, no real data).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$SCRIPT_DIR/.." && pwd)"
CLI="$REPO/scripts/llm-wiki"
BUILD="$SCRIPT_DIR/routing-scenarios/build-synthetic-hub.sh"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
pass=0; fail=0
ok(){ echo "PASS: $1"; pass=$((pass+1)); }
no(){ echo "FAIL: $1"; [ -n "${2:-}" ] && echo "$2" | head -20; fail=$((fail+1)); }

hub="$tmp/hub"; "$BUILD" "$hub" >/dev/null
items=("$hub"/topics/casey-family/inbox/*.md)
set +e; out="$("$CLI" route-preflight --hub "$hub" "${items[@]}")"; rc=$?; set -e
if [ "$rc" -eq 0 ] && python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ok"; assert d["routing_required"] is True; assert d["references"] and all(r["ok"] for r in d["references"])' <<<"$out"; then
  ok "preflight passes with routing rules and a readable ownership file"; else no "preflight passes with routing rules and a readable ownership file" "$out"; fi
if python3 -c '
import json,sys; d=json.load(sys.stdin)
dup={i["item"].rsplit("/",1)[1]: i["duplicates"] for i in d["items"]}
assert dup["08-duplicate-digest.md"]==["topics/general/raw/notes/2026-01-01-shared-digest.md"], dup
assert all(not v for k,v in dup.items() if k!="08-duplicate-digest.md"), dup' <<<"$out"; then
  ok "preflight reports the byte-identical duplicate and nothing else"; else no "preflight reports the byte-identical duplicate and nothing else" "$out"; fi
if ! grep -q 'Placeholder\|0400 000 000\|Weekly digest' <<<"$out"; then
  ok "preflight output contains paths and hashes only, no item content"; else no "preflight output contains paths and hashes only, no item content" "$out"; fi

nohub="$tmp/nohub"; "$BUILD" "$nohub" --no-rules >/dev/null
set +e; out2="$("$CLI" route-preflight --hub "$nohub")"; rc2=$?; set -e
if [ "$rc2" -eq 3 ] && grep -q 'required by wikis.json but the rules file is missing' <<<"$out2"; then
  ok "missing routing file blocks when routing is required"; else no "missing routing file blocks when routing is required" "$out2"; fi

rm "$hub-ownership.md"
set +e; out3="$("$CLI" route-preflight --hub "$hub")"; rc3=$?; set -e
if [ "$rc3" -eq 3 ] && grep -q 'reference a file that is missing' <<<"$out3"; then
  ok "missing referenced ownership file blocks routing"; else no "missing referenced ownership file blocks routing" "$out3"; fi

: > "$hub/routing.md"
set +e; out4="$("$CLI" route-preflight --hub "$hub")"; rc4=$?; set -e
if [ "$rc4" -eq 3 ] && grep -q 'rules file is empty' <<<"$out4"; then
  ok "empty routing file blocks routing"; else no "empty routing file blocks routing" "$out4"; fi

plain="$tmp/plain"; mkdir -p "$plain/topics"; echo '{"wikis":{}}' > "$plain/wikis.json"
set +e; out5="$("$CLI" route-preflight --hub "$plain")"; rc5=$?; set -e
if [ "$rc5" -eq 0 ] && grep -q '"routing_required": false' <<<"$out5"; then
  ok "hubs without routing settings are not blocked"; else no "hubs without routing settings are not blocked" "$out5"; fi


# Hardening cases.
h2="$tmp/h2"; "$BUILD" "$h2" >/dev/null
printf 'See https://example.com/rules.md and `%s-ownership.md` here.\n' "$h2" > "$h2/routing.md"
set +e; o="$("$CLI" route-preflight --hub "$h2")"; r=$?; set -e
if [ "$r" -eq 0 ] && ! grep -q 'example.com' <<<"$o"; then
  ok "URLs in routing prose are not treated as file references"; else no "URLs in routing prose are not treated as file references" "$o"; fi
mkdir -p "$tmp/sp/My Docs"; echo rules > "$tmp/sp/My Docs/own.md"
printf 'Read `%s/sp/My Docs/own.md`.\n' "$tmp" > "$h2/routing.md"
set +e; o="$("$CLI" route-preflight --hub "$h2")"; r=$?; set -e
if [ "$r" -eq 0 ] && grep -q 'My Docs/own.md' <<<"$o"; then
  ok "backticked reference paths with spaces are checked"; else no "backticked reference paths with spaces are checked" "$o"; fi
echo '{bad' > "$h2/wikis.json"
set +e; o="$("$CLI" route-preflight --hub "$h2")"; r=$?; set -e
if [ "$r" -eq 3 ] && grep -q 'registry is missing, unreadable or invalid' <<<"$o"; then
  ok "invalid wikis.json blocks routing"; else no "invalid wikis.json blocks routing" "$o"; fi
h3="$tmp/h3"; "$BUILD" "$h3" >/dev/null; rm "$h3/routing.md"; mkdir "$h3/routing.md"
set +e; o="$("$CLI" route-preflight --hub "$h3")"; r=$?; set -e
if [ "$r" -eq 3 ] && grep -q 'not a regular file' <<<"$o"; then
  ok "a directory in place of the rules file blocks routing"; else no "a directory in place of the rules file blocks routing" "$o"; fi
h4="$tmp/h4"; "$BUILD" "$h4" >/dev/null
set +e; o="$("$CLI" route-preflight --hub "$h4" "$h4/topics/casey-family/inbox/missing.md")"; r=$?; set -e
if [ "$r" -eq 3 ] && grep -q 'Item is missing' <<<"$o"; then
  ok "a missing inbox item blocks routing"; else no "a missing inbox item blocks routing" "$o"; fi
cp "$h4/topics/casey-family/inbox/10-shell-alias-tips.md" "$h4/topics/casey-family/inbox/11-same-tips.md"
printf 'secret reflection copy\n' > "$h4/topics/diary/raw/notes/private-name.md"
cp "$h4/topics/diary/raw/notes/private-name.md" "$h4/topics/casey-family/inbox/12-copy-of-private.md"
set +e; o="$("$CLI" route-preflight --hub "$h4" "$h4"/topics/casey-family/inbox/1[012]-*.md)"; r=$?; set -e
if [ "$r" -eq 0 ] && grep -q 'same batch:' <<<"$o" && grep -q 'topics/diary/raw/notes/<name withheld: sensitive topic>' <<<"$o" && ! grep -q 'private-name' <<<"$o"; then
  ok "same-batch duplicates found and sensitive file names withheld"; else no "same-batch duplicates found and sensitive file names withheld" "$o"; fi


# ---- Deliberate sharing between wikis (routing-shared rules) ----
cls(){ python3 -c '
import json,sys; d=json.load(sys.stdin); name=sys.argv[1]
item=[i for i in d["items"] if i["item"].endswith("/"+name)][0]
print(item["class"])' "$1"; }
s1="$tmp/s1"; "$BUILD" "$s1" >/dev/null
printf 'Practitioner letter, synthetic.\nClinic letter body for Alex Example.\n' > "$s1/topics/diary/raw/notes/2026-02-01-practitioner-letter.md"
cp "$s1/topics/diary/raw/notes/2026-02-01-practitioner-letter.md" "$s1/topics/casework/inbox/letter-copy.md"
letter_sha="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$s1/topics/casework/inbox/letter-copy.md")"
cat >> "$s1/routing.md" <<'MD'

```routing-shared
[
  {"id": "practitioner-letters", "wikis": ["diary", "casework"], "files": ["raw/notes/*-practitioner-letter.md"]}
]
```
MD
set +e; o="$("$CLI" route-preflight --hub "$s1" --target casework "$s1/topics/casework/inbox/letter-copy.md")"; r=$?; set -e
if [ "$r" -eq 0 ] && [ "$(cls letter-copy.md <<<"$o")" = shared-allowed ] && python3 -c '
import json,sys; d=json.load(sys.stdin); i=d["items"][0]
assert i["duplicates"]==[], i
assert i["shared_copies"]==[{"location":"topics/diary/raw/notes/<name withheld: sensitive topic>","wiki":"diary","rule":"practitioner-letters"}], i' <<<"$o"; then
  ok "a copy allowed by a routing-shared rule is accepted as deliberate sharing"; else no "a copy allowed by a routing-shared rule is accepted as deliberate sharing" "$o"; fi
set +e; o="$("$CLI" route-preflight --hub "$s1" --target tech "$s1/topics/casework/inbox/letter-copy.md")"; set -e
if [ "$(cls letter-copy.md <<<"$o")" = duplicate ]; then
  ok "the same copy aimed at a wiki outside the rule is still a duplicate"; else no "the same copy aimed at a wiki outside the rule is still a duplicate" "$o"; fi
set +e; o="$("$CLI" route-preflight --hub "$s1" "$s1/topics/casework/inbox/letter-copy.md")"; set -e
if [ "$(cls letter-copy.md <<<"$o")" = duplicate ]; then
  ok "without --target an allowed copy is not approved"; else no "without --target an allowed copy is not approved" "$o"; fi
cp "$s1/topics/casework/inbox/letter-copy.md" "$s1/topics/casework/raw/notes/2026-02-02-practitioner-letter.md"
set +e; o="$("$CLI" route-preflight --hub "$s1" --target casework "$s1/topics/casework/inbox/letter-copy.md")"; set -e
if [ "$(cls letter-copy.md <<<"$o")" = duplicate ] && grep -q '"rule": "practitioner-letters"' <<<"$o"; then
  ok "a copy already in the target wiki stays a duplicate even when sharing is allowed"; else no "a copy already in the target wiki stays a duplicate even when sharing is allowed" "$o"; fi
rm "$s1/topics/casework/raw/notes/2026-02-02-practitioner-letter.md"
cp "$s1/topics/diary/raw/notes/2026-02-01-practitioner-letter.md" "$s1/topics/diary/raw/notes/other-name.md"
set +e; o="$("$CLI" route-preflight --hub "$s1" --target casework "$s1/topics/casework/inbox/letter-copy.md")"; set -e
if [ "$(cls letter-copy.md <<<"$o")" = duplicate ]; then
  ok "a second copy the rule does not name keeps the item held"; else no "a second copy the rule does not name keeps the item held" "$o"; fi
rm "$s1/topics/diary/raw/notes/other-name.md"
sed -i.bak "s/\"files\": \[\"raw\/notes\/\*-practitioner-letter.md\"\]/\"sha256\": [\"$letter_sha\"]/" "$s1/routing.md"
set +e; o="$("$CLI" route-preflight --hub "$s1" --target casework "$s1/topics/casework/inbox/letter-copy.md")"; set -e
if [ "$(cls letter-copy.md <<<"$o")" = shared-allowed ]; then
  ok "a routing-shared rule can name copies by sha256"; else no "a routing-shared rule can name copies by sha256" "$o"; fi
set +e; o="$("$CLI" route-preflight --hub "$s1" --target nowhere)"; r=$?; set -e
if [ "$r" -eq 3 ] && grep -q "Target wiki 'nowhere' is not in wikis.json" <<<"$o"; then
  ok "an unknown --target blocks routing"; else no "an unknown --target blocks routing" "$o"; fi
for bad in '{"id": "x"' '[{"id": "one", "wikis": ["diary"], "files": ["raw/*"]}]' '[{"id": "ghost", "wikis": ["diary", "nope"], "files": ["raw/*"]}]' '[{"id": "vague", "wikis": ["diary", "casework"]}]' '[{"id": "esc", "wikis": ["diary", "casework"], "files": ["../x"]}]'; do
  s2="$tmp/s2"; rm -rf "$s2" "$s2-ownership.md"; "$BUILD" "$s2" >/dev/null
  printf '\n```routing-shared\n%s\n```\n' "$bad" >> "$s2/routing.md"
  set +e; o="$("$CLI" route-preflight --hub "$s2")"; r=$?; set -e
  if [ "$r" -eq 3 ] && grep -q 'routing-shared' <<<"$o"; then
    ok "malformed routing-shared rule blocks routing: ${bad:0:40}"; else no "malformed routing-shared rule blocks routing: ${bad:0:40}" "$o"; fi
done

# ---- Similarity screening: a signal for review, never proof of duplication ----
s3="$tmp/s3"; "$BUILD" "$s3" >/dev/null
RAW="$s3/topics/general/raw/notes"; IN3="$s3/topics/general/inbox"
cat > "$RAW/2026-03-01-chat-export.md" <<'MD'
---
title: "Chat export"
source: "inbox/chat-a.txt"
---
[2026-03-01 09:15] Person A: first synthetic message about the archive request
[2026-03-01 09:16] Person B: second synthetic reply about the archive request
[2026-03-01 09:20] Person A: third synthetic message with the reference number
MD
# Later export: same three turns plus two turns the stored note lacks.
cat > "$IN3/later-export.txt" <<'TXT'
[2026-03-01 09:15] Person A: first synthetic message about the archive request
[2026-03-01 09:16] Person B: second synthetic reply about the archive request
[2026-03-01 09:20] Person A: third synthetic message with the reference number
[2026-03-01 09:31] Person B: fourth synthetic turn added after the first export
[2026-03-01 09:40] Person A: fifth synthetic turn with an attachment note
TXT
# Same body, new frontmatter (what a re-ingest would produce).
{ printf -- '---\ntitle: "Different metadata"\nsource: "elsewhere"\n---\n'; sed '1,4d' "$RAW/2026-03-01-chat-export.md"; } > "$IN3/reformatted.md"
# Subset of the stored note.
sed -n '5,6p' "$RAW/2026-03-01-chat-export.md" > "$IN3/partial.txt"
# Same words, a different speaker on one turn.
sed '1,4d; s/09:16\] Person B/09:16] Person C/' "$RAW/2026-03-01-chat-export.md" > "$IN3/other-speaker.txt"
# Same turns, different timestamps.
sed '1,4d; s/09:2/10:2/' "$RAW/2026-03-01-chat-export.md" > "$IN3/other-time.txt"
# Name trap: same file name as the stored note, unrelated content.
mkdir -p "$IN3/sub"; printf 'Completely different synthetic notes about a garden plan.\nNothing here matches the stored chat at all.\n' > "$IN3/sub/2026-03-01-chat-export.md"
set +e; o="$("$CLI" route-preflight --hub "$s3" --target general "$IN3/later-export.txt" "$IN3/reformatted.md" "$IN3/partial.txt" "$IN3/other-speaker.txt" "$IN3/other-time.txt" "$IN3/sub/2026-03-01-chat-export.md")"; r=$?; set -e
check(){ python3 -c '
import json,sys; d=json.load(sys.stdin); want=dict(a.split("=",1) for a in sys.argv[1:])
got={i["item"].rsplit("/",1)[1]: i for i in d["items"]}
for name, cls in want.items():
    assert got[name]["class"]==cls, (name, got[name]["class"], got[name].get("similar"))
lat=[s for s in got["later-export.txt"]["similar"] if s["location"].startswith("topics/")][0]
assert lat["units_only_in_item"]==2 and lat["shared_units"]==3 and lat["location"]=="topics/general/raw/notes/2026-03-01-chat-export.md", lat
assert got["later-export.txt"]["duplicates"]==[]' "$@"; }
if [ "$r" -eq 0 ] && check later-export.txt=related reformatted.md=possible-duplicate partial.txt=possible-duplicate other-speaker.txt=related other-time.txt=related 2026-03-01-chat-export.md=new <<<"$o"; then
  ok "similarity screen: extra turns, speaker and timestamp changes are related, not duplicates; name matches are ignored"; else no "similarity screen: extra turns, speaker and timestamp changes are related, not duplicates; name matches are ignored" "$o"; fi
if ! grep -q 'synthetic message\|garden plan\|Person A' <<<"$o"; then
  ok "similarity output carries counts and paths only, no content"; else no "similarity output carries counts and paths only, no content" "$o"; fi
mkdir -p "$s3/topics/general/.wiki-staging/batch"; cp "$IN3/partial.txt" "$s3/topics/general/.wiki-staging/batch/child.txt"
set +e; o="$("$CLI" route-preflight --hub "$s3" --target general "$IN3/partial.txt")"; set -e
if ! grep -q 'wiki-staging' <<<"$o"; then
  ok "staged collection children are not treated as existing copies"; else no "staged collection children are not treated as existing copies" "$o"; fi
mkdir -p "$s3/topics/diary/raw/notes"; sed '1,4d' "$RAW/2026-03-01-chat-export.md" > "$s3/topics/diary/raw/notes/private-chat.txt"
set +e; o="$("$CLI" route-preflight --hub "$s3" --target general "$IN3/later-export.txt")"; set -e
if grep -q 'topics/diary/raw/notes/<name withheld: sensitive topic>' <<<"$o" && ! grep -q 'private-chat' <<<"$o"; then
  ok "similar files in sensitive topics have their names withheld"; else no "similar files in sensitive topics have their names withheld" "$o"; fi


# ---- Review hardening ----
s4="$tmp/s4"; "$BUILD" "$s4" >/dev/null
R4="$s4/topics/general/raw/notes"; I4="$s4/topics/general/inbox"
printf 'Alice: the first synthetic long message here\n\nBob: yes\n' > "$R4/short-chat.md"
printf 'Alice: the first synthetic long message here\n\nBob: no\n' > "$I4/short-changed.txt"
printf 'Alice: the first synthetic long message here\n\nBob: yes\n\nAlice: STOP\n' > "$I4/short-extra.txt"
printf -- '---\nAlice: a brand new synthetic opening turn\n\nBob: another new turn in the export\n---\nAlice: the first synthetic long message here\n\nBob: yes\n' > "$I4/dash-turns.txt"
printf 'Alice: the first synthetic long message here\n\nBob: yes\n\nAlice: one more turn\n' | iconv -f UTF-8 -t UTF-16 > "$I4/utf16.txt"
head -c 64 /dev/urandom > "$I4/binary.bin"
set +e; o="$("$CLI" route-preflight --hub "$s4" --target general "$I4/short-changed.txt" "$I4/short-extra.txt" "$I4/dash-turns.txt" "$I4/utf16.txt" "$I4/binary.bin")"; set -e
if python3 -c '
import json,sys; d=json.load(sys.stdin); g={i["item"].rsplit("/",1)[1]: i for i in d["items"]}
for n in ("short-changed.txt","short-extra.txt","dash-turns.txt","utf16.txt"):
    assert g[n]["class"]=="related", (n, g[n]["class"], g[n]["similar"])
assert g["utf16.txt"]["screened"] is True
assert g["binary.bin"]["screened"] is False and g["binary.bin"]["not_screened_reason"]' <<<"$o"; then
  ok "short turns, dash-fenced turns and UTF-16 exports are screened; unscreened items are marked"; else no "short turns, dash-fenced turns and UTF-16 exports are screened; unscreened items are marked" "$o"; fi
printf '\n```routing-shared\n[{"id": "all", "wikis": ["diary", "casework"], "files": ["raw/*/*"]}]\n```\n' >> "$s4/routing.md"
set +e; o="$("$CLI" route-preflight --hub "$s4")"; r=$?; set -e
if [ "$r" -eq 3 ] && grep -q 'only wildcards' <<<"$o"; then
  ok "catch-all file globs are rejected"; else no "catch-all file globs are rejected" "$o"; fi
s5="$tmp/s5"; "$BUILD" "$s5" >/dev/null
printf '\n  ```routing-shared\n[]\n  ```\n' >> "$s5/routing.md"
set +e; o="$("$CLI" route-preflight --hub "$s5")"; r=$?; set -e
if [ "$r" -eq 3 ] && grep -q 'could not be read' <<<"$o"; then
  ok "an unreadable routing-shared fence blocks routing"; else no "an unreadable routing-shared fence blocks routing" "$o"; fi
s6="$tmp/s6"; "$BUILD" "$s6" >/dev/null
printf '\n```routing-shared\n[{"id": "letters", "wikis": ["diary", "casework"], "files": ["raw/notes/*-letter.md"]}]\n```\n' >> "$s6/routing.md"
printf 'Synthetic letter text, shared.\n' > "$s6/topics/diary/raw/notes/2026-01-01-letter.md"
cp "$s6/topics/diary/raw/notes/2026-01-01-letter.md" "$s6/topics/casework/inbox/x.md"
printf 'Synthetic letter text, shared.\n' > "$s6/topics/diary/raw/notes/2026-01-02-other-letter.md"
set +e; o="$("$CLI" route-preflight --hub "$s6" --target casework "$s6/topics/casework/inbox/x.md")"; set -e
if [ "$(cls x.md <<<"$o")" = shared-allowed ] && ! grep -q 'other-letter\|2026-01-01-letter' <<<"$o"; then
  ok "glob segments match one level and every named copy is approved with names withheld"; else no "glob segments match one level and every named copy is approved with names withheld" "$o"; fi
mkdir -p "$s6/topics/.archive/diary/raw/notes"; printf 'archived secret synthetic\n' > "$s6/topics/.archive/diary/raw/notes/secret-name.md"
cp "$s6/topics/.archive/diary/raw/notes/secret-name.md" "$s6/topics/casework/inbox/y.md"
cp "$s6/topics/casework/inbox/y.md" "$s6/topics/diary/inbox/z-batch-name.md"
set +e; o="$("$CLI" route-preflight --hub "$s6" "$s6/topics/diary/inbox/z-batch-name.md" "$s6/topics/casework/inbox/y.md")"; set -e
if grep -q 'topics/.archive/diary/raw/notes/<name withheld' <<<"$o" && ! grep -q 'secret-name\|"same batch: [^"]*z-batch-name' <<<"$o"; then
  ok "archived and same-batch sensitive names are withheld"; else no "archived and same-batch sensitive names are withheld" "$o"; fi
mkdir -p "$s6/topics/general/.wiki-staging/c"; for n in 1 2; do printf 'Same staged synthetic child body.\n' > "$s6/topics/general/.wiki-staging/c/child-$n.md"; done
ls "$s6"/topics/general/.wiki-staging/c/* > "$tmp/list.txt"
set +e; o="$("$CLI" route-preflight --hub "$s6" --target general --items-from "$tmp/list.txt")"; set -e
if python3 -c 'import json,sys; d=json.load(sys.stdin); c=[i["class"] for i in d["items"]]; assert c==["new","duplicate"], c' <<<"$o"; then
  ok "--items-from compares a whole staged batch in one run"; else no "--items-from compares a whole staged batch in one run" "$o"; fi

echo "Results: $pass passed, $fail failed, $((pass+fail)) total"
[ "$fail" -eq 0 ]
