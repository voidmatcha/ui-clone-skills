# Comparative benchmark — run procedure

Non-mandatory operator guide for running an independently specified
ui-clone-skills-vs-peers comparison. This document does not itself run
anything — see AGENTS.md "Run-based skill
maintenance": do not start clone runs, browser capture campaigns, or
model-driven sessions from this doc without the maintainer explicitly asking
for that work.

## 0. Before you start

- Record the candidate URLs, justification, viewport, timeout, tools, and
  model id/version in the benchmark's own run manifest before capture.
  Confirm each URL is still live and matches its justification.
- Use the same pinned model for every tool and every run. A model change
  mid-benchmark invalidates
  cross-tool comparison for every metric except `source_purity` (which is
  model-independent for the fast-path variant).
- Each run must start from a fresh session: no reused browser profile
  (fresh agent-browser `--session <name>`, never a name reused from a prior
  run), no reused LLM conversation/context, no warm cache directories copied
  from a previous attempt.
- Run browser-heavy replicates serially on one host. Before each run and after
  its last browser process exits, enforce an exclusive browser boundary:

  ```bash
  bash scripts/verify/benchmark-browser-guard.sh before <run-prefix> --exclusive
  # run exactly one replicate; every session name starts with <run-prefix>
  bash scripts/verify/benchmark-browser-guard.sh after <run-prefix> --exclusive
  ```

  `--exclusive` means no other `agent-browser` work may be running: the guard
  can close all sessions and reap detached Chrome helpers that no longer have a
  usable session registration. A guard failure invalidates the environment;
  stop before consuming another replicate. Do not retry the operation inside
  the run or switch browser platforms, because either changes the measured
  intervention and execution conditions. The routine before/after guard is
  benchmark setup, not a human intervention; manual recovery after a guard
  failure is an intervention and must be recorded.

## 1. Freeze the reference capture (once per site)

1. Capture the live site once, at the fixed settings (1440x900, DPR 1) —
   full-page screenshot plus a 60fps scroll+hover recording split into a
   frame sequence — using `ui-capture` (this repo's own capture skill is
   fine to use for the *reference* capture; it does not touch any tool under
   test).
2. Freeze it: checksum the capture directory (e.g. `find <dir> -type f
   -exec sha256sum {} \; | sort > checksums.txt`) and treat it as read-only
   from that point on. Every tool run and every declared variant compares
   against this same frozen capture — never re-capture the reference
   mid-benchmark, even if the live site changes.
3. Lay the frozen reference out so the scorer can find it:
   `<ref-dir>/full.png` (full-page screenshot), `<ref-dir>/frames/` (60fps
   sequence, sorted filenames), and the reference's CSS/HTML files under
   `<ref-dir>/` for source-purity comparison.

## 2. Run each tool (3 runs per tool, site, and declared variant)

Run each tool in its own clean working directory / worktree, per the tool's
own documented invocation recorded in the run manifest. Use one unique
three-or-more-character run prefix for all of that replicate's browser
sessions, as required by the boundary above. Record,
for every run:

- `wall_clock_seconds` — start to finish (or to timeout/abort) of that run.
- `tokens_total` — total tokens consumed across the run's session(s), if the
  tool/host reports it; otherwise best-effort from the host's own usage
  report.
- `human_interventions` — count every time the operator had to answer a
  prompt, retry a failed step by hand, fix an environment issue, or
  otherwise act instead of the tool proceeding unattended. Zero is a valid
  and desirable value; do not round non-zero counts down.
- `completion` — one of `DONE`, `INCOMPLETE_MAX_ITER`, `INCOMPLETE_BUDGET`,
  `INCOMPLETE_TIMEOUT`, `ABORTED`; use `INCOMPLETE_TIMEOUT` for anything that hit the 4h
  wall-clock cap without reaching the tool's own "done" signal).

When a tool supports both captured-markup and rebuild-from-spec modes, run the
same three site/session combinations once per mode (`variant:
fidelity_fast_path_on` and `variant: fidelity_fast_path_off`). Report variants
as separate rows instead of averaging them into one tool result.

Write one `run-log.json` per run, next to that run's implementation output,
with exactly the keys in `ui_clone.comparative_bench.aggregator.RUN_LOG_SCHEMA`:

```json
{
  "site": "framer-motion-site",
  "tool": "copycat-skill",
  "variant": "default",
  "run_id": "run-1",
  "wall_clock_seconds": 1830,
  "tokens_total": 412000,
  "human_interventions": 1,
  "completion": "DONE"
}
```

