# Final QA — Step 5

Final verification for [SKILL.md](SKILL.md).

Inspect source: the default output needs a React entry,
authored UI components, and Tailwind without source-CSS conflict. Static
HTML driven only by TypeScript, or a React root wrapping one page-sized HTML
string, is not a React component rebuild. Label captured markup; a stack
mismatch stays `INCOMPLETE` unless the user requested that alternative.

## 1. Visual QA

```bash
python -m ui_clone.fast qa <url> <impl-url> <component> <session> --impl-root impl
```

Serve without waiting for Vite network idle. QA checks health, intro
settling, and six widths (1440/768/390 fully; 1024/1280/1600 for height/DOM):

1. **Heights first** — fix document/section drift before pixel differences.
2. **Theme variants** — reload for a matching theme; otherwise palette parity is inconclusive.
3. **Slices, two layers** — compare matching viewport offsets: strict DOM
   (canvases hidden, AE/SSIM) and loose rendered canvas (SSIM/palette).
   Bounded ref-vs-ref calibration separates noisy references. A failing row
   within the worst of K reloads (default 3) is `noise-bound`: not a pass.
   Re-measure grading changes on a real run. Random widths are
   `stochastic`; `envelope` is a hint only (`docs/agent-cli.md`).
   Unreachable, repeated (including fixed overlays), or flat-reference slices
   (`reference-frame-uniform`, recaptured once) are `UNMEASURABLE`; a uniform
   clone over reference content FAILs. Content beyond the reachable driver
   makes whole-page coverage `UNMEASURABLE`; inspect lower states with observed input.
4. **GPU surfaces** — require a live WebGL/WebGPU context and about six frames
   over two seconds from matching regions on both sides. Static substitutes
   fail. Offscreen targets remain incomplete; inspect scroll
   offsets and rect. Context liveness does not prove scene parity.

Main widths check typography/images; 1440 adds keyframes, reveals, hover.
After QA, read `<ref-root>/<component>/fast-qa.md` (`tmp/ref` by default),
then failing JSON rows. Exit 0 requires every applicable row to pass.

`completion.tier` is `PASS`, `PASS_WITH_CHECKER_LIMITS`, or `INCOMPLETE`. The
limit tier needs zero failing rows, a receipt per non-passing row
(`reference-baseline-outlier`; motion wrappers write `load-latency-driven`,
`network-latency-driven`), and every applicable Fast QA and motion check run.
Report `coverageText` and `notMeasured`; never complete, exits 1. Failing,
unexplained `UNMEASURABLE`, or unrun rows stay `INCOMPLETE`.

Reconcile `opaqueFrameInspections` with `ROUTING.md`.
Unknown/malformed rows are `INCOMPLETE`; auxiliary frames need
`classificationEvidence`, content frames also need `evidenceStatus: verified`
and `verificationEvidence` for layout/assets, motion, interactions, and renderer.
A parent canvas cannot certify embedded content. Older manifests use
`surface-map.json`; unknown never means no frames.

Default `--jobs 2` isolates browser pairs; `--jobs 1` under pressure.
Run applicable video/click/hover recorders sequentially, then
`python -m ui_clone.fast completion <component>` for the final tier (a result older than the clone is `stale`).
`--widths <w>` writes iteration-only `fast-qa-iteration.md`; omit it for final six-width QA.

## 2. Motion QA

Select `skills/visual-debug/scripts/` checks by behavior.
Record `APPLICABLE` with results, evidenced `NOT_APPLICABLE`, or `UNMEASURABLE`
in `ROUTING.md`. If absence, media phase, or raw IO/WAAPI signals are ambiguous,
read [media-phase.md](media-phase.md) before skipping or attributing checks.
Resampling cannot certify native timing; unsupported cadence stays unmeasurable.

Reconcile `ROUTING.md` interactions with fresh checks. Missing applicable
results or behavior remain incomplete even when the repair queue is empty.
For gated or virtual-scroll pages, verify post-unlock states with the input
that reaches them; use [stateful experiences](stateful-experience.md) for
substantial gated states. Zero physical scroll range makes the
settled-position pre-filter inapplicable. Name each pass's sampled state.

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
declarations still run without discovery.

A failed or missing hover-discovery artifact is `UNMEASURABLE`, not proof of no hover. Hover requires a closing verdict; a truncated result is incomplete, a failed fallback fails, and capped sweeps disclose sampled targets. Scroll mode
compares settled positions and pin/sticky intervals; splash uses timed video.
Zero verified observed/declared hover targets are `INCOMPLETE`; validated
discovery plus a no-hover sweep supports `NOT_APPLICABLE`. Splash distribution
similarity cannot certify failed temporal SSIM (`UNMEASURABLE`).
For observed scroll motion absent from `motion.json`, set
`UI_CLONE_OBSERVED_SCROLL=1`. Missing/malformed `motion.json` is `INCOMPLETE`.

Transient overlays or partial lifecycle evidence schedule splash without WAAPI; for an intro
missed by the probe, set `UI_CLONE_OBSERVED_SPLASH=1`. Unclassified IO/WAAPI
candidates remain `INCOMPLETE`. Calibrate random physics against repeated
references; structural parity does not prove matching random trajectories.

Test reversible controls in both directions and dependent state. For wheel/drag
mismatches, align post-intro baselines and compare event timing, capture/cancel,
deltas, duration, and transforms; coordinates miss velocity. Separate capture
drift from runtime defects before tuning; unstable evidence remains unmeasurable.
A click ROI whose reference fails its own recording is `UNMEASURABLE`
(noise-bound), never PASS.
Unusable transition self-calibration makes rescued comparisons `NOISE-BOUND`, never PASS.

A trigger ROI does not certify its panel. For page-wide effects, measure
`VIDEO_COMPARE_AFFECTED_SELECTOR=body` (it widens the ROI only) and retain trigger results separately.
A hidden panel cannot be its pre-action ROI.

## 3. Repair loop

After the applicable checks have written their artifacts, build the focused
repair queue:

```bash
python -m ui_clone.fast repair-plan <url> <impl-url> <component> <session> --impl-root impl
```

It writes schema-v2 `repair-plan.json` with failing widths/states, unmatched
sections, evidence, diagnosis, and rerun commands. `queueEmpty` means no routed
failure remains; `needsFullVerification` stays true. Follow `nextCommand`, fix
the source defect, and rebuild the plan. Use `CLICK_TARGET_IDS` for targeted
click reruns. Routing is not acceptance: rerun Fast QA and the
motion checks after the queue empties.

For every failing row, decide before editing:

- **Spec wrong** — the value was extracted wrong or missed: re-measure the
  original, fix the spec, then the component.
- **Build wrong** — the spec is right and the builder ignored it: fix the
  component.
- **Checker or measurement wrong** — e.g. a capture taken under an overlay:
  report it with a reproducer instead of changing the clone to satisfy it.

Fix the source, then rerun only the affected check; unchanged retries add no
evidence. Retain logs; repair failures until resolved or an explicit scope/resource
limit stops work. Run full QA after the final edit. If two attempts leave a
failure unexplained, follow [visual-debug](../visual-debug/SKILL.md).
When a resource limit interrupts verification, retain the partial attempt and
report the last completed phase, remaining checks as `NOTRUN` or `UNMEASURABLE`,
and the next command.
