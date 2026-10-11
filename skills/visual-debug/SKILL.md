---
name: visual-debug
description: "Diagnose why an existing implementation differs from reference evidence using AE/SSIM, pixel, section, computed-style, and transition diffs. Use for post-implementation mismatch or repair guidance; not baseline capture or full clone generation."
metadata:
  filePattern:
    - "**/tmp/ref/**/fast-qa.json"
    - "**/tmp/ref/**/slices/**"
    - "**/tmp/ref/**/frames/**"
    - "**/tmp/ref/**/diff/**"
    - "**/side-by-side/**"
  bashPattern:
    - "compare.*metric"
    - "ffmpeg.*ssim"
    - "ae-compare"
    - "batch-compare"
    - "batch-scroll"
    - "computed-diff"
    - "auto-diagnose"
  priority: 90
---


# Visual Debug

Explain why an implementation differs from its reference and name the fix,
using deterministic comparisons first and images last.

- **Use when:** a clone exists and a `fast-qa.json` row fails or the user reports a mismatch.
- **Input:** `tmp/ref/<component>/` evidence plus the implementation URL.
- **Output:** per failing row, the diagnosis and re-verify command (below).
- **First command:** read `tmp/ref/<component>/fast-qa.md`; see
  [Route from the QA report](#route-from-the-qa-report).

## Boundary and return contract

- Use this skill when a clone already exists: a failing `fast-qa.json` row, or
  a mismatch the user reports. Missing reference evidence goes to
  [ui-capture](../ui-capture/SKILL.md); building or rebuilding a clone goes to
  [ui-reverse-engineering](../ui-reverse-engineering/SKILL.md).
- Return, per failing row: the region or selector, the measured difference,
  its class (implementation, reference/capture, checker, or unknown), the
  root cause, the fix, and the exact command that re-verifies it. The caller
  owns source edits unless it delegated the repair.
- Matching text, heights, fired events, or a green build do not prove
  appearance or motion parity.

## Required invariants

- Measure before looking. Use the tools below; open a diff image only when the
  tools do not explain the row.
- Never weaken a threshold, mask the measured subject, or edit a checker to clear a failure.
  An explicitly masked splash comparison is diagnostic-only, not acceptance.
  When the checker itself is wrong (e.g. it fails the reference against
  itself), report it with a reproducer.
- Classify before editing, fix one root cause at a time, and re-run only the
  affected check before the full QA.
- Read compact verdicts first; fetch only the failing target's artifact rows.
  Preserve full logs and truncation flags. A summary is not new acceptance.
- Every `agent-browser` command uses `--session <name>`, every eval is an
  IIFE, large output goes to files, and you close each session you opened
  (never `close --all`).

## Setup

Check `agent-browser`, `magick`, `dssim`, and `ffmpeg`; if any is missing,
surface the install command from the repository README instead of running a
remote installer. Resolve scripts from the plugin or checkout:

```bash
SCRIPTS_DIR="${VISUAL_DEBUG_SCRIPTS_DIR:-}"
if [ -z "$SCRIPTS_DIR" ]; then
  for root in "${PLUGIN_ROOT:-}" "${CODEX_PLUGIN_ROOT:-}" "${CLAUDE_PLUGIN_ROOT:-}" "${UI_CLONE_ROOT:-}" "$PWD" "$PWD/.." "${INSTALL_DIR:-$HOME/.local/share/ui-clone-skills}"; do
    [ -n "$root" ] && [ -f "$root/skills/visual-debug/scripts/auto-diagnose.sh" ] && SCRIPTS_DIR=$(cd "$root/skills/visual-debug/scripts" && pwd) && break
  done
fi
[ -n "$SCRIPTS_DIR" ] || { echo "Set VISUAL_DEBUG_SCRIPTS_DIR or PLUGIN_ROOT" >&2; exit 1; }
```

## Route from the QA report

Start from `tmp/ref/<component>/fast-qa.md`; open `fast-qa.json` only for the
rows it names. If there is no report yet, run the QA first
(`python -m ui_clone.fast qa <url> <impl-url> <component> <session> --impl-root impl`).

| Failing row | First step |
| --- | --- |
| `health` | Fix the environment it names (wrong or stale build, missing import, blank page, console error); nothing else is meaningful until it passes |
| Document or section height | Compare section boxes with `layout-diff.sh`, then `computed-diff.sh` on that section; check `recon.json` `clippedContent` for content the page hides |
| DOM-layer slice (`diffFraction` / `ssim`) | `python -m ui_clone.fast.slice_diagnosis <refPath> <implPath>` checks raw backgrounds and vertical displacement; then `auto-diagnose.sh` or `computed-diff.sh` |
| Rendered slice (`rendered`) or GPU surface | The canvas content differs: see the GPU track in [gpu-track.md](../ui-reverse-engineering/gpu-track.md); a failing live-context check means the effect is approximated |
| `typography-parity` | `computed-diff.sh` on the listed text selectors |
| `runtime-image-validity` | Fix the listed `src` paths or the asset copy step |
| `keyframes-diff` / `reveal-trigger` / `transition-fires` | `keyframes-diff.sh`, `hover-tree-diff.sh`, or a scroll-through comparison of the listed elements; reveals must start hidden and appear on scroll |
| Motion scripts from final QA | Their own result files under the ref dir name the failing target |

Alignment crops are diagnostic only. Fix cumulative section/pin geometry in source;
never shift acceptance images. Small AE with low SSIM can mean a wrong background.
If a failing slice reports `visible-video-phase-unverified`, inspect its
`mediaPhase` playback times and visible bounds. Compare the reference and clone
at matching video frames before treating that pixel difference as a layout or
styling defect; the original slice remains failed until fresh QA passes.

Before editing for a slice or motion row, check whether the reference switched
render paths under QA load (fps-driven tier downgrades, persisted session
locks): port such guards instead of forcing either side. A real-progress loader
that finishes earlier on locally served assets is environment timing; never add
delays to match it.

Exact commands and the other diagnostics are in [tool-routing.md](tool-routing.md);
domain selector sets are in [common-selectors.md](common-selectors.md).

## Done

A row is fixed when the command that failed it passes again on fresh
implementation evidence. Clone completion belongs to `ui-reverse-engineering`:
it requires final-scope `fast-qa.json` plus every applicable supplemental motion
row named in its final-QA contract. Report remaining rows and their next command;
do not promote a targeted visual-debug rerun into whole-clone completion.
