# AGENTS.md — ui-clone-skills development guide

ui-clone-skills is motion forensics for the animated web — four jobs against a live URL (`decode` / `clone` / `verify` / `extract`) backed by one extraction engine that pulls real CSS + animation params from JS bundles and verifies with AE/SSIM diff.

Canonical project guide for Claude Code, Codex, and other agent hosts. Claude Code loads `CLAUDE.md`, which imports this file via `@AGENTS.md`; Codex and other `AGENTS.md`-aware tools read this file directly.

## Project structure

```
ui_clone/          Python package (fast recon/QA, hooks, metrics, teardown)
skills/            3 reusable skills; skill-owned primitives live under skills/<skill>/scripts/
scripts/           Repo automation: ci/, hooks/, extract/, verify/
hooks/             Claude/Codex host hook registration and shim plumbing
tests/             pytest suite for gates, hooks, metrics, and pipeline behavior
.claude-plugin/    Claude Code plugin manifest and marketplace metadata
.codex-plugin/     Codex plugin manifest
CLAUDE.md          Thin Claude Code entrypoint that imports this file
```

## Script location policy

- Host lifecycle hook registration stays in `hooks/` (`hooks.json`, `codex-hooks.json`, `shim.sh`). Do not move `shim.sh` into `scripts/`; hook manifests call it as host integration plumbing.
- Repo-level automation lives in `scripts/`: `scripts/ci/` for CI/review/security, `scripts/hooks/` for local git/tool hooks, `scripts/extract/` for shared extraction helpers, and `scripts/verify/` for shared verification wrappers.
- Skill-owned primitives live under `skills/<skill>/scripts/`. `skills/visual-debug/scripts/` owns AE/SSIM, section, transition, and visual-diff primitives.
- Orchestration skills should reference shared/skill-owned scripts by their canonical location instead of duplicating compatibility shims.

## Verification before commit

```
[] bash scripts/ci/ci-local.sh — 0 failures (mirrors GitHub Actions; runs pytest + mypy + ruff + oxlint + shell + review)
[] bash scripts/ci/pre-push-security.sh — 0 blockers (security + cross-ref + version sync + lockfile freshness)
```

`scripts/ci/ci-local.sh` is the single source of truth for what CI runs. `scripts/hooks/pre-push-guard.sh` calls it automatically before `git push` when configured as an agent hook — the hook entries are machine-local and documented in `README_detail/install.md` → "Maintainer push hooks" (bypass for emergencies: `UI_RE_SKIP_CI_LOCAL=1 git push`). If you change CI, update `ci-local.sh` to match — and vice versa. Run a single test module with `uv run python -m pytest tests/test_<module>.py`; validate default-flow behavior with the focused fast recon/QA tests before the full checks.

## Run-based skill maintenance

When asked to improve this skill from existing clone runs, treat those runs as
read-only evidence by default. Preserve their captures, logs, failures, and code;
fix shared producers/checkers/instructions here with focused regression fixtures.
Do not resume clone agents, rewrite site implementations, or start another full
capture/verification campaign unless the user requests that work. Separate
checker defects, invalid measurements, and implementation defects in the report;
a checker regression passing does not establish that the original clone is done.

## Rules

### Lint
- Python: ruff and mypy. JavaScript: `npx --yes oxlint@1.99.0` with `.oxlintrc.json`, which keeps only the rules for code that is certainly wrong. Silence one line with `// oxlint-disable-next-line <rule> -- <reason>`, never a whole file.
- The Matchakit copies are linted in Matchakit, not here.

### Language
- All skill docs (`skills/**/*.md`), README, CHANGELOG, eval fixtures (`skills/*/evals/*.json`): **English only**. Enforced by `scripts/ci/review.sh` language check.
- Code comments: English only
- Commit messages: English only

### Source fidelity
- This repo does not enforce identity/name redaction. Preserve observed site names, service names, brand text, asset URLs, image/video/Lottie references, alt/title/aria labels, and other user-visible identity strings when they are part of the reference, clone output, benchmark, test fixture, or explanatory evidence.
- Generic examples may use placeholders when they are clearer, but placeholders are a style choice, not a compliance rule. Do not rewrite source copy to `Example`, generic brands, sanitized labels, emoji, gradients, or placeholder text for policy reasons.
- Do not treat HTTP 200, page title, section ids, build success, source string presence, or a proxy/cache of the original site runtime as fidelity evidence. Clone quality requires actual rendered text, visible assets, DOM/section structure, and motion runtime behavior to match the reference from generated implementation source.
- Captured post-hydration markup with every original script removed, injected by the implementation and driven by rebuilt behavior code, is an allowed CSS-preservation path; reports must label it captured markup, never a component rebuild. Loading, proxying, or mirroring the original runtime stays disallowed.

