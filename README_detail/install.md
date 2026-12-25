# Install — Claude Code & Codex

<a id="requirements"></a>

## Requirements

macOS 14+ or Ubuntu 22.04+, including WSL2. Native Windows is unsupported.

| Tool | Purpose |
| --- | --- |
| Node 22+, npm and Chrome | Installer, CLI and browser-based element recording. The CLI alone runs on Node 20+ |
| `uv` and Python 3.11+ | Recon, QA and metrics |
| `agent-browser` | Page capture and interactions |
| ImageMagick and `dssim` | Pixel and structural comparisons |
| `ffmpeg` | Video capture and frame extraction |

## Install with one command

The default install registers **both** Claude Code and Codex marketplaces in one pass. Each registration is skipped silently if that host's CLI (`claude` / `codex`) is not on PATH, so the same one-liner works on a Claude-only box, a Codex-only box, or a box with both.

```bash
tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" && rm -f "$tmp"
```

The downloaded script uses Git to clone or fast-forward the checkout at
`~/.local/share/ui-clone-skills`. Set `INSTALL_DIR` to choose a different
location. An occupied destination or changes to tracked files can stop the
update. Use the existing checkout's `./install.sh` to install your own edits.
On upgrade, the Codex installer removes dangling links for retired agents
only when they point to the corresponding missing files in that checkout.

For Claude Code: the installer registers the staged, real-file plugin source at `~/.local/share/ui-clone-skills-claude-src` as the `voidmatcha` marketplace and installs the plugin (user scope), so new Claude Code sessions load it automatically. If the CLI install step fails, run it manually inside Claude Code:

```
/plugin install ui-clone-skills@voidmatcha
```

For Codex: the installer reuses the same staged plugin source, writes `~/.agents/plugins/marketplace.json`, and runs `codex plugin add ui-clone-skills@local`. The global plugin is skills-only and contains the three public skills. Verify it with `codex plugin list | grep 'ui-clone-skills@local (installed)'`.

Codex installation is skills-only by default; the measured workflow does not
require hooks. Maintainers who want project-local completion guards may enable
the two current routes explicitly with `ui-clone hooks enable --project-root
<clone-project>`, review `/hooks` if prompted, and start a fresh session.
Installation and updates remove legacy ui-clone entries from
`~/.codex/hooks.json` while preserving foreign hooks and trust-state entries.

The installer is idempotent: it bootstraps shared dependencies, registers the local checkout for whichever host(s) are present, and skips anything already installed.

## Use the CLI from a checkout

For the [element motion demo](../docs/motion.md), install Node 22+, npm, uv and
Chrome. From a fresh checkout run the following commands.

```bash
npm ci --ignore-scripts
node bin/ui-clone motion --help
uv run python scripts/verify/motion-benchmark.py --out tmp/motion-controls
```

The lockfile pins Playwright Core 1.66.0 and the development dependency
agent-browser 0.45.0. The Node wrapper prefers the checkout's local browser
binary. Direct Python commands use the caller's PATH. Run them with
`PATH="$PWD/node_modules/.bin:$PATH"` to use the same agent-browser.

Node 22+ is required for the full development install and for installing the
current agent-browser. The user-facing CLI and saved-data diagnostics still
support Node 20+. `./install.sh --no-deps` retains that Node 20 path when the
required browser tools are already available.

## Motion runtime in installed plugins

Host caches omit `node_modules`. Motion recorders resolve the exact pinned
`playwright-core` from their own plugin root or the shared runtime cache under
`${XDG_CACHE_HOME:-$HOME/.cache}/ui-clone-skills/node-runtime/`. They do not
resolve a library from the current working directory or install dependencies
when capture starts. The shipped `motion-runtime-lock.json` preserves the
lockfile integrity pin in npm bundles that omit the root `package-lock.json`.

A normal `./install.sh` prepares this shared runtime during dependency
bootstrap. `./install.sh --no-deps` refreshes host registration and plugin
caches while skipping that bootstrap. To prepare only the Node motion library,
then refresh both available hosts from this checkout:

