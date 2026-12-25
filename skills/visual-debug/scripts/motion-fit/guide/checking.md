# Check a motion step by step

[Back to the short guide](../README.md). `node cli.mjs` runs in the folder of `cli.mjs`,
`node bin/ui-clone` in the root of a ui-clone-skills checkout.

### Check a paused animation down to a chosen movement

For one animation that you can pause and move to any time. It takes two
rounds of reads: training reads for the model, then check reads that are
planned before any of them is taken.

1. Choose how far apart the reads may be. Some read, training or check,
   falls in any stretch that long, so take the time that the shortest
   movement that matters spends above half of its height. For a rounded or
   triangular bump that is half of its length, here 20 ms of 40. For a
   shake it is half of one swing out and back, not of the whole cycle: 10 ms
   for one that goes to both sides within 40. A bump lower than four times
   the error budget can still pass. The steps need a width of at least ten
   clock steps, 10 ms on a 1 ms clock. Both rounds together take about 125
   reads for 2 s at 20 ms, and more when step 3 asks for closer rows.
2. Read the position every four such widths, here every 80 ms, and at the
   end. Take at least eight reads: an animation of 300 ms needs one every
   40 ms. Read 1 ms before the end too. If the position jumps between those
   two, the animation loops or does not hold its end, and the earlier one
   is the last read. Otherwise the end is. Keep only that one. Save the
   rows as `fit.json`, in the order of their times:

   ```json
   [{ "ms": 0, "px": 0, "subjectKey": "card", "readbackMs": 0, "resolutionMs": 1 }]
   ```

   `ms` is the time you requested and `readbackMs` the time the clock
   returned. In Chromium that can be 1000.9999999999999 for 1001.
   `resolutionMs` is the smallest step the clock is known to keep apart.
   For 1, seek two times 1 ms apart and see that they stay apart, but leave
   that pair out of the file. Two rows closer than four such steps get no
   check between them, and the result is then `partial` at best. Drop the
   row before the last one if it is that close to the end. Use whole
   milliseconds in Chromium or WebKit. Firefox returns some of them
   changed, and the tool then [refuses the rows](#how-the-check-reads-are-planned)
   with exit 1.

   Chromium cuts layout lengths, such as `height`, `width`, `left` and `top`,
   to 1/64 px. Movements up to about 150 px then miss the tool's limit for a
   `cubic-bezier`, and it returns another model. When every `px` times 64 is
   a whole number, give both commands of the tool `--pixel-step 0.015625`.
   The error budget stays 0.5. End the rows where the movement ends: a rest
   behind it hides the curve. An accordion that opens by 75 px in 300 ms
   failed its check without the unit and returned the
   `cubic-bezier(0.87, 0, 0.13, 1)` of its source with it.

   `px` can hold any one number that the animation changes. For several, such
   as x, y and opacity, take them in the same reads and run the steps once
   for each. Read fractions of a pixel: whole ones rarely let the rows
   predict each other. The error budget is 0.5 in the unit of `px`. For a
   small range give both commands of the tool a smaller one, such as
   `--max-error-px 0.005` for opacity or scale: within 0.5, a linear fade
   from 0 to 1 passes for an eased one. For a turning element use the angle,
   `Math.atan2(b, a) * 180 / Math.PI` from the computed `matrix(a, b, …)`.
   Add or subtract 360 where it jumps, in a later read so that it follows
   from the training row before it. The position of a turning element does
   not show how it turns, even when the check passes.
3. Plan the check reads:

   ```bash
   node cli.mjs --motion --max-gap-ms 20 fit.json > planned.json
   node -p 'const { validation: v, checkPlan: c } = require("./planned.json"); ({ rows: v.prediction?.status, plan: c.status, gapsWithoutRead: c.gapsWithoutRead })'
   node -p 'JSON.stringify(require("./planned.json").checkPlan.schedule)' > plan.json
   ```

   `rows` says whether the rows are close enough. From eleven rows on, the
   tool leaves out a third of them at a time and predicts those from the
   rest. It prints `undefined` for fewer rows. Unless it is
   `within-budget`, halve the step, add the reads in between to
   `fit.json`, at whole milliseconds, and plan again. Leave a gap shorter
   than eight clock steps whole. Do this before you read any check, and
   stop when the rows are half a width apart. A single `cubic-bezier` needs it only
   below eleven rows, several keyframes nearly always do. When
   `gapsWithoutRead` is not 0, that many pairs of rows are too close for a
   read between them: drop one of each pair, not the first or last row.

   If `rows` still says something else at half the width, as for most
   springs, the rows support no simple model. Run
   [`check-motion.mjs`](../README.md) on the page instead. It then records the
   path itself and tests it on another visit.

   On 300 generated animations that played no part in setting this up, 61 % of
   the clean recordings passed at 20 ms and 69 % at 10 ms without closer rows.

   If `plan.json` holds `undefined`,
   `plan` says why. `no-model-selected` on rows that all have the same `px`
   means that this element or axis does not move.
4. Read every `holdout` time in `plan.json` as printed and save the rows,
   in the same form, as `checks.json`.
5. Check the model against them and print the fields that decide:

   ```bash
   node cli.mjs --motion --holdout checks.json --schedule plan.json fit.json > report.json
   node -p 'const { selected, holdout: { status, comparison: c, gaps }, validation } = require("./report.json"); ({ selected, status, maxErrorPx: c.maxErrorPx, worstMs: c.worstMs, widestMs: gaps?.widestMs, validation: validation.status })'
   ```

| Field in `report.json` | What it tells you |
|---|---|
| `selected` | The model, such as `cubic`, `segments` or `linear`. The last is a CSS `linear()` that can have many stops. Its CSS is in `report[report.selected].css`, for `segments` in [`playback(report).parts`](reference.md#how-do-i-replay-a-clip-with-idle-frames). |
| `holdout.status` | The verdict on that model. `within-budget`, exit 0: every check read matched. `over-budget`, exit 3: the model is wrong, and `holdout.comparison.worstMs` is where it is most wrong. `partial`, exit 3: no read was over the budget, but a gap has none or is wider than planned. |
| `holdout.gaps.widestMs` | The longest stretch without a read. A bump shorter than twice this can be missed. Report it with the verdict. |
| `validation.status` | `unstable` means that the model changed, or missed a row, when a third of the training rows was left out. Beside a passed check, use the curve but do not read its parts as the source's. `insufficient` means too few rows for that test. Report both. |
| `readCoverage` | How finely the time was read: `read-to-declared-gap`, or `unmeasured` with the reasons. See [below](#how-the-check-reads-are-planned). It never changes the verdict or the exit code. |

A pass means that the model reproduces the motion, with every
movement that the reads have met. It does not mean that the motion is the
curve you expected. To look for a movement in it, compare the rows with
that curve.

Exit 1 is a refusal of the input, not a verdict. Where it can, the message
names the rows to correct and a time in them, such as a planned read
without a row.

A passed check is evidence for this one track. `acceptanceEligible` is
`false` in every report: a fit never accepts a clone. After `over-budget`,
see [After a failed check](#after-a-failed-check). The rules behind the plan are
under [How the check reads are planned](#how-the-check-reads-are-planned).

### Read a script-driven animation with a held clock

For an animation that a script draws, which has nothing to pause. It was
tried with Motion's springs, tweens and keyframes and on one page of GSAP. [`page-clock.mjs`](../../page-clock.mjs) of the
visual-debug skill replaces the page's clock before it loads: animation
frames, timers, `performance.now()`, `Date`, CSS and Web Animations then
move only when told to. The animation can be read at any whole millisecond,
and the [steps for a paused one](#check-a-paused-animation-down-to-a-chosen-movement)
apply. [`check-motion.mjs`](../README.md#measure-an-element-of-a-page) does all
of this in one command. By hand, with Playwright, an open `browser` and a
script saved in the folder of `cli.mjs`, for a card that a click moves:

```js
import { writeFileSync } from 'node:fs';
import { installPageClock, readHeld } from '../page-clock.mjs';

const visit = async (times, frameMs) => {
  const page = await browser.newPage();
  await page.addInitScript(installPageClock);
  await page.goto('https://example.com');
  const rows = await readHeld(page, {
    times, frameMs,
    start: () => document.querySelector('#open').click(),
    read: () => document.querySelector('.card').getBoundingClientRect().left,
  });
  await page.close();
  return rows;
};
const times = Array.from({ length: 16 }, (_, i) => i * 80); // 0 to 1200 ms
const [rows, again] = [await visit(times, 16), await visit(times, 7)];
const apart = Math.max(...rows.map((row, i) => Math.abs(row.px - again[i].px)));
if (apart > 0.05) throw Error('The motion depends on the frame rate or differs between visits: ' + apart);
writeFileSync('fit.json', JSON.stringify(rows));
```

Before `start` the page runs for 1000 ms of its own time, so that handlers
are attached and intros are over. Pass a longer `leadMs` when that takes
longer: a click that comes too early moves nothing, and flat rows are the
only sign. Leave `start` out for an animation that begins on load. Its first
milliseconds then include the page's own setup. The clock only moves
forward, so each round of reads is a new visit, and every step of the clock
waits for one real frame, about 20 ms. Read the checks of step 4 with
`visit(plan.holdout, 7)`. For a replay, read every whole millisecond in one
visit and let `readPosition` return those rows.

The two visits draw their frames at different times. Motion that moves by a
share per frame, as many smooth scrollers and followers do, fails that
comparison. [Record it](#check-a-recording-of-a-running-animation) instead.
Motion that counts the steps of a timer passes it, and moves farther than in
a browser whose timers run late.

Every read is also a frame, so visits that read the same times share those
frames, and reads 1 ms apart leave nothing to compare. Compare visits with
reads far apart, as above. A step that a library starts on its next frame
starts up to one frame later, in a browser as here. On the GSAP home page
that moved a fast shape by up to 4.3 px between visits with frames 4 to 17 ms
apart, and one pair of visits did not show it. When the code above throws and
the rows show the same motion with a later start, use a `frameMs` of 1 for the
rows and the checks, which takes about 17 s per second of motion. Otherwise
record it. Read a copy and its original with the same `times` and `frameMs`.

Workers, video, smooth scrolling by the browser, scroll-driven animations,
`scheduler.postTask` and the network keep their own clock, and motion that
waits for them can read wrong in both visits alike. Compare a few rows with
a recording of the running page before you rely on them. The result says
what the page draws at a time, not when a browser draws it: lost frames and
late timers do not show.

On 100 generated animations drawn by a script in Chromium, 98 clean ones
passed at 20 ms. From recordings at 60 Hz, 43 of the same 100 did, and 34 of
those recordings had lost frames.

### Check a recording of a running animation

For an animation that you can neither pause nor read with a [held
clock](#read-a-script-driven-animation-with-a-held-clock). Its frames limit
what the check can see, and both other ways see more.

1. Decide the longest stretch without a frame that you accept. At 60 Hz,
   34 ms allows single lost frames, but not two in a row. At 120 Hz use 17.
2. Record one row for every frame, and stop at the end of the animation or
   of the first pass of a loop. Run this in the page when the animation
   starts, and save the result as `recording.json`:

   ```js
   const record = (node, lengthMs) => new Promise((done) => {
     const rows = [], [animation] = node.getAnimations();
     let first;
     requestAnimationFrame(function frame(now) {
       first ??= now;
       const ms = animation ? animation.currentTime : now - first;
       if (ms !== null && ms <= lengthMs && !(ms <= rows.at(-1)?.ms))
         rows.push({ ms, px: node.getBoundingClientRect().left, subjectKey: 'card' });
       if (now - first <= lengthMs + 100) requestAnimationFrame(frame);
       else done(rows);
     });
   });
   ```

   Take the time from the animation or from the frame callback, as here.
   `performance.now()` inside the callback is up to a few milliseconds
   late, and then a clean animation fails. If the position jumps back in
   the last row, drop that row.
3. Print the widest gap before you look at the positions:

   ```bash
   node -p 'const r = require("./recording.json"); Math.max(...r.slice(1).map((x, i) => x.ms - r[i].ms))'
   ```

   Keep the first recording that is within your limit, and report how many
   you made. When the gap returns at the same place, report it as unchecked.
4. Split the rows. Every other one goes to the check, and so does the one
   before the last:

   ```bash
   node -e 'const { writeFileSync } = require("fs"), rows = require("./recording.json"), n = rows.length, held = (_, i) => i === n - 2 || (i % 2 === 1 && i < n - 1); writeFileSync("fit.json", JSON.stringify(rows.filter((r, i) => !held(r, i)))); writeFileSync("checks.json", JSON.stringify(rows.filter(held)))'
   ```

   The fit needs eight rows, so the recording needs 15. For an animation
   too short for that, record it twice with times from the animation: the
   first recording is `fit.json` and the second `checks.json`.
5. Check with your limit. The error budget is 0.5 in the unit of `px`. For
   opacity or scale add `--max-error-px 0.005`:

   ```bash
   node cli.mjs --motion --max-gap-ms 34 --holdout checks.json fit.json > report.json
   node -p 'const { selected, holdout: { status, comparison: c, gaps } } = require("./report.json"); ({ selected, status, maxErrorPx: c?.maxErrorPx, worstMs: c?.worstMs, widestMs: gaps.widestMs, betweenMs: gaps.widestIntervalMs })'
   ```

`within-budget`, exit 0, means that every frame kept for the check matched
the model. A bump shorter than twice `widestMs` can still be missed.
`partial`, exit 3, means that no frame was over the budget, but that there
was none for longer than your limit at `betweenMs`, or none to check in
some interval. Raising the limit afterwards only hides the gap.

`over-budget`, exit 3, means that the model is wrong. Report it, and never
record again because of it: with enough recordings a wrong model passes
once. Closer rows need a higher frame rate. The result is common here. 300
generated animations that played no part in choosing the split gave 197
recordings at 60 Hz without a gap over 34 ms. 125 of them passed, 7 of
these with an error over the budget between the frames, by up to 1.4 px in
all. At 120 Hz 164 of 205 passed, all within the budget. Most springs
failed at both. One recording cannot show motion that differs between runs.

### How the check reads are planned

`--max-gap-ms N` without `--holdout` adds `checkPlan` to the report. It
changes no other part and not the exit code. `checkPlan.schedule` is a
complete `{ fit, holdout, maxGapMs }` plan in milliseconds. Fix it before
any extra read, request every time as printed and never match a nearby
frame afterwards. Record on each read the `resolutionMs` of its clock.

**Where the reads go.** Each gap gets one check on a whole clock tick,
between three eighths and five eighths of the gap and more than a tick and
a half from both training times. The tick rotates from gap to gap, because
a hidden cycle can be zero at the same tick of every gap. Further reads
form a grid of the stated width through the check, or equal parts where
the grid does not fit the clock. A gap under four ticks has no such tick
and gets no read: `gapsWithoutRead` counts those, and above 0
`holdout.status` is `partial` at best. Without a declared `resolutionMs`
the check is the 61.8% point of the gap.

| `checkPlan.status` | Meaning |
|---|---|
| `meets-request` | No two neighboring reads are farther apart than `N`, also after a round trip through seconds. |
| `wider-than-requested` | The clock cannot meet `N`. `schedule.maxGapMs` is the width that the reads reach. `gapsWiderThanRequested` counts the gaps. |
| `too-few-reads`, `too-many-reads` | No schedule: a file holds 2 to 4096 check times. |
| `resolution-undeclared` | A gap needs a further read, but its rows declare no `resolutionMs`. |
| `no-model-selected` | There is no model to test. |

**What the reads covered.** With `--holdout` and a declared gap, or with
`--explain`, `readCoverage` stands beside the verdict. A `within-budget` result says nothing about a movement shorter
than `readCoverage.widestUnobservedMs`, and one of exactly that length can
still fall between two reads.

| Reason for `unmeasured` | What to do |
|---|---|
| `max-gap-undeclared` | Plan with `--max-gap-ms` and pass the plan with `--schedule`. |
| `gap-over-declared-limit` | Two reads are farther apart than declared. Read at the declared spacing. |
| `native-round-trip-excess` | The requests are inside the limit and only the conversion through seconds widened a readback, such as 4025 ms returning 4025.0000000000005. It is not a late read. `holdout.status` is still `partial`. A printed plan avoids it. |

Chromium stores animation time as double-precision seconds, so a paused
request of `ms` reads back as exactly `(ms / 1000) * 1000`. Requests one
declared tick apart can then read back closer than that tick. The fit
stops with `Conflicting recorded clock evidence` and exit code 1, and the
message names a read behind it. No planned read is that close. Keep reads
you add yourself two ticks apart.

Firefox rounds `currentTime` to 20 µs by default. Version 162 on an
Apple Silicon Mac returned 317 of the whole milliseconds from 0 to 10000
as 0.02 ms less, such as 32.98 for 33, and a recording with one of them
is refused. Of 30 schedules printed for a 1 ms clock, 28 held at least
one such time, so read the check in Chromium or WebKit. WebKit 26 rounds
to 1 µs. It returned every whole millisecond exactly, and two of three
multiples of 1000/60 ms changed, such as 16.667 for 16.666666666666668.

On a clock that rounds, seek the training times before you read any
position, and every time of a printed schedule before you read the first
of them. Compare the clock only. If it does not return one exactly,
change the width, or the training times when a check time is affected,
and plan again. Never replace a single planned time. Rows without a
`readbackMs` are fitted on an unknown clock.

None of these fields changes the primary fit, its holdout status or the
exit code. `acceptanceEligible` stays false.

### After a failed check

`over-budget` means that the model is wrong between the
training times. Report the failed check with whatever you do next.

Do not add its reads to the training rows and fit again until the reads
match. The new fit runs through those reads and the next checks land
beside them, so matching reads show little, even when the result is
`within-budget`. In cases built to defeat the plan, 19 of 56 refits with
matching reads were still over the budget elsewhere.

Keep the failed plan's reads apart, and test the next result against them:

- To keep a model, record again at half the training step and plan at a
  quarter of the new step. When the rows had predicted each other, the
  miss is a local bump or jump that closer rows seldom turn into a model.
- To keep the motion without a model, let
  [`check-motion.mjs`](../README.md) record its path, a read every
  millisecond, and compare that with the kept reads.

Reject the result when one of the kept reads is over the budget, or when
the new check of a model is not `within-budget`. In the same cases, 5 of
50 models that passed were still wrong. If you cannot afford the reads,
report the failed check and stop.

### Check motion between frames

Use `probeMotion` with two seekable targets on one elapsed clock. The
callback must take a fresh measurement at each request, including backward
seeks. Throw if either target is missing or the seek fails. For example,
in a controlled fixture with both tracks paused at the same origin:

```js
import { probeMotion, keyframeTimes } from 'motion-fit/probe';

const effects = animations.map(({ effect }) => ({
  timing: effect.getTiming(),
  keyframes: effect.getKeyframes().map(({ computedOffset }) => ({ computedOffset })),
}));
const result = await probeMotion({
  expectedTimesMs: [0, 50, 100, 150, 200],
  keyframeTimesMs: keyframeTimes(effects),
  maxSamples: 9, maxErrorPx: 0.5,
  measure(ms) {
    for (const animation of animations) animation.currentTime = ms;
    return { ms, referencePx: reference.getBoundingClientRect().left,
      candidatePx: candidate.getBoundingClientRect().left };
  },
});
console.log(result.status, result.comparison.worstMs, result.bound);
```

All seed times are mandatory. The total budget includes the seeds and
must be at most 4096. Up to half the remaining requests (rounded up) can
use distinct in-window keyframe times. When space is limited, the probe
prioritizes the middle keyframe in each seed interval before revisiting
its edges. Include relevant ancestor effects.
`keyframeTimes` projects offsets for single, normal or reverse iterations
with zero iteration start, numeric millisecond timing and linear effect
easing. It skips unsupported clocks. Per-keyframe easing is allowed.
For a positive duration, distinct offsets within one effect must
produce distinct nonnegative times when in range. A collision throws.
Repeated offsets and coincident effects can still share a request.
The helper reads timing only. Review `seedTimesMs`, `keyframeProbesMs`,
`requestsMs` in call order and `samples` in clock order. If no miss was
observed, inspect `unmeasuredKeyframesMs` for uncovered in-window events.
Measure those times separately if the budget permits. Count the extra
requests and retain the first result. To require all keyframes up front,
include their distinct, sorted times in the original seed clock.

Optionally return `referenceReadbackMs` and `candidateReadbackMs`
with a common conservative `resolutionMs` or null. The two reports are
`acquisition.reference` and `acquisition.candidate`. `acquisition.skewMs`
lists requests with unequal native readings. With timing evidence
supplied, a conditional rate bound requires both clocks to be separated
and aligned. Each certified interval must also satisfy the rate bound
on the native clock. An inward endpoint shift needs a one-sided bound
over the remaining tail. If verification fails, the bound is null and
a conditional early stop is labeled `unverified-clock`. Position
comparisons remain available.

Further probes bisect gaps using width, movement and observed errors.
Without an independent rate limit, `bound` is null. A pulse can still hide
between samples. `no-miss-observed` applies only to measured positions.
Use the original schedule for assertions and holdout checks. Keep adaptive
samples separate from the data used to fit or choose a curve.

Supply `maxErrorRatePxPerMs` only when the absolute position error has an
independently justified maximum rate of change. For endpoint errors A, B,
gap G and rate L, the conditional upper bound is (A + B + L × G) / 2.
The largest bound gets priority. `bound.unresolvedIntervals` counts bounds
above the limit. Zero can end probing early. An observed contradiction
sets `bound.status` to `contradicted` and resumes heuristic probing.
`resolution-limit` means no eligible gap has a distinct representable
midpoint. Every output is diagnostic.

### Check the limits of an estimate

Use `node cli.mjs --motion --explain track.json` for the original fit plus
`explanation`. A result of `unverified` identifies missing evidence. To check
observed support, supply `--holdout between.json --schedule times.json`
with independent observations and actual clock readbacks. Keep the original
exit code and all conflicting evidence. Even `supported-observations` cannot
rule out movement between samples. A saved report cannot establish its own
provenance. The programmatic equivalent is `explainFit(fitMotion(rows, options))`.
