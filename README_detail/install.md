# Install — Claude Code & Codex

The default install registers **both** Claude Code and Codex marketplaces in one pass. Each registration is skipped silently if that host's CLI (`claude` / `codex`) is not on PATH, so the same one-liner works on a Claude-only box, a Codex-only box, or a box with both.

```bash
tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" && rm -f "$tmp"
```

For Claude Code: the installer registers the local projection at `~/plugins/ui-clone-skills` as the `voidmatcha` marketplace and installs the plugin (user scope), so new Claude Code sessions load it automatically. If the CLI install step fails, run it manually inside Claude Code:

```
/plugin install ui-clone-skills@voidmatcha
```

For Codex: the installer reuses the same lightweight plugin projection, writes `~/.agents/plugins/marketplace.json`, and runs `codex plugin add ui-clone-skills@local`. The global plugin is skills-only and contains the three public skills. Verify it with `codex plugin list | grep 'ui-clone-skills@local (installed)'`.

Codex installation is skills-only by default; the measured workflow does not
require hooks. Maintainers who want project-local completion guards may enable
the three current routes explicitly with `ui-clone hooks enable --project-root
<clone-project>`, review `/hooks` if prompted, and start a fresh session.
Installation and updates remove legacy ui-clone entries from
`~/.codex/hooks.json` while preserving foreign hooks and trust-state entries.

The installer is idempotent: it bootstraps shared dependencies, registers the local checkout for whichever host(s) are present, and skips anything already installed.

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
strict-pipeline routes with the current three-route manifest, or run
`ui-clone hooks disable --project-root <clone-project>` to use the skills-only
default. Review `/hooks` if prompted, then start a fresh Codex session.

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

Codex still lists the plugin as `ui-clone-skills@local` with path
`~/plugins/ui-clone-skills`; Claude Code still installs
`ui-clone-skills@voidmatcha` from the same projection. That is expected. The
projection is intentionally smaller than the full checkout so both hosts see
only the public skills (`ui-reverse-engineering`, `ui-capture`, and
`visual-debug`) and not scratch runs, caches, or virtualenvs.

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

## Maintainer push hooks (optional, development checkout only)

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

⚠️ `npx skills add voidmatcha/ui-clone-skills` is a skill-docs-only path when the receiving host does not register bundled hook manifests. System dependencies are not bootstrapped, and the default completion guard is unavailable. Use this only when you want the skills without host integration.

## Install system deps manually

```bash
# one-liner (macOS)
brew install imagemagick dssim ffmpeg && npm i -g agent-browser && uv_tmp=$(mktemp) && curl -LsSf -o "$uv_tmp" https://astral.sh/uv/install.sh && sh "$uv_tmp" && rm -f "$uv_tmp"

# one-liner (Linux / WSL2)
sudo apt install -y ffmpeg imagemagick && cargo install dssim && npm i -g agent-browser && uv_tmp=$(mktemp) && curl -LsSf -o "$uv_tmp" https://astral.sh/uv/install.sh && sh "$uv_tmp" && rm -f "$uv_tmp"

# verify
agent-browser --version && magick --version && dssim --help && ffmpeg -version && uv --version && python3 --version
```

`uv` auto-creates a virtualenv and installs `scikit-image` + `Pillow` on first run — no manual `pip install` needed.
