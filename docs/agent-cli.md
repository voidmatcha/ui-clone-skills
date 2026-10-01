# Agent-readable CLI

The supported workflow has two primary commands: capture measured evidence,
then run one final QA after the implementation is assembled. Focused GPU and
repair-plan helpers do not introduce a resumable gate driver, goal card, or
strict mode.

## Run from a checkout

Use the in-checkout Python module while npm publishing is paused:

```bash
python -m ui_clone.fast --help
```

The wrapper uses the same two subcommands when they are exposed by a linked
checkout. Do not use an unlinked registry copy to validate checkout changes.

## Recon

```bash
python -m ui_clone.fast recon <url> <component> <session> \
  [--ref-root tmp/ref] [--widths 1440,768,390] [--timeout-ms 30000] \
  [--intent clone|capture|decode]
```

Recon resets its owned browser session, waits out intro overlays, and writes
`tmp/ref/<component>/recon.json` plus the surface map, motion evidence, design
tokens, viewport sweeps, and per-section specs that the index names. Read the
index and `motion-summary.json` before opening larger artifacts.

The component argument names the run directory. `--intent clone` is the
default and participates in the clone completion hook; capture-only and
decode-only work must declare their intent so terminal recon is not mistaken
for an unfinished clone. Canonical QA does not currently certify section-only
builds, so report those as scoped and `INCOMPLETE`.

Exit 0 means every required capture step recorded `ok: true`. A nonzero exit
means at least one `captureStatus` entry failed; inspect that entry's `error`
before retrying. Do not replace a failed canonical step with unrelated evidence.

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

A final sweep with no width options includes 1440, 768, 390, 1024, 1280, and
1600. A repair retry with `--widths 390` runs only 390 and writes
`fast-qa-iteration.json`/`.md` without replacing final evidence; pass
`--band-widths ...` explicitly if a targeted retry also needs desktop bands.

After compositing, a focused preflight catches dead or replaced GPU contexts
without paying for the full width sweep:

```bash
python -m ui_clone.fast gpu <impl-url> <component> <session> --ref-root tmp/ref
```

Start diagnosis from `fast-qa.md`. A run is complete only when every in-scope
width and every applicable motion check named by
`skills/ui-reverse-engineering/final-qa.md` passes. A build, HTTP 200 response,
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
as documented in `docs/comparative-benchmark-run-procedure.md`. The command is
destructive to every `agent-browser` session on the host and is not an ordinary
single-clone cleanup command.

## Status reporting

There is no separate status database. Use the artifacts themselves:

- `recon.json`: capture steps, output paths, routing inputs, and errors.
- `ROUTING.md`: DOM/GPU ownership and builder plan.
- `TEARDOWN.md`: readable decode output and evidence labels.
- `fast-qa.md`: compact final-QA verdict and next failing rows.
- `fast-qa.json`: machine-readable measurements for targeted diagnosis.
- `repair-plan.json`: focused diagnostics and rerun commands for recorded failures.

Report `DONE` only from fresh passing evidence. Otherwise report `INCOMPLETE`,
name the failing rows, and include the next recon, diagnostic, or QA command.
