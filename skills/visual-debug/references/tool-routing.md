# Visual-debug tool routing — Step 5

Read this only when [SKILL.md](../SKILL.md)'s route table does not give the exact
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
VIEW_W=1440 bash "$SCRIPTS_DIR/layout-health-check.sh" <session> <orig> <impl> [out-dir]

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

Transition extraction streams native-resolution PNGs under a live reserve guard,
losslessly deduplicates repeats, and records storage receipts. Lossless extraction
does not remove compression already present in the browser recording. Selector
working clips use lossless FFV1 to avoid introducing a second encoding artifact.
For a bounded raw-pixel diagnostic, `scripts/verify/lib/record_cdp_png.mjs`
accepts an explicit isolated-session loopback `--endpoint`, `--target-id`, and
fresh `--out` directory. Set `--duration-ms`, `--max-frames`, `--max-bytes`, and
`--min-free-bytes` for the available resources. Wait for `--ready-file` before
trusted input; `--stop-file` requests clean shutdown. Do not attach to a daily
browser or change application clocks. The recorder retains received PNG bytes
and CDP frame-swap timestamps without resampling; it cannot prove delivery of
every browser frame. Its receipt is diagnostic and explicitly ineligible for
canonical comparison. Signals, missing timestamps, hidden targets, unexpected
navigation, and resource exhaustion retain failed partial evidence.
When late pixel changes coincide with codec keyframes, compare decoded raw
frames and live PNG evidence before attributing them to an interaction. Retain
the failed recording; encoding artifacts do not justify a threshold or mask waiver.
The initial guard budgets one native frame; full-family estimates are advisory.
Random timing (source shows random primitives): `transition-envelope.sh --source-root <ref-src> <orig> <impl> <out> <action>` repeats the compare 3+ times; range-consistent, never a pass.

Before comparing, remove implementation-only chrome (dev banners, badges,
overlays) with the implementation's own hide flag; it is an invalid input,
not a product difference.

## Which tool

| Symptom | First tool | Escalation |
| --- | --- | --- |
| Slice differs, cause unclear | `auto-diagnose.sh` | Fix a named covering element before fonts or spacing. Read the diff image only if it finds nothing |
| CSS, reset, or spacing suspicion | `computed-diff.sh` | `tree-diff.sh` |
| Right style, wrong position | `layout-tree-diff.sh` | Containing block, sticky or pin lifecycle |
| Hover looks wrong | `hover-tree-diff.sh` | Duration, easing, and the hovered element's identity |
| Entrance or scroll curve wrong | `keyframes-diff.sh` | Compare `motion.json` params with the implementation |
| Breaks only at one width | `breakpoint-collision-check.sh` | `layout-diff.sh` at that width |
| Footer or section vanished | `stray-absolute-check.sh` | Positioned ancestors |

Run keyframe checks at the failing width with `VIEW_W=390` or the relevant
pixel width. Read `bindingDiffs` for changes in counts, delay, duration,
easing and playback settings. The check compares computed uses of each
animation name in document order, including generated before and after
content. Compare the `target` fields when both elements have short text or
accessible labels. Empty or repeated labels leave target identity uncertain.
The `renamed` map pairs unique identical declarations under different names.
Confirm any script that listens for an animation name separately.
Check `rangeStart` and `rangeEnd` when the timeline follows scroll or view
progress. Unused rules stay in the inventory. Unreadable definitions and
later opaque stylesheets that could override a used rule leave the comparison
unresolved. Check `unreadableSheets` and `possibleOverrides` on both pages. A matching declaration cannot establish
the time of the first visible frame. Replay the input to measure that.

## GPU motion mismatch

An `animates` mismatch is a symptom, not proof of broken physics. Inspect the
retained frames, motion summaries, and sampling context before rerunning QA.
Keep the implementation and checker fixed during diagnosis.
GPU rows retain `motionSummaries` and per-side `samplingContext` receipts.
`visible-at-boundaries` describes the observations before and after capture,
not continuous foreground monitoring. Document/load-event age is not the time
since the experience became ready; establish that separately when it matters.

1. Establish comparable state: target visible and on-screen, document active,
   loader gone, same route/scroll/camera state, pointer position, and elapsed
   time since readiness. A hidden tab or different initialization age can change
   simulation behavior. Record unknown state rather than assuming equality.
2. Separate idle motion from input response. On both sides, capture a short idle
   interval, the same observed pointer/drag action, and the return to idle. Record
   actual trusted input and resulting transforms or frame deltas. A JavaScript
   state mutation proves only the controlled condition, not user interaction.
3. If only the implementation remains frozen under comparable input, inspect its
   render loop, visibility/route guards, physics sleep, and resource readiness
   against source evidence. Do not force perpetual wake-up to satisfy a metric.
   If repeated references disagree, investigate sampling and stochastic state
   before tuning the clone. Randomness is not an automatic checker exemption.
4. Return the cause as implementation, capture/checker, or unresolved, with the
   evidence and smallest next experiment. After a justified fix, repeat that
   diagnostic, then run fresh canonical QA. Diagnostic liveness alone cannot
   certify scene fidelity or clear an earlier canonical failure.

For document-height drift with matching main boxes, inspect the lowest overflow
edge and its contributing element, margins, pseudo-elements, and fixed/absolute
containing blocks. Do not insert a spacer to match a total without a source cause.
For collapsed controls or shortened sticky sections, check the layout health
[display and first-child diagnostics](common-selectors.md#css-framework--legacy-bundle-class-collision-canaries).

## Output and cleanup

Read summaries before raw JSON, keep eval output in files, and close each
session you opened by name, including on errors.