```bash
node scripts/extract/motion-runtime.mjs --install
./install.sh --no-deps
node scripts/extract/motion-runtime.mjs --check
```

`--install` uses the pinned package and integrity; it reuses an already prepared
shared runtime without invoking npm. An initial install needs the package to be
available through npm or its offline cache. `--check` only checks library
resolution and fails with setup instructions when it is unavailable. It does
not download anything or establish browser readiness.

The recorders use an installed Chrome by default. Set `UI_CLONE_CHROMIUM_PATH`
to an absolute browser executable path, or `UI_CLONE_BROWSER_CHANNEL` to a
supported installed browser channel, when selecting another installation.
Preparing the library does not download a browser or its operating-system
libraries. Run an actual motion capture to check browser launch readiness;
`motion --help` and the runtime `--check` do not launch one.

Start a fresh Claude Code or Codex session after refreshing a plugin cache.
The local `ui-clone` link resolves to the checkout, so a working checkout
command alone does not prove that either host cache contains the new files.

## Upgrading to 0.9.0

Version 0.9.0 replaces the legacy strict, resumable gate pipeline with the
measured default flow: run `python -m ui_clone.fast recon`, build from its
evidence, then run `python -m ui_clone.fast qa` after composition. Removed
pipeline and gate commands are no longer compatibility entry points. Evidence
from an older run may still help diagnosis, but it is not current completion
evidence; produce a fresh `fast-qa.json` for the implementation being accepted.

After upgrading, rerun the installer and start a fresh host session so the new
versioned plugin cache and hook manifest are active:

```bash
./install.sh --no-deps
```

If an existing Codex workspace opted into `.codex/hooks.json`, refresh it with
`ui-clone hooks enable --project-root <clone-project>` to replace deleted
strict-pipeline routes with the current two-route manifest, or run
`ui-clone hooks disable --project-root <clone-project>` to use the skills-only
default. Review `/hooks` if prompted, then start a fresh Codex session.

The current manifests register `PreToolUse` → `pre_bash` for Fast QA tracking and
`Stop` → `default_done` for the completion guard. Browser diagnostics are no
longer registered as a `PostToolUse` hook. The legacy `devtools_errors` module
and shim support remain available for existing integrations.

## Use a development checkout as the plugin source

When you want Claude Code and/or Codex to use a specific local checkout (for
example `/path/to/your/ui-clone-skills-checkout`) instead of the curl-installed checkout under
`~/.local/share/ui-clone-skills`, run the installer from that checkout:

```bash
cd /path/to/your/ui-clone-skills-checkout
./install.sh --no-deps
```

This does **not** clone a second copy. It treats the current directory as the
source of truth, then recreates the shared plugin projection at
`~/plugins/ui-clone-skills` with symlinks back to the checkout:

```text
~/plugins/ui-clone-skills/.claude-plugin -> /path/to/your/ui-clone-skills-checkout/.claude-plugin
~/plugins/ui-clone-skills/.codex-plugin -> /path/to/your/ui-clone-skills-checkout/.codex-plugin
~/plugins/ui-clone-skills/hooks         -> /path/to/your/ui-clone-skills-checkout/hooks
~/plugins/ui-clone-skills/ui_clone      -> /path/to/your/ui-clone-skills-checkout/ui_clone
~/plugins/ui-clone-skills/scripts       -> /path/to/your/ui-clone-skills-checkout/scripts
~/plugins/ui-clone-skills/skills/<public-skill>
    -> /path/to/your/ui-clone-skills-checkout/skills/<public-skill>
```

The symlink projection supports local CLI use. Host installation copies the
public plugin files into `~/.local/share/ui-clone-skills-claude-src` and refreshes
the versioned Claude Code and Codex caches from that staged source. The staged
source is intentionally smaller than the full checkout so both hosts see only
the public skills (`ui-reverse-engineering`, `ui-capture`, and `visual-debug`)
and not scratch runs, caches, virtualenvs, or `node_modules`.

