# Final QA — Step 5

The single verification pass of the default mode in [SKILL.md](SKILL.md). Do
not declare done by looking at a screenshot.

## 1. Visual QA

```bash
python -m ui_clone.fast qa <url> <impl-url> <component> <session> --impl-root impl
```

Serve the implementation from a production build or a dev server, whichever the
project uses; do not wait for network idle against a Vite dev server. The
command runs health checks (reachable, fresh build, imports, blank viewport,
console and hydration errors, mobile overflow), waits out intros, then per
width (1440/768/390; 1024/1280/1600 for heights and the DOM layer only):

1. **Heights first** — document and section heights. A height mismatch shifts
   every later slice, so fix it before reading pixel numbers.
2. **Theme variants** — when recon saw the reference render different themes
   on different loads, the reference is reloaded until it shows the clone's
   theme. If it never does, palette parity is recorded as inconclusive rather
   than failed.
3. **Slices, two layers** — viewport slices at identical scroll offsets. The
   DOM layer is captured with every canvas hidden and diffed strictly (fuzzed
   AE plus SSIM). Every slice records the reference twice first; the bounded
   ref-vs-ref noise floor can relax a noisy capture, while a wildly unstable
   reference becomes unmeasurable instead of falsely failing the clone. Where a canvas is on screen, the rendered slice is also
   checked loosely (SSIM and palette), because canvas-drawn content such as a
   WebGL hero would otherwise go unchecked and animation keeps two captures
   from matching exactly.
4. **GPU surfaces** — the clone must run a live WebGL/WebGPU context over
   each reference WebGL/WebGPU region (checked with the recon probes
   preloaded; a static image, CSS gradient, 2D canvas, or dead captured canvas
   fails), then about six frames over two seconds of the same region on both
   sides: renders, animates, and matches the reference palette.

Each main width also checks typography and images; 1440 adds keyframes,
scroll reveals, and hover transitions that must fire. It writes `fast-qa.json`
and `fast-qa.md` (worst slices with ref/impl/diff
paths) and exits 0 only when every row passes.

Widths run through two isolated browser-worker pairs by default (`--jobs 2`;
use `--jobs 1` on a constrained machine). At 1440px the report also attributes
existing slice evidence to each recon section as a quick first repair target.
During repair, `--widths <w>` runs only that width unless `--band-widths` is
explicitly supplied and writes `fast-qa-iteration.json`/`.md`; it never
replaces canonical final evidence. The final command without `--widths` still
runs all six widths and writes `fast-qa.json`/`.md`.

## 2. Motion QA

Pixel slices at rest do not prove motion. Run the checks that apply to what
`motion.json` and the sweep found, from `skills/visual-debug/scripts/`:

| Found in recon | Check |
| --- | --- |
| CSS transitions | `transition-compare.sh <url> <impl-url> <session>` |
| Hover states | `hover-state-compare.sh <url> <impl-url> <session> <ref-dir>` |
| Click states (tabs, accordions, menus) | `click-state-compare.sh <url> <impl-url> <session> <ref-dir>` |
| Scroll-driven motion, pins, reveals | `video-motion-compare.sh <url> <impl-url> <session> <ref-dir>` |
| Custom or variable fonts | `font-parity-check.sh <session> <url> <impl-url> <ref-dir>` |

These scripts work from recon artifacts alone: hover and click targets are
discovered live, and scroll/splash/reveal signals come from `motion.json`. A 60 fps video compare takes several minutes; do not
wrap it in a short timeout.

## 3. Repair loop

After the applicable checks have written their artifacts, build the focused
repair queue:

```bash
python -m ui_clone.fast repair-plan <url> <impl-url> <component> <session> --impl-root impl
```

It writes schema-v2 `repair-plan.json` with the failing width, click target id, or scroll
sample; the relevant diff; an automatic diagnosis command where available;
and the smallest rerun command. `queueEmpty` means only that no routed failure
remains; `needsFullVerification` stays true. Follow `nextCommand`, fix that source defect,
then rebuild the plan. A click rerun uses `CLICK_TARGET_IDS` so one failed tab
does not record every click target again. This is repair routing, not an
acceptance shortcut: run the full Fast QA and every applicable motion check
once after the queue is empty.

For every failing row, decide before editing:

- **Spec wrong** — the value was extracted wrong or missed: re-measure the
  original, fix the spec, then the component.
- **Build wrong** — the spec is right and the builder ignored it: fix the
  component.
- **Checker or measurement wrong** — e.g. a capture taken under an overlay:
  report it with a reproducer instead of changing the clone to satisfy it.

Fix at the source, never with a compensating offset. Rerun only the failing
width or check while iterating, then the full QA once at the end. When a
failure stays unexplained after two attempts, follow
[visual-debug](../visual-debug/SKILL.md).
