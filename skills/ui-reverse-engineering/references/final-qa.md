# Final QA — Step 5

## Default pass

Run once, sequentially:

```bash
python -m ui_clone.fast held <url> <impl-url> --intro 200,600,1200,2400,5000 \
  --intro-ms 5000 --settle-ms 1000 --offsets <scroll positions> --moving \
  --hover <selector> --out tmp/ref/<component>/held-1
python -m ui_clone.fast qa <url> <impl-url> <component> <session> --impl-root impl
```

`held` samples equal clock times. Choose times inside effects and unique, reachable
controls. For staggered reveals replace `--moving` with `--moving-at 64,160,288`.
Inspect residual differences and repair confirmed `clone` rows. For missing targets or
canvases preserve the reference class on the corresponding element and verify behavior.
Do not retry `UNMEASURABLE` rows unchanged or wait for lower load.
To name the elements behind a wrong delay, easing or stagger, run
`node "$UI_CLONE_ROOT/bin/ui-clone" find-motion --url <url> --copy <impl-url> --watch-ms 3000 --out <new dir>`
from load, and again with `--scroll-to <px>` or `--click <css>`. It is diagnostic and changes no row.

Require React entry/authored components and conflict-free Tailwind. Static HTML/
TypeScript or page-sized strings in React do not prove component reconstruction.
Label captured markup; unrequested stack mismatches remain `INCOMPLETE`.

## 1. Visual QA

Set scope first. Desktop defaults to 1440px. Responsive fully checks 1440/768/390
and DOM/height bands at 1024/1280/1600. Custom uses
`--scope custom --required-widths 390,768` for declared widths fully.
Preserve responsive CSS and disclose unverified layouts. Keep scope through
repairs (`--widths` with original scope/required widths); final QA omits overrides.
For blocking covers add `--entry-target` and repeat reviewed `--entry-selector` as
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

Under pressure use `--jobs 1`.
Results older than implementation are `stale`. Match click/hover `VIEWPORTS` and
video/transition `VIEW_W`/`VIEW_H` to scope, repeating required layouts and keeping
optional runs separate. Disclose `motionReview` gaps.
Separate `fidelity.settled`/`fidelity.motion`. Capture first reveal, active frames,
reversal and return after jumping past targets, with input/sample times and worst
intermediate error. Paused timelines/repeated stills cannot prove native motion.
When handling automatic galleries retain elapsed time alongside paired states. Separate hover
endpoints, CSS timing and trajectory.

## 2. Motion recordings

When verifying a full clone follow [recordings](motion-recordings.md).
Honor narrower requests and disclose unchecked families.

## 3. Repair loop

```bash
python -m ui_clone.fast repair-plan <url> <impl-url> <component> <session> --impl-root impl
```

Check `captureReview`, `pairedTiming`, `scrollMotion` and `responseDiagnostic`.
Unset iteration-only `UI_CLONE_HOVER_REPLAY=1` before final QA.
Retest repairs across recon states with
`python -m ui_clone.fast state-check <source-origin> <current-origin> --candidate <new-origin> --plan plan.json --out <new-dir>`.
Resolve regressions before full QA.

Review `nativeChecks` for virtual scroll or canvas input. Verify readiness and
the selector. Treat source line hints as leads. Review `recordingQueue` against scope and safe inputs. Run applicable recorders
serially across remaining widths, then `python -m ui_clone.fast completion <component> --impl-root impl --criteria`.
Check `reachableDiagnostics`, `phaseDiagnosis` and GPU `sequenceDiagnostics` before
editing. Diagnostics cannot close gaps.

Read diagnosis before `nextCommand`.
Click subsets use `CLICK_TARGET_IDS`. `queueEmpty` requires fresh scoped QA/motion;
`needsFullVerification` stays true. Remeasure wrong specs, repair components and reproduce checker defects separately. Rerun affected checks.
After two unexplained failures use
[visual diagnosis](field-guide.md#capture-and-diagnosis). When handling GPU motion follow
[tool routing](field-guide.md#render-order) before another
whole-page comparison. Freeze implementation/checker bytes before full QA; edits require new receipts.
On interruption keep
partial evidence, phase, next command, `NOTRUN`/`UNMEASURABLE` checks and storage
receipt. Resolve constraints before resuming. Run families
sequentially with lossless deduplication/live reserve guard. 