The installer respects `CLAUDE_CONFIG_DIR` and `CODEX_HOME` for the respective
host caches. Use `--claude-only` or `--codex-only` to refresh one host; preserve
the intended account's environment when multiple host profiles are installed.
A same-version reinstall refreshes stale cache content without a version bump.

Re-run the same command whenever you want to re-point either host at a different
checkout or refresh the projection after moving the checkout:

```bash
cd /path/to/the/checkout/the/hosts/should/use
./install.sh --no-deps
```

The installer also writes the fallback marker
`~/.config/ui-clone-skills/root` to the current checkout. Hook commands normally
receive `CLAUDE_PLUGIN_ROOT` / `CODEX_PLUGIN_ROOT` from the plugin host; the
project-scoped Codex hooks, standalone scripts, and inline skill snippets use that
marker when no host-provided plugin root is available.

## Prepare one release above upstream

From a development checkout, refresh the upstream ref and check the version
before changing any files. The script reads the local `origin/main` ref and
does not fetch, commit or publish.

```bash
git fetch origin
uv run --no-sync python scripts/ci/prepare-release.py
```

| Result | Meaning | Next action |
| --- | --- | --- |
| `ready` (exit 0) | Already one patch, minor or major ahead | Keep this version for further local changes |
| `needs-bump` (exit 1) | Local and upstream versions match | Apply the chosen step once |
| `error` (exit 2) | Upstream evidence, versions or lock metadata could not be verified | Resolve the reported conflict before retrying |

Run `uv run --no-sync python scripts/ci/prepare-release.py --apply` to prepare
the next patch when a bump is needed. Add `--step minor` or `--step major`
to choose that step explicitly. This updates all six version declarations,
the root package versions in `package-lock.json` and `uv.lock`, and the
`metadata.version` copies in the three public skill entrypoints.
Running it again against the same upstream keeps the prepared version.
For example, `0.9.0` is one minor step above `0.8.16`. An explicit step
that conflicts with a prepared version fails.

Update the matching [changelog](../CHANGELOG.md) section yourself, then
refresh local plugin caches with `./install.sh --no-deps`.

## Maintainer push hooks (optional, development checkout only)

For a release check, run `npm ci` first. The default
`bash scripts/ci/ci-local.sh` includes serial browser tests when Chrome and
Playwright are available. GitHub requires that suite via `--motion` and runs
`bash scripts/ci/ci-local.sh --integration` separately with the locked
`agent-browser`. Set `UI_CLONE_CHROMIUM_PATH` to select an executable.
Use `uv audit --locked` and `npm audit --audit-level=high` to reproduce the
dependency checks. The Actions summary records unavailable Snyk coverage.

`scripts/hooks/pre-push-guard.sh` (runs `scripts/ci/pre-push-security.sh` and
`scripts/ci/ci-local.sh` before a `git push`) and
`scripts/hooks/post-push-refresh.sh` (re-installs from the just-pushed state
after a successful push) are not part of the plugin. They only run when the
agent host is told to call them around its Bash tool. The wiring is
machine-local and untracked (`.claude/` is gitignored), so each maintainer adds
it to their own `.claude/settings.local.json` or `.claude/settings.json` in the
checkout:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "bash \"${CLAUDE_PROJECT_DIR:-$PWD}/scripts/hooks/pre-push-guard.sh\""
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "bash \"${CLAUDE_PROJECT_DIR:-$PWD}/scripts/hooks/post-push-refresh.sh\""
          }
        ]
      }
    ]
  }
}
```

Both scripts read the tool input from stdin, exit 0 for anything that is not
a `git push`, and honor the bypass variables documented in their headers
(`UI_RE_SKIP_CI_LOCAL=1`, `UI_RE_SKIP_RELEASE_CHECKS=1`,
`UI_CLONE_SKIP_POST_PUSH_REFRESH=1`). The Codex analogue is a project-local
`.codex/hooks.json` with the same two commands; it is gitignored for the same
reason.

## Install only one host

```bash
# downloaded installer
tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" --claude-only && rm -f "$tmp"
tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" --codex-only && rm -f "$tmp"

