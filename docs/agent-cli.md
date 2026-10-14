# Agent-readable CLI

The supported workflow has two primary commands: capture measured evidence
(`recon`), then run one final QA (`qa`) after the implementation is assembled.
The focused `gpu` preflight and `repair-plan` helpers do not introduce a
resumable gate driver, goal card, or strict mode.

## Run from a checkout

Use the in-checkout Python module while npm publishing is paused:

```bash
python -m ui_clone.fast --help
```

The wrapper exposes the same subcommands (`recon`, `gpu`, `qa`,
`repair-plan`, `routes`, `completion`, `stamp`) as `node bin/ui-clone <subcommand> ...`. Do not use an unlinked
registry copy (`npx ui-clone-cli`) to validate checkout changes. Completion
hooks recognize the module, `node bin/ui-clone`, and `npx ui-clone-cli` forms.

## Recon

```bash
python -m ui_clone.fast recon <url> <component> <session> \
  [--ref-root tmp/ref] [--widths 1440,768,390] [--timeout-ms 30000] \
  [--intent clone|capture|decode]
```

Recon resets its owned browser session, records bounded pre-settle overlay
markup and lifecycle in `load-lifecycle.json`, waits out intro overlays, and writes
`tmp/ref/<component>/recon.json` plus the surface map, motion evidence, design
tokens, viewport sweeps, and per-section specs that the index names. Read the
index, `motion-summary.json`, and `load-lifecycle-summary.json` before opening
larger artifacts. The lifecycle summary names its raw artifact and reports
missing, invalid, or truncated fields; it is capture metadata, not acceptance.
When the lifecycle probe stops at its observation limit,
`loadLifecycle.status` is `partial` with `selfStopped: true`. Splash is then
applicable but unmeasured until its comparison runs, even if no transient exit
was recorded.
`dynamicSectionStates` names bounded extra specs in `dynamic-states/<width>/`
when a section gains substantial markup during the sweep; inspect them before
scaffolding a settled state. `scanLimited`, an invalid dynamic spec, or a probe
error leaves recon partial instead of silently omitting the state.
Viewport sweeps use the active native, element-backed Lenis, or Locomotive
scroll driver. A sweep that cannot reach its requested offset fails as
unmeasurable rather than saving repeated first-viewport images.
A reference slice that is one flat colour (grayscale stddev <= 0.5; the loader or a blank overlay still
covers the page) is an invalid measurement, not a diff: SSIM against content is meaningless. When the
clone slice has content, or intro settle was incomplete, QA waits once for the intro to settle (the larger
of `introSettleMs` and the last overlay exit in `load-lifecycle-summary.json`, capped at 15 s), recaptures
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
times, prints the single final tier, and exits 0 only for `PASS`. A motion result written
before the newest implementation input is `stale` (family status `stale`, unresolved) and
cannot keep a limit tier; `repair-plan` routes it as `<family>-stale`.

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

## Final QA

```bash
python -m ui_clone.fast qa <ref-url> <impl-url> <component> <session> \
  --impl-root <implementation-root> \
  [--ref-root tmp/ref] [--widths 1440,768,390] \
  [--band-widths 1024,1280,1600] [--jobs 2] \
  [--slice-threshold 0.03] [--ssim-threshold 0.90]
```

QA checks runtime health and height first, then compares viewport slices at the
requested widths with two isolated width workers by default. It separates the DOM layer from canvas/GPU regions, checks
live GPU contexts, and writes `fast-qa.json` plus the compact `fast-qa.md`
report under the run directory for an unscoped final sweep.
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

With `--impl-root`, QA fingerprints the implementation inputs (source, public
assets, config) before and after the sweep and records them under
`implementationInputs`; the `implementation-inputs` health check fails when
they changed during QA, and the completion hook rejects stale reports. Files
over 16 MiB, and any file past a 64 MiB hashed total, are fingerprinted by size
and mtime instead of SHA-256, which is deterministic and does not block QA.
Only a wall-time overrun or an unreadable tree makes the snapshot unmeasurable.

QA always writes its report, including after a crash; read `fast-qa.md` before
rerunning. A final sweep with no width options includes 1440, 768, 390, 1024,
1280, and 1600. Final-sweep eligibility is judged on the effective width set, so
passing the default `--widths 1440,768,390` explicitly stays eligible. A repair retry with `--widths 390` runs only 390 and writes
`fast-qa-iteration.json`/`.md` without replacing final evidence; pass
`--band-widths ...` explicitly if a targeted retry also needs desktop bands.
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
`skills/ui-reverse-engineering/final-qa.md` passes, and any opaque-frame
inspection obligations are reconciled. A build, HTTP 200 response,
or source-string match is not completion evidence.

## Repair plan

After Fast QA and the applicable click/motion checks have run, route only the
recorded failures:

```bash
python -m ui_clone.fast repair-plan \
  <ref-url> <impl-url> <component> <session> \
  --impl-root <implementation-root> [--ref-root tmp/ref]
```

The command writes schema-v2 `repair-plan.json`. `queueEmpty` means no routed
failure remains; it is not a completion claim, and `needsFullVerification`
stays true. Each issue carries its evidence and the
smallest diagnosis or rerun command. Static retries select one width, click
retries select one manifest id with `CLICK_TARGET_IDS`, and trajectory retries
point `auto-diagnose.sh` at the failed sample. Exit 1 means the queue is not
empty; it is not a new acceptance gate. After repairing the queue, rerun the
full final QA and applicable motion checks.

After the motion checks, `python -m ui_clone.fast completion <component> [--ref-root tmp/ref]`
re-derives the stored `completion` block from the Fast QA rows and the current motion results and
prints the single final tier (see Completion tiers).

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
