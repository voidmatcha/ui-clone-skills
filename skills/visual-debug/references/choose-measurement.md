# Choose how to measure a motion

Some motions have one exact path that a copy can match. Others change with
the visit, the frames or the input, and a copy can match only their rule.
Find out which one you have before you fit a curve.

## Find the element first

When you do not know which elements move, run
`node "$SCRIPTS_DIR/find-motion.mjs" --help`. It reads every element in view
after one load, click or scroll, lists those that move by themselves and, with
`--copy`, compares each with its pair in the copy. Take a `selector` from its
`result.json` to the steps below. Its answer is diagnostic.

## Sort the motion first

[`check-motion.mjs`](../scripts/motion-fit/README.md#measure-an-element-of-a-page)
sorts a motion and then measures it. Use the function below only for a
quantity or a start action that the command does not offer.

`classifyMotion` in [page-clock.mjs](../scripts/page-clock.mjs) reads six
fresh visits at the same times: one without the start action, three with
frames of 16 ms and two with frames of 7 ms. Declare the times first and
cover the whole movement. `openPage`, `start` and `read` are yours.

```js
import {classifyMotion, installPageClock, readHeld} from './page-clock.mjs'

const times = [0, 100, 200, 300, 400, 500, 600]
const result = await classifyMotion(async ({frameMs, start: act}) => {
  const page = await openPage(installPageClock) // addInitScript before goto
  try {
    return await readHeld(page, {times, frameMs, leadMs: 300, read, start: act ? start : undefined})
  } finally {
    await page.close()
  }
})
```

The result describes these six visits. It is no acceptance result, and a
difference that none of the visits showed stays unknown.

| `kind` | Measure | You may claim | You may not claim |
| --- | --- | --- | --- |
| `time-based` | [Read it with a held clock](../scripts/motion-fit/guide/checking.md#read-a-script-driven-animation-with-a-held-clock), fit and check | The largest difference at the times read | Equality between those times |
| `depends-on-frames` | The command compares frames of 2 and 1 ms itself and measures a mere late start. Otherwise look in the page's script for the rule that runs on each frame, such as a share of the distance left. Copy the rule and test it with `--copy` | The rule and its error at the frame lengths tested | One path for every display |
| `varies-between-visits` | Find the source: a random value, server data or a start time. Then [compare variable motion](variable-motion.md) | The range or rule over the visits recorded | A match with one chosen visit |
| `no-movement` | Check the selector, the property, the start action and the times | Nothing yet | That the element never moves |

`runsWithoutStart: true` means that the element also moves without your
action. Isolate that movement before you attribute any of it to the action.

## Motions that the held clock cannot sort

| Motion | Measure |
| --- | --- |
| Follows a wheel, scroll or pointer | Record the input and the response on one clock. See [input-driven motion](field-guide.md#input-driven-motion) and [controlled wheel trials](field-guide.md#controlled-wheel-trials) |
| Wheel or scroll under the held clock | Set the scroll position before each frame. Chained wheel events can land on different frames in each visit, so compare the original with itself first |
| Video, worker or native smooth scrolling | Record it at real speed and declare `--max-gap-ms`. Lost frames stay unmeasured |
| Canvas or WebGL | Compare pixels of matching frames. One element's position says nothing about the scene |

## Report the limit with the result

State the kind, the viewport, the input, the times read, the largest
difference and what was not measured. Finitely many reads cannot prove that
two motions are equal, and equal motion does not reveal the original code.