# from a local checkout
./install.sh --claude-only       # register Claude marketplace only
./install.sh --codex-only        # register Codex marketplace only
```

## Manual / advanced install paths

```bash
git clone https://github.com/voidmatcha/ui-clone-skills.git
cd ui-clone-skills
./install.sh                    # all flags: ./install.sh --help
./install.sh --no-deps          # skip system deps (already installed)
./install.sh --no-marketplace   # skip all marketplace registrations
./install.sh --claude-only      # Claude marketplace only
./install.sh --codex-only       # Codex marketplace only (alias: --codex)
```

## Shared hook venv

Every installed copy of this plugin (Claude's version-keyed cache, Codex's own
cache, and a development checkout) points `uv run --project` at ONE shared
venv instead of building its own: `${XDG_CACHE_HOME:-$HOME/.cache}/ui-clone-skills/hook-venv`
(override with `UI_CLONE_HOOK_VENV`). This is what keeps a version bump or
reinstall from rebuilding a ~200MB venv inside each disposable plugin-cache
copy — it is one fixed path, not one per version or per lockfile hash, and
`uv` transparently resyncs it whenever the invoking copy's `uv.lock` differs
from what's currently installed there, so it stays built once and reused
across every copy and every version in the common case (matching lockfiles).

`--uninstall` does not remove it: it is not owned by any one installed
version, regenerable at no cost worse than the first hook fire after deleting
it (`rm -rf "${UI_CLONE_HOOK_VENV:-$HOME/.cache/ui-clone-skills/hook-venv}"`),
and removing it on every uninstall would defeat the point of sharing it in
the first place if you reinstall shortly after.

Every caller that spawns `uv run --project` against this shared venv also
passes `--no-dev --frozen`: `hooks/shim.sh`, `bin/ui-clone`, and the fast recon
and QA entrypoints — `--no-dev` so the venv never carries the
dev-only toolchain (pytest, mypy, ruff, ...), `--frozen` so a
pyproject.toml/uv.lock drift errors loudly instead of silently re-resolving
inside a cache copy that shouldn't be writable. `install.sh`'s install-time
probe verifies the load-bearing half of this — that `[tool.uv] package =
false` in `pyproject.toml` actually kept this shared venv from installing
`ui-clone-skills` itself — by checking the venv for the project's own
dist-info after the first real sync, rather than assuming any particular `uv`
version honors the setting.

## SKILL.md-only copy (no hooks)

```bash
npx skills add voidmatcha/ui-clone-skills
```

Select the three public skills for automatic dispatch. To test an unreleased
checkout, run the following from the target project with a reviewed local path.

```bash
skills add /absolute/path/to/ui-clone-skills --agent codex claude-code \
  --skill ui-capture ui-reverse-engineering visual-debug
```

This copies the selected skills with their own files. It does not provision
hooks. When a skill needs the shared engine and finds no plugin or checkout, it
runs `npx --yes ui-clone-cli@<version>` for its own release. npm keeps that copy
in its cache. The engine prepares its Python environment with `uv` on first use.

npm cannot supply the system programs. List the missing ones with an install
command for each:

```bash
npx --yes ui-clone-cli@0.9.2 doctor
```

A missing program stops only the measurements that use it. The report lists
those as not measured. Without network access these saved-evidence tools still run:

| Installed skill | Available offline |
| --- | --- |
| visual-debug | Fit an observed position track with `node scripts/motion-fit/cli.mjs --motion track.json` |
| ui-capture | Check one capture window with `node scripts/capture-ready/cli.mjs window.json`. Capture named states using an available browser. |
| ui-reverse-engineering | Locate helpers with `node scripts/ui-clone.mjs doctor`. Route saved inputs to matching installed helpers. |

Resolve each script relative to the folder containing its SKILL.md. For a
project installation use the actual skill directory in your host, for example
`.agents/skills` for Codex or `.claude/skills` for Claude Code.

```bash
helper=".agents/skills/ui-reverse-engineering/scripts/ui-clone.mjs"
node "$helper" doctor
printf '%s\n' '{"requestedMs":450,"beforeMs":460,"afterMs":480,"earlyMs":5,"lateMs":100}' |
  node "$helper" diagnose -
