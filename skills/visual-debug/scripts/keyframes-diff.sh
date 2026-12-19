#!/usr/bin/env bash
# keyframes-diff.sh — Compare @keyframes declarations between ref and impl
#
# Extracts all @keyframes rules from both pages' stylesheets and diffs:
#   1. Keyframes only on one side (missing/extra animations)
#   2. Same-name keyframes with different step properties
#
# Catches:
#   - Missing entrance animations (hero text fade-in)
#   - Different timing curves baked into @keyframes
#   - Wrong @keyframes referenced via animation-name
#
# Usage: bash keyframes-diff.sh <session> <orig-url> <impl-url> [out-dir]

set -euo pipefail

if ! command -v agent-browser &>/dev/null; then
  echo "ERROR: agent-browser not found"; exit 2
fi

SESSION="${1:?Usage: keyframes-diff.sh <session> <orig-url> <impl-url> [out-dir]}"
ORIG_URL="${2:?Missing orig-url}"
IMPL_URL="${3:?Missing impl-url}"
OUT_DIR="${4:-tmp/keyframes-diff}"

VIEW_W="${VIEW_W:-1440}"
VIEW_H="${VIEW_H:-900}"
WAIT_MS="${WAIT_MS:-3000}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${UI_CLONE_ROOT:-}"
if [ -z "$ROOT" ]; then
  for root in "$SCRIPT_DIR/../../.." "${PLUGIN_ROOT:-}" "${CODEX_PLUGIN_ROOT:-}" "${CLAUDE_PLUGIN_ROOT:-}"; do
    if [ -n "$root" ] && [ -f "$root/ui_clone/fast/keyframes.py" ]; then
      ROOT="$root"
      break
    fi
  done
fi
if [ -z "$ROOT" ] || [ ! -f "$ROOT/ui_clone/fast/keyframes.py" ]; then
  echo "ERROR: set UI_CLONE_ROOT to a checkout with ui_clone/fast/keyframes.py" >&2
  exit 2
fi
EXTRACT_JS=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from ui_clone.fast.keyframes import EXTRACT_JS; print(EXTRACT_JS)' "$ROOT")

mkdir -p "$OUT_DIR"

REF_SESS="${SESSION}-kf-ref"
IMPL_SESS="${SESSION}-kf-impl"

# L-MEA-13 class: macOS mktemp needs TRAILING Xs — create then rename.
TMP_IMPL="$(mktemp /tmp/kf-impl-XXXXXX)"
mv "$TMP_IMPL" "${TMP_IMPL}.json"
TMP_IMPL="${TMP_IMPL}.json"
# L-MEA-13 class: macOS mktemp needs TRAILING Xs — create then rename.
TMP_REF="$(mktemp /tmp/kf-ref-XXXXXX)"
mv "$TMP_REF" "${TMP_REF}.json"
TMP_REF="${TMP_REF}.json"

cleanup() {
  agent-browser --session "$REF_SESS" close >/dev/null 2>&1 || true
  agent-browser --session "$IMPL_SESS" close >/dev/null 2>&1 || true
  rm -f "$TMP_IMPL" "$TMP_REF"
}
trap cleanup EXIT

echo "═══ Keyframes Diff ═══"
echo "  orig: $ORIG_URL"
echo "  impl: $IMPL_URL"
echo ""

capture() {
  local session="$1" url="$2" output="$3"
  agent-browser --session "$session" open "$url" >/dev/null
  agent-browser --session "$session" set viewport "$VIEW_W" "$VIEW_H" >/dev/null
  agent-browser --session "$session" wait "$WAIT_MS" >/dev/null
  agent-browser --session "$session" eval "$EXTRACT_JS" > "$output"
}

capture "$REF_SESS" "$ORIG_URL" "$TMP_REF"
capture "$IMPL_SESS" "$IMPL_URL" "$TMP_IMPL"

if [ ! -s "$TMP_REF" ] || [ ! -s "$TMP_IMPL" ]; then
  echo "ERROR: keyframes extraction returned empty"; exit 2
fi

python3 -I - "$TMP_REF" "$TMP_IMPL" "$OUT_DIR" "$ROOT" live <<'PYEOF'
import json, sys, os
sys.path.insert(0, sys.argv[4])
from ui_clone.fast.keyframes import compare_captures, keyframes_diff_result

def parse(path):
    with open(path) as f: raw = f.read().strip()
    if raw.startswith('"') and raw.endswith('"'):
        return json.loads(json.loads(raw))
    return json.loads(raw)

ref  = parse(sys.argv[1])
impl = parse(sys.argv[2])
out_dir = sys.argv[3]

