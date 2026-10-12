# Visual-debug tool routing — Step 5

Read this only when [SKILL.md](SKILL.md)'s route table does not give the exact
command. Every script below takes URLs, not pipeline artifacts.

## Commands

```bash
# Explain one failing slice (diff image path from fast-qa.md)
bash "$SCRIPTS_DIR/auto-diagnose.sh" <session> <orig> <impl> <diff.png> [out.json]

# Computed styles of named elements, side by side
bash "$SCRIPTS_DIR/computed-diff.sh" <session> <orig> <impl> "h1" "h2" "img" "button" "header" "main" "footer"

# Structure, layout, hover, and keyframe trees (targeted, not all at once)
bash "$SCRIPTS_DIR/tree-diff.sh"        <session> <orig> <impl> [out-dir]
bash "$SCRIPTS_DIR/layout-tree-diff.sh" <session> <orig> <impl> [out-dir]
bash "$SCRIPTS_DIR/hover-tree-diff.sh"  <session> <orig> <impl> [out-dir]
bash "$SCRIPTS_DIR/keyframes-diff.sh"   <session> <orig> <impl> [out-dir]

# Section boxes and total height
bash "$SCRIPTS_DIR/layout-diff.sh" <session> <orig> <impl>

# Implementation-only structural smells
bash "$SCRIPTS_DIR/stray-absolute-check.sh" <session> <impl> 1280 800
bash "$SCRIPTS_DIR/breakpoint-collision-check.sh" <session> <impl>

# Broad standalone sweep outside fast QA
bash "$SCRIPTS_DIR/batch-scroll.sh" <orig> <impl> <session> <dir>
bash "$SCRIPTS_DIR/batch-compare.sh" <dir>
bash "$SCRIPTS_DIR/dssim-compare.sh" <dir>

# Reclaim disk: dry-run by default, --apply deletes only recomputable
# *-delta-frames / *-delta-timing-frames PNGs whose source frames exist
bash "$SCRIPTS_DIR/transition-frames-clean.sh" --root <root> <transitions-dir> [--apply]
```

Transition recording streams native PNGs under a live reserve guard, losslessly deduplicates repeats, and records storage receipts. The initial guard budgets one native frame; full-family estimates are advisory.
Random timing (source shows random primitives): `transition-envelope.sh --source-root <ref-src> <orig> <impl> <out> <action>` repeats the compare 3+ times; range-consistent, never a pass.

Before comparing, remove implementation-only chrome (dev banners, badges,
overlays) with the implementation's own hide flag; it is an invalid input,
not a product difference.

## Which tool

| Symptom | First tool | Escalation |
| --- | --- | --- |
| Slice differs, cause unclear | `auto-diagnose.sh` | Read the diff image only if it finds nothing |
| CSS, reset, or spacing suspicion | `computed-diff.sh` | `tree-diff.sh` |
| Right style, wrong position | `layout-tree-diff.sh` | Containing block, sticky or pin lifecycle |
| Hover looks wrong | `hover-tree-diff.sh` | Duration, easing, and the hovered element's identity |
| Entrance or scroll curve wrong | `keyframes-diff.sh` | Compare `motion.json` params with the implementation |
| Breaks only at one width | `breakpoint-collision-check.sh` | `layout-diff.sh` at that width |
| Footer or section vanished | `stray-absolute-check.sh` | Positioned ancestors |

Fix critical rows first; each report is severity sorted.

## Output and cleanup

Read summaries before raw JSON, keep eval output in files, and close each
session you opened by name, including on errors.
