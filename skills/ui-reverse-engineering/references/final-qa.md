# Final QA — Step 5

Require React entry/authored components and conflict-free Tailwind. Static HTML/
TypeScript or page-sized strings in React do not prove component reconstruction.
Label captured markup; unrequested stack mismatches remain `INCOMPLETE`.

## 1. Visual QA

```bash
python -m ui_clone.fast qa <url> <impl-url> <component> <session> --impl-root impl
```

Set scope first. Desktop defaults to 1440px. Responsive fully checks 1440/768/390
and DOM/height bands at 1024/1280/1600. Custom uses
`--scope custom --required-widths 390,768` for declared widths fully.
Preserve responsive CSS and disclose unverified layouts. Keep scope through
repairs (`--widths` with original scope/required widths); final QA omits overrides.
When handling covers repeat reviewed `--entry-selector` as
[`UI_CLONE_ENTRY_SELECTOR`](field-guide.md#scope-and-acceptance).
When nominating builds, use [the nomination protocol](field-guide.md#scope-and-acceptance).
When requiring declared experiences, [pin requirements](field-guide.md#scope-and-acceptance).

Fix document/section heights before pixels. Match theme variants or report palette
inconclusive. Compare identical viewport offsets in strict DOM (hidden canvases,
AE/SSIM) and loose canvas (SSIM/palette) layers. Ref-vs-ref calibration bounds
noise; within-worst-of-K reloads (default 3) is `noise-bound`, not passing.
Remeasure grading changes on real runs. Random widths are `stochastic`; envelopes
are hints. Unreachable/repeated/fixed-overlay or flat-reference slices are
`UNMEASURABLE` (uniform reference recaptured once); uniform clones over content fail.
Content beyond the reachable driver leaves whole-page coverage unmeasurable.
GPU needs live contexts and ~6 frames/2s from matched regions. Static substitutes
fail, offscreen surfaces remain incomplete, and liveness cannot prove scene parity.
Check typography/images plus scoped motion/interactions. Read `fast-qa.md`, then
failing JSON rows. Exit 0 requires all applicable rows passing.

`completion.tier` is `PASS`, `PASS_WITH_CHECKER_LIMITS` or `INCOMPLETE`.
Checker limits need zero failures, every applicable check run, and receipts for
nonpassing rows (`reference-baseline-outlier`, `load-latency-driven`,
`network-latency-driven`). Report `coverageText`/`notMeasured`; limits never complete
and exit 1. Failures, unexplained unmeasurable rows or missing runs remain incomplete.
When handling opaque frames apply [stateful experiences](stateful-experience.md).

Under pressure use `--jobs 1` (default 2 isolated pairs). Run video/click/hover
recorders sequentially, then `python -m ui_clone.fast completion <component>`.
Results older than implementation are `stale`. Match click/hover `VIEWPORTS` and
video/transition `VIEW_W`/`VIEW_H` to scope, repeating required layouts and keeping
optional runs separate. Refresh audits after edits; disclose `motionReview` gaps.
Separate `fidelity.settled`/`fidelity.motion`. Capture first reveal, active frames,
reversal and return after jumping past targets, with input/sample times and worst
intermediate error. Paused timelines/repeated stills cannot prove native motion.
When handling automatic galleries retain elapsed time alongside paired states. Separate hover
endpoints, CSS timing and trajectory.

## 2. Motion QA

Record `APPLICABLE`, evidenced `NOT_APPLICABLE` or `UNMEASURABLE` in `ROUTING.md`.
When handling ambiguous absence/media/raw IO/WAAPI use [media-phase.md](media-phase.md).
Unsupported cadence stays unmeasurable; resampling cannot certify native timing.
When handling exact scroll use [timing checks](field-guide.md#repeated-inputs).
Reconcile fresh results with obligations. Gated/virtual states need native unlock
and reachable inputs; zero physical range invalidates settled-position filtering.
Name sampled states; missing behavior/results remain incomplete.

Select `skills/visual-debug/scripts/` wrappers. Splash/disappearing overlay and
scroll/pins/reveals use `video-motion-compare.sh`; transitions use
`transition-compare.sh`; hover/click use `hover-state-compare.sh`/
`click-state-compare.sh`. Arguments are `<url> <impl-url> <session> <ref-dir>`,
except transitions omit ref-dir. Custom/variable fonts use
`font-parity-check.sh <session> <url> <impl-url> <ref-dir>`.

Splash requires fresh appearance, active behavior, exit and page readiness.
Partial lifecycle/overlays schedule it without WAAPI. Set `UI_CLONE_OBSERVED_SPLASH=1`
for missed intros and `UI_CLONE_OBSERVED_SCROLL=1` for observed uncaptured scroll.
Missing/malformed `motion.json` or unclassified IO/WAAPI remains incomplete.
Scroll compares settled/pin intervals; splash uses timed video. Distribution cannot
rescue temporal SSIM. Random physics requires repeated references; structure alone
cannot establish random trajectory parity.

Declared controls in `transition-spec.json` still run with discovery disabled
(`MAX_CLICK_TARGETS=0`/`MAX_HOVER_TARGETS=0`). When handling gated `setupScript`, reversals
and page-wide effects use [stateful experiences](stateful-experience.md).
Hover needs valid discovery and a closing verdict. Missing/truncated evidence
is incomplete, failed fallback fails, caps disclose sampled targets. Only validated
discovery plus no-hover sweep supports `NOT_APPLICABLE`.

### Source-observed runtime states

Replay [observed states](runtime-state-checks.md) on both sides and retain
`ROUTING.md` obligations until fresh evidence resolves them. Scoped visual passes
cannot establish whole-clone completion.

## 3. Repair loop

```bash
python -m ui_clone.fast repair-plan <url> <impl-url> <component> <session> --impl-root impl
```

Read schema-v2 diagnosis before `nextCommand`; verification does not repair.
Click subsets use `CLICK_TARGET_IDS`. `queueEmpty` requires fresh scoped QA/motion;
`needsFullVerification` stays true. Wrong specs require measurement, wrong builds
require component fixes, and checker/capture defects require reproducers rather
than compensating clone edits. Fix causes, rerun affected checks and retain logs.
Unchanged retries add no evidence. After two unexplained failures use
[visual diagnosis](field-guide.md#capture-and-diagnosis). When handling GPU motion follow
[tool routing](field-guide.md#render-order) before another
whole-page comparison. Record hypothesis, observation and change.
Freeze implementation/checker bytes before full QA; edits require new receipts.
Continue until resolved or explicit scope/resource limits. On interruption keep
partial evidence, phase, next command, `NOTRUN`/`UNMEASURABLE` checks and storage
receipt. Resolve constraints before resuming; estimates are advisory. Run families
sequentially with lossless deduplication/live reserve guard. Short diagnostics
cannot replace required comparison windows.
