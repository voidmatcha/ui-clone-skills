# Run local motion controls

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Reproduce the local checks

```bash
uv run python scripts/verify/motion-benchmark.py --out tmp/motion-controls
PATH="$PWD/node_modules/.bin:$PATH" uv run python scripts/verify/interaction-benchmark.py --out tmp/native-controls
```

The first command serves the local [fixtures](../tests/fixtures/motion_benchmark/)
temporarily, runs three healthy controls and four seeded defects, then writes
`benchmark.json`, `benchmark.html`, per-case logs and a portable `motion-demo.html`.
The second uses ffmpeg and real browser input to check hover exit, a scroll
threshold and video progression. Results are in `interaction-benchmark.json`.
Errors and inconclusive cases stay visible in the denominators.
See [pilot results and limits](motion-pilot.md) and the
[full comparison procedure](comparative-benchmark-run-procedure.md).

To test hidden cards, lost selectors and return paths without a live site, use
a fresh output directory and the same browser setup as the scroll probe.

```bash
uv run python scripts/verify/scroll-state-benchmark.py --out tmp/scroll-state-controls
```

Open `benchmark.json` and the two local `report.html` files. The benchmark
checks 42 selector samples and 42 paths, including changed middle stops,
a wrong return, an unstable original and an ambiguous replacement. A
successful diagnostic must still leave the deliberately incomplete strict
observations incomplete. Exit 1 means a failed control. Exit 2 retains
inconclusive evidence, including missing cells or changed inputs.

## Repeat local browser controls over two hours

With the development dependencies installed, point `UI_CLONE_CHROMIUM_PATH`
at the Chromium executable. The following command runs the same local
controls, including observer deliveries and scroll returns, serially in
13 rounds with starts scheduled ten minutes apart.
Allow time for the last round to finish.

```bash
uv run python scripts/verify/motion-soak.py --out tmp/motion-soak \
  --rounds 13 --interval-seconds 600
```

Use a new directory per run. Inspect `summary.json` and each round's
`round.json`, `checks.xml` and logs. A missing test, a skip, an error or a
change to monitored inputs during a round excludes the round from
repeatability claims. Results from different input hashes stay separate.
A test with both pass and fail outcomes in one group is flaky. The command
exits 1 for observed test failures and 2 for incomplete evidence without
confirmed failures. These fixture checks do not grade a live clone.

## Optional headless shell

If system Chrome spends a long time closing, install Playwright's matching
headless shell outside the checkout for diagnostic runs. These commands use a
private temporary directory on macOS or Linux. The export lasts for this shell.

```bash
export PLAYWRIGHT_BROWSERS_PATH="$(mktemp -d "${TMPDIR:-/tmp}/ui-clone-1.66.0.XXXXXXXX")"
./node_modules/.bin/playwright-core install --only-shell chromium
export UI_CLONE_CHROMIUM_PATH="$(find "$PLAYWRIGHT_BROWSERS_PATH" -type f -name chrome-headless-shell -print -quit)"
test -x "$UI_CLONE_CHROMIUM_PATH" && uv run python scripts/verify/motion-benchmark.py --out tmp/shell-controls
```

The motion recorder uses the selected executable for both reference recordings
and the candidate. The override leaves the agent-browser capture workflow alone.
On the pilot Mac a copy under `node_modules/.cache` received zero animation
frames on a visible blank page. The temporary installation delivered frames.
Use `unset UI_CLONE_CHROMIUM_PATH PLAYWRIGHT_BROWSERS_PATH` to return to system
Chrome. Keep the full browser for GPU and native interaction claims.

To replay the second pilot's five controls and the delayed-start and frame-stall
regressions, run this from the checkout with the selected browser.

```bash
UI_CLONE_INTEGRATION=1 uv run python -m pytest tests/integration/test_motion_controls.py
```
