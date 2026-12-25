# Test the three skills with Tessl

Use these tasks to check whether the agent captures the requested states,
finds a visual defect or reproduces the observed interaction. Each task
ships with local inputs and a 100-point rubric. The rubric rewards fresh
evidence separately from source analysis. A perfect endpoint can hide a
late start, a missing sample or a different return path.

| Suite | Tasks in [evals/](../evals/) | Evidence to inspect |
| --- | --- | --- |
| `visual-debug` | `diagnose-coverage`, `diagnose-layout`, `diagnose-motion` | A misleading score, a mobile layout shift and a late reveal |
| `ui-capture` | `capture-states`, `capture-scroll`, `capture-dialog` | Hover and return, inner scroll offsets, keyboard focus and dismissal |
| `ui-reverse-engineering` | `decode-transition`, `decode-scroll`, `rebuild-section` | Per-property timing, scroll-linked progress and a responsive React section |

## Validate locally

Use a Git checkout with the development dependencies and the Tessl CLI.
These commands were tested with Tessl 0.130.0. Use a new output path for
each export. The browser check uses the checkout's Playwright and Chromium
setup. The two saved-evidence diagnostics also work offline.

```bash
python -m pytest -q tests/test_tessl_package.py tests/test_skill_evals.py tests/test_skill_bootstrap.py
node tests/integration/tessl-fixtures.mjs
tessl eval lint evals
mkdir -p tmp
python scripts/verify/tessl-check.py --out tmp/tessl-all
python scripts/verify/tessl-check.py --suite visual-debug --out tmp/tessl-debug
```

The last command stages only the three diagnosis tasks in
`tmp/tessl-debug/plugin/evals/`. The staged plugin retains all three
skills so cross-references resolve. The exporter rebases links to shared
docs in this copy, lints it, packs it and checks the manifest and skill
files against the archive. See `result.json` for the SHA-256, scenario
names and count of checked relative file links. Link checks cover file
paths, excluding fragments. Rubrics stay outside the agent context.

The local check exits with an error if selecting a single skill would
break a relative link. The saved `result.json` still includes
`unavailableWithSkillOnly`. It counts
links from each entrypoint and from all its Markdown files, and lists
the distinct targets outside that skill. In a single-skill run, inspect
the downloaded solution files to confirm which guides reached the agent.

This is a skills-only pack. Provide a reviewed full checkout through
`UI_CLONE_ROOT` for commands that need the Python package or shared
scripts. Keep dependencies identical across comparison arms. Without
them report the missing checks. See [installation](../README_detail/install.md).
The prompt fixtures in `skills/*/evals/` separately check routing and
expected outputs. Local validation performs no hosted evaluation or publication.

## Interpret a hosted evaluation

Check the selected workspace and project visibility. Use
`tessl org usage` to inspect available credits. The manifest defaults to private. Verify project
access independently. A cost estimate can be incomplete and does not set
a spending cap. The CLI can submit a run without an interactive prompt.

After authorizing the upload and credit use, point a hosted run at the
staged plugin **directory**. For three diagnosis tasks with shared guides,
use the directory created with `--suite visual-debug` and keep the full
plugin context. For an isolated diagnosis pilot, add `--skill visual-debug`.
This removes sibling skills and their guides while leaving the task list
unchanged. Label the two experiments separately. Compare the default
baseline with the skill arm using the same inputs, model and repeat
count. Check activation separately with
`--skip-forced-context-activation`. Save the run ID, version, per-task
scores, execution gaps and costs, including negative deltas.

For a fresh comparison, use `--force` for each run to avoid cached solutions.
Keep task, fixture and rubric bytes fixed. Confirm both arms have new
solution IDs and report the score for each arm alongside their difference.
Compare agent runtime and input plus output tokens separately. Do not add
cache counters twice. One attempt per arm is exploratory, especially if
the same tasks guided the edits. Report `tessl review` scores separately
from task outcomes and from the public registry score.

A scenario file, a lint pass and an executed scenario are distinct.
The [registry changelog](https://docs.tessl.io/changelog-web.md#update-2026-05-13-features)
describes a coverage adjustment to the review score. Confirm the exact
public skill and version actually show the completed scenarios before
reporting a registry change. A private pilot alone cannot establish that.

See [Tessl evaluation instructions](https://docs.tessl.io/improving-your-skills/evaluate-skill-quality-using-scenarios)
and [pricing](https://tessl.io/pricing/).
