# Final QA — Step 5

## Default pass

Run each command once, one after the other:

```bash
python -m ui_clone.fast held <url> <impl-url> --intro 200,600,1200,2400,5000 \
  --intro-ms 5000 --settle-ms 1000 --offsets <scroll positions> --moving \
  --hover <selector> --out tmp/ref/<component>/held-1
python -m ui_clone.fast qa <url> <impl-url> <component> <session> --impl-root impl
```

`held` compares both pages at equal times on one clock, so a busy computer does
not matter. Holding the clock can change the load order: when fresh ordinary visits
agree with each other but not with `held`, match the visits and report the row. Choose intro times and offsets inside each measured effect, and one
`--hover` per kind of control. Hovers run after the last offset, so a header that hides on scroll needs its own run without offsets. `--moving` catches wrong reveal delays. Repair `clone` rows and
rows whose pixels still differ; rerun only those.
When QA cannot find a target or canvas on the clone, add the reference class it names
to the element you rebuilt for it, then rerun QA. The class identifies; it proves nothing.
Then report. Do not retry `UNMEASURABLE` rows or wait for a quieter computer.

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

Under pressure use `--jobs 1`. Run recorders sequentially, then
`python -m ui_clone.fast completion <component>`.
Results older than implementation are `stale`. Match click/hover `VIEWPORTS` and
video/transition `VIEW_W`/`VIEW_H` to scope, repeating required layouts and keeping
optional runs separate. Disclose `motionReview` gaps.
Separate `fidelity.settled`/`fidelity.motion`. Capture first reveal, active frames,
reversal and return after jumping past targets, with input/sample times and worst
intermediate error. Paused timelines/repeated stills cannot prove native motion.
When handling automatic galleries retain elapsed time alongside paired states. Separate hover
endpoints, CSS timing and trajectory.

## 2. Motion recordings

When the user asks for recorded motion follow [recordings](motion-recordings.md).
Otherwise list recorded motion as not checked, never passed or `NOT_APPLICABLE`.
The tier then stays `INCOMPLETE`, which is a valid delivery.

## 3. Repair loop

```bash
python -m ui_clone.fast repair-plan <url> <impl-url> <component> <session> --impl-root impl
```

Before repairs, run the report's `held` command.

Read schema-v2 diagnosis before `nextCommand`; verification does not repair.
Click subsets use `CLICK_TARGET_IDS`. `queueEmpty` requires fresh scoped QA/motion;
`needsFullVerification` stays true. Wrong specs require measurement, wrong builds
require component fixes, and checker/capture defects require reproducers rather
than compensating clone edits. Fix causes, rerun affected checks.
After two unexplained failures use
[visual diagnosis](field-guide.md#capture-and-diagnosis). When handling GPU motion follow
[tool routing](field-guide.md#render-order) before another
whole-page comparison. Freeze implementation/checker bytes before full QA; edits require new receipts.
On interruption keep
partial evidence, phase, next command, `NOTRUN`/`UNMEASURABLE` checks and storage
receipt. Resolve constraints before resuming. Run families
sequentially with lossless deduplication/live reserve guard. 
