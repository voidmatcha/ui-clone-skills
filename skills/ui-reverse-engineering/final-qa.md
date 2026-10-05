# Final QA — Step 5

Final verification for [SKILL.md](SKILL.md); screenshots alone cannot certify completion.

Before visual closeout, inspect source: the default output needs a React entry,
authored UI components, and Tailwind use without source-CSS conflict. Static
HTML driven only by TypeScript, or a React root wrapping one page-sized HTML
string, is not a React component rebuild. Label captured markup; a stack
mismatch stays `INCOMPLETE` unless the user requested that alternative.

## 1. Visual QA

```bash
python -m ui_clone.fast qa <url> <impl-url> <component> <session> --impl-root impl
```

Serve the build without waiting for Vite network idle. QA checks health, intro
settling, and six widths (1440/768/390 fully; 1024/1280/1600 for height/DOM):

1. **Heights first** — fix document/section drift before pixel differences.
2. **Theme variants** — reload varying references for a matching theme;
   otherwise palette parity is inconclusive.
3. **Slices, two layers** — compare matching viewport offsets: strict DOM
   (canvases hidden, AE/SSIM) and loose rendered canvas (SSIM/palette).
   Bounded ref-vs-ref calibration separates noisy or unstable references. A
   failing row within independent-reload reference noise is `noise-bound`: not
   pass, not acceptance evidence.
   Unreachable/repeated slices are `UNMEASURABLE`. If recorded content sections
   exceed the reachable driver range, retain top-slice metrics but mark whole-page
   coverage `UNMEASURABLE`; check lower states with source-observed input.
4. **GPU surfaces** — require a live WebGL/WebGPU context and about six frames
   over two seconds from the matching region on both sides. Static substitutes
   fail. Offscreen targets remain incomplete; inspect requested/observed scroll
   offsets and live rect. Context liveness alone does not prove scene parity.

Main widths check typography/images; 1440 adds keyframes, reveals, and hover.
After QA, read `<ref-root>/<component>/fast-qa.md` (`tmp/ref` by default),
then failing JSON rows. Targeted `--widths` runs write
`fast-qa-iteration.md`. Exit 0 requires all rows to pass.

Reconcile every `opaqueFrameInspections` row with `ROUTING.md`, even without GPU.
Unknown/malformed rows are `INCOMPLETE`; auxiliary frames need
`classificationEvidence`, content frames also need `evidenceStatus: verified`
and `verificationEvidence` for layout/assets, motion, interactions, and renderer.
A parent canvas cannot certify embedded content. Older manifests use
`surface-map.json`; unknown never means no frames.

Default `--jobs 2` isolates browser pairs; use `--jobs 1` under pressure.
Run applicable video/click/hover recorders sequentially with Fast QA.
`--widths <w>` writes iteration-only reports; omit it for final six-width QA.

## 2. Motion QA

Select `skills/visual-debug/scripts/` checks by reference behavior.
Record `APPLICABLE` with results, evidenced `NOT_APPLICABLE`, or `UNMEASURABLE`
in `ROUTING.md`. If absence, media phase, or raw IO/WAAPI signals are ambiguous,
read [media-phase.md](media-phase.md) before skipping or attributing checks.
Resampling cannot certify native timing; unsupported capture cadence remains
unmeasurable, with raw recordings retained.

Reconcile `ROUTING.md` interactions with fresh checks. Missing applicable
results or behavior remain incomplete even when the repair queue is empty.
For gated or virtual-scroll pages, verify post-unlock states with the input
that reaches them; use [stateful experiences](stateful-experience.md) when
recon found substantial gated states. Zero physical scroll range makes the
settled-position pre-filter inapplicable, not wheel/pointer-driven progress
verified. Name the sampled state for each pass.