# Retain the plain rule-map format for previously exported declaration-only reports.
live = len(sys.argv) > 5 or any(isinstance(d, dict) and isinstance(d.get("keyframes"), dict) for d in (ref, impl))
if live:
    result = compare_captures(ref, impl, tol=0)
    if "missing" not in result:
        sys.exit("Invalid keyframe capture")
    ref, impl = ref["keyframes"], impl["keyframes"]
else:
    result = keyframes_diff_result(ref, set(ref), impl, tol=0)
ref_names, impl_names = set(ref), set(impl)
only_ref = sorted(ref_names - impl_names)
only_impl = sorted(impl_names - ref_names)
shared_diffs = result["different"]
status = "PASS" if result["pass"] else "WARN"

# ── Markdown ──
md = os.path.join(out_dir, "keyframes-diff.md")
with open(md, "w") as f:
    f.write("# Keyframes Diff Report\n\n")
    f.write(f"**Ref keyframes**: {len(ref_names)}  ")
    f.write(f"**Impl keyframes**: {len(impl_names)}  ")
    f.write(f"**Only ref**: {len(only_ref)}  ")
    f.write(f"**Only impl**: {len(only_impl)}  ")
    f.write(f"**Shared with diffs**: {len(shared_diffs)}\n\n")

    f.write(f"**{status}** {result['detail']}\n\n")
    if live:
        f.write("The rule inventory includes unused CSS. The verdict checks referenced rules and computed bindings.\n\n")
    if result.get("renamed"):
        f.write("## Identical declarations with changed names\n\n")
        for original, candidate in result["renamed"].items():
            f.write(f"- `{original}` → `{candidate}`\n")
        f.write("\n")
    if only_ref:
        f.write("## Rule names only in ref\n\n")
        for n in only_ref:
            f.write(f"- `{n}` ({len(ref[n])} steps)\n")
        f.write("\n")
    if only_impl:
        f.write("## Only in impl (extra)\n\n")
        for n in only_impl:
            f.write(f"- `{n}` ({len(impl[n])} steps)\n")
        f.write("\n")
    if shared_diffs:
        f.write("## Shared keyframes with property diffs\n\n")
        for sd in shared_diffs:
            f.write(f"### `@keyframes {sd['name']}`\n\n")
            f.write("| Stop | Property | Ref | Impl |\n|---|---|---|---|\n")
            for d in sd["diffs"][:30]:
                f.write(f"| {d['stop']} | `{d['prop']}` | {d['ref']} | {d['impl']} |\n")
            f.write("\n")

# ── JSON ──
payload = {
    **result,
    "only_ref": only_ref,
    "only_impl": only_impl,
    "shared_diffs": shared_diffs,
}
js = os.path.join(out_dir, "keyframes-diff.json")
with open(js, "w") as f:
    json.dump(payload, f, indent=2)

# Keep transition artifacts under <ref-dir>/transitions. Preserve the legacy
# root JSON for existing diagnostic consumers.
if os.path.basename(out_dir) == "transitions":
    root_js = os.path.join(os.path.dirname(out_dir), "keyframes-diff.json")
    with open(root_js, "w") as f:
        json.dump(payload, f, indent=2)

# ── Canonical result artifact ──
# The stable result artifact is transitions/keyframes-diff-result.txt.
result_path = os.path.join(out_dir, "keyframes-diff-result.txt")
with open(result_path, "w") as f:
    f.write(
        f"keyframes-diff: ref={len(ref_names)} impl={len(impl_names)} "
        f"only_ref={len(only_ref)} only_impl={len(only_impl)} "
        f"bindings_changed={result.get('bindingDiffCount', 0)} "
        f"shared_diffs={len(shared_diffs)} -> {status}\n"
    )
    f.write(result["detail"] + "\n")
    for name, candidate in result.get("renamed", {}).items():
        f.write(f"RENAMED {name} -> {candidate}\n")
    for n in result["missing"]:
        f.write(f"MISSING {n}\n")
    for sd in shared_diffs:
        f.write(f"DIFF {sd['name']} ({len(sd['diffs'])} property diff(s))\n")

print(f"  Ref: {len(ref_names)} keyframes, Impl: {len(impl_names)} keyframes")
print(f"  Only ref:  {len(only_ref)}  (rule names)")
print(f"  Only impl: {len(only_impl)} (extra)")
print(f"  Shared with diffs: {len(shared_diffs)}")
print(f"  Report: {md}")

print(f"  {status} {result['detail']}")
sys.exit(0 if result["pass"] else 1)
PYEOF
