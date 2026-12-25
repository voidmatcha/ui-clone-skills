# Fit CSS easing to measured motion

Turn the measured positions of one moving element into a CSS curve, and test
that curve on reads it has not seen. The folder is a reviewed copy of
`@matchakit/motion-fit` with a command of its own. It needs Node.js 20+ and
has no runtime dependencies.

## Measure an element of a page

Start here. One command opens the page in Chromium, holds its clock, reads
the element, finds a curve and checks it:

```bash
node ../check-motion.mjs --url https://example.com --click '#open' \
  --selector '.card' --property x --watch-ms 1200 --out evidence/card
```

It needs `playwright-core` and a Chromium browser. Set
`UI_CLONE_CHROMIUM_PATH` to use a certain one.

- `--property` is `x`, `y`, `width`, `height` or `opacity`. Run it once for each.
- `--watch-ms` is longer than the movement, delay included.
- Leave `--click` out for a movement that begins on load. With it, nothing
  before the click is read, in the copy either.
- The first element that `--selector` matches is read. `note` says when there
  are more.
- `--copy URL` compares your copy with the original over the whole time
  watched, before and after the movement too. It uses the same selectors.
- `--max-gap-ms` (20) is the longest stretch without a read. A bump shorter
  than twice this can be missed. Each halving costs about twice the reads.

| `verdict` | Exit | Meaning |
| --- | --- | --- |
| `match` | 0 | The curve, or the copy, stayed within the budget at every time read |
| `mismatch` | 3 | It did not. `reason` gives the largest difference and its time |
| `not-measured` | 2 | There is no answer. `reason` says why and what to change |

Wrong input ends with exit 1. The budget is 0.5 px, or 0.005 for opacity.

`curve.css` is the easing for a transition from `from` to `to` over
`durationMs` after a delay of `startMs`. For `x` and `y` those are places in
the viewport: move your element by `to - from`.

When `curve.model` is `path`, no single curve was found, as with most
springs. `curve.css` is then a CSS `linear()` of the measured path, and
`path.json` holds its points, with `ms` counted from time 0. Look at that
path: a movement you did not expect is part of it. An element that returns
to its start has no easing, so play `path.json` as keyframes.

`startsOnFrame: true` means that the page starts the movement on its next
frame. The reads then use frames of 1 ms, which takes a minute or more, and
in a browser the start varies by up to one frame.

A `match` covers this element, property, viewport and the times read. It
accepts no clone, and equal motion does not reveal the original code. The
command reads what the page draws at a time, not when a browser draws it,
so lost frames do not show.

`not-measured` often means that the page has no single path. The visual-debug
guide `references/choose-measurement.md` names the measurement for motion
that varies between visits, depends on frames or follows a scroll or pointer.
A place cannot be read while the element is absent. Its `opacity` can.

## Try a recording

For measurements you already have, as an array of `{ms, px}` in the order
of their times:

```bash
node cli.mjs --motion track.json
```

Keep gaps and use one element per file. Exit 0 is a suggestion, 2 means that
no supported curve fits, 3 that a requested check failed or is partial, and
1 that the input is wrong.

### Check frames that the fitter never saw

A suggestion from saved rows alone is untested. Record positions at other
times and pass them with `--holdout between.json`. They are compared with
the curve and never used to fit it. The [full steps](guide/reference.md#check-frames-that-the-fitter-never-saw)
show how to read the result.

## Go deeper

| Task | Guide |
| --- | --- |
| Do the check by hand, record a running page, act on a failed check | [Checking](guide/checking.md) |
| Wheel, scroll, pointer and retriggered motion | [Input](guide/input.md) |
| Known keyframe times, seekable pages, exact jumps | [Clocks](guide/clocks.md) |
| Functions, models, result fields, tests and limits | [Reference](guide/reference.md) |
