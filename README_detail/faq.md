# FAQ

### How is this different from v0 / Lovable / Bolt.new?
v0, Lovable, and Bolt.new generate UI from text prompts. `ui-clone-skills` clones from a *live URL*: it downloads the actual stylesheet, runs `getComputedStyle` against the rendered DOM, and greps the JS bundle for GSAP / Framer Motion / Lenis / anime.js parameters — so transitions, scroll behavior, and responsive breakpoints match the original instead of being re-imagined.

### How is this different from `screenshot-to-code` or Anima / Builder.io / Plasmic?
Screenshot-to-code reads pixels with a vision model; Anima / Builder.io / Plasmic import Figma files. `ui-clone-skills` takes a live URL and extracts real CSS, real animation params, and real DOM structure — none of which a screenshot or a Figma file actually contains. The output is verified against the original via AE/SSIM pixel diff in a loop, not generated once and trusted. The vision-model limitation is documented by [Design2Code (NAACL 2025)](https://aclanthology.org/2025.naacl-long.199/): even GPT-4V output was rated acceptable to replace the original in only ~49% of cases on a human-evaluated benchmark.

### Does it work with Webflow / Framer / GSAP-built sites?
Yes — `ui-clone-skills` supports Webflow, Framer, and GSAP-built sites end-to-end. Webflow IX2 timelines, GSAP / ScrollTrigger / SplitText / DrawSVG, Framer Motion springs + scroll handlers, anime.js timelines, and Lenis / Locomotive smooth-scroll parameters are extracted from the live JS bundle into `transition-spec.json` and reproduced in the React + Tailwind output. Webflow premium plugins fall back to OSS equivalents (SplitText → `splitting`, ScrollSmoother → `lenis`, DrawSVG → `stroke-dashoffset`).

### Does it support Next.js and Tailwind v4?
Yes — `ui-clone-skills` supports both Next.js and Tailwind v4. Output is framework-agnostic JSX/TSX usable from any React host; [Tailwind v4](https://tailwindcss.com/blog/tailwindcss-v4)'s individual `translate:` / `rotate:` / `scale:` properties are detected and reconciled against legacy `transform:` shorthand to prevent the doubled-translate bug class (per the [MDN `translate` spec](https://developer.mozilla.org/en-US/docs/Web/CSS/translate), individual transform properties compose *before* the `transform` shorthand, so the same translation can be applied twice if both are emitted).

### Does it need OpenAI API or anything besides Claude / Codex?
No — `ui-clone-skills` doesn't need an OpenAI API or any third-party LLM beyond Claude or Codex. System dependencies are local CLI tools (`agent-browser`, `imagemagick`, `dssim`, `ffmpeg`, `uv` + Python 3.11) — see [Requirements](../README.md#requirements). The same skills run unchanged on Claude Code or Codex from a single `install.sh` one-liner.

### How does the "no vision tokens" claim work — when *do* you use vision tokens?
Routine verification uses CLI tools — [ImageMagick AE (Absolute Error)](https://usage.imagemagick.org/compare/) for pixel diff and `dssim` for [SSIM-based](https://ece.uwaterloo.ca/~z70wang/research/ssim/) structural similarity (the original Wang/Bovik 2004 metric, [IEEE TIP](https://ieeexplore.ieee.org/document/1284395/)) — and never sends screenshots to an LLM. Vision is optional and reserved for scoped diagnosis of a diff image when metrics and computed styles cannot explain the mismatch; final acceptance remains deterministic.

### Is the output production-ready?
The output is a React + Tailwind implementation, not a production-readiness guarantee. Review the code and its recorded validation gaps before deployment. Cloned designs are subject to copyright, trademark, and font licensing — see [Responsible use](./responsible-use.md). Intended cases are learning, prototyping, internal tools, and rebuilding your own previous site; commercial deployment of cloned third-party designs is not.

### Can static QA pass while the initial transition fails?
Yes. Settled layout, working controls, and temporal pixels are separate claims.
Report masks and calibration explicitly: a distribution match establishes only
structural similarity; if strict frame comparison fails, temporal parity remains
unmeasurable, not a calibrated pass.
First-paint video includes script and font readiness as well as animation.
Observe dependency readiness, reveal onset, and exit separately before changing
timing; matching duration alone cannot overturn a failed pixel comparison.
Retain the failure rather than fitting an artificial delay or loosening a gate.

### Does more verification necessarily mean more model tokens?
No. Local frame extraction and pixel comparisons consume compute and elapsed
time; model context grows when their outputs are read or repeated. Preserve
full evidence on disk, return compact verdicts, and inspect only the failing
target's DOM, styles, or bundle slice. Compare equivalent validated scope,
report cached and uncached input separately, and do not mix benchmark runs
with later repair or skill-maintenance costs.

### What happens when extraction fails or the site uses paid fonts / DRM canvas?
Recon records the failing capture step and its error in `recon.json`; final QA
keeps unsupported or unmeasurable surfaces visible instead of reporting them as
matched. Report the blocker and preserve the evidence rather than retrying an
unbounded loop.
