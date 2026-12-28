# Agent-readable CLI

## Pick the smallest useful measurement

| Task | Checkout command | Evidence |
| --- | --- | --- |
| Inspect a live page | `node bin/ui-clone inspect URL [--widths 1440,768,390]` | Fresh decode recon. |
| Diagnose an element | `node bin/ui-clone motion URL --selector CSS [--against URL]` | [Interactive motion report](motion.md), JSON and simple timing tokens when available. |
| Compare two URLs | `node bin/ui-clone compare REF IMPL [--impl-root DIR] [--scope responsive]` | Desktop by default. Without source binding this writes an iteration report and leaves completion incomplete, even when the measured slices match. |
| Prepare a build | `node bin/ui-clone clone URL [--section 0]` | Clone-intent recon and a handoff to `ui-reverse-engineering`. Select an exact measured selector, slug or zero-based index. An ambiguous or missing match stops the handoff. |

Each shortcut takes `--out NEW_DIR` or allocates a fresh directory in
`tmp/ui-clone/`. Inspect, compare and clone write `result.json` with artifact
paths. Source-bound Fast QA still needs separate applicable checks and final
completion. A handoff never generates code or certifies a section. For a complete
build use `recon`, implement the measured sections, then run `qa` and `completion`.

## Run from a checkout

Inside this checkout use the Python module:

```bash
python -m ui_clone.fast --help
```

The wrapper exposes the same subcommands (`inspect`, `motion`, `compare`, `clone`, `recon`, `gpu`, `qa`,
`held`, `motion-loop`, `native-trace`, `state-check`, `slice`, `repair-plan`, `repair-cycle`, `candidate-qa`, `routes`, `completion`, `stamp`) as `node bin/ui-clone <subcommand> ...`. `npx ui-clone-cli`
runs the published copy, so never use it to validate checkout changes. Completion
hooks recognize the module, `node bin/ui-clone`, and `npx ui-clone-cli` forms.

### Saved evidence and standalone skills

