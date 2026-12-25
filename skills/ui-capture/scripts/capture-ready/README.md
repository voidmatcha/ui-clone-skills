# Diagnose a failed browser capture

This skill includes a reviewed copy of `@matchakit/capture-ready` and its own CLI. No separate Matchakit installation is required.

Inspect a single CSS target on an existing page. This private ESM package has
no runtime dependencies. It performs one read with no retries, navigation,
clock changes or readiness waits. Package it locally with
`npm pack --offline --ignore-scripts` and install the tarball in a test project.

Visible CSS image URLs on the target, its descendants or generated content
can produce `css-image-unverified`. A URL alone cannot establish that an image
decoded or painted. The helper leaves the result inconclusive without requesting
the image again. Pure gradients need no asset check. A failed HTML image remains
a blocker even when an uncertain CSS image is present.

```js
import { inspectCapture } from 'capture-ready';

try {
  await expect(page.locator('#card')).toHaveScreenshot('card.png');
} catch (original) {
  try {
    const observation = await inspectCapture(page, { selector: '#card' });
    await testInfo.attach('after-failure', {
      body: JSON.stringify(observation),
      contentType: 'application/json',
    });
  } finally {
    throw original;
  }
}
```

Start with the original trace, video or screenshot. This optional diagnostic
records a later observation on a still-open page. It cannot establish the
cause of the earlier failure. Preserve the original test outcome, baseline
and retry policy. No global setup is needed.

### Optional Playwright failure attachment

For a suite that already uses the page fixture, copy
[`examples/after-failure.mjs`](examples/after-failure.mjs) beside the spec.
Use the selector of the visual target that failed.

```js
import { test } from '@playwright/test';
import { attachAfterFailure } from './after-failure.mjs';

test.afterEach(async ({ page }, testInfo) => {
  await attachAfterFailure(page, testInfo, '#card');
});
```

The helper loads the package only on unexpected failures and timeouts.
It attaches one JSON observation with a 250 ms page read limit. A missing
package produces an inconclusive attachment. A closed reporter can leave
no attachment. Keep the original assertion and trace. A `clear` result
cannot rule out a missing request or a state change before this read.

| Status | Meaning |
| --- | --- |
| `blocked` | The sample found a possible blocker such as an active animation, busy ancestor, hidden target, loading fonts or incomplete image. |
| `inconclusive` | The target was missing or ambiguous, the read failed, coverage was limited, or some content could not be inspected. |
| `clear` | The sample found no covered blocker. Future layout, hydration, JS motion and rendering stability remain unknown. |

The probe counts running and pending animations on the target, its subtree
and ancestors. Hidden descendant assets and spinners are filtered when
visibility checks are available. A pending fade-in can still matter. Font
state is document-wide. `clipped-target` means that the target has a box
but its intersection with rectangular ancestor scrollports is empty.
A target outside the viewport can also be clipped by its own scroll container.
Both reasons are retained when both apply. An animation or pending image inside a clipped descendant is checked against
its own ancestors. Partial clipping alone is allowed. Rotated clips, masks and sibling overlays
need a screenshot. The scan reports limits at 512 elements, 128 ancestor
levels and 256 animations. Shadow roots, embedded documents and video or
canvas content require separate evidence. When a blocker and a coverage
limit coexist, both reasons appear under `blocked`.

A clipped slide can still enter the viewport. The probe keeps running
effects that can move it and filters clipped paint-only effects. For video,
`video-error`, `video-seeking` and `video-frame-pending` identify observable
blockers. The probe never seeks, pauses or waits for a frame. A decoded
frame alone cannot prove that two players show the same instant.

Visible SVG SMIL subjects add `svg-animation` because their animation timing
is unavailable through `getAnimations()`. The same uncertainty is retained
for paused and completed SMIL. Static SVG and hidden motion subjects do not
add this reason. Animation sources inside the target and local references
inside a containing SVG are inspected. That additional SVG scan stops at
512 elements with `svg-animation-limit`. External animation references and
script-driven SVG motion require separate evidence.

## Diagnose a missed capture window

Record the requested time and both ends of the screenshot on the same
monotonic clock, in milliseconds. Set both tolerances before capturing.

```js
import { inspectCaptureTiming } from 'capture-ready';

const timing = inspectCaptureTiming({
  requestedMs: 450, beforeMs: 460, afterMs: 610, earlyMs: 5, lateMs: 100,
});
// outside-window, late-finish, durationMs 150
```

An early or late start points to scheduling. A late finish with an on-time
start means the screenshot crossed the deadline. Invalid clock readings
are inconclusive. Keep the original frames and test result in every case.

With Node 20+, run `node cli.mjs window.json` from this directory or pipe
the same five fields as one JSON object to `node cli.mjs -`. The CLI returns
0 for a window within bounds, 2 for outside or inconclusive results and
1 for invalid input. A timely capture alone cannot establish visual fidelity.

## Interpret page observations

The output contains reason codes, counts and page-clock time. Do not compare
timestamps across visits. The host timeout defaults to 1000 ms and bounds
the wait for a result without cancelling browser work. Invalid API arguments
throw. A closed page returns an inconclusive diagnostic. A partial or
contradictory response from a page adapter yields `invalid-observation`.

The UI Clone input audit records this as `afterFailure` on unmeasurable
visits with an available page. It skips blocked navigation. Successful
recordings do not run this probe. Run `node --test tests/capture-ready.test.mjs`
from the checkout for host checks and `node --test tests/capture-ready.browser.mjs`
for local Chromium fixtures.