## 3. Score each run

For each run, capture the impl's own full-page screenshot + frame sequence
at the same fixed settings, lay it out the same way as the frozen reference
(`<impl-dir>/full.png`, `<impl-dir>/frames/`), and score it against the
frozen reference for that site:

```bash
uv run python -m ui_clone.comparative_bench.scorer \
  --ref-dir  benchmark/comparative/work/<site>/ref \
  --impl-dir benchmark/comparative/work/<site>/<tool>/<variant>/<run-id>/impl \
  --ref-frames-dir  benchmark/comparative/work/<site>/ref/frames \
  --impl-frames-dir benchmark/comparative/work/<site>/<tool>/<variant>/<run-id>/impl/frames \
  --out benchmark/comparative/work/<site>/<tool>/<variant>/<run-id>/scorer-result.json
```

`--ref-frames-dir`/`--impl-frames-dir` are optional; omit them for a run
where a 60fps recording wasn't captured — `motion_ssim` reports `null`
rather than failing the whole score.

### Reading `source_purity`

`source_purity` is no longer a single byte-identical check. A tool's
"fidelity fast path" (reusing the reference's SSR HTML/CSS but re-bundling or
minifying it) changes every file hash, so a byte-identical check alone scores
that reuse as 0.0 even though the content was reused verbatim. The scorer
result's `source_purity` object now has:

- `css_rule_overlap.overlap_fraction` — fraction of the impl's CSS rules
  (from `.css` files and `<style>` blocks, normalized for whitespace/comments/
  declaration order, properties lowercased) that also appear verbatim in the
  reference's CSS.
- `html_structure_overlap.jaccard_overlap` — Jaccard similarity of 8-token
  tag+class shingles between the impl's and reference's markup; survives
  attribute-order/whitespace noise and per-tag class renaming, drops for a
  structurally different DOM.
- `byte_identical.identical_fraction` — the original SHA-256 check, kept
  for continuity with older runs but no longer authoritative on its own.
- `source_purity` — `css_rule_overlap.overlap_fraction` (None when the impl
  has no parseable CSS). HTML structure overlap is not part of it: a faithful
  clone reproduces the reference's tag/class structure with its own CSS, so a
  high structural value is expected and is not evidence of reuse (the pilot's
  independently styled clone scored 0.92 structure, 0.0 CSS). This is the field the aggregator
  reports as `source_purity_fraction`; the aggregator also breaks out
  `css_rule_overlap_fraction`, `html_structure_overlap_fraction`, and
  `byte_identical_fraction` as separate columns.

**Known gap:** an impl that injects CSS via JS at runtime (e.g. an
unbuilt Vite dev server, which serves stylesheets through `<script>`-injected
`<style>` tags rather than static `.css` files or `<style>` blocks present in
the captured HTML) will show `css_rule_overlap.overlap_fraction: None` —
CSS-in-JS-bundle extraction is out of scope for this scorer. Capture the
impl's *rendered* HTML (after JS runs, so injected `<style>` tags are
present) rather than the raw server response, and `html_structure_overlap`
still applies against that captured DOM even when `css_rule_overlap` cannot
find any on-disk stylesheet to compare.

## 4. Aggregate and publish

```bash
uv run python -m ui_clone.comparative_bench.aggregator \
  --runs-dir benchmark/comparative/work \
  --out-csv  benchmark/comparative/results/results.csv \
  --out-md   benchmark/comparative/results/results.md
```

`--runs-dir` is walked recursively for any `run-log.json`; directory layout
under it is not prescribed — the (site, tool, variant, run_id) identity comes
from each `run-log.json`'s own fields.

`results.md` is the comparison table: mean pixel diff at 1440/768/390,
mean/worst SSIM, mean source purity (plus its `css_rule_overlap`/
`html_structure_overlap`/`byte_identical` sub-means — see "Reading
`source_purity`" above), mean wall clock, mean tokens, mean human
interventions, and completion rate — one row per (site, tool, variant).
`results.csv` is the raw per-run data those means are computed from; keep
both, since the CSV is what a follow-up statistical test (e.g. is a mean
difference real or noise across only 3 runs) would need.

`benchmark/` is gitignored in this repo (see `.gitignore` and the existing
`benchmark/history.csv` convention) — publish `results.md`/`results.csv`
wherever the maintainer wants the review shared; this repo's checked-in
files are the spec, scorer, aggregator, and this doc, not the run output.