| Found in recon | Check |
| --- | --- |
| Initial-load splash or disappearing overlay | `video-motion-compare.sh <url> <impl-url> <session> <ref-dir>` plus fresh-navigation appearance, active behavior, exit, and page-readiness checks |
| CSS transitions | `transition-compare.sh <url> <impl-url> <session>` |
| Hover states | `hover-state-compare.sh <url> <impl-url> <session> <ref-dir>` |
| Click states (tabs, accordions, menus) | `click-state-compare.sh <url> <impl-url> <session> <ref-dir>` |
| Scroll-driven motion, pins, reveals | `video-motion-compare.sh <url> <impl-url> <session> <ref-dir>` |
| Custom or variable fonts | `font-parity-check.sh <session> <url> <impl-url> <ref-dir>` |

When `transition-spec.json` declares observed controls, use
`MAX_CLICK_TARGETS=0` or `MAX_HOVER_TARGETS=0` for the corresponding check:
declarations still run without speculative discovery. Check other controls
separately only when recon shows they apply.

A failed or missing hover-discovery artifact is `UNMEASURABLE`, not proof of no hover. Scroll mode
compares settled positions and pin/sticky intervals; splash uses timed video.
Zero verified observed/declared hover targets are `INCOMPLETE`; validated
discovery plus a no-hover sweep supports `NOT_APPLICABLE`. Splash distribution
similarity cannot certify failed temporal SSIM; report `UNMEASURABLE`.
If splash timing or masking is ambiguous, follow [media-phase.md](media-phase.md).
For observed scroll motion absent from `motion.json`, set
`UI_CLONE_OBSERVED_SCROLL=1`. Missing/malformed `motion.json` is `INCOMPLETE`.

Transient lifecycle overlays schedule splash even without WAAPI; for an intro
missed by the probe, set `UI_CLONE_OBSERVED_SPLASH=1`. In matched fresh
contexts, verify loader appearance, animation, exit, and control release.
Unclassified IO/WAAPI candidates remain `INCOMPLETE`. Calibrate random physics
against repeated references; structural parity does not prove matching random
trajectories.

Test reversible controls in both directions and dependent state. For wheel/drag
mismatches, align post-intro baselines and compare event timing, capture/cancel,
deltas, duration, and transforms; coordinates miss velocity. Separate capture
drift from runtime defects before tuning; unstable evidence remains unmeasurable.
A click ROI whose reference fails its own recording is `UNMEASURABLE`
(noise-bound), never PASS.

A trigger ROI does not certify its panel. For page-wide effects, measure
`VIDEO_COMPARE_AFFECTED_SELECTOR=body` and retain trigger results separately.
A panel hidden before the action cannot serve as its pre-action measurement ROI.

## 3. Repair loop

After the applicable checks have written their artifacts, build the focused
repair queue:

```bash
python -m ui_clone.fast repair-plan <url> <impl-url> <component> <session> --impl-root impl
```

It writes schema-v2 `repair-plan.json` with failing widths/states, capture
errors, evidence, diagnosis, and rerun commands. `queueEmpty` means no routed
failure remains; `needsFullVerification` stays true. Follow `nextCommand`, fix
the source defect, and rebuild the plan. Use `CLICK_TARGET_IDS` for targeted
click reruns. This is routing, not acceptance: rerun full Fast QA and applicable
motion checks after the queue empties.

For every failing row, decide before editing:

- **Spec wrong** — the value was extracted wrong or missed: re-measure the
  original, fix the spec, then the component.
- **Build wrong** — the spec is right and the builder ignored it: fix the
  component.
- **Checker or measurement wrong** — e.g. a capture taken under an overlay:
  report it with a reproducer instead of changing the clone to satisfy it.

Fix the source, then rerun only the affected check. Unchanged retries add no
evidence. Keep raw logs on disk; inspect verdicts and selected failing rows,
not every frame. Run full QA at the end. If two attempts leave a failure unexplained, follow
[visual-debug](../visual-debug/SKILL.md).
When a resource limit interrupts verification, retain the partial attempt and
report the last completed phase, remaining checks as `NOTRUN` or `UNMEASURABLE`,
and the next focused command. Do not treat interrupted motion as a pass or
discard existing captures to make a retry fit.