printf '%s\n' '[{"ms":0,"px":0},{"ms":50,"px":5},{"ms":100,"px":10},{"ms":150,"px":15},{"ms":200,"px":20}]' |
  node "$helper" diagnose -
```

The first example reports a window within bounds. The second suggests a line
and reports insufficient validation. Neither certifies a clone.
`doctor` checks each adjacent CLI module and manifest against the release
fingerprint. A missing sibling can use a matching full installation. A present
but mismatched module must be replaced from the same release. `missingTools`
lists absent system programs.

The helper accepts `inspect`,
`motion`, `compare`, `clone`, `recon` and `qa` with the same arguments as
the checkout CLI. It checks `UI_CLONE_ROOT`,
`PLUGIN_ROOT`, `CODEX_PLUGIN_ROOT` and `CLAUDE_PLUGIN_ROOT` in order and
uses the first configured root or the local installer's root marker. It rejects
a different version. With no root it calls `npx` as above.
Use `./install.sh` from a reviewed checkout for the full setup. The
[runtime checks](#motion-runtime-in-installed-plugins) explain library
preparation and how to confirm browser readiness.

If a complete checkout is already prepared, set `UI_CLONE_ROOT` to its absolute
path when running from another project. A copied skill directory alone is not
a valid runtime root. Keep the checkout or plugin version aligned with the
skill instructions, then start a fresh host session after an update.

### Maintain the bundled diagnostics

Standalone installs include the shared code. Users need neither a Matchakit
checkout nor an npm install for these diagnostics. Matchakit owns the JavaScript
and declarations for `@matchakit/motion-fit` and `@matchakit/capture-ready`.
This checkout owns the skill entry points, CLI and batch adapters, browser
orchestration and final QA. A motion fit alone cannot certify a clone.

Run `node scripts/verify/skill-modules.mjs` for an offline check. It checks
both the shared files in `scripts/verify/matchakit-lock.json` and the
executable fingerprints used by the skill dispatcher. A local adapter change
needs review before `node scripts/verify/skill-modules.mjs --write`.
That command cannot approve edits to the shared files.

To update the shared files, test the two packages in a reviewed Matchakit
workspace first. Run the following from this checkout. The first command
lists differences and exits nonzero if an update is needed. The second copies
the reviewed files and refreshes both locks. Both packages must match their
respective local versions. Local edits or upstream file removals stop the sync.

```sh
node scripts/verify/skill-modules.mjs --matchakit /path/to/matchakit
node scripts/verify/skill-modules.mjs --matchakit /path/to/matchakit --write
node scripts/verify/skill-modules.mjs --matchakit /path/to/matchakit
bash scripts/verify/curve-fit-package.sh
```

## Install system deps manually

```bash
# one-liner (macOS)
brew install imagemagick dssim ffmpeg && npm i -g agent-browser && uv_tmp=$(mktemp) && curl -LsSf -o "$uv_tmp" https://astral.sh/uv/install.sh && sh "$uv_tmp" && rm -f "$uv_tmp"

# one-liner (Linux / WSL2)
sudo apt install -y ffmpeg imagemagick && cargo install dssim && npm i -g agent-browser && uv_tmp=$(mktemp) && curl -LsSf -o "$uv_tmp" https://astral.sh/uv/install.sh && sh "$uv_tmp" && rm -f "$uv_tmp"

# verify
agent-browser --session install-check --version && magick --version && dssim --help && ffmpeg -version && uv --version && python3 --version
```

`uv` auto-creates a virtualenv and installs `scikit-image` + `Pillow` on first run — no manual `pip install` needed.
