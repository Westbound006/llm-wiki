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
if [ "$rc" -eq 0 ] && python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ok"; assert d["routing_required"] is True; assert d["references"] and all(r["readable"] for r in d["references"])' <<<"$out"; then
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
if [ "$rc2" -eq 1 ] && grep -q 'required by wikis.json but the rules file is missing' <<<"$out2"; then
  ok "missing routing file blocks when routing is required"; else no "missing routing file blocks when routing is required" "$out2"; fi

rm "$hub-ownership.md"
set +e; out3="$("$CLI" route-preflight --hub "$hub")"; rc3=$?; set -e
if [ "$rc3" -eq 1 ] && grep -q 'reference a missing file' <<<"$out3"; then
  ok "missing referenced ownership file blocks routing"; else no "missing referenced ownership file blocks routing" "$out3"; fi

: > "$hub/routing.md"
set +e; out4="$("$CLI" route-preflight --hub "$hub")"; rc4=$?; set -e
if [ "$rc4" -eq 1 ] && grep -q 'rules file is empty' <<<"$out4"; then
  ok "empty routing file blocks routing"; else no "empty routing file blocks routing" "$out4"; fi

plain="$tmp/plain"; mkdir -p "$plain/topics"; echo '{"wikis":{}}' > "$plain/wikis.json"
set +e; out5="$("$CLI" route-preflight --hub "$plain")"; rc5=$?; set -e
if [ "$rc5" -eq 0 ] && grep -q '"routing_required": false' <<<"$out5"; then
  ok "hubs without routing settings are not blocked"; else no "hubs without routing settings are not blocked" "$out5"; fi

echo "Results: $pass passed, $fail failed, $((pass+fail)) total"
[ "$fail" -eq 0 ]