### Naming
- Python package: `ui_clone`
- npm packages: `ui-clone-cli` (binary `ui-clone`), `agent-browser`
- GitHub: `vercel-labs/agent-browser`, `rtk-ai/rtk`
- Owner: `voidmatcha`

### Agent-readable CLI

Prefer the in-checkout forms: `python -m ui_clone.fast recon`, `python -m ui_clone.fast qa`, or `node bin/ui-clone ...`. `npx ui-clone-cli` runs the published copy, never this checkout. A skills-only install fetches `npx --yes ui-clone-cli@<version>`, so the pins in `skills/**/*.md` follow every version bump (`tests/test_skill_bootstrap.py` checks them). The fast CLI contract is documented in `docs/agent-cli.md`.

### Matchakit copies
- `skills/visual-debug/scripts/motion-fit/` and `skills/ui-capture/scripts/capture-ready/` hold copies of the
  [Matchakit](https://github.com/voidmatcha/matchakit) libraries, plus adapters owned here. Fix the library there first, then copy it.
- `node scripts/verify/skill-modules.mjs --matchakit <checkout>` compares the copies. The copies are 0.0.1. Matchakit
  0.0.2 moved its JavaScript from `src` to `dist/module`, so update that script before the next sync.

### Releasing
- The skills call `npx ui-clone-cli@<version>`, so publish `ui-clone-cli` to npm and check it before pushing that version to `main`.
- Commit freely on a work branch. `main` gets one commit per release and no pull requests: `git switch main`, then
  `git merge --squash <branch>` and one commit. Never rewrite commits that are already on `origin/main`.
- The owner publishes with 2FA. Never publish or push without their approval. Build the archive with `npm pack` from a clean commit.

### Sub-doc conventions
- Keep default-flow docs limited to recon/routing, the DOM and GPU tracks,
  compositing, and final QA; do not reintroduce the removed gated pipeline.
- Cross-links must point to a live default-flow document or one of the other two
  public skills.
- All agent-browser commands must use `--session <name>`
- All JS evals must use IIFE: `(() => { ... })()`

### Version sync
- Six files carry the version and `scripts/ci/pre-push-security.sh` blocks the push unless **all six** match: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, `pyproject.toml`, `package.json`, `ui_clone/__init__.py`. Bump them together — the enumeration here is the one agents follow, so a short list guarantees a blocker.
- Claude caches the plugin per version (`~/.claude/plugins/cache/<marketplace>/<plugin>/<version>`), so a content change shipped without a version bump installs as stale.
- Until pushed, the version is exactly one release step above origin's (`git fetch origin` and read `origin/main`'s `package.json` first). If it already is, do not bump again: add the change to that version's CHANGELOG section and reinstall with `./install.sh --no-deps`, which replaces a stale same-version cache. `pre-push-guard.sh` blocks a version more than one step ahead.

### Token management
- Large eval output → pipe to file, then Read/Grep specific lines
- Never let DOM/style JSON print to stdout
- Ref screenshots: AE/SSIM diff first; inspect images only when numeric and
  computed-style evidence cannot explain a mismatch.
- Large source files and sub-docs over 200 lines: use targeted reads or `rg`.
  Redirect long CI, test, and browser output to `/tmp/<name>.log` and inspect only
  the relevant tail or matches.

## Claude Code and Codex

- Shared skill logic lives in `skills/`. Keep `CLAUDE.md`, `.claude-plugin/*`, `.codex-plugin/*`, `hooks/*.json`, and install guidance as thin host adapters; do not duplicate skill docs or put host-specific behavior in shared skills.
- Public surface parity: both hosts must expose the same three public skills, with equivalent names, descriptions/responsibilities, and default prompts or prompt guidance: `ui-reverse-engineering`, `ui-capture`, `visual-debug`.
- Hook parity: `hooks/hooks.json` and `hooks/codex-hooks.json` may differ by host manifest shape, matcher vocabulary, status messages, and timeouts, but every command that calls `shim.sh` must call `hooks/shim.sh` and route to the same `ui_clone.hooks.*` modules unless a host lacks that lifecycle event.
- Legitimate host-specific differences are limited to manifest schema shape, hook manifest file (`hooks/hooks.json` vs `hooks/codex-hooks.json`), hook status messages/timeouts, install command details such as `install.sh --codex`, and Claude marketplace metadata.
- Runtime paths must be resolved from environment/plugin roots, not hard-coded local paths. Prefer `PLUGIN_ROOT` / `CODEX_PLUGIN_ROOT` / `CLAUDE_PLUGIN_ROOT` fallbacks in commands and scripts.

## Review checklist

Full checklist lives in `scripts/ci/review.sh` header (automated). Run `bash scripts/ci/review.sh` before push.