Run `node bin/ui-clone doctor` to check the local module fingerprints and
locate the engine. This is a file check only. Verify dependencies separately.
For [a skills.sh copy](../README_detail/install.md#skillmd-only-copy-no-hooks),
use the installed `ui-reverse-engineering/scripts/ui-clone.mjs` in place of
`bin/ui-clone`. The diagnostics below use Node 20+ without a browser or Python.

- `diagnose evidence.json` selects a motion track or a capture window from the
  JSON shape. Use `-` for stdin. Unknown or mixed inputs fail without opening
  any URL. Use explicit commands for options such as an axis or holdout.
- `capture-timing window.json` accepts exactly `requestedMs`, `beforeMs`,
  `afterMs`, `earlyMs` and `lateMs`. Record the first three on the same
  monotonic clock and declare both tolerances before sampling. Exit 0
  indicates a timely window, 2 means outside or inconclusive and 1 means
  input or tooling error. Preserve the original diagnostic and all failures.

### Find what moves

`find-motion` needs no selector. It holds the page's clock, performs one action
and reads the box, opacity, colours and `clip-path` of every element in view at
each step. It lists
the elements that move by themselves and the interval of each stagger:

```bash
node bin/ui-clone find-motion --url URL --copy COPY_URL \
  --scroll-to 1800 --watch-ms 2000 --strip --out tmp/reveal
```

Leave the action out for motion that begins on load, or use `--click CSS`.
With `--copy`, each element is paired with the copy's by its text, or else by
tag and resting place, and compared at the same times:

- `mismatch` (exit 3) names each element with its largest difference, when it
  happens, and `lagMs` when the copy does about the same thing later. It also
  names a stagger with another interval and an element with text that moves in
  one page only.
- `not-measured` (exit 2) means nothing moved, or a moving element without
  text found no pair.
- `match` (exit 0) covers the elements and times read. An element that differs
  between two visits of one page is listed and left out.

`--strip` saves `strip.png`, up to eight frames across the movement with the
copy below the original. Each page is opened twice, so allow about half a
minute for a heavy site. What a canvas draws, shadow roots, filters and masks
are not read, and `notRead` counts the canvases in view. `webgl` names the renderer: with `software: true` a page that checks for a graphics card shows its fallback, so unset `UI_CLONE_CHROMIUM_PATH` to use the installed Chrome. `pageScroll` records where each page is at every reading; when the two pages are at different places the verdict says so and elements are not compared. A page that scrolls inside an element does not follow `--scroll-to`, which gives `not-measured`. `commonLagMs` is one shift in time shared by the elements that differ. After a load the start follows loading time, so a shared shift alone gives `not-measured`; after a click or a scroll it stays a mismatch. `--browser firefox` or `--browser webkit` uses Playwright's build of that engine, installed with `npx playwright-core install firefox webkit`. The result is diagnostic and never changes the completion verdict.
Read one listed element closely with `check-motion` and its `selector`.

### Measure one animation

`check-motion` opens a page, triggers one element and prints the easing that
fits its recorded path. It runs without Python and needs Chrome:

```bash
node bin/ui-clone check-motion --url URL --click '#open' \
  --selector '.card' --property x --watch-ms 1200 --out tmp/card
```

Add `--copy URL` to check a rebuild against that path. See
[measuring an element of a page](../skills/visual-debug/scripts/motion-fit/README.md#measure-an-element-of-a-page)
for triggers, properties and what each verdict means.

### Fit motion

The Node wrapper also offers `node bin/ui-clone fit-motion track.json`.
It reads [observed positions or a video report](compare-website-animations.md),
returns diagnostic JSON and runs without Python. Add `--holdout between.json`
to check measured positions reserved between fit timestamps. Exit 0 means
a playback suggestion exists and any requested holdout is within budget.
One reserved row per interval is enough for that, however wide the interval
is. Beside `--holdout`, `--max-gap-ms N` turns a match into `partial`, exit
3, where no row was recorded for longer than `N`. The [steps for a running
animation](../skills/visual-debug/scripts/motion-fit/guide/checking.md#check-a-recording-of-a-running-animation)
say how to split the rows.
For two controlled wheel recordings or a reference and an independent
projection, run `node bin/ui-clone fit-motion --scroll-layers trial.json`.
The [trial format](../skills/visual-debug/scripts/motion-fit/guide/input.md#compare-a-controlled-wheel-trial)
requires the pre-input box, every planned role and an exact time grid.
Use `joint` for combined geometry and document scroll results. Supply
`{ plan, captures }` for two to eight original visits to check repeatability
before tuning a forecast. Keep missing visits as `null`.
Report unmeasured roles separately from geometry failures. This command
does not measure image similarity or establish clone acceptance.

Use `fit-motion --explain track.json` to include a diagnostic breakdown.
The statuses `no-fit`, `contradicted`, `unverified` and `supported-observations`
distinguish missing models, conflicts, gaps and evidence at observed times.
An exit code of zero can still carry `unverified`, or `contradicted` when
`validation.status` is `unstable`. The flag preserves the original model,
exit code and holdout checks. It applies to a single fit.
Add `--max-gap-ms N` before any check read and without `--holdout` to get
`checkPlan.schedule`, the times to read for that width. Set `N` to half of
the shortest bump or swing that matters. The [step-by-step check](../skills/visual-debug/scripts/motion-fit/guide/checking.md#check-a-paused-animation-down-to-a-chosen-movement)
shows the input rows, the steps and which field gives the verdict, and
[how the reads are planned](../skills/visual-debug/scripts/motion-fit/guide/checking.md#how-the-check-reads-are-planned)
explains every status. Read `holdout.status` and the exit code, where
`over-budget` means that the selected model is wrong between the training
times. With a declared gap or `--explain`, `readCoverage` beside it is `unmeasured`
until the reads meet that gap, and `readCoverage.widestUnobservedMs` is the longest movement
that can be missed. It never changes the verdict or the exit code.

For discrete selection changes, record the last old
state and the first new state on two reference visits and the implementation.
Keep missing intervals inconclusive. If installed, the `visual-debug` skill
includes `compare-state-events.mjs` and a guide to state switches.
On a repeatable, seekable scalar track, use `fit-motion --plan-reads`
with `--source-keyframes times.json` to list missing measurements. Include
`--holdout` when reserving existing check times. Keep the original recording
and verdict. See [planning follow-up measurements](../skills/visual-debug/scripts/motion-fit/guide/clocks.md#plan-fresh-position-readings).
Use `--keyframes frames.json` to supply an increasing array of measured
training times in milliseconds, for example `[0,425,1000]`.
When the original runtime supplies timing independently of position,
use `--source-keyframes times.json` instead. These times may fall between
observations. Report `sourceTiming.validation` alongside `validation`.
Inspect [missing positions and step ambiguity](../skills/visual-debug/scripts/motion-fit/guide/clocks.md#when-the-time-is-known-but-the-position-is-missing)
before reusing a suggestion.
For a single forward animation with an isolated progress probe, pass
`--source-clock clock.json` alone. See [recording a separate clock](../skills/visual-debug/scripts/motion-fit/guide/clocks.md#inspect-the-clock-at-an-exact-jump).
Count errors even at uncertain jumps.
With `--holdout`, pass `--schedule times.json` to enforce the original
`fit` and `holdout` timestamp arrays, including every sample in each gap.
Exit 3 indicates partial holdout coverage or a missed position, 2 indicates
insufficient fit evidence and 1 indicates invalid input. Inspect the separate
`validation` result before reusing a suggestion.

Compare up to three independently measured proposals with a [frozen repair plan](motion.md#run-a-bounded-repair-cycle). The command preserves failed attempts and leaves source files untouched.

### Nominate a candidate for fresh QA

Start with a new component directory containing recon for the same URL.
Keep each observation beside its own `build.json`, a map from relative file
names to SHA-256 digests covering the authored source and `dist/index.html`
with its local dependencies. Pin the protocol before testing any candidates.

```bash
python -m ui_clone.fast candidate-qa protocol.json A/observation.json B/observation.json C/observation.json \
  --protocol-sha256 "$PROTOCOL_SHA256" --component trial --session trial-qa \
  --scope responsive --out trial-decision.json
```

A candidate must retain the measured baseline pairs and action results.
Known paired losses or candidate errors prevent nomination even when the
average improves. A provisional gain without known losses can receive
diagnostic QA. If no candidate qualifies, `nomination` is null. Inspect
`nominationReason`, `losses`, `qaPassed`, `adopted` and `adoptionReason`.
The command serves verified files on loopback and checks both builds again
after QA. Adoption requires a clean paired improvement and fresh canonical
QA within the selected scope. A provisional nomination stays on hold.
No working tree is replaced. Use a
stable preview and a fresh component for subsequent video comparisons.

## Recon

```bash
python -m ui_clone.fast recon <url> <component> <session> \
  [--ref-root tmp/ref] [--widths 1440,768,390] [--timeout-ms 30000] \
  [--intent clone|capture|decode]
```

For a first-visit check alone, pass `--entry-only` with a fresh component
directory and session. Specify one width (default 1440). This writes
`entry-visit.json` and `entry-survey.json` without a sweep or build handoff.
Ordinary recon also surveys before variant reloads, checking near open,
intro settle and 9 and 15 seconds of navigation time when still ahead.
It samples each resized layout again before scrolling. Late changes, embedded
content and custom controls can escape sampling. `no-signal` never certifies
readiness. A limited or failed scan requires manual inspection. A page too
large to scan whole does not make recon partial, but a failed survey does. Read the
[interaction procedure](../skills/ui-reverse-engineering/references/interaction-lifecycle.md#before-target-input)
for target-specific checks and the `prepare_target` helper. An entry review in
the clone handoff precedes building. It cannot turn partial recon into success.

Recon resets its owned browser session, records bounded pre-settle overlay
markup and lifecycle in `load-lifecycle.json`, waits out intro overlays, and writes
`tmp/ref/<component>/recon.json` plus the surface map, motion evidence, design
tokens, viewport sweeps, and per-section specs that the index names. Read the
index, `motion-summary.json`, and `load-lifecycle-summary.json` before opening
larger artifacts. The lifecycle summary names its raw artifact and reports
missing, invalid, or truncated fields. Each geometry change retains the
previous and current observation times and sequence numbers. When the clock
returns the same timestamp twice, `timingResolved: false` means only sample
order is known. Do not infer an elapsed time or a causal relationship.
When the lifecycle probe stops at its observation limit,
`loadLifecycle.status` is `partial` with `selfStopped: true`. Splash is then
applicable but unmeasured until its comparison runs, even if no transient exit
was recorded.
`dynamicSectionStates` names bounded extra specs in `dynamic-states/<width>/`
when a section gains substantial markup during the sweep; inspect them before
scaffolding a settled state. `scanLimited`, an invalid dynamic spec, or a probe
error leaves recon partial instead of silently omitting the state.
Per-width `dynamicSectionStates.budgets` records attempts, charged elements,
skipped growth events and the first omitted target. The sweep shares 18,000
elements across up to 18 attempts per width, with at most 3,000 per tree.
Viewport sweeps use the active native, element-backed Lenis, or Locomotive
scroll driver. A sweep that cannot reach its requested offset fails as
unmeasurable rather than saving repeated first-viewport images.
QA observes current intro readiness; a recon delay alone cannot certify that
the loader exited. Unresolved readiness remains unmeasurable. For a reference
with measured slow asset loading, set `UI_CLONE_INTRO_READY_TIMEOUT_MS=90000`
to allow bounded observation (default 15000, maximum 120000 ms). The check exits
when readiness is observed; this does not replace splash timing verification.
Retain the attempt's `intro-readiness.json` evidence when diagnosing failures.
A recorded overlay whose selector now names several elements, such as slides
that share one class, cannot say which element left. It is listed under
`sharedSelectorMatches` and does not decide readiness. A loader named as one
(`loader`, `preloader`, `loading`, `splash`) still does.

An overlay's `exitMs` records its first disappearance. Check `postExit`
in `load-lifecycle-summary.json` for subsequent observations of the same
node. The first 12 changes include hidden-reason changes. Counts and the
last sampled state continue after truncation. Visibility here describes
the element's own style and viewport intersection. It does not establish
paint order, ancestor opacity or whether page controls are usable.
An intro observation's `reconHistory` describes the earlier visit.
Repeated selectors, a remount or missing evidence can prevent linking
the two visits. A returned video can be a background or a loader.
Verify the foreground separately and keep unresolved readiness open.

At each checked width, `runtime-text-sequence` compares rendered text in
document order on fresh visits. The bounded scroll sweep checks peak copy
counts and compares the order of jointly observed groups. It samples changing
text after returning to the top. An unmatched
heading, missing prefix or clipped label can fail even if the pixel score is
high. Inspect `checks/<width>/runtime-text-sequence.json` under the QA attempt.
For a focused diagnostic, run
`python -m ui_clone.fast.qa_text --width 390 REF_URL IMPL_URL OUT_DIR`.
For an entry screen, use full QA with the original `--entry-selector` and
`--entry-target` so fresh visits can verify and replay the step.
The diagnostic writes its own evidence. Rerun QA after a repair. A fresh
visit cannot reproduce session-only state or guarantee exhaustive coverage
of every transient label.

A reference slice that is one flat colour (grayscale stddev <= 0.5; the loader or a blank overlay still
covers the page) is an invalid measurement, not a diff: SSIM against content is meaningless. When the
clone slice has content, or intro settle was incomplete, QA observes readiness again (the initial delay is
the larger of `introSettleMs` and the last overlay exit in `load-lifecycle-summary.json`, capped at 15 s), recaptures
the reference and its calibration frame, and records both attempts in the row's `frameUniformity` receipt
(`width`, `offset`, `stddev`, `dominantValue`, `path`). Content after the settle makes a real comparison;
a frame still flat is `UNMEASURABLE` with `reference-frame-uniform` and no pixel metric. It is neither FAIL
nor PASS and never a checker limit, so it keeps the tier `INCOMPLETE` and cannot reach
`PASS_WITH_CHECKER_LIMITS`. A flat clone slice over reference content is a FAIL
(`implementation-frame-uniform`, excluded from noise-bound calibration). Both sides flat with a settled
intro (pure colour sections, or canvas-only content under the hidden-canvas DOM layer) compare normally.
For a long document with at least three distinct scroll offsets, a sweep whose
reference and clone slices are all pixel-identical or perceptually identical
has `scrollStatus: unmeasurable` and cannot pass the width; a fixed overlay can
otherwise hide the page beneath it.

Page checks scroll the two pages differently, so a full run opens both again
before the slices (`sliceVisit: settled`). With an entry step or an aligned
random theme it keeps the first visit (`after-page-checks`).

After an unreachable offset in a full sweep, `reachableDiagnostics` can sample
the remaining positions, up to 24 within 150 seconds, four spread ones first.
`notSampled` lists the rest and `repair-plan` lists what fell below the limits. Inspect requested vs actual offsets on both
pages before and after capture. Only aligned, distinct positions are compared.
These rows stay outside official slices and coverage. For hover QA, a blocked
child can be probed through a unique enclosing control if the identity,
pointer position and native input can be verified on both pages.

The runtime text artifact includes `phaseDiagnosis`. Read the shared states,
missing words and changing slots, including clock-shaped strings. Observed
times are local to each page. Overlap cannot prove matching onset or a full cycle.
Even when text passes, check `phaseReview` and `phaseDiagnosis.sequence`.
For equal sets of sampled text states, `unpaired-transitions` identifies a
change seen on one side with a different predecessor or successor on the
other. Follow the sample indices on that side. State numbers are page-local.
With the same ordered runs and increasing timestamps, `separate-windows`
flags disjoint bounds for an interior state's duration. Those bounds run
from the span of equal samples to the span between the surrounding different
samples, assuming continuity between equal samples. Sparse sampling can
miss changes. Recheck a full cycle before attributing a difference to
playback. Both diagnostics leave the text verdict unchanged.

GPU `sequenceDiagnostics` compares up to twelve matched crops on a 32 by 32
grid. Use peak frame error, signed changes and activity centers to locate
differences. Sequential visits have no guaranteed phase alignment.

A failing slice whose receipts show another image or film state on the two pages, as a
carousel does, is photographed again with both page clocks held (`held_recheck.py`). This is a diagnosis:
`heldRecheck.matches` in the row says whether the pages match at that one moment, and the slice keeps its verdict and scores.
A static picture or slides in another order can match at one moment too, so check the order, speed and start yourself.
When both pages draw random numbers and the reference does not repeat itself, they are
photographed once more with the same numbers, as with `held --same-random`. `UI_CLONE_QA_HELD=0` turns it off.
Fast QA calibrates each slice against a second same-session reference frame,
which cannot see per-load randomness or time-based animation. A failing row
that calibration left unwidened triggers K reference reloads per width (default 3,
`UI_CLONE_QA_RELOAD_SAMPLES`, minimum 1); if the clone differs no more than the
worst sample does (diff within 0.005, SSIM within 0.01) the row is `noise-bound`:
not pass, not fail. Every sample must be measurable; a failed capture is skipped
and recorded in `independentCalibration.samples` (count, requested, shortfall,
per-sample diff/ssim/geometry), and no sample means no grade. The report carries
`independentReloads`, `verdict: NOISE-BOUND`, `noiseBound`, `acceptanceEligible: false`
(unless the tier below applies), a repair-plan issue, a stderr line, and exit 1. Reference-variant sites and
worse-than-noise rows keep FAIL. A bounds-only `paired visible image state differs`
row (same assets, kind, opacity, near-equal transform) is also eligible: the
reload's image state is captured and the row is `noise-bound` only if the pixel
criteria hold, the largest reload geometry delta is at least 2 px and the clone's
delta is within it plus 2 px (`independentCalibration.geometry`). Ambiguous
pairing keeps FAIL. Repair plans list checker limits last, aimed at a non-noise row.

### Completion tiers

`fast-qa.json#completion` and `repair-plan.json#completion` label a run:
`PASS` (everything measured passes), `PASS_WITH_CHECKER_LIMITS`, or `INCOMPLETE`
(everything else: any failing row, any `UNMEASURABLE` row without a limit
reason, a health, GPU, or opaque-frame problem). `PASS_WITH_CHECKER_LIMITS`
requires zero failing rows, every non-passing row carrying a receipt below, and
all applicable checks run. It is never a complete pass: `pass` stays false, exit
is 1, and `completion.notMeasured` states what was not verified. Only this tier
keeps `acceptanceEligible` true past noise-bound or stochastic rows, and
`default_done` re-derives it from the stored rows, so an edited label or receipt
blocks.

`fast qa`, `repair-plan`, `default_done`, and teardown each call
`motion_receipts.final_completion` on the stored Fast QA rows and current motion
results. The stored tier can predate later motion checks, so run
`python -m ui_clone.fast completion <component>` last: it rewrites the stored `completion`
block, `verdict`, `scope.completionTier` and `fast-qa.md`, keeps the files' modification
times, and prints the single final tier. It also validates final scope and source
fingerprints through the shared acceptance checker; exit 0 requires an accepted
`PASS`. Use `--impl-root` to bind an explicit implementation directory. Required
motion results written before the newest implementation input are `stale` and
unresolved; `repair-plan` routes them as `<family>-stale`. Old optional results
are excluded from current coverage without adding new verification obligations.
Their historical outcome remains in `completion.revalidationNeeded` and the
coverage summary. A scoped `PASS` does not resolve these exclusions or certify
whole-clone behavior; rerun the relevant check against current source to replace
the old evidence.

The tier covers Fast QA plus the motion checks that apply. `completion.fastQaTier`
is the Fast QA verdict alone; `completion.tier` also reads
`transitions/*-result.txt` (`ui_clone/fast/motion_receipts.py`) and
`completion.coverageText` names the result (`Fast QA only; no applicable motion
check was evaluated`, or `Fast QA plus motion checks (splash limit, scroll pass,
click limit, hover fail)`). A motion family applies when `motion.json`
(splash, scroll) or `transition-spec.json` / `states/click/manifest.json` (click,
hover) say so, or when its result file exists. An applicable check with no result,
an unfinished result (no completion sentinel or final verdict line), an
`UNMEASURABLE` row, or a divergence without a validated receipt makes a
Fast QA `PASS` or `PASS_WITH_CHECKER_LIMITS` report `INCOMPLETE`; Fast QA alone never
keeps either past it. Motion rows all covered by receipts turn a Fast QA `PASS` into the
limit tier. Hover needs a closing verdict; a header-only result is incomplete,
a failed fallback probe fails, and a capped sweep reports `sampled` targets in
`coverageText`. A click or hover family whose only problems are `UNMEASURABLE` rows reports
`unmeasurable` in `coverageText`, not `fail`. A scoped `click-state-compare.sh` rerun
(`CLICK_TARGET_IDS` or `VIEWPORTS`) keeps the complete earlier rows it did not rerun, each
with its own `# row generated:` time; a row older than the newest implementation input is
`stale`. An `INCOMPLETE` Fast QA keeps its tier and reports the motion state. `default_done` names the tier and `coverageText`
when it accepts a ref or blocks, and blocks the limit tier when a motion result file is
older than the newest implementation file.

For transition frame comparison, an unusable reference self-calibration series
cannot turn rescued frame or arc matches into `PASS`; the comparison is
`NOISE-BOUND` and remains unresolved.

Checker-limit reasons:

- `reference-baseline-outlier`: with every requested reload captured (at least
  2), the clone is within both slice thresholds of each reload and the first
  reference capture is outside at least one threshold of each reload
  (`checkerLimit.receipt.samples`: clone and baseline diff/SSIM per reload).
- `load-latency-driven` (splash): `video-motion-compare.sh` writes
  `transitions/video-motion/splash/checker-limit.json` after a splash divergence.
  The clone and reference list the same overlays in order, the splash overlay and
  load event end 500 ms or more apart in the same direction, the failing aligned
  frames end 30 or more frames before the arc, span no longer than the slower
  overlay lived, and stay at or above SSIM 0.5. The progress phase itself stays
  unmeasured. The clone's `load-lifecycle-summary.json` comes from
  `UI_CLONE_IMPL_LIFECYCLE` (default `<ref-root>/../impl-recon/<component>-impl`).
- `network-latency-driven` (click): after a click divergence
  `click-state-compare.sh` runs `ui_clone/fast/click_probe.py` in a fresh session
  per side (`click-state/<id>/network-probe.json`: every resource first requested
  after the click with `PerformanceResourceTiming` duration and decoded bytes,
  plus the settled open state of each fetched image) and writes
  `checker-limit.json` beside the target's `result.txt` only when all hold: each
  non-beacon reference fetch has exactly one clone fetch of the same asset with
  equal non-zero decoded bytes; the settled states match (rect within 1 px,
  transform, opacity, backdrop filter and colour, styled ancestors, full-viewport
  scrims); a reference fetch outlasts the clone's by 100 ms or more; and the failing
  frames span no longer than that fetch plus 250 ms. Frames outside the fetch window
  stay unmeasured.

When a click row gets no receipt, `network-probe-verdict.json` (same directory, bound
to `result.txt`) names the first condition that failed (`probe`, `fetch-pairing`,
`byte-equality`, `settled-open-state`, `fetch-timing`, or `failing-frame-window`) and the
wrapper and coverage text repeat it. A row that failed on its calibrated `arc(cal)`
verdict has no failing frame rows, so it fails `failing-frame-window`; the verdict records
the arc gap in milliseconds next to the slowest reference fetch as evidence only. No
threshold depends on it.

A receipt is bound to the `result.txt` it was written for (`boundSha256`) and
removed when the wrapper reruns, so a later rerun cannot inherit it. Generic
`noise-bound` rows, stochastic widths, hover divergences, and a `reveal-trigger`
that is `UNMEASURABLE` carry no limit reason and stay `INCOMPLETE`. The
`reveal-trigger` row carries `reasonCounts` (unresolved candidates per reason) and
`singleCharacterTexts` for diagnosis. Split-text spans (one per character or word, two or more under
the same text-bearing parent) are compared as that paragraph: the clone paragraph must have
identical text, unambiguously, and the group's reveal timing is the any-member-visible
sequence of its fragments. A group with no such counterpart stays one unresolved entry
(`fragments`: its span count); a lone span stays an ordinary candidate; it becomes a limit only if every reason is a
verified checker limit such as `text-differs-per-load` on both sides.

For repeated labels, the layout fallback compares copies within the same section
and article context. Counts, tags, sizes and relative positions must agree.
If the reference never shows a transition, the layout match stays unresolved
even when its neighbors pass. During native scroll sampling, every member
must have an opacity and transform at each step, including the initial state.
Missing samples cannot prove that an element appeared or stayed hidden.

`fast-qa.json#machine` records load average, CPU count and concurrent Chromium
processes at start and end (`peakLoadAvg1`, `peakBrowsers`) for diagnosing
`UNMEASURABLE` scroll or video-phase rows; it never changes a grade.

`runtime-image-validity` is reference-relative: a clone-broken visible image whose
normalized asset name (query, fragment, `url()` stripped; or a clone name that
flattens the reference's id directory as `<id>_<name>`, boundary and id both
required; bounds only break ties between same-name candidates) is also broken and
visible in the reference at the same width is `also-broken-in-reference`, a
faithful reproduction that does not fail. Matching is one-to-one by occurrence;
breakage that the reference loads or lacks is `clone-only-broken` and fails.
`reference-only-broken` is informational. The detail always names the faithful
matches; if the reference probe fails, the absolute judgment is used and says so.
Only `<img>` elements are sampled, so a broken CSS background is not detected.

Stochastic widths (per-load random tilt or scatter) get a separate aggregate
judgement that never pretends frames match. A width is `stochastic` when 2/3
(and 2+) of its reload-sampled rows have a worst reload diff >= 0.01 and >= 0.5x
the clone diff; about-0 noise is not. `stochastic.source` lists randomness
primitives and literal ranges in the ref root and `--impl-root`: evidence only.
`stochastic.sourceCompare` (ui_clone/fast/source_ranges.py) normalizes each primitive
(`gsap.utils.random(a, b[, step])`, `"random(a, b)"`, `Math.random() * N [+-M]`,
`(Math.random() - c) * N`, rounded forms, `crypto.getRandomValues`) into kind,
literal interval, context key (rotation, x, y, scale, ...) and file:line, and
compares ref and clone intervals (tolerance 5% of width + 0.05; ref copies may
share one clone primitive; same-context matches preferred). It reports counts
with parse coverage, `refOnly`/`implOnly`, `coverage` and a status:
`ranges-covered`, `ranges-missing` or `unparseable` (under 2 parseable ref
intervals or under half parseable). Deterministic, so stable between runs, but
only source evidence: never a pass, no exit-code or `acceptanceEligible` effect;
covered means the intervals exist somewhere in the clone, not that they drive the
same behavior. Non-literal arguments (a `jitter(20)` parameter, `* r`) are not
resolved: they appear in `implUnparsed` and can cause false `refOnly`. A `refOnly` interval can also
belong to a route that was not captured (a bundle holds code for every page: a gift-page intro keyed on
`[data-hero-gift]` was `refOnly` although that selector never occurs in the captured DOM), so check the
selector against the captured markup before treating it as a defect of the captured page. The report
and stderr print the status; the repair plan lists one `source-range-gap` issue
(`refOnly` file/line/interval) after repairable widths and before checker limits.
With `UI_CLONE_QA_ENVELOPE=1` (default off: the status flipped between real runs
of one clone) such a width reloads the reference AND the clone K times at every slice (cap 40
extra; `envelope.reloads`, `cloneReloads`, `envelopeWallSeconds`). The expected
clone-vs-ref diff is (ref-vs-ref + clone-vs-clone)/2 per paired reload (both
sides differ from a common base, so a clone as variable as the reference gives
ref-vs-ref). Over active slices (diff > 0.01) clone p50 and p90 must stay within
the pooled expected quantile x1.25 + 0.005 (one row varies 15-35% between
reloads), and the share of slices beyond the worst expected value plus margin
within min(0.75, 2/(K+1)). Status: `envelope-consistent`, `envelope-exceeded`
(outside reference variation) or `unmeasurable` (under 3 active slices).
Consistent is range-consistent, not frame-equal, not a pass: rows keep their
status, the width fails, `acceptanceEligible` is false, exit is non-zero. Repair
plans list one `checker-limit-stochastic` issue; exceeded widths come first.
Random transition timing: opt-in `transition-envelope.sh` (visual-debug) repeats `video-transition-compare.sh` N>=3 times; `ui_clone/transition_envelope.py` checks clone onset/duration min..max within reference +/- max(2 frames, 15% spread), never a pass. Experimental: margins are provisional and one real run (3 repeats of a menu click) showed
original onset varying 26-33 frames, a single clone outlier deciding `envelope-exceeded`, duration 0 on every
recording (first and last change coincide), and onset not load-relative (`.baseline-frame` is never written), so
treat the verdict as a hint, not evidence of a defect.
Open only the needed overlay's raw markup when rebuilding transient UI.
`opaqueFrameInspections` retains each cross-origin iframe as an unresolved
inspection obligation even when `gpuSurfaces` is empty. Classify content versus
auxiliary from frame evidence before treating an empty parent GPU list as complete.
Fast QA gates recorded unresolved obligations in `opaqueFrames`; it validates
evidence fields, not the embedded frame's actual pixels or runtime.

The component argument names the run directory. `--intent clone` is the
default and participates in the clone completion hook; capture-only and
decode-only work must declare their intent so terminal recon is not mistaken
for an unfinished clone. Canonical QA does not currently certify section-only
builds, so report those as scoped and `INCOMPLETE`.

Exit 0 means every required capture step recorded `ok: true`. A nonzero exit
means at least one `captureStatus` entry failed; inspect that entry's `error`
before retrying. If `agent-browser` is not installed, recon exits cleanly with
a `captureStatus` error entry instead of a traceback. Do not replace a failed canonical step with unrelated evidence.

Recon probes the page after every load. A response status of 400 or more, a `chrome-error://`
document, a known block title or text ("HTTP 429", "Slow down", "Access denied", "Just a moment",
`ERR_*`), or no sections in a document no taller than the viewport with no canvas, video or iframe,
makes the run `captureStatus: blocked`: `blockedCaptures` lists `width`, `loadIndex`, `phase`,
`status`, `title`, `url` and `evidence` per hit, no further load is issued, and Fast QA, the
default-done hook and teardown treat the reference as unmeasurable (`INCOMPLETE`), never `ok`.
For a rate-limiting host re-run later with `--load-pause-ms <ms>` (or `UI_CLONE_LOAD_PAUSE_MS`;
default 0, no pause) so loads are spaced at human pace. Recon does not retry, rotate identity or
route around a block.

`agent-browser open`/`reload` fail after a fixed ~25s navigation wait that no env var or flag extends, so
a slow page can fail the command with its document already committed. Recon probes the document on that
timeout: if one exists it continues (waiting up to 20s for `interactive`), otherwise it retries once after a
3s backoff; a second timeout with no document makes the run `captureStatus: incomplete`. Each timeout and
its recovery (`continued-without-retry`, `retry-succeeded`, `continued-after-retry`, `failed`) is recorded in
`detail.loadEvents` of the step that issued the load and in `navigationTimeouts`; Fast QA reports the same
list and fails `page-navigation` when a load never committed. A recovered load still goes through the
blocked-page probe above.

The click, hover, video-motion and splash recordings (`video-transition-compare.sh`, the hover presence
probe, `ab_open_at_viewport`) open the reference through the same logic: `python -m ui_clone.fast.navigation_recovery
open <session> <url>` via `scripts/lib/nav-recovery.sh`. The CLI's own timeout text is still printed; a
`↻ navigation-recovery` line follows in the wrapper output (so it lands in `*-result.txt`) and the event is
appended to `navigation-recovery.json` in the recording directory. A page that never commits stays
`UNMEASURABLE`.

## Focused slice diagnostics

```bash
python -m ui_clone.fast slice <ref-url> <impl-url> <component> <session> \
  --impl-root <implementation-root> --width 1440 --offset 4500 [--offset 9000] \
  [--ref-root tmp/ref]
```

Offsets are distinct nonnegative integer CSS pixels, visited in the supplied order.
Repeated visits to the same offset require separate attempts to preserve each image.
The command reuses QA health, viewport/reload, intro settling, media phase
synchronization, normalized pixel metrics, and reference calibration. It omits
page checks and the whole-page repeated-slice detector; it retains height and
scroll-driver checks. Requested offsets and actual clamped positions are recorded
separately. A successful exit means only that these diagnostic samples matched.

Each attempt writes `slice-attempts/<id>/slice.json` under the component directory,
including implementation fingerprints before/after capture, checker stamps,
capture settings, and scope. It never replaces `fast-qa.json`, iteration QA,
motion reports, or earlier attempts, and cannot certify a whole clone. Source
fingerprints do not prove that a running server loaded those sources. Existing
samples remain evidence of their recorded build and settings after later edits;
rerun final QA and applicable motion checks to establish current completion.

### Why a slice failed

```bash
python -m ui_clone.fast held <ref-url> <impl-url> --from <fast-qa.json> --out <new-dir>
python -m ui_clone.fast held <ref-url> <impl-url> --offsets 0,4500 --moving --out <new-dir>
python -m ui_clone.fast held <ref-url> <impl-url> --intro 200,1200 --hover '[data-action="shop"]' --out <new-dir>
```

QA photographs two live pages. A film, a moving strip or a slow frame can put them at
different moments, so a right clone can score low. This command visits each page twice
with the page clock held and each visible film asked to seek to a fixed time.
`videoPresentation` compares reported media times in document order when all
[video frame callbacks](https://developer.mozilla.org/en-US/docs/Web/API/HTMLVideoElement/requestVideoFrameCallback)
arrive after the seek completes. A callback registered before that seek cannot
confirm the new frame. Missing callbacks leave presentation unknown. When the browser supports
frame callbacks, failure to confirm the seek prevents a hold. A film whose
metadata arrives during the wait is sought within that same wait. A failed
source stays unheld without delaying other films. Equal
times cannot prove equal content. A repeatable cross-page time difference stays
`not-held` even when `videoLag` identifies a small offset.

| Cause | Meaning | Next step |
|---|---|---|
| `conditions` | The pages match within the QA limits under equal conditions | Do not change the clone for this score |
| `clone-part` | The whole window is within the QA limits, but more differs than between two visits to one page | Open the pictures at `box`. A missing or moved heading looks like this |
| `clone-small` | Each page repeats itself, and the two differ by no more than two visits to one page may | Look inside `box` when the part matters, such as a small label |
| `clone` | Each page repeats itself, but the two differ | Repair what `box` shows |
| `not-held` | A page differs from itself, or a film, font, image or offset was not equal | The cause is open. Read the listed problem |

`--intro` compares load times. `--hover` samples 100, 300 and 1000 ms after
pointer entry. Use one unique CSS target per page, including in an open shadow
root. For a child with pointer events disabled, use the same interactive owner.
The pointer enters at the middle of the visible part. If that point is covered, the row stays unresolved.
`--press` does the same after a real click, and presses given in a row continue
from each other: open a menu, then close it. Hovers run after the last offset, so
check a header that hides on scroll in a run without offsets. The probe checks the
[hit target](https://playwright.dev/docs/actionability#receives-events) and native pointer delivery.
`--moving` samples at 200 ms after each scroll step. Replace it with
`--moving-at 64,160,288` for up to eight distinct times from 16 through 320 ms.
Unobserved intervals and real-time cadence remain unverified.

Use `--scroll-container '.rail' --axis x --offsets 0,300,600` for a horizontal
strip, or `--axis y` for a vertical panel. The probe scrolls the native container
into view and steps by its client size. Its center must be reachable. Use
nonnegative offsets. For requests past the end, `scrollClamped` requires a
matching positive native maximum on all four visits. A snap away from the
expected offset by more than two pixels stays `not-held`. Check `scrollLimit`
on each capture and `reached` against `requested`.

A preview server without byte ranges, such as `python -m http.server`, cannot move a film.
A page that draws random numbers differs from itself. Do not mask such an area: the mask also
hides wrong text under it. Run again with `--same-random`, which gives each line of code on both
pages the same numbers, and compare the look of the random drawing itself by eye. The numbers belong to the place in the code that asks: a clone
that draws three values in one helper gets others than a page that asks in three places. Native smooth
scrolling runs outside the held clock, so its path cannot be compared. Some pages draw their own scroll in a window as
high as the screen, and no offset moves them: `--wheel 1400,2800` turns a real mouse wheel that far on
both pages. `--click` presses one selector on both
pages first, such as a consent button. The exit code is 0 for `conditions`, 3 for `clone`, `clone-part` and `clone-small`,
2 for `not-held`, and 1 when the pages could not be read. The command explains a slice. It
changes no QA score, verdict or completion.

To investigate a timing shift, use `held` with
`--same-random --intro 100,300,500,700,900,1100`. In `held.json`,
`randomActivity` compares the first call counts and subsequent increments.
Matching totals can hide differences in which random stream consumed
draws during setup. With two or more intro times, `streamActivity` compares
the profiles of active call sites across both repeats. It records counts
only, without stack traces. A profile includes the count at the first
sample and the increments between samples. Identical profiles cannot prove
identical random values or map one call site to another.

If content varies between page loads, add `--count-selector '.tile'` to
`held --intro`. Use up to four distinct selectors. `initialCounts` includes
hidden matches before advancing the clock. Check that the starting grid is
comparable before investigating timing. This count does not check visibility,
positions or shape identity.

With five to eight stable
intro samples, `phaseAlignment` looks for one constant offset across all
repeat pairings. At least 60% of samples and three visibly distinct states
must overlap. The check considers every triple so that a first frame
resembling two later states cannot hide a distinct pair. Positive offsets
mean the implementation reaches the sampled
states later. Ambiguous or unresolved results do not identify a delay.
These diagnostics leave original timestamps and slice scores intact.

### Trace real input and intermediate motion

```bash
python -m ui_clone.fast native-trace <ref-url> <impl-url> --selector '#work' --wheel=450,900,-450 --pointer 820,610 --out <new-dir>
python -m ui_clone.fast native-trace <ref-url> <impl-url> --selector canvas --hover '#about' --ready-ms 8000 --out <new-dir>
```

For a canvas reel, add `--wheel-target '#deck'` to require delivery through
that element and `--observe '.active-title'` to record the associated text,
link and state attributes. Choose up to three unique observation selectors.
In `trace.json`, inspect each step's `observations` for changes between the
initial and final state. Each sequence records time from input delivery.
`reference-varies` means the two originals disagreed on state order.
`unresolved-sampling` means that observations of a missing intermediate
state fit entirely between samples on the other visit. The surrounding
states must match. The gap must exceed 1.5 times that visit's median frame
interval, with at least three positive intervals. A one-frame flash at
normal cadence still counts as a difference. Inspect the `samplingGap`
bounds and raw sequences before attributing an omission.
`same-order` cannot establish matching timing, visibility or canvas pixels.
An invalid screenshot interval keeps the run incomplete. Other valid times
and independent geometry remain available in the report.
A missing or ambiguous element or a value over 512 characters makes the
observation incomplete.

If one slow screenshot disrupts the next wheel or hover step, try
`--input-gap-ms 500`. This schedules the next input no earlier than the
previous event time plus `--duration-ms` and the requested gap. The gap
defaults to zero and accepts 0 through 2000 ms. Use the same gap when
comparing runs. Original screenshot deadlines and inter-input spacing
checks still apply. Replay checks each gap against the requested minimum.
The idle image must finish before the first input. Active and end captures
must not overlap, and the end capture must finish by the next input.
A context cleanup error leaves the recording incomplete
and preserves the visit files.

If PNG encoding exceeds the timing window, retry with `--fast-png` in a
new directory. This requests Chromium's experimental
[`optimizeForSpeed`](https://chromedevtools.github.io/devtools-protocol/tot/Page/#method-captureScreenshot)
for lossless viewport PNGs. Files may be larger. The same deadline covers
capture, encoding, transfer and disk writes. Check `timingValid` and the
recorded intervals even with this option. In each active and end sample,
`invalidTimingSides` identifies affected visits. `captureTimingMs` separates
the delay before capture from the time spent capturing and writing the PNG.
Negative remaining time means the visit exceeded the window. Check
`timingFailures` for early or late starts, long captures, combined delays,
invalid intervals and overlapping captures. These diagnoses do not change
the 100 ms deadline.

Use this supplemental diagnostic when a page transforms content at fixed
`scrollY`, when a transparent control drives canvas pixels, or when two
animations reach the same endpoint at different speeds. Review the URL,
inputs and readiness first. Use unique document CSS selectors. Choose a box
to observe independently of the hover target. No setup or click is performed.
Give one to eight signed vertical wheel deltas or one hover entry and return.
Use `--pointer x,y` to choose the resting point. For below-fold controls,
`--align-hover` centers the control on each visit and checks document and
nested offsets before comparison. Entry uses the first source center on
every visit. For a partially visible target, review a visible point after
alignment and supply `--hover-at x,y` in viewport pixels. Inspect
`hoverPoint` in `trace.json`. A covered point or a different input owner
leaves the trace incomplete. Review `warnings` for page errors and
candidate identity differences. They also say when WebGL is drawn in software,
where a page may show a fallback without its 3D canvas. Confirm the intended counterpart first. Adjust `--width` and `--height`
(default 1440 and 900), `--ready-ms` (5000), `--active-ms` (160) and
`--duration-ms` (1600) before sampling.

[Playwright wheel delivery](https://playwright.dev/docs/api/class-mouse#mouse-wheel)
can precede movement. Compare two fresh reference visits A/B with one
implementation C from trusted input delivery. The recorder retains original
[animation frames](https://developer.mozilla.org/en-US/docs/Web/API/Window/requestAnimationFrame)
in a/b/c.json and unmasked PNGs. In `trace.json` inspect AB variation before
AC and BC. Check start, interior and end errors, estimated speed and
first crossings on a 20 ms grid. Intervals over 100 ms block interpolation.
Check `trajectory.<field>.betweenGrid` when a brief movement falls between
ticks. At a recorded frame time the estimated distances from C to both
sources can exceed the largest candidate error on the grid (`gridMax`).
The report keeps the strongest such observation. Each visit shows its
interpolated value, surrounding frame times and endpoint values. A zero
anchor uses the last pre-input observation at `beforeMs`.

`bracketGap` measures separation between C's endpoint range and the
combined source range. The extra inspection hint requires this gap to
exceed both `gridMax` and the largest source difference across frame
times and grid ticks (`repeatMax`). Check frame cadence and gallery wraps
before attributing a difference. Repair ranking still uses the original grid.

PNG brackets describe capture times. They cannot prove actual presentation.
For sparse traces, `lastObserved` and `lastObservedMs` describe a specific
observed frame. Do not compare these as equal-time endpoints. A late frame,
different delivery or incomplete window leaves the probe incomplete. Inspect
temporal changed pixels alongside geometry. Independent playback can also
change pixels. A stationary or offscreen box cannot establish response parity.
Exit 0 means recorded, 2 means incomplete or invalid. Neither affects QA.

For wheel input inspect `scrollMotion` for each visit and `scrollSequence`
for signed reversals. Compare document scroll, ancestor scroll, translation
and target position. A stationary window can hide movement in a nested rail.
Only trust a response estimate for the observed direction and sample window.
Fitting requires dense samples across delivery, a monotone response and a
settled tail. A fitted time constant cannot identify the site's library or
source settings. Preserve raw samples when coverage is incomplete.

### Check a repair across routes and widths

Use a reviewed JSON plan containing plain paths, document offsets in CSS
pixels and a unique visible landmark with identifying text at each offset.

```json
{"states":[{"path":"/","landmark":"h1","text":"Home"},{"path":"/about","offset":0,"landmark":"main h1","text":"About"}],"widths":[1440,768,390],"height":900,"settleMs":1000}
```

```bash
python -m ui_clone.fast state-check https://source.test --plan plan.json --out source-samples
python -m ui_clone.fast state-check https://source.test http://127.0.0.1:4173 --candidate http://127.0.0.1:4174 --plan plan.json --out repair-samples
```

Supply distinct HTTP(S) origins and a new directory. Omit `--candidate`
to check just the current implementation. One to 36 state and width
combinations run serially in desktop Chromium at DPR 1. A narrow width
does not emulate a phone. Each combination visits source, current and
candidate in order, then in reverse, in fresh contexts. The recorder never
clicks discovered links. Check `unverifiedLinks`, `linksTruncated`,
`occlusionUnknown` and missing widths separately. Use `native-trace` for
virtual scroll or nested movement.

Read `states.json` and the raw receipts beside the unmasked PNGs.
Check status, redirects, readiness, landmark, actual offset and repeatability
before interpreting the four cross-visit pairs per build. Document heights
are reported separately. A variable source can coexist with a missing
candidate landmark. A `resolved-sample` requires matching pixels and layout
on every pair. Inspect each `regressed-sample` and remaining difference in
`reviewQueue`. Confirm CSS timing hints on the real control. Capture windows
and declared keyframes cannot prove phase alignment. Exit 2 means an invalid
or unresolved run, 1 means review items remain, 0 means no queued item.
This command neither edits builds nor grants acceptance.

## Final QA

```bash
python -m ui_clone.fast qa <ref-url> <impl-url> <component> <session> \
  --impl-root <implementation-root> \
  [--ref-root tmp/ref] [--widths 1440,768,390] \
  [--band-widths 1024,1280,1600] [--jobs 2] \
  [--slice-threshold 0.03] [--ssim-threshold 0.90]
```

For a blocking cover add `--entry-selector '.enter button' --entry-target '#story'`
to QA or candidate QA. Choose a reviewed button and a unique content landmark
on both pages. The survey records `blockingWidths` for a large central entry
overlay (including a positioned layer in a locked app shell), a consent
panel with a reachable choice covering the center, or a central modal.
A banner away from the center can require review without blocking body measurements.
On flagged layouts QA requires both selectors. The landmark must start
inaccessible and receive two consecutive center hits after the native click,
with the same URL and document on each side. An unobstructed layout may
omit the button on both sides. At least one width must activate it.

Read `fidelity.settled.widths[width].entry` separately from the body SSIM.
A cover SSIM of 1 says nothing about the body. Check `cover.uniformRGB` for
all three captures. A solid original or repeat cannot verify a visible button.
A solid clone against a visible, stable original fails the cover check.
The raw score remains available in both cases. Missing entry evidence leaves
body SSIM unmeasured and blocks acceptance. Unmeasurable rows retain their
raw diagnostics and count toward missing coverage. Measurable mismatches
stay in the mean and worst score. An entry mismatch still fails even when
the body is reachable. Record the exit separately to verify its motion.

Repeat the reviewed selector when checking scroll positions on new visits.
Keep the original QA URLs and choose a width with a recorded entry check.

```bash
UI_CLONE_ENTRY_SELECTOR='.enter button' VIEW_W=1440 VIEW_H=900 \
  bash skills/visual-debug/scripts/video-motion-compare.sh "$REF_URL" "$IMPL_URL" "$SESSION" "$REF_DIR"
```

The trajectory probe and dense sweep check each fresh page before masking
content. A saved QA report alone cannot trigger a click. The button must be
unique, visible, enabled, unobstructed and outside any form. A width with no
button on either side stays unclicked. A mismatch blocks measurement.
Changing the entry or QA attempt invalidates resumed scroll chunks.
Settled samples do not establish wheel timing or the cover exit transition.

QA checks runtime health and height first, then compares viewport slices at the
requested widths with two isolated width workers by default. It separates the DOM layer from canvas/GPU regions, checks
live GPU contexts, and writes `fast-qa.json` plus the compact `fast-qa.md`
report under the run directory for an unscoped final sweep.
Slice `ssim` retains full precision. The score combines three grayscale
resolutions and can reach 1 even when RGB values differ. For exact equality,
read `rgbComparison.identical`, `changedPixels`, and `maxChannelDelta`.
These describe the supplied screenshot pair before masks and resizing.
Different sizes have no comparable pixel count. Check `selfCalibration` for
reference variability and prefer the `rendered` pair when a separate DOM
capture hides GPU surfaces. Capture normalization and media timing still
apply. Pixel equality at a single instant cannot establish transition parity.

When both pages stack canvases over one region, Fast QA pairs them by kind and
document order. The stacks need the same number, known kinds, order and place.
`stackPairing` records the pair, or why the surface stays ambiguous and fails. It
says which canvas was required, and cannot notice two swapped layers of one kind,
so motion and palette are still compared. The quick `gpu` command reads only the
clone and keeps refusing a stack.

The `fidelity` block tracks two independent sets of measurements.

- `settled.widths` reports per-width RGB identity counts, comparable and
  missing pairs, mean and worst SSIM, and reference self-comparison. The exact
  rate uses all requested samples and stays null when none were comparable.
  `rgb.pixels.matchRate` divides matching pixels by all compared pixels
  across valid pairs. Missing pairs contribute no pixels. The rate stays
  null without measured pixels. One differing pixel makes a whole screenshot
  inexact even if the pixel match rate is very high.
- `motion.families` reports refreshed motion outcomes. `motion.widths`
  keeps reveal and hover target counts, including skipped, stale and unknown
  observations. A measured sample rate and a motion family verdict have
  different denominators. There is no blended score. Run `completion` after
  motion checks to refresh this informational breakdown and the canonical tier.

### Reading the success criteria

Run `python -m ui_clone.fast completion component --criteria` after the
applicable motion checks. Supply the same `--ref-root` and `--impl-root` as QA.
The refreshed `fidelity.criteria` contains independent results.

| Field | What it measures |
| --- | --- |
| `screen` | Per-width slice checks, exact RGB pairs and the scroll-position verdict |
| `interaction` | Observed hover and reveal outcomes for the selected targets |
| `timing` | Intro video, CSS hover metadata and saved input audits |
| `coverage` | Required and missing rendered widths, unmeasurable scrolling and declared target count |

Read `fidelity.criteria.screen.widths[width].visual` for a separate, automated
assessment of the settled screens at that width. Fast QA prints it beside the
official result. The same rows appear in the Markdown report and in
`completion --criteria`.

| Label | Interpretation |
| --- | --- |
| `VISUAL PASS` | At least two planned screens, all measured. Health, height and slice checks pass. Mean SSIM is at least 0.99 and the lowest SSIM is at least 0.95. |
| `VISUAL SINGLE_SCREEN` | One screen matched or less than half a viewport of new content was available. Other gallery states remain unverified. |
| `VISUAL REVIEW` | Inspect the lowest-scoring position (`worstOffset` in pixels) and any failed height or slice checks. |
| `VISUAL HOLD` | The scope, coverage, health or evidence does not support a grade. Check `reason` before comparing scores. |

Grades exclude layout-only band widths. To count as two screens, both pages
must cover at least 1.5 unique viewport heights. If a page grows and extends the sweep,
QA checks the heights again at the last stop. An uncovered end gives `HOLD`.

A nearly duplicated last screen can inflate a plain average. The grade
requires both the original mean and `coverageWeightedMeanSsim` to reach 0.99.
The latter weights whole-frame scores by how many new vertical pixels each
stop adds on the reference, using recorded snap positions and the page end.
It does not calculate SSIM on cropped strips. The original scores remain intact.

Inspect `verticalCoverage` for the reference and implementation separately.
`coveredPx` counts the union of viewport intervals. Each entry in `gaps`
is a missed vertical range in CSS pixels, from the start up to the end
(exclusive). A shared scroll snap can skip a strip even when every recorded
still matches. A visual pass does not grade that strip. For older reports
without observed positions, coverage uses recorded snaps or assumes the
planned position clamped to the page end. `assumedStops` counts those
planned positions used without a measurement.

At `worstOffset`, compare `worstScreen.domSsim` with the visible score and
`worstScreen.referenceRepeatSsim` when available. One repeat cannot establish
the cause of variation. When hiding canvases leaves the reference DOM flat,
`visibleCompositeDiagnostic` keeps the initial visible frames and their SSIM
on the slice. The DOM stays unmeasurable and those scores never count toward
the grade or completion.

Supply `--impl-root` for a current grade. Missing, empty or changed source
fingerprints give `HOLD`. The separate `recordedStatus` describes only the
archived screen measurements and cannot verify the current implementation.

The grade uses the rendered composite wherever present. It covers the
recorded stills at that width only. SSIM is a proxy for visual similarity.
It cannot establish human approval, motion fidelity or whole-site completion.
The grade never changes thresholds for official QA, its exit code or its tier.

For each count breakdown, `agreementAmongMeasured` divides passing samples by
measured samples. `measuredFraction` divides measured samples by requested
samples. An empty denominator yields null. One match and nine missing targets
have agreement 1, measured fraction 0.1 and partial status. A declared plan
describes its selected targets only. Whole-site coverage stays unknown.
Inspect `gpuTrack` separately for per-surface diagnostics and follow the
[motion measurement guide](motion.md#separating-timing-scroll-and-gpu-evidence)
to investigate a mismatch. Only the refreshed completion tier determines
the scoped QA result.

### Require a declared page experience

For a page with an intro, real wheel input, clicks and hover, pin a reviewed
`transition-spec.json` before measurement. Add a top-level `experience` object
containing `refUrl` and `viewports` such as `["1440x900","390x900"]`.
In `transitions`, give each row a unique alphanumeric, underscore or hyphen
`id`. Include all three trigger types. Each `click` or `hover` row needs one
`selector`. Each `scroll-input` row needs a reviewed
[forward and reverse action](../skills/ui-reverse-engineering/references/stateful-experience.md#native-virtual-scroll-recordings).
Only execute scripts you authored or reviewed.

Run responsive QA first. Keep the same URLs, implementation, component and
plan for all three motion wrappers. Export `VIEWPORTS=1440x900,390x900`
for click and hover and `VIEW_W=1440 VIEW_H=900` for video in this example.
The first declared viewport covers intro and wheel motion. Every listed
viewport requires every declared click and hover.

```bash
python -m ui_clone.fast completion trial --impl-root impl --criteria \
  --require-experience "$SPEC_SHA256"
```

The additional `experience.tier` needs canonical PASS, all six responsive
widths, calibrated slices, the pinned spec, bound video results and measured
target rows. A changed attempt, missing row, truncated hover pool or stale
result leaves this command nonzero. Read `experience.checks`, `missing` and
`screen.referenceMinSsim` separately from RGB identity and the canonical tier.
This result covers one page and the declared actions. Other routes and
undiscovered behaviors remain outside the claim.

Check each width's `referenceQuality` and the matching `repair-plan`
`captureReview` before changing the implementation. A collapsed source or
missing landmark warrants a fresh capture. Inspect GPU
`sequenceDiagnostics.pairedTiming` for capture brackets and document age
differences. Comparing same-index frames cannot synchronize scene clocks.
Keep original mismatches and unavailable samples.

### Reaching a hover target

For skipped targets, inspect `responseDiagnostic` for transient, pseudo-element
and neighboring changes. A bounded neighborhood can miss distant effects.
To test for a clone-only response, set `UI_CLONE_HOVER_REPLAY=1` on a separate
QA run. Extra input may change page state, so this always writes
`fast-qa-iteration`. Unset it before fresh final QA. Truncated or unstable
observations cannot establish absence of a response.

Fast QA tests the center of a target first. If another element covers the
center, it looks for a reachable point on the target and uses the same relative
point on the implementation. If the usual points miss a clipped target, QA
tries the midpoint of the area inside the viewport and clipping ancestors.
The browser must confirm a hit at that point on both pages. The pointer must
reach the input, leave it and restore the baseline styles.

For pointer-transparent subjects QA can pair a unique reachable ancestor
with the original observed subject. A hidden target behind a closed
`aria-controls` disclosure is recorded even when actions are disabled.
Set `UI_CLONE_DISCOVER_DISCLOSURES=1` only for an authorized interaction
with safe local controls on both sides. QA checks opening and restoration
with native input. A group of hidden matches must share one controlled
panel. For offscreen controls, QA verifies the same labels and hit targets
after scrolling into view. Missing, ambiguous or obstructed targets remain unresolved.

For each measured subject, `transition-fires` also records native CSS
`transitionrun` events on entry and exit. A different property, duration,
delay, easing, or missing effect on one side fails the comparison even when
the settled values agree. `timing.status` is `matched` only when both
directions were observed and matched. A single observed direction is
`partial`. No observed CSS events on either side means `not-measured`.
Skipped targets add no measured samples. Matching CSS metadata leaves
intermediate pixels, JavaScript motion and input latency unverified.

For motion claims, start a fresh navigation before the first input. Capture
the first reveal, its active frames and the return path before any sweep can
consume a one-shot effect. Include a fast jump past the target and an
interrupted transition. Record input times, actual sample times, target
geometry and two independent reference runs. Compare the worst intermediate
frame as well as the settled states. Report duplicate frames, missing
observations and reference disagreement separately. A paused local animation
time is an appearance diagnostic. Keep native playback evidence alongside it.

For failed transitions, inspect `repair-plan.json` issue `hoverDiagnostics`.
A target is matched by tag, enclosing control and readable label. Text inside
`style`, `script`, `template` and `noscript` elements is not part of the label.
Separate measured endpoint differences from unreachable targets. The candidate
categories describe observed hit tests and cannot establish intent.
Some targets only appear after a control is activated. For a separate run,
set `UI_CLONE_HOVER_PLAN` to the path of a local JSON file you reviewed. Keep
the original run. Use the final document URLs after redirects, in reference
and implementation order. Each route key must match an exact selector in the
selected `transition-fires` entries. For example, a navigation link may need
the menu open, while an image becomes visible when its enclosing link is hovered.

```json
{
  "urls": ["https://example.org/", "http://127.0.0.1:4173/"],
  "routes": {
    ".menu-link": {
      "before": {"action":"open", "selector":"button.menu", "name":"Menu", "panel":"nav"},
      "after": {"action":"close", "selector":"button.menu", "name":"Close", "panel":"nav"}
    },
    "img.photo": {"owner":"a.card"}
  }
}
```

- Use only harmless local toggles. The probe checks the specified name,
  hit point and panel state on both pages before clicking. It accepts enabled
  `button[type=button]` controls and `a[href="#"]`. A button without a `type`
  must be enabled and have no associated form or `form`, `formaction` or
  `formmethod` attribute. A step such as `{"action":"tab","selector":".skip-link"}` presses
  Tab once and requires focus on that element. Never load a plan from a page.
- Choose at most one input. `owner` is an enclosing link or button. `control`
  selects one link or button in the same navigation landmark. A navigation
  control must cause an observed change on the reference.
- A `phase` such as `{"selector":".slide.active[data-index='2']","settleMs":1200}`
  waits up to 75 seconds for the subject or its ancestor to enter that state
  naturally. Both browsers must observe an inactive state first. Only one
  candidate may be active. Use 1 to 5000 milliseconds for settling. Phase
  observation works with a direct target or a decorative background.
- `foreground` requires a phase and identifies the unique text element over
  the center of a decorative, pointer-transparent image in the same section.
  The probe checks nine points and watches the image during foreground hover.
  Unchanged paired observations remain skips. Check playback separately.

Missing controls, phase drift and failed actions remain unresolved. The plan
cannot set grades, force styles or navigate to arbitrary links.

### Reference motion targets

Recon saves `motion-inventory.json` in the reference directory. Inspect
`declarationsAndLeads`, actual CSS start events and repeated inline changes
separately. IDs are local to each load or width sweep. A repeated selector
can describe several cards. A missing window is unavailable and a capped
window is partial. The probe can miss canvas, embedded content, custom
properties and changes between callbacks. Use the load lifecycle timeline
for insertion order, late siblings, asset readiness and geometry changes.

For text reveals, identify the stationary clipping ancestor, moving line
and paragraph separately. Record overflow, clip path, transforms and
fractional bounds during motion. Preserve the clipping hierarchy and
line reflow. Applying a changing inset to a moving paragraph can expose
a different edge even when its text follows the same trajectory. Inspect
siblings at the reported bounds when the viewport differs outside a
matching crop.

Recon writes `motion-targets.draft.json` with up to 64 candidate selectors drawn
in turn from observed families. A selector seen by several families takes one
place, and `alsoIn` names the others. Inspect `omittedGroups`, partial windows,
observer targets and selectors that match several elements. A listener can exist without visible
motion. The draft never replaces the reviewed plan or sets its denominator.
Before building, identify interactions on the reference. Save a local
`motion-targets.json` beside the inventory. Keep a copy with the run inputs.
Each id is unique. Include the exact options and, for a custom wheel trace,
the ordered `inputs` array. Plan every relevant trigger even when there is no
automated check for it.

```json
{
  "reference": "https://reference.test/",
  "targets": [
    {
      "id": "card", "trigger": "scroll-input",
      "options": {
        "selector": "#card", "width": 1440, "height": 900,
        "startPx": 0, "endPx": 720, "readyWaitMs": 0, "durationMs": 1200,
        "setupMs": 1200, "stepMs": 16, "controlCss": false
      }
    },
    {"id": "gallery", "trigger": "autoplay"}
  ]
}
```

### Preflight and replay one reviewed target

```bash
node bin/ui-clone motion-loop motion-targets.json
node bin/ui-clone motion-loop motion-targets.json --target card --plan-sha256 <digest> --out tmp/control
node bin/ui-clone motion-loop motion-targets.json --target card --plan-sha256 <digest> --out tmp/trial --against https://baseline.test/ --against https://proposal.test/
```

Preflight is offline. Inspect the reference URL and each ID before supplying
the printed file digest. Fix blocked entries in a new reviewed plan. Keep
separate actions (click, autoplay, load, pointer paths) open for independent
checks. Never derive a scroll range from a wheel delta. For a physical target
use the exact options above and optional top-level `inputs` (ordered `ms`,
`deltaY` pairs). Each attempt retains its own input-audit files.

For a locked gallery use a target like
`{"id":"wheel","trigger":"wheel","selector":"article.active","deltas":[280,-280]}`.
For entry and exit use `{"id":"card","trigger":"hover","selector":".card"}`
with optional `--align-hover` and `--hover-at x,y`. The loop keeps the
entry point from the first control across all builds. Inspect `hoverPoint`
in `loop.json` and check the return to `--pointer` separately.
Add measured native settings, for example
`--axis left --pointer 5,50 --active-ms 220 --ready-ms 9000 --width 1440 --height 900 --duration-ms 2220`.
Choose top, left, width, height, opacity or scroll. Options in the plan pin
width, height, durationMs and readyWaitMs. A legacy scroll-input containing
only one immediate vertical impulse in options.inputs (atMs and deltaX zero)
can also be probed natively. Its setupMs and stepMs describe the old clock.
Native sampling uses trusted delivery and the native-trace grid. This separate
probe cannot supply the missing physical audit. Timed series stay separate.

Each invocation starts with three source visits in directory 0. Each following
directory measures two source visits and one isolated build. Use final URLs.
The command writes `protocol.json` before navigation. Read `loop.json` for the
target, digest, attempted URLs, errors and selected index (1 is the baseline).
Each proposal names its incumbent, any regressed samples and the number of
improved measurements. Check clock and wheel issues separately.

Native ranking compares the selected axis and peak changes against three
control curves. Each step freezes a rectangle around the visible source path.
Idle, active and end crops contribute separate AE and SSIM losses. Inspect
`regions` for visibility, changed pixels and overlap with both repeat responses.
Only changes inside the subject's old or current bounds count toward overlap.
The full crop still determines AE and SSIM. Before each PNG, `probe` records
how many of five points hit the subject or a descendant and screens for
empty, unpainted containers. No hits, missing probes or an empty box block
promotion. The check follows ordinary wrappers, including descendants
that restore visibility. Hidden children, transparent text and empty
pseudo-elements alone cannot establish paint. If an apparently empty
target overlaps a separate canvas, `overlappingCanvas` leaves the visit
unresolved. Check the canvas and the input target separately. Overlap
cannot establish which surface drew a card. A `paintLimit` marks an
incomplete check after 128 descendant nodes or 32 canvases.

Read `hitMask`
from the low bit up for center, upper left, upper right, lower left and
lower right. The source must repeat that pattern at the same phase. Losing
some of those hits leaves a proposal unresolved even at equal hit counts.
Check `lostHitMask` and the PNGs. Noninteractive targets, transparent
overlays and occlusion between probes still require visual review.

A jump of at least one viewport on the measured axis stops ranking. For a
repeating wheel gallery, measure the full cycle independently, including gaps.
Pin it as `options.wrapPx` in a new reviewed plan for `left` or `top`. Only
periods larger than the viewport on that axis are supported. The loop removes
a single confirmed period per jump before interpolation. It retains the raw
trace and requires matching jump directions and visible evidence. If the
period is unknown, probe a continuously visible card in a separate plan.
Keep the original target open.

Physical ranking checks fixed-clock frame AE and
SSIM, trajectory peaks and wheel onset, retaining the original frame hashes.
When reference scroll jitter exceeds the existing limit, inspect
`wheel.referenceScroll`. It compares the sequence of observed scroll offsets
and brackets each change between consecutive samples. Check the first
different position against trusted receipts. Separate windows indicate a
timing difference, while overlapping windows cannot establish identical
timing. A zero-width interval or one longer than 34 ms leaves a sample gap.
Read `referenceScroll.peak` for the two values at the reported maximum.
Each side retains the sample or interpolation endpoints and neighboring
trusted inputs and document scroll events. A receipt near a peak does not
establish what caused the movement. Check for missing or truncated events.
These observations never rescale time, replace raw peaks or unblock ranking.
A replacement must improve at least one metric without worsening any other.
Stop at two consecutive misses or three proposals. Exit 0 indicates a plan
listing, a measured control or a shortlist for review. Exit 2 leaves the
experiment unresolved. Verify the actual build, held-out actions and fresh QA
separately. This command cannot establish identity of a build behind a URL.

### Retain a physical audit for motion review

For a scroll target, use an unused output directory under that reference.
Keep separate runs for alternate paths, versions and input schedules.

```bash
node bin/ui-clone motion https://reference.test/ --against https://candidate.test/ \
  --selector '#card' --driver input-audit --end-px 720 --duration-ms 1200 \
  --out tmp/ref/demo/motion-audits/card
```

When repeat visits diverge during a CSS transition, keep the original
audit and run the same command with `--control-css` in a separate output
directory. The fixed-clock arm drives supported document animations.
The native wheel arm keeps its own clock. Inspect
`clock.controlledAnimations` for the cumulative counts on reference A,
reference B and the candidate. Zero is valid when a page uses JavaScript
only. A missing or inconsistent control record leaves the clock comparison
unmeasurable. A match under clock control cannot replace native playback.
Keep the original plan and raw evidence for both experiments.

Check `wheel.a.receiptMatch` in `capture.json` before interpreting a replay.
It counts requested, dispatched and received inputs. Missing, merged,
untrusted or out-of-order receipts leave the original events intact but
invalidate dispatch-to-frame pairs. The recorder skips wheel B and C when
A cannot supply a valid input sequence. A paired sequence alone establishes
neither a valid target response nor repeatable timing.
During reanalysis the comparator checks the dispatch log against the plan
and compares receipt counts with the raw events. When pairing fails, look
for the affected visit under `wheel.delivery`. Its counts do not establish
delivery timing. Older recordings may lack dispatch evidence.

QA and completion display `motionReview` separately. The denominator is the
declared list. An absent or invalid plan leaves coverage unknown. The reviewer
checks URL, options and recorded files, then replays the saved comparisons
from input receipts and full PNGs. Larger plans require more processing time.
For stable reference pairs, `viewportDifferences` gives the first, last
and peak differing samples, peak bounds (right and bottom exclusive) and
the number of differing frames with an exact subject crop. Inspect the
clipping hierarchy and nearby moving elements at those coordinates.
`observed` requires complete, exact fixed-clock samples with repeatable
references plus an observed native wheel response. Wheel observations describe
input and target behavior only. A measured mismatch is `different`. Missing or
invalid evidence and other triggers remain `unresolved` here. Review those
triggers separately with applicable motion checks. This diagnostic cannot
certify current build identity, the completeness of a plan, all native
intermediate pixels or the whole clone. Refresh the recordings after edits.

### Observing an automatic sequence

For independently advancing galleries, preserve an ordinary capture first.
When a verified repeating sequence causes different visible states, set
`UI_CLONE_AUTOPLAY_PLAN` to the absolute path of a JSON file for a separate
settled-state run. Use the same file for Fast QA, trajectory and dense scroll.
The region selector must uniquely identify the animated subtree. The label
selector is relative to that region and identifies the incoming item.

```json
{
  "region": "[aria-roledescription='carousel']",
  "label": "[aria-current='true'] .title",
  "sequence": ["First", "Second", "Third"],
  "periodMs": 3000,
  "settleMs": 1200
}
```

For an image gallery with no text labels and a fixed DOM order, add
`"items": "img.slide"`, set `label` to the single active image selector and
use `"sequence": ["1","2","3"]` for three images. Each item must be an image.
The observer checks the item count, active position and load status. Use text
labels when the gallery recycles or reorders nodes.

Supply the full observed label order with no duplicates. The whole cycle
must fit within 120 seconds. The first natural reference advance sets the
target. The other side must advance in order to that label within one cycle.
The probe reads visibility and running animations before and after each
capture group. A missing element, changed label, unsettled state or timeout
is unmeasurable. Both sides offscreen need no wait. Neither page's playback
is changed by the observer. Visible states and input coordinates are saved
under the slice's `autoplay` and in adjacent JSON receipts. A reflow can
cause one position correction. The initial and settled coordinates are
retained. This option can add a full rotation per layer and visible position.
Compare elapsed time, drift and moving frames separately. A matching resting
image cannot certify those properties.

QA reads the same scroll driver as recon and marks unreachable offsets
unmeasurable; a changed driver coordinate alone does not prove visual parity.
When the document cannot scroll and no lenis/Locomotive/`.lenis` root applies, the
driver falls back to the dominant inner scroller (`overflow-y` auto/scroll, at least
60% of the viewport in both axes, widest scrollable extent, DOM order on ties). QA
records `scrollDriver` per width and marks scroll `UNMEASURABLE` when reference and
clone chose different driver types and either side used the dominant-scroller
fallback. Inner element names, tags, ids, classes, and selection paths are
diagnostic only; height and reached-offset checks establish coordinate parity.

When both pages show autoplay looping `<video>` reels in a compared slice, QA
pauses both at the same `currentTime` (`min(2.0, duration / 2)` seconds), waits for the seek and a decoded
frame, and records a `videoPhaseSync` receipt per slice. A reel that is already
paused at that phase is not waited on again. If synchronization fails (seek or
frame timeout, differing durations, a reel on only one side), the slice is
`unmeasurable` with the reason, never a pass; a reel missing on one side can be
a real clone defect. Pixel thresholds and video masking are unchanged, and
pages without a looping video follow the unchanged path.

If a loaded reel returns to time zero after a seek, check the actual
`video.seekable` intervals on both pages. Each attempted seek records
`seekableBefore` and `seekableAfter`. Coverage stays unknown for missing,
invalid or truncated intervals (more than 16). A ten-second duration and
`readyState === 4` can coexist with a seekable range of only 0–0 seconds.
For a static local MP4, request a small byte range from the preview server.
Verify a `206 Partial Content` response, a correct `Content-Range` and the
requested bytes. Also check loading, decoding and script-driven seeks.
Keep the failed capture. Recheck the same build with a range-capable
server in a new output directory. A seek is useful only if the browser
can present the requested frame.

With `--impl-root`, QA fingerprints the implementation inputs (source, public
assets, config) before and after the sweep and records them under
`implementationInputs`; the `implementation-inputs` health check fails when
they changed during QA, and the completion hook rejects stale reports. Files
over 16 MiB, and any file past a 64 MiB hashed total, are fingerprinted by size
and mtime instead of SHA-256, which is deterministic and does not block QA.
Only a wall-time overrun or an unreadable tree makes the snapshot unmeasurable.

QA always writes its report, including after a crash; read `fast-qa.md` before
rerunning. Final QA defaults to `--scope desktop` (1440px only). Use
`--scope responsive` for 1440/768/390 fully plus 1024/1280/1600 DOM/height bands,
or `--scope custom --required-widths 390,768` for explicit fully rendered targets.
Declare scope from the user request/task before measuring. Recon's captured
widths do not create acceptance obligations. Preserve responsive source CSS
regardless of verification scope and label other layouts as unverified.

Reports retain `acceptanceScope`, `requiredWidths`, `requiredRenderedWidths`, and
`requiredBandWidths` in `scope`. A repair `--widths 390` must retain the original
scope flags; missing required coverage writes `fast-qa-iteration.json`/`.md`
without replacing final evidence. Passing a desktop-scoped run certifies only
that scope. Never narrow a responsive request after a failure. Explicit additional
widths in a run are measured and cannot have their failures silently ignored;
keep optional diagnostic runs separate from the acceptance report.
Each attempt keeps its own screenshots, health evidence, and report copy under
`qa-attempts/<id>/`. The top-level report files remain the latest-run entrypoints;
use their `scope.artifactRoot` or per-row paths to inspect retained evidence.

After compositing, a focused preflight catches dead or replaced GPU contexts
without paying for the full width sweep:

```bash
python -m ui_clone.fast gpu <impl-url> <component> <session> --ref-root tmp/ref
```

Start diagnosis from `fast-qa.md`. A run is complete only when every in-scope
width and every applicable motion check named by
`skills/ui-reverse-engineering/references/final-qa.md` passes, and any opaque-frame
inspection obligations are reconciled. A build, HTTP 200 response,
or source-string match is not completion evidence.

## Repair plan

After Fast QA, route failures and missing recordings:

```bash
python -m ui_clone.fast repair-plan \
  <ref-url> <impl-url> <component> <session> \
  --impl-root <implementation-root> [--ref-root tmp/ref]
```

The command writes schema-v2 `repair-plan.json`. Review optional `nativeChecks`
for failed widths with declared hover or observed wheel inputs. Verify the
current spec, selector, readiness and timing before running a suggested command.
Source hints are keyword matches in files whose SHA-256 still matches QA.
They do not establish causality. Use a fresh output directory for each probe.
When present, `recordingQueue`
groups missing or stale families by recorder command. Review inputs and scope
before use. Run the shared splash/scroll command once, then cover any
`remainingWidths` separately. Recheck applicability in the source evidence.
`queueEmpty` means no routed
failure remains; it is not a completion claim, and `needsFullVerification`
stays true. Each issue carries its evidence and the
smallest diagnosis or rerun command. Static retries select one width, click
retries select one manifest id with `CLICK_TARGET_IDS`, and trajectory retries
point `auto-diagnose.sh` at the failed sample. Exit 1 means the queue is not
empty; it is not a new acceptance gate. After repairing the queue, rerun the
full final QA and applicable motion checks.

After the motion checks, `python -m ui_clone.fast completion <component> [--ref-root tmp/ref] [--impl-root impl] [--criteria]`
re-derives the stored `completion` block from the Fast QA rows and the current motion results and
prints the single final tier (see Completion tiers).

### Compare two repeat baselines with later QA (maintainers)

```bash
python scripts/verify/clone-qa-benchmark.py --baseline b1.json b2.json --candidate a1.json a2.json --out comparison.json
```

Supply separate official reports for one reference, build and requested scope.
The comparator checks the run mode, primary width and diagnostic or replay
settings as inputs. A final run can lose eligibility after the sweep. The
comparator retains that outcome and checks its noise-bound or stochastic
evidence against the report before comparing observations.
The two baselines must share a checker. Use a fresh output path. Keep the
original hashes, machine observations and raw scores. Exit 1 (`REVIEW`) flags
changes to stable fields, numbers outside the two baseline values, and new
categorical values. This includes improvements and calibration changes.
Existing variation or ambiguous duplicate identity alone returns 3 (`INCONCLUSIVE`). Only unchanged fields
throughout return 0 (`UNCHANGED`). Exit 2 indicates invalid inputs or output.
Inspect each candidate separately. Two repeats cannot bound site variance
or prove causation.

For multiple saved sites, run
`python scripts/verify/clone-qa-matrix.py --manifest matrix.json --out fresh.json`.

```json
{"schemaVersion":1,"cases":[{"id":"home","cohort":"development","refUrl":"https://source.test/","implUrl":"http://127.0.0.1:4173/","widths":[1440],"baseline":["b1.json","b2.json"],"candidate":["a1.json"]}]}
```

Paths resolve from the manifest. Use two distinct baseline captures and at
least one later capture per case. Never reuse reports or duplicate a source
URL and width. Reserve `independent` for held-out cases. An empty cohort
stays `NOT_MEASURED`. Verify coverage separately from unchanged verdicts.
The exit codes follow the single-site comparison.

### Checker build stamp

`fast-qa.json#checker` and `recon.json#checker` record the code that captured the report;
`fast-qa.json#completion.gradedBy` records the code that last derived the tier (`fast qa` and
`python -m ui_clone.fast completion` both set it, and `completion` keeps the capture stamp). A stamp is
`{"schema": 1, "treeSha256", "fileCount", "skippedUnreadable"}` plus `gitHead` and `dirty` only when a `.git`
sits next to the checker root. A missing `.git`, a failing `git` or an unreadable file never fails a run; if
hashing itself fails the stamp is `{"schema": 1, "error": ...}` with no `treeSha256`. `treeSha256` hashes the
sorted relative paths and bytes of `ui_clone/**/*.py`, `scripts/verify/**`, `scripts/lib/**`,
`skills/visual-debug/scripts/**`, `skills/visual-debug/prompts/**` and `skills/ui-reverse-engineering/scripts/**`
(the recon probe bundle). It skips `__pycache__`, `.venv`, `node_modules`, tool caches, `.DS_Store` and `*.pyc`, ignores
mtimes and modes, and follows symlinks. A checkout, a `git archive` extraction and the `cp -RL` snapshot
`install.sh` stages hash alike, so a bench harness can map a stamp to a commit with
`python -m ui_clone.fast stamp [--root DIR]` (prints the stamp JSON; default root is the running checkout or
snapshot).

Read it as a checker-code version, not a whole-plugin version: `bin/`, `hooks/` and the `SKILL.md`,
recon-routing and final-QA instructions do not move it. `gitHead` names the code only when `dirty` is `false`,
and `dirty` is computed over the hashed file set, so an edit outside it (docs, tests, hooks) leaves it `false`.
Within one `fast qa` run the grader is the capturer unless the tree changed during the run; then the capture
stamp carries `treeChangedDuringRun: true`. `fast-qa.md` and the `completion` command print
`checker <first 12 hex>`, plus `graded by <h12> (captured by <h12>)` when the grader differs from the capturer
(`unknown` for a report that predates the field). This is informational only and never blocks; older reports
without the fields load unchanged. Motion wrapper result files are not stamped.

## Route coverage

Fast QA certifies sampled rendered widths of one page; `requiresSeparateChecks`
always lists `routes`. To see which reference routes the clone appears to lack:

```bash
python -m ui_clone.fast routes <ref-url> <impl-url> <component> <session> \
  [--ref-root tmp/ref] [--max-routes 12]
```

It collects same-origin links from the reference home page only (depth 1; assets,
mailto/tel/javascript, external hosts and `/admin`, `/login`, `/cart`,
`/checkout`, `/account`, `/wp-admin`, `/logout` are skipped), loads each route serially in the
`<session>-ref` and `<session>-impl` sessions with about 1.5 s between loads, and
compares a rendered fingerprint (final path, title, first heading, text length,
link count, text hash). Classes: `match`, `differs` (fields listed),
`clone-missing` (the clone serves a 404-looking page),
`clone-fallback` (the clone served its home for a path whose reference page
differs from the reference home; a Vite preview returns 200 for every path, so
status codes cannot show this), `reference-unreachable`, `unmeasurable`. It
writes `<ref-root>/<component>/routes.json` and `routes.md`, exits 0 unless the
tool itself fails (2), and is evidence only: never a pass signal, no effect on
`fast-qa.json`, `acceptanceEligible` or `qa` exit codes (a later `qa` only echoes
the summary line on stderr). Public sites only. The `source-range-gap` repair
issue marks `refOnly` ranges whose nearby selectors are all absent from the
captured DOM as `routeGatedLikely`, a hint that they belong to an uncaptured route.

## Browser identity and cleanup

Every manual `agent-browser` command uses `--session <name>`, and every eval is
an IIFE. Keep large results in files. Close only sessions you opened:

```bash
agent-browser --session <session> close
```

The recon and QA drivers own their browser lifecycle and close their sessions
on success and failure. If a manual retry uses explicit namespace or color
scheme overrides, reuse those exact values for the whole retry.

Repeated comparative benchmarks have a stronger host-level boundary because
detached Chrome helpers cannot always be mapped back to a session name. Run
those replicates serially and use
`scripts/verify/benchmark-browser-guard.sh before|after <run-prefix> --exclusive`
as documented in `docs/comparative-benchmark-run-procedure.md`. The command
closes the sessions named with the run prefix and reaps only the browser
processes it recorded for them; it never closes other runs' sessions. Run the
`before` step once per prefix and the `after` step to release it. A stale
ownership manifest makes a repeated `before` exit 2 until `after` has run.

## Status reporting

There is no separate status database. Use the artifacts themselves:

Video comparison stdout shows at most ten frame rows while retaining aggregate
verdicts and the full `result.txt`. Set `UI_CLONE_VERBOSE_RESULTS=1` for all
terminal frame rows. This changes presentation, not thresholds or exit status.

- `recon.json`: capture steps, output paths, routing inputs, opaque-frame
  inspection obligations, and errors.
- `ROUTING.md`: DOM/GPU ownership and builder plan.
- `TEARDOWN.md`: readable decode output and evidence labels.
- `fast-qa.md`: compact final-QA verdict and next failing rows.
- `fast-qa.json`: machine-readable measurements for targeted diagnosis.
- `repair-plan.json`: focused diagnostics and rerun commands for recorded failures.

Report `DONE` only from fresh passing evidence. Otherwise report `INCOMPLETE`,
name the failing rows, and include the next recon, diagnostic, or QA command.
