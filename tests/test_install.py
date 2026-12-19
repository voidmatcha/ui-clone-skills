from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALL_SH = REPO_ROOT / "install.sh"


@pytest.fixture(autouse=True)
def _isolate_installer_python_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UI_CLONE_PYTHON_CANDIDATES", "python3")


def _extract_shell_quote() -> str:
    text = INSTALL_SH.read_text(encoding="utf-8")
    match = re.search(r"^shell_quote\(\) \{\n(?:.*\n)*?^\}\n", text, re.MULTILINE)
    assert match is not None, "shell_quote helper not found in install.sh"
    return match.group(0)


def test_source_smoke_bytecode_does_not_trigger_plugin_eviction(tmp_path: Path) -> None:
    script = INSTALL_SH.read_text(encoding="utf-8")
    helper = script.split("plugin_content_mismatches() {", 1)[1].split("\n}\n", 1)[0]
    source = tmp_path / "source"
    cache = tmp_path / "cache"
    (source / "ui_clone/__pycache__").mkdir(parents=True)
    (source / "ui_clone/__pycache__/__init__.cpython-313.pyc").write_bytes(b"runtime")
    (source / "ui_clone/recorder.py").write_text("new")
    (cache / "ui_clone").mkdir(parents=True)
    (cache / "ui_clone/recorder.py").write_text("old")
    command = 'CLAUDE_PLUGIN_SRC_PRUNE=__pycache__\nplugin_content_mismatches() {' + helper
    command += '\n}\nplugin_content_mismatches "$1" "$2"'
    output = subprocess.check_output(
        ["bash", "-c", command, "test", source, cache], text=True, timeout=10
    )
    assert output.splitlines() == ["changed:ui_clone/recorder.py"]


def test_codex_install_does_not_register_working_repo_as_marketplace() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")

    assert 'claude plugin marketplace add "$REPO_ROOT"' not in text
    assert 'codex plugin marketplace add "$REPO_ROOT"' not in text
    assert 'codex plugin marketplace add $(shell_quote "$REPO_ROOT")' not in text


def test_codex_install_cleans_legacy_global_hooks_instead_of_merging() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    match = re.search(
        r"^cleanup_legacy_codex_hooks\(\) \{\n(?:.*\n)*?^\}\n",
        text,
        re.MULTILINE,
    )

    assert match is not None, "installer must expose legacy global-hook cleanup"
    body = match.group(0)
    assert "run_codex_hooks_manager remove" in body
    assert "-m ui_clone.codex_hooks_install" in text
    assert "codex_hooks_install merge" not in text
    assert "hooks/codex-hooks.json" not in body
    assert 'hooks_file="${CODEX_HOME:-$HOME/.codex}/hooks.json"' in body


def test_claude_install_uses_real_file_source_not_the_symlink_projection() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")

    assert 'claude plugin marketplace add "$CLAUDE_PLUGIN_SRC"' in text
    assert 'claude plugin marketplace add "$CODEX_PLUGIN_DIR"' not in text, (
        "the symlink projection must never be the Claude marketplace source"
    )
    assert "Refreshing Claude marketplace" in text
    assert "current_source" in text


def test_plugin_projection_prunes_stale_local_artifacts() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")

    keep_match = re.search(
        r'^CODEX_PLUGIN_PROJECTION_KEEP="([^"]+)"',
        text,
        re.MULTILINE,
    )
    assert keep_match is not None
    assert 'for existing in "$plugin_dir"/* "$plugin_dir"/.[!.]* "$plugin_dir"/..?*' in text
    assert 'case " $CODEX_PLUGIN_PROJECTION_KEEP " in' in text
    assert 'rm -rf "$existing"' in text
    assert ".venv" not in keep_match.group(1)


def test_hook_shim_resolves_symlink_projection_to_real_project_root() -> None:
    text = (REPO_ROOT / "hooks" / "shim.sh").read_text(encoding="utf-8")

    assert 'realpath "$script_path"' in text
    assert 'uv run --project "$project_root"' in text
    assert 'dirname "$script_path")/..' in text


def test_shared_hook_venv_contract_is_present_everywhere_it_must_be() -> None:
    """Pin the tokens that make the shared hook venv (fable review, this
    session) actually correct, not just present. A change that silently
    dropped any one of these — PYTHONPATH in particular, since it is the
    ONLY thing making `import ui_clone` resolve once the shared venv stops
    installing the project itself — would otherwise leave the full test
    suite green while breaking every real invocation. See
    hooks/shim.sh's own comment on the shared-venv race this guards against.
    """
    shim = (REPO_ROOT / "hooks" / "shim.sh").read_text(encoding="utf-8")
    assert "UI_CLONE_HOOK_VENV" in shim
    assert 'UV_PROJECT_ENVIRONMENT="${UI_CLONE_HOOK_VENV:-' in shim
    assert 'PYTHONPATH="$project_root"' in shim
    assert "--no-dev --frozen" in shim

    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.uv]" in pyproject
    assert "package = false" in pyproject

    bin_ui_clone = (REPO_ROOT / "bin" / "ui-clone").read_text(encoding="utf-8")
    assert "UI_CLONE_HOOK_VENV" in bin_ui_clone
    assert "UV_PROJECT_ENVIRONMENT" in bin_ui_clone
    assert "--no-dev" in bin_ui_clone and "--frozen" in bin_ui_clone

    for skill_md in (
        REPO_ROOT / "skills" / "ui-capture" / "SKILL.md",
        REPO_ROOT / "skills" / "ui-reverse-engineering" / "SKILL.md",
    ):
        text = skill_md.read_text(encoding="utf-8")
        assert "UV_PROJECT_ENVIRONMENT" in text, skill_md
        assert "PYTHONPATH" in text, skill_md
        assert "--no-dev" in text and "--frozen" in text, skill_md

def test_codex_install_uses_personal_projection_marketplace() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")

    assert 'CODEX_PERSONAL_MARKETPLACE="$HOME/.agents/plugins/marketplace.json"' in text
    assert 'CODEX_PLUGIN_DIR="$HOME/plugins/$PLUGIN_NAME"' in text
    assert 'codex plugin list --marketplace "$CODEX_MARKETPLACE_NAME"' in text
    assert 'codex plugin add "$PLUGIN_NAME@$CODEX_MARKETPLACE_NAME"' in text

    # The marketplace source must NOT be the projection. Codex copies the source
    # into its own versioned cache and skips symlinks while copying, and the
    # projection is entirely symlinks — pointing at it produced a cache holding one
    # empty skills/ dir and no plugin.json while `codex plugin list` still said
    # "installed, enabled". Derive it from the staged real-file tree instead.
    assert 'CODEX_PLUGIN_SOURCE_PATH="./plugins/$PLUGIN_NAME"' not in text
    assert 'CODEX_PLUGIN_SOURCE_PATH="${CLAUDE_PLUGIN_SRC#"$HOME"/}"' in text.replace(
        './${CLAUDE_PLUGIN_SRC#"$HOME"/}', '${CLAUDE_PLUGIN_SRC#"$HOME"/}'
    )
    # Entries written before that move still name the projection; ownership and
    # removal have to keep recognising them or an upgrade strands them.
    assert 'CODEX_PLUGIN_SOURCE_PATH_LEGACY="./plugins/$PLUGIN_NAME"' in text


def test_codex_install_projects_public_plugin_surface() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")

    assert 'CODEX_PUBLIC_SKILLS="ui-reverse-engineering ui-capture visual-debug"' in text
    assert (
        'CODEX_PLUGIN_PROJECTION_ITEMS=".claude-plugin .codex-plugin bin hooks scripts'
        in text
    )
    projection_match = re.search(r'^CODEX_PLUGIN_PROJECTION_ITEMS="([^"]+)"', text, re.MULTILINE)
    assert projection_match is not None
    assert "README_detail" in projection_match.group(1).split()
    assert "for item in $CODEX_PLUGIN_PROJECTION_ITEMS" in text
    assert "for item in .codex-plugin .codex skills hooks scripts" not in text
    assert "for skill in $CODEX_PUBLIC_SKILLS" in text
    assert 'ln -s "$src" "$dst"' in text

def test_projection_prune_removes_a_dangling_symlink() -> None:
    """The projection cleanup loop skips entries failing ``[ -e ]``. A symlink
    left dangling by a source rename fails that test, so stale non-allowlisted
    links survive every reinstall — the prune silently exempts exactly the
    entries it exists to remove."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert '[ -e "$existing" ] || [ -L "$existing" ] || continue' in text, (
        "projection prune still skips dangling symlinks"
    )


def test_install_creates_local_ui_clone_bin_from_projection() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")

    assert 'LOCAL_BIN_DIR="${UI_CLONE_LOCAL_BIN_DIR:-$HOME/.local/bin}"' in text
    assert 'LOCAL_CLI_BIN="$LOCAL_BIN_DIR/ui-clone"' in text
    assert "install_local_cli_bin()" in text
    assert 'local src="$CODEX_PLUGIN_DIR/bin/ui-clone"' in text
    assert 'ln -s "$src" "$dst"' in text
    assert "install_local_cli_bin || return" in text


def test_shell_quote_produces_copy_paste_safe_codex_command() -> None:
    helper = _extract_shell_quote()
    cases = {
        "/path/with spaces/repo": "codex plugin marketplace add '/path/with spaces/repo'",
        "/tmp/owner's repo; $(whoami) & data": "codex plugin marketplace add '/tmp/owner'\\''s repo; $(whoami) & data'",
    }

    for path, expected in cases.items():
        script = f"""
{helper}
REPO_ROOT={shlex.quote(path)}
printf "codex plugin marketplace add %s\\n" "$(shell_quote "$REPO_ROOT")"
"""
        result = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            check=True,
        )

        assert result.stdout == f"{expected}\n"


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _write_cache_faking_codex(
    path: Path,
    *,
    populate: bool = True,
    add_exit: int = 0,
    listed: bool = False,
    runtime_extra: bool = False,
) -> None:
    copy = (
        '  cp -R "$src"/. "$dst"/\n'
        if populate
        else "  # deliberately leave the cache unchanged\n"
    )
    listing = (
        '  printf "ui-clone-skills@local  installed, enabled  0.9.0  %s\\n" "$src"\n'
        if listed
        else "  :\n"
    )
    extra = (
        '  mkdir -p "$dst/ui_clone/__pycache__" "$dst/.venv/lib"\n'
        '  printf runtime > "$dst/ui_clone/__pycache__/runtime.pyc"\n'
        '  printf runtime > "$dst/.venv/lib/runtime.py"\n'
        if runtime_extra
        else ""
    )
    _write_executable(
        path,
        "#!/usr/bin/env bash\n"
        'printf "codex %s\\n" "$*" >> "$COMMAND_LOG"\n'
        'src="$HOME/.local/share/ui-clone-skills-claude-src"\n'
        'if [ "$1 $2" = "plugin list" ]; then\n'
        f"{listing}"
        "  exit 0\n"
        "fi\n"
        'if [ "$1 $2" = "plugin add" ]; then\n'
        f"  [ {add_exit} -eq 0 ] || exit {add_exit}\n"
        '  ver="$(sed -n \'s/.*"version"[[:space:]]*:[[:space:]]*"\\([^\"]*\\)".*/\\1/p\' "$src/.codex-plugin/plugin.json" | head -1)"\n'
        '  dst="${CODEX_HOME:-$HOME/.codex}/plugins/cache/local/ui-clone-skills/$ver"\n'
        '  mkdir -p "$dst"\n'
        f"{copy}"
        f"{extra}"
        "  exit 0\n"
        "fi\n"
        "exit 0\n",
    )


def _write_python_wrapper(path: Path) -> None:
    real_python = shutil.which("python3")
    assert real_python is not None
    _write_executable(
        path,
        f"""#!/usr/bin/env bash
if [ "$#" -eq 2 ] && [ "$1" = "-c" ] && [[ "$2" == *"sys.version_info >= (3, 11)"* ]]; then
  printf "%s\\n" {shlex.quote(str(path))}
  exit 0
fi
if [ "$#" -ge 4 ] && [ "$1" = "-m" ] && [ "$2" = "pip" ] && [ "$3" = "uninstall" ]; then
  printf "python3 %s\\n" "$*" >> "$COMMAND_LOG"
  exit 0
fi
exec {shlex.quote(real_python)} "$@"
""",
    )


def _write_owned_editable_python_wrapper(path: Path) -> None:
    """Like _write_python_wrapper, but deterministically answers
    remove_owned_editable_install's ownership heredoc as "owned" instead of
    delegating it to the ambient real python3 (whose actual package state is
    not hermetic — it depends on whatever this repo's own dev venv or system
    pythons happen to have editable-installed at test-run time). Every OTHER
    heredoc script `uninstall_all` runs (e.g. public-skill ownership proofs)
    still delegates to the real interpreter unchanged, which
    _write_fake_editable_python does not support (it has no such fallback)."""
    real_python = shutil.which("python3")
    assert real_python is not None
    _write_executable(
        path,
        f"""#!/usr/bin/env bash
if [ "$#" -eq 2 ] && [ "$1" = "-c" ] && [[ "$2" == *"sys.version_info >= (3, 11)"* ]]; then
  printf "%s\\n" {shlex.quote(str(path))}
  exit 0
fi
if [ "$#" -ge 4 ] && [ "$1" = "-m" ] && [ "$2" = "pip" ] && [ "$3" = "uninstall" ]; then
  printf "python3 %s\\n" "$*" >> "$COMMAND_LOG"
  exit 0
fi
if [ "$#" -eq 1 ] && [ "$1" = "-" ]; then
  stdin_content="$(cat)"
  if [[ "$stdin_content" == *"DISTRIBUTION_NAME"* ]]; then
    printf "owned\\n"
    exit 0
  fi
  exec {shlex.quote(real_python)} - <<< "$stdin_content"
fi
exec {shlex.quote(real_python)} "$@"
""",
    )


def _write_fake_editable_python(
    path: Path,
    *,
    resolved_path: Path | None = None,
    supported: bool = True,
    require_break_system_packages_for_install: bool = False,
    require_break_system_packages_for_uninstall: bool = False,
) -> None:
    resolved = resolved_path or path
    state = path.with_suffix(".installed")
    discovery = f"printf '%s\\n' {shlex.quote(str(resolved))}" if supported else ":"
    _write_executable(
        path,
        f"""#!/usr/bin/env bash
if [ "$#" -eq 2 ] && [ "$1" = "-c" ] && [[ "$2" == *"sys.version_info >= (3, 11)"* ]]; then
  {discovery}
  exit 0
fi
if [ "$#" -ge 3 ] && [ "$1" = "-m" ] && [ "$2" = "pip" ] && [ "$3" = "install" ]; then
  printf "%s|%s\\n" {shlex.quote(str(path))} "$*" >> "$COMMAND_LOG"
  if [ {str(require_break_system_packages_for_install).lower()} = true ] &&
     [[ " $* " != *" --break-system-packages "* ]]; then
    printf "externally-managed-environment\\n" >&2
    exit 1
  fi
  touch {shlex.quote(str(state))}
  exit 0
fi
if [ "$#" -ge 3 ] && [ "$1" = "-m" ] && [ "$2" = "pip" ] && [ "$3" = "uninstall" ]; then
  printf "%s|%s\\n" {shlex.quote(str(path))} "$*" >> "$COMMAND_LOG"
  if [ {str(require_break_system_packages_for_uninstall).lower()} = true ] &&
     [[ " $* " != *" --break-system-packages "* ]]; then
    exit 1
  fi
  rm -f {shlex.quote(str(state))}
  exit 0
fi
if [ "$#" -eq 1 ] && [ "$1" = "-" ]; then
  printf "owned\\n"
  exit 0
fi
if [ "$#" -eq 2 ] && [ "$1" = "-c" ] && [[ "$2" == *"installed_package"* ]]; then
  printf "%s|verify|%s\\n" {shlex.quote(str(path))} "$PWD" >> "$COMMAND_LOG"
  [ -f {shlex.quote(str(state))} ]
  exit $?
fi
exit 1
""",
    )


def test_editable_install_covers_deduped_supported_interpreters(tmp_path: Path) -> None:
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    first = fake_bin / "python-first"
    second = fake_bin / "python-second"
    duplicate = fake_bin / "python-duplicate"
    unsupported = fake_bin / "python-unsupported"
    _write_fake_editable_python(first)
    _write_fake_editable_python(second)
    _write_fake_editable_python(duplicate, resolved_path=first)
    _write_fake_editable_python(unsupported, supported=False)
    command_log = tmp_path / "commands.log"

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "UI_CLONE_PYTHON_CANDIDATES": ":".join(
                map(str, (first, duplicate, unsupported, second))
            ),
        }
    )
    result = subprocess.run(
        [
            "bash",
            str(INSTALL_SH),
            "--no-deps",
            "--no-marketplace",
            "--claude-only",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    lines = command_log.read_text(encoding="utf-8").splitlines()
    installs = [line for line in lines if "|-m pip install " in line]
    assert len(installs) == 2
    assert {line.split("|", 1)[0] for line in installs} == {str(first), str(second)}
    assert all("--user -e" in line for line in installs)
    assert all("--break-system-packages" not in line for line in installs)
    assert {line for line in lines if "|verify|/" in line} == {
        f"{first}|verify|/",
        f"{second}|verify|/",
    }
    assert first.with_suffix(".installed").exists()
    assert second.with_suffix(".installed").exists()
    assert str(unsupported) not in result.stdout


def test_editable_install_hides_recovered_pep668_probe_error(tmp_path: Path) -> None:
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    python = fake_bin / "python-homebrew"
    _write_fake_editable_python(
        python,
        require_break_system_packages_for_install=True,
    )
    command_log = tmp_path / "commands.log"
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "UI_CLONE_PYTHON_CANDIDATES": str(python),
        }
    )

    result = subprocess.run(
        [
            "bash",
            str(INSTALL_SH),
            "--no-deps",
            "--no-marketplace",
            "--claude-only",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "externally-managed-environment" not in result.stdout + result.stderr
    installs = [
        line
        for line in command_log.read_text(encoding="utf-8").splitlines()
        if "|-m pip install " in line
    ]
    assert installs == [
        f"{python}|-m pip install --quiet --user -e {REPO_ROOT}",
        (f"{python}|-m pip install --quiet --user --break-system-packages -e {REPO_ROOT}"),
    ]
    assert python.with_suffix(".installed").exists()


def test_uninstall_checks_every_deduped_supported_interpreter(tmp_path: Path) -> None:
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    first = fake_bin / "python-first"
    second = fake_bin / "python-second"
    duplicate = fake_bin / "python-duplicate"
    unsupported = fake_bin / "python-unsupported"
    _write_fake_editable_python(first)
    _write_fake_editable_python(second)
    _write_fake_editable_python(duplicate, resolved_path=first)
    _write_fake_editable_python(unsupported, supported=False)
    first.with_suffix(".installed").touch()
    second.with_suffix(".installed").touch()
    command_log = tmp_path / "commands.log"

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "UI_CLONE_PYTHON_CANDIDATES": ":".join(
                map(str, (first, duplicate, unsupported, second))
            ),
        }
    )
    subprocess.run(
        ["bash", str(INSTALL_SH), "--uninstall"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    uninstalls = [
        line
        for line in command_log.read_text(encoding="utf-8").splitlines()
        if "|-m pip uninstall " in line
    ]
    assert uninstalls == [
        f"{first}|-m pip uninstall -y ui-clone-skills",
        f"{second}|-m pip uninstall -y ui-clone-skills",
    ]
    assert not first.with_suffix(".installed").exists()
    assert not second.with_suffix(".installed").exists()


def test_uninstall_retries_externally_managed_python_with_break_flag(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    python = fake_bin / "python-homebrew"
    _write_fake_editable_python(
        python,
        require_break_system_packages_for_uninstall=True,
    )
    python.with_suffix(".installed").touch()
    command_log = tmp_path / "commands.log"
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "UI_CLONE_PYTHON_CANDIDATES": str(python),
        }
    )

    result = subprocess.run(
        ["bash", str(INSTALL_SH), "--uninstall"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    uninstalls = [
        line
        for line in command_log.read_text(encoding="utf-8").splitlines()
        if "|-m pip uninstall " in line
    ]
    assert uninstalls == [
        f"{python}|-m pip uninstall -y ui-clone-skills",
        f"{python}|-m pip uninstall -y --break-system-packages ui-clone-skills",
    ]
    assert not python.with_suffix(".installed").exists()


def _write_claude_plugin_source(path: Path) -> None:
    plugin_dir = path / ".claude-plugin"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps({"name": "ui-clone-skills", "version": "0.0.0"}) + "\n",
        encoding="utf-8",
    )
    (plugin_dir / "marketplace.json").write_text(
        json.dumps(
            {
                "name": "voidmatcha",
                "plugins": [{"name": "ui-clone-skills", "source": "./"}],
            }
        )
        + "\n",
        encoding="utf-8",
    )


def _skill_tree_hash(root: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix().encode()
        if path.is_symlink():
            kind, content = b"L", os.readlink(path).encode()
        elif path.is_dir():
            kind, content = b"D", b""
        else:
            kind = b"X" if path.stat().st_mode & 0o111 else b"F"
            content = path.read_bytes()
        digest.update(kind + b"\0" + relative + b"\0")
        digest.update(str(len(content)).encode() + b"\0" + content + b"\0")
    return digest.hexdigest()


def test_uninstall_removes_owned_artifacts_and_preserves_conflicts(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    codex_home = home / ".codex"
    agents_skills = home / ".agents" / "skills"
    local_bin = home / ".local" / "bin"
    plugin_dir = home / "plugins" / "ui-clone-skills"
    fake_bin = tmp_path / "bin"
    command_log = tmp_path / "commands.log"

    for path in (codex_home / "agents", agents_skills, local_bin, fake_bin):
        path.mkdir(parents=True, exist_ok=True)

    _write_executable(
        fake_bin / "codex",
        '#!/usr/bin/env bash\nprintf "codex %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )
    _write_executable(
        fake_bin / "claude",
        '#!/usr/bin/env bash\nprintf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )
    # Not _write_python_wrapper: its ownership heredoc delegates to the
    # ambient real python3, which is only "editable-installed" by
    # coincidence of dev-environment state (pyproject.toml's
    # `[tool.uv] package = false` stopped uv from installing ui-clone-skills
    # into ANY uv-managed venv, including this repo's own — so an ambient
    # python3 resolved from a uv-run PATH no longer has it). This test needs
    # a python3 that deterministically IS the "owned editable install"
    # remove_owned_editable_install is being exercised to find and remove,
    # while still falling back to the real interpreter for every other
    # ownership-proving heredoc `uninstall_all` runs before that point.
    _write_owned_editable_python_wrapper(fake_bin / "python3")

    plugin_dir.mkdir(parents=True)
    for item in (".codex-plugin", "bin", "README.md"):
        source = REPO_ROOT / item
        (plugin_dir / item).symlink_to(source, target_is_directory=source.is_dir())
    (plugin_dir / "skills").mkdir()
    for skill in ("ui-reverse-engineering", "ui-capture", "visual-debug"):
        (plugin_dir / "skills" / skill).symlink_to(
            REPO_ROOT / "skills" / skill,
            target_is_directory=True,
        )
    (plugin_dir / "user-note.txt").write_text("keep me\n", encoding="utf-8")

    owned_cli = local_bin / "ui-clone"
    owned_cli.symlink_to(plugin_dir / "bin" / "ui-clone")

    shutil.copytree(
        REPO_ROOT / "skills" / "ui-reverse-engineering",
        agents_skills / "ui-reverse-engineering",
    )
    shutil.copytree(
        REPO_ROOT / "skills" / "ui-capture",
        agents_skills / "ui-capture",
    )
    conflicting_skill = agents_skills / "visual-debug"
    shutil.copytree(REPO_ROOT / "skills" / "visual-debug", conflicting_skill)

    marketplace = home / ".agents" / "plugins" / "marketplace.json"
    marketplace.parent.mkdir(parents=True)
    marketplace.write_text(
        json.dumps(
            {
                "name": "local",
                "interface": {"displayName": "Local Plugins"},
                "plugins": [
                    {
                        "name": "ui-clone-skills",
                        "source": {
                            "source": "local",
                            "path": "./plugins/ui-clone-skills",
                        },
                    },
                    {
                        "name": "ui-clone-skills",
                        "source": {"source": "local", "path": "./other/plugin"},
                    },
                    {"name": "unrelated", "source": {"source": "git", "url": "x"}},
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    marketplace.chmod(0o640)

    marker_dir = home / ".config" / "ui-clone-skills"
    marker_dir.mkdir(parents=True)
    (marker_dir / "root").write_text(f"{REPO_ROOT}\n", encoding="utf-8")
    legacy_claude_source = home / ".local" / "share" / "ui-clone-skills"
    _write_claude_plugin_source(legacy_claude_source)
    legacy_capture = legacy_claude_source / "skills" / "ui-capture"
    shutil.copytree(REPO_ROOT / "skills" / "ui-capture", legacy_capture)
    for path in (
        agents_skills / "ui-capture" / "references" / "detection.md",
        legacy_capture / "references" / "detection.md",
    ):
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\nlegacy installed version\n")
    known_marketplaces = home / ".claude" / "plugins" / "known_marketplaces.json"
    known_marketplaces.parent.mkdir(parents=True)
    known_marketplaces.write_text(
        json.dumps(
            {
                "voidmatcha": {
                    "source": {
                        "source": "directory",
                        "path": str(legacy_claude_source),
                    },
                    "installLocation": str(legacy_claude_source),
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(codex_home),
            "AGENTS_SKILLS_DIR": str(agents_skills),
            "UI_CLONE_LOCAL_BIN_DIR": str(local_bin),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )
    result = subprocess.run(
        ["bash", str(INSTALL_SH), "--uninstall"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert not owned_cli.is_symlink()
    assert not (agents_skills / "ui-reverse-engineering").exists()
    assert not (agents_skills / "ui-capture").exists()
    assert not conflicting_skill.exists()
    assert (plugin_dir / "user-note.txt").read_text() == "keep me\n"
    assert not (plugin_dir / ".codex-plugin").exists()
    assert not (plugin_dir / "bin").exists()
    assert not (plugin_dir / "README.md").exists()
    assert not (plugin_dir / "skills").exists()
    assert not (marker_dir / "root").exists()

    remaining_plugins = json.loads(marketplace.read_text())["plugins"]
    assert marketplace.stat().st_mode & 0o777 == 0o640
    assert [item["source"].get("path") for item in remaining_plugins] == [
        "./other/plugin",
        None,
    ]
    assert "codex plugin remove ui-clone-skills@local" in command_log.read_text()
    assert "python3 -m pip uninstall -y ui-clone-skills" in command_log.read_text()
    assert "claude plugin uninstall ui-clone-skills@voidmatcha" in command_log.read_text()
    assert "preserving user-owned path" in result.stdout


def test_uninstall_preserves_conflicting_cli_and_install_marker(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    local_bin = home / ".local" / "bin"
    marker_dir = home / ".config" / "ui-clone-skills"
    local_bin.mkdir(parents=True)
    marker_dir.mkdir(parents=True)
    cli = local_bin / "ui-clone"
    cli.write_text("#!/bin/sh\n", encoding="utf-8")
    marker = marker_dir / "root"
    marker.write_text("/another/checkout\n", encoding="utf-8")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(local_bin),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
        }
    )
    subprocess.run(
        ["bash", str(INSTALL_SH), "--uninstall"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert cli.read_text() == "#!/bin/sh\n"
    assert marker.read_text() == "/another/checkout\n"


def test_uninstall_preserves_non_owned_python_distributions(tmp_path: Path) -> None:
    cases = [
        (
            "non-editable",
            {"url": REPO_ROOT.as_uri(), "dir_info": {"editable": False}},
            "distribution is not editable",
        ),
        (
            "different-source",
            {
                "url": (tmp_path / "another-checkout").as_uri(),
                "dir_info": {"editable": True},
            },
            "editable source is",
        ),
    ]

    for name, direct_url, expected_warning in cases:
        case_dir = tmp_path / name
        home = case_dir / "home"
        fake_bin = case_dir / "bin"
        fake_site = case_dir / "site-packages"
        dist_info = fake_site / "ui_clone_skills-9.9.9.dist-info"
        fake_bin.mkdir(parents=True)
        dist_info.mkdir(parents=True)
        (dist_info / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: ui-clone-skills\nVersion: 9.9.9\n",
            encoding="utf-8",
        )
        (dist_info / "direct_url.json").write_text(
            json.dumps(direct_url) + "\n",
            encoding="utf-8",
        )
        command_log = case_dir / "commands.log"
        _write_python_wrapper(fake_bin / "python3")

        env = os.environ.copy()
        env.update(
            {
                "HOME": str(home),
                "CODEX_HOME": str(home / ".codex"),
                "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
                "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
                "COMMAND_LOG": str(command_log),
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "PYTHONPATH": str(fake_site),
            }
        )
        result = subprocess.run(
            ["bash", str(INSTALL_SH), "--uninstall"],
            cwd=case_dir,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )

        assert expected_warning in result.stdout
        assert not command_log.exists()


def test_codex_install_migrates_owned_direct_skills_and_preserves_edits(
    tmp_path: Path,
) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(INSTALL_SH, checkout / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", checkout / "pyproject.toml")
    shutil.copytree(REPO_ROOT / ".claude-plugin", checkout / ".claude-plugin")
    shutil.copytree(REPO_ROOT / ".codex-plugin", checkout / ".codex-plugin")
    shutil.copytree(REPO_ROOT / "skills", checkout / "skills")
    shutil.copytree(REPO_ROOT / "bin", checkout / "bin")
    shutil.copytree(REPO_ROOT / "hooks", checkout / "hooks")
    home = tmp_path / "home"
    agents_skills = home / ".agents" / "skills"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_codex(fake_bin / "codex")
    # A Codex-only install must not invoke a second host from the user's PATH.
    _write_executable(fake_bin / "claude", '#!/bin/sh\necho "unexpected-claude" >> "$COMMAND_LOG"\n')
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(agents_skills),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )

    skills = ("ui-reverse-engineering", "ui-capture", "visual-debug")
    receipt_skills = {}
    for skill in skills:
        installed = agents_skills / skill
        shutil.copytree(checkout / "skills" / skill, installed)
        receipt_skills[skill] = {
            "path": str(installed.resolve()),
            "sha256": _skill_tree_hash(installed),
            "source": str(checkout),
            "version": "0.8.13",
        }
    ownership = home / ".config" / "ui-clone-skills" / "public-skills.json"
    ownership.parent.mkdir(parents=True)
    ownership.write_text(
        json.dumps({"schemaVersion": 1, "skills": receipt_skills}, indent=2) + "\n",
        encoding="utf-8",
    )
    customized = agents_skills / "visual-debug"
    (customized / "user-notes.md").write_text("keep me\n", encoding="utf-8")
    result = subprocess.run(
        [
            "bash",
            str(checkout / "install.sh"),
            "--codex-only",
            "--no-deps",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "post-install edits" in result.stdout
    assert not (agents_skills / "ui-reverse-engineering").exists()
    assert not (agents_skills / "ui-capture").exists()
    assert (customized / "user-notes.md").read_text(encoding="utf-8") == "keep me\n"
    remaining = json.loads(ownership.read_text(encoding="utf-8"))["skills"]
    assert set(remaining) == {"visual-debug"}
    assert "unexpected-claude" not in command_log.read_text()


def test_legacy_skill_history_removes_untouched_and_preserves_unknown(
    tmp_path: Path,
) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(INSTALL_SH, checkout / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", checkout / "pyproject.toml")
    shutil.copytree(REPO_ROOT / ".claude-plugin", checkout / ".claude-plugin")
    shutil.copytree(REPO_ROOT / ".codex-plugin", checkout / ".codex-plugin")
    shutil.copytree(REPO_ROOT / "skills", checkout / "skills")
    shutil.copytree(REPO_ROOT / "bin", checkout / "bin")
    # hooks/hooks.json is the file that decides whether the installed plugin
    # has any hooks at all; the installer refuses a source without it.
    shutil.copytree(REPO_ROOT / "hooks", checkout / "hooks")
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    subprocess.run(
        ["git", "-C", str(checkout), "config", "user.email", "test@example.com"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(checkout), "config", "user.name", "Test"],
        check=True,
    )
    subprocess.run(["git", "-C", str(checkout), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(checkout), "commit", "-qm", "version N"],
        check=True,
    )

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_codex(fake_bin / "codex")
    _write_executable(
        fake_bin / "claude",
        '#!/usr/bin/env bash\nprintf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )

    def environment(home: Path) -> dict[str, str]:
        env = os.environ.copy()
        env.update(
                {
                    "HOME": str(home),
                    "CODEX_HOME": str(home / ".codex"),
                    "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
                "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
                "COMMAND_LOG": str(command_log),
                "PATH": f"{fake_bin}:{env['PATH']}",
            }
        )
        return env

    legacy_home = tmp_path / "legacy-home"
    legacy_env = environment(legacy_home)
    shutil.copytree(
        checkout / "skills" / "ui-capture",
        legacy_home / ".agents" / "skills" / "ui-capture",
    )
    with (checkout / "skills" / "ui-capture" / "references" / "detection.md").open(
        "a", encoding="utf-8"
    ) as handle:
        handle.write("\nsource version N+1\n")
    subprocess.run(["git", "-C", str(checkout), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(checkout), "commit", "-qm", "version N+1"],
        check=True,
    )
    subprocess.run(
        [
            "bash",
            str(checkout / "install.sh"),
            "--codex-only",
            "--no-deps",
        ],
        cwd=tmp_path,
        env=legacy_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert not (legacy_home / ".agents" / "skills" / "ui-capture").exists()

    unknown_home = tmp_path / "unknown-home"
    unknown_env = environment(unknown_home)
    shutil.copytree(
        checkout / "skills" / "ui-capture",
        unknown_home / ".agents" / "skills" / "ui-capture",
    )
    customized = unknown_home / ".agents" / "skills" / "ui-capture"
    (customized / "user-notes.md").write_text("keep me\n", encoding="utf-8")
    result = subprocess.run(
        [
            "bash",
            str(checkout / "install.sh"),
            "--codex-only",
            "--no-deps",
        ],
        cwd=tmp_path,
        env=unknown_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "preserving unowned direct skill" in result.stdout
    assert (customized / "user-notes.md").read_text(encoding="utf-8") == "keep me\n"


def test_marketplace_rewrite_is_atomic_and_preserves_permissions(
    tmp_path: Path,
) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(INSTALL_SH, checkout / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", checkout / "pyproject.toml")
    shutil.copytree(REPO_ROOT / ".claude-plugin", checkout / ".claude-plugin")
    shutil.copytree(REPO_ROOT / ".codex-plugin", checkout / ".codex-plugin")
    shutil.copytree(REPO_ROOT / "skills", checkout / "skills")
    shutil.copytree(REPO_ROOT / "bin", checkout / "bin")
    # hooks/hooks.json is the file that decides whether the installed plugin
    # has any hooks at all; the installer refuses a source without it.
    shutil.copytree(REPO_ROOT / "hooks", checkout / "hooks")

    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_codex(fake_bin / "codex")
    marketplace = home / ".agents" / "plugins" / "marketplace.json"
    marketplace.parent.mkdir(parents=True)
    original = {
        "name": "local",
        "plugins": [{"name": "unrelated", "source": {"source": "git", "url": "x"}}],
    }
    marketplace.write_text(json.dumps(original, indent=2) + "\n", encoding="utf-8")
    marketplace.chmod(0o640)
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )

    subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--codex-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    installed = json.loads(marketplace.read_text(encoding="utf-8"))
    assert [item["name"] for item in installed["plugins"]] == [
        "unrelated",
        "ui-clone-skills",
    ]
    assert marketplace.stat().st_mode & 0o777 == 0o640

    marketplace.write_text(json.dumps(original, indent=2) + "\n", encoding="utf-8")
    marketplace.chmod(0o640)
    marketplace.parent.chmod(0o500)
    try:
        result = subprocess.run(
            ["bash", str(checkout / "install.sh"), "--no-deps", "--codex-only"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
        )
    finally:
        marketplace.parent.chmod(0o700)

    assert result.returncode != 0
    assert json.loads(marketplace.read_text(encoding="utf-8")) == original
    assert marketplace.stat().st_mode & 0o777 == 0o640


def test_marketplace_symlink_survives_install_and_uninstall(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(INSTALL_SH, checkout / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", checkout / "pyproject.toml")
    shutil.copytree(REPO_ROOT / ".claude-plugin", checkout / ".claude-plugin")
    shutil.copytree(REPO_ROOT / ".codex-plugin", checkout / ".codex-plugin")
    shutil.copytree(REPO_ROOT / "skills", checkout / "skills")
    shutil.copytree(REPO_ROOT / "bin", checkout / "bin")
    # hooks/hooks.json is the file that decides whether the installed plugin
    # has any hooks at all; the installer refuses a source without it.
    shutil.copytree(REPO_ROOT / "hooks", checkout / "hooks")

    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_codex(fake_bin / "codex")

    marketplace = home / ".agents" / "plugins" / "marketplace.json"
    marketplace.parent.mkdir(parents=True)
    target = tmp_path / "shared" / "marketplace.json"
    target.parent.mkdir()
    unrelated = {
        "name": "unrelated",
        "source": {"source": "git", "url": "https://example.test/plugin.git"},
    }
    target.write_text(
        json.dumps({"name": "local", "plugins": [unrelated]}, indent=2) + "\n",
        encoding="utf-8",
    )
    target.chmod(0o640)
    marketplace.symlink_to(target)

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )

    subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--codex-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert marketplace.is_symlink()
    assert marketplace.resolve() == target.resolve()
    installed = json.loads(target.read_text(encoding="utf-8"))
    assert [item["name"] for item in installed["plugins"]] == [
        "unrelated",
        "ui-clone-skills",
    ]
    assert target.stat().st_mode & 0o777 == 0o640

    subprocess.run(
        ["bash", str(checkout / "install.sh"), "--uninstall"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert marketplace.is_symlink()
    assert marketplace.resolve() == target.resolve()
    uninstalled = json.loads(target.read_text(encoding="utf-8"))
    assert uninstalled["plugins"] == [unrelated]
    assert target.stat().st_mode & 0o777 == 0o640


def test_marketplace_broken_symlink_install_fails_closed(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(INSTALL_SH, checkout / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", checkout / "pyproject.toml")
    shutil.copytree(REPO_ROOT / ".claude-plugin", checkout / ".claude-plugin")
    shutil.copytree(REPO_ROOT / "skills", checkout / "skills")
    shutil.copytree(REPO_ROOT / "bin", checkout / "bin")
    # hooks/hooks.json is the file that decides whether the installed plugin
    # has any hooks at all; the installer refuses a source without it.
    shutil.copytree(REPO_ROOT / "hooks", checkout / "hooks")

    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_executable(
        fake_bin / "codex",
        '#!/usr/bin/env bash\nprintf "codex %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )
    marketplace = home / ".agents" / "plugins" / "marketplace.json"
    marketplace.parent.mkdir(parents=True)
    missing_target = tmp_path / "missing" / "marketplace.json"
    marketplace.symlink_to(missing_target)
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--codex-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert marketplace.is_symlink()
    assert os.readlink(marketplace) == str(missing_target)
    assert not missing_target.exists()


def test_claude_install_refreshes_recognized_known_marketplace_source(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    old_source = home / ".local" / "share" / "ui-clone-skills"
    _write_claude_plugin_source(old_source)
    known_marketplaces = home / ".claude" / "plugins" / "known_marketplaces.json"
    known_marketplaces.parent.mkdir(parents=True)
    known_marketplaces.write_text(
        json.dumps(
            {
                "voidmatcha": {
                    "source": {"source": "directory", "path": str(old_source)},
                    "installLocation": str(old_source),
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_executable(
        fake_bin / "claude",
        '#!/usr/bin/env bash\nprintf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )
    _write_python_wrapper(fake_bin / "python3")

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )
    subprocess.run(
        ["bash", str(INSTALL_SH), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    commands = command_log.read_text(encoding="utf-8")
    remove = "claude plugin marketplace remove voidmatcha"
    add = (
        f"claude plugin marketplace add {home / '.local' / 'share' / 'ui-clone-skills-claude-src'}"
    )
    assert remove in commands
    assert add in commands
    assert commands.index(remove) < commands.index(add)


def test_uninstall_removes_recognized_legacy_projection_symlink(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    old_source = home / ".local" / "share" / "ui-clone-skills"
    _write_claude_plugin_source(old_source)
    plugin_dir = home / "plugins" / "ui-clone-skills"
    plugin_dir.parent.mkdir(parents=True)
    plugin_dir.symlink_to(old_source, target_is_directory=True)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
        }
    )
    subprocess.run(
        ["bash", str(INSTALL_SH), "--uninstall"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert not plugin_dir.is_symlink()
    assert (old_source / ".claude-plugin" / "plugin.json").is_file()


def test_uninstall_cleans_up_legacy_bare_codex_symlink(
    tmp_path: Path,
) -> None:
    """fable-20260910 (Codex dev-hook parity review, finding 6).

    CODEX_PLUGIN_PROJECTION_ITEMS no longer contains the bare ".codex" so a
    maintainer-local ".codex/hooks.json" can never be projected. The uninstall
    still cleans a pre-existing install whose $CODEX_PLUGIN_DIR/.codex is
    itself a whole-directory symlink.
    """
    home = tmp_path / "home"
    plugin_dir = home / "plugins" / "ui-clone-skills"
    plugin_dir.mkdir(parents=True)
    # Legacy state (a): .codex itself is a whole-directory symlink, as it
    # would be from an install predating the CODEX_PLUGIN_PROJECTION_ITEMS
    # narrowing.
    (plugin_dir / ".codex").symlink_to(REPO_ROOT / ".codex", target_is_directory=True)

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
        }
    )
    result = subprocess.run(
        ["bash", str(INSTALL_SH), "--uninstall"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (plugin_dir / ".codex").exists()
    assert "removed legacy projection symlink" in result.stdout
    assert not plugin_dir.exists(), (
        "the now-empty plugin_dir must be fully removed, not left behind "
        f"with a 'preserving user-owned path' warning: {result.stdout}"
    )
    assert f"preserving user-owned path: {plugin_dir}" not in result.stdout


def test_claude_legacy_settings_fallback_and_conflict_preservation(
    tmp_path: Path,
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_executable(
        fake_bin / "claude",
        '#!/usr/bin/env bash\nprintf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )
    _write_python_wrapper(fake_bin / "python3")

    legacy_home = tmp_path / "legacy-home"
    legacy_source = legacy_home / ".local" / "share" / "ui-clone-skills"
    _write_claude_plugin_source(legacy_source)
    legacy_settings = legacy_home / ".claude" / "settings.json"
    legacy_settings.parent.mkdir(parents=True)
    legacy_settings.write_text(
        json.dumps(
            {
                "extraKnownMarketplaces": {
                    "voidmatcha": {
                        "source": {
                            "source": "directory",
                            "path": str(legacy_source),
                        }
                    }
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    legacy_log = tmp_path / "legacy.log"
    legacy_env = os.environ.copy()
    legacy_env.update(
        {
            "HOME": str(legacy_home),
            "CODEX_HOME": str(legacy_home / ".codex"),
            "AGENTS_SKILLS_DIR": str(legacy_home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(legacy_home / ".local" / "bin"),
            "COMMAND_LOG": str(legacy_log),
            "PATH": f"{fake_bin}:{legacy_env['PATH']}",
        }
    )
    subprocess.run(
        ["bash", str(INSTALL_SH), "--uninstall"],
        cwd=tmp_path,
        env=legacy_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "claude plugin uninstall ui-clone-skills@voidmatcha" in legacy_log.read_text()
    assert "claude plugin marketplace remove voidmatcha" in legacy_log.read_text()

    conflict_home = tmp_path / "conflict-home"
    conflict_source = conflict_home / "marketplace"
    conflict_plugin = conflict_source / ".claude-plugin"
    conflict_plugin.mkdir(parents=True)
    (conflict_plugin / "plugin.json").write_text(
        json.dumps({"name": "another-plugin"}) + "\n",
        encoding="utf-8",
    )
    (conflict_plugin / "marketplace.json").write_text(
        json.dumps({"name": "voidmatcha", "plugins": [{"name": "another-plugin"}]}) + "\n",
        encoding="utf-8",
    )
    known = conflict_home / ".claude" / "plugins" / "known_marketplaces.json"
    known.parent.mkdir(parents=True)
    known.write_text(
        json.dumps(
            {
                "voidmatcha": {
                    "source": {
                        "source": "directory",
                        "path": str(conflict_source),
                    }
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    conflict_log = tmp_path / "conflict.log"
    conflict_env = os.environ.copy()
    conflict_env.update(
        {
            "HOME": str(conflict_home),
            "AGENTS_SKILLS_DIR": str(conflict_home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(conflict_home / ".local" / "bin"),
            "COMMAND_LOG": str(conflict_log),
            "PATH": f"{fake_bin}:{conflict_env['PATH']}",
        }
    )
    result = subprocess.run(
        ["bash", str(INSTALL_SH), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=conflict_env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    assert "not a validated ui-clone-skills source" in result.stderr
    assert not conflict_log.exists()


def test_uninstall_cleans_hooks_without_uv_and_is_fail_closed_on_codex_failure(
    tmp_path: Path,
) -> None:
    for name, with_hooks, codex_exit, expected_rc in (
        ("missing-uv", True, 0, 0),
        ("codex-failure", False, 1, 1),
    ):
        case_dir = tmp_path / name
        home = case_dir / "home"
        fake_bin = case_dir / "bin"
        fake_bin.mkdir(parents=True)
        command_log = case_dir / "commands.log"
        _write_python_wrapper(fake_bin / "python3")
        _write_executable(
            fake_bin / "codex",
            f"""#!/usr/bin/env bash
printf "codex %s\\n" "$*" >> "$COMMAND_LOG"
if [ "$1 $2" = "plugin remove" ]; then exit {codex_exit}; fi
exit 0
""",
        )

        marketplace = home / ".agents" / "plugins" / "marketplace.json"
        marketplace.parent.mkdir(parents=True)
        marketplace.write_text(
            json.dumps(
                {
                    "name": "local",
                    "plugins": [
                        {
                            "name": "ui-clone-skills",
                            "source": {
                                "source": "local",
                                "path": "./plugins/ui-clone-skills",
                            },
                        }
                    ],
                }
            )
            + "\n",
            encoding="utf-8",
        )
        marker = home / ".config" / "ui-clone-skills" / "root"
        marker.parent.mkdir(parents=True)
        marker.write_text(f"{REPO_ROOT}\n", encoding="utf-8")
        codex_config = home / ".codex" / "config.toml"
        codex_config.parent.mkdir(parents=True, exist_ok=True)
        codex_config.write_text(
            '[plugins."ui-clone-skills@local"]\nenabled = true\n',
            encoding="utf-8",
        )
        if with_hooks:
            hooks = home / ".codex" / "hooks.json"
            hooks.parent.mkdir(parents=True, exist_ok=True)
            hooks.write_text(
                '{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": '
                '[{"type": "command", "command": '
                '"python -m ui_clone.hooks.pretool"}]}]}}\n',
                encoding="utf-8",
            )

        env = os.environ.copy()
        env.update(
            {
                "HOME": str(home),
                "CODEX_HOME": str(home / ".codex"),
                "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
                "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
                "COMMAND_LOG": str(command_log),
                "PATH": f"{fake_bin}:/usr/bin:/bin",
            }
        )
        result = subprocess.run(
            ["bash", str(INSTALL_SH), "--uninstall"],
            cwd=case_dir,
            env=env,
            capture_output=True,
            text=True,
        )

        assert result.returncode == expected_rc
        if expected_rc == 0:
            assert "Uninstall complete." in result.stdout
            cleaned = json.loads((home / ".codex" / "hooks.json").read_text(encoding="utf-8"))
            assert cleaned == {"hooks": {}}
        else:
            assert "Uninstall incomplete" in result.stdout
            assert "Uninstall complete." not in result.stdout
            assert marker.is_file()
            plugins = json.loads(marketplace.read_text(encoding="utf-8"))["plugins"]
            assert [item["name"] for item in plugins] == ["ui-clone-skills"]
            assert codex_config.read_text(encoding="utf-8") == (
                '[plugins."ui-clone-skills@local"]\nenabled = true\n'
            )


def test_uninstall_removes_exact_stale_claude_marketplace(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    missing_source = home / ".local" / "share" / "ui-clone-skills"
    known = home / ".claude" / "plugins" / "known_marketplaces.json"
    known.parent.mkdir(parents=True)
    known.write_text(
        json.dumps(
            {
                "unrelated": {
                    "source": {
                        "source": "directory",
                        "path": str(home / "unrelated"),
                    }
                },
                "voidmatcha": {
                    "source": {
                        "source": "directory",
                        "path": str(missing_source),
                    },
                    "installLocation": str(missing_source),
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_executable(
        fake_bin / "claude",
        '#!/usr/bin/env bash\nprintf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
        }
    )
    subprocess.run(
        ["bash", str(INSTALL_SH), "--uninstall"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    commands = command_log.read_text(encoding="utf-8")
    assert "claude plugin uninstall ui-clone-skills@voidmatcha" in commands
    assert "claude plugin marketplace remove voidmatcha" in commands
    assert "unrelated" in json.loads(known.read_text(encoding="utf-8"))


def test_claude_marketplace_source_is_self_contained_real_files(tmp_path: Path) -> None:
    """The directory registered as the Claude marketplace must contain real
    files, not symlinks into the checkout.

    `claude plugin install` copies the marketplace source into
    ~/.claude/plugins/cache/<owner>/<plugin>/<version> WITHOUT following
    symlinks. A symlinked source therefore caches as an empty shell: no
    hooks.json, no skills, so every session whose cwd is outside the checkout
    loads nothing. Measured on the live machine before this test existed: the
    0.7.24 cache directory held 0 files and one empty skills/ dir, while
    `claude plugin list` reported the plugin installed and enabled.

    Do NOT try to verify this by asking a `claude -p` session to name its
    available skills. That reports none even when the plugin loads correctly,
    so it cannot distinguish the two states — it was tried, and it agreed with
    itself both before and after the fix. The observables that do work are the
    cached file count and a hook side effect on disk (a `pre_bash` browse crumb
    from an out-of-repo session).
    """
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(INSTALL_SH, checkout / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", checkout / "pyproject.toml")
    for item in (".claude-plugin", "skills", "bin", "hooks"):
        shutil.copytree(REPO_ROOT / item, checkout / item, symlinks=True)

    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_executable(
        fake_bin / "claude",
        '#!/usr/bin/env bash\nprintf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )

    subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    logged = command_log.read_text(encoding="utf-8")
    match = re.search(r"^claude plugin marketplace add (\S+)$", logged, re.MULTILINE)
    assert match is not None, f"no marketplace add logged; got:\n{logged}"
    source = Path(match.group(1))
    assert source.is_dir(), f"registered marketplace source does not exist: {source}"

    links = [p for p in source.rglob("*") if p.is_symlink()]
    assert links == [], (
        "the Claude marketplace source must contain zero symlinks — the host "
        f"caches it without following them; found: {[str(p) for p in links[:5]]}"
    )

    hooks_json = source / "hooks" / "hooks.json"
    assert hooks_json.is_file() and not hooks_json.is_symlink(), (
        f"hooks.json must be a real file in the marketplace source: {hooks_json}"
    )
    assert json.loads(hooks_json.read_text(encoding="utf-8"))

    skills = sorted(p.name for p in (source / "skills").iterdir())
    assert skills == ["ui-capture", "ui-reverse-engineering", "visual-debug"], (
        f"marketplace source must ship exactly the public skills; got {skills}"
    )
    for name in skills:
        assert (source / "skills" / name / "SKILL.md").is_file(), (
            f"public skill {name} must carry a real SKILL.md in the source"
        )
    assert not (home / ".agents" / "skills").exists(), (
        "Claude installation must not create a separate Codex skill surface"
    )


def test_claude_install_removes_only_owned_legacy_skill_shadows(tmp_path: Path) -> None:
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")

    legacy = home / ".claude" / "skills"
    legacy.mkdir(parents=True)
    (legacy / "ui-capture").symlink_to(checkout / "skills" / "ui-capture")
    user_owned = legacy / "visual-debug"
    user_owned.mkdir()
    (user_owned / "SKILL.md").write_text("user owned\n", encoding="utf-8")

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=_claude_probe_env(tmp_path, home, fake_bin, log),
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert not (legacy / "ui-capture").exists()
    assert user_owned.is_dir()
    assert (user_owned / "SKILL.md").read_text(encoding="utf-8") == "user owned\n"
    assert not (home / ".agents" / "skills").exists(), (
        "Claude installation must not create a separate Codex skill surface"
    )


def test_codex_no_marketplace_preserves_legacy_skill_shadows(tmp_path: Path) -> None:
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")

    legacy = home / ".codex" / "skills"
    legacy.mkdir(parents=True)
    (legacy / "ui-capture").symlink_to(checkout / "skills" / "ui-capture")
    user_owned = legacy / "visual-debug"
    user_owned.mkdir()
    (user_owned / "SKILL.md").write_text("user owned\n", encoding="utf-8")

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )
    result = subprocess.run(
        [
            "bash",
            str(checkout / "install.sh"),
            "--codex-only",
            "--no-deps",
            "--no-marketplace",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert (legacy / "ui-capture").is_symlink()
    assert user_owned.is_dir()
    assert (user_owned / "SKILL.md").read_text(encoding="utf-8") == "user owned\n"
    assert not (home / ".agents" / "skills").exists(), (
        "Codex installation must expose skills only through the plugin cache"
    )


@pytest.mark.parametrize(
    ("populate", "add_exit", "expected_error"),
    [
        (False, 0, "differs from the staged source"),
        (True, 7, "plugin install did not complete"),
    ],
)
def test_codex_delivery_failure_preserves_legacy_skills(
    tmp_path: Path, populate: bool, add_exit: int, expected_error: str
) -> None:
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_codex(
        fake_bin / "codex", populate=populate, add_exit=add_exit, listed=not populate
    )

    legacy = home / ".codex" / "skills"
    legacy.mkdir(parents=True)
    shadow = legacy / "ui-capture"
    shadow.symlink_to(REPO_ROOT / "skills" / "ui-capture")

    if not populate:
        version = json.loads(
            (REPO_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
        )["version"]
        cache = home / ".codex" / "plugins" / "cache" / "local" / "ui-clone-skills" / version
        (cache / ".codex-plugin").mkdir(parents=True)
        (cache / ".codex-plugin" / "plugin.json").write_text("{}\n", encoding="utf-8")

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "UI_CLONE_PYTHON_CANDIDATES": "/bin/false",
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )
    result = subprocess.run(
        ["bash", str(INSTALL_SH), "--codex-only", "--no-deps"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert expected_error in result.stdout + result.stderr
    assert shadow.is_symlink(), "failed delivery must preserve the last working skill surface"


def test_codex_verified_delivery_then_migrates_legacy_skills(tmp_path: Path) -> None:
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_codex(fake_bin / "codex", runtime_extra=True)

    legacy = home / ".codex" / "skills"
    legacy.mkdir(parents=True)
    shadow = legacy / "ui-capture"
    shadow.symlink_to(REPO_ROOT / "skills" / "ui-capture")
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "UI_CLONE_PYTHON_CANDIDATES": "/bin/false",
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )
    result = subprocess.run(
        ["bash", str(INSTALL_SH), "--codex-only", "--no-deps"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "content-matched" in result.stdout
    assert not shadow.exists()


def test_reinstall_refreshes_an_already_installed_claude_plugin(tmp_path: Path) -> None:
    """An install over an existing install must refresh the host's copy.

    The host caches the plugin per version under
    ~/.claude/plugins/cache/<owner>/<plugin>/<version>, so 'already in
    `plugin list`' does not mean 'up to date' — it means the cache exists. When
    the installer treats that as nothing-to-do, every content change after the
    first install ships to a stale cache. The refresh is `plugin update`, not
    uninstall+install: uninstall rewrites enabledPlugins in settings.json, and
    a failure between the two steps leaves no plugin at all where a stale one
    stood.
    """
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(INSTALL_SH, checkout / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", checkout / "pyproject.toml")
    for item in (".claude-plugin", "skills", "bin", "hooks"):
        shutil.copytree(REPO_ROOT / item, checkout / item, symlinks=True)

    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    command_log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    # Reports the plugin as already installed, the way a second run sees it.
    _write_executable(
        fake_bin / "claude",
        "#!/usr/bin/env bash\n"
        'printf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n'
        'if [ "$1" = "plugin" ] && [ "$2" = "list" ]; then\n'
        '  printf "  ui-clone-skills@voidmatcha\\n"\n'
        "fi\n",
    )
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(command_log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )

    subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    logged = command_log.read_text(encoding="utf-8")
    assert "plugin update ui-clone-skills@voidmatcha" in logged, (
        f"an already-installed plugin must be refreshed via `plugin update`; got:\n{logged}"
    )
    assert "plugin uninstall" not in logged, (
        "refresh must not go through uninstall — a mid-failure leaves the user "
        f"with no plugin where a stale one stood; got:\n{logged}"
    )


def _write_cache_faking_claude(path: Path, *, populate: bool) -> None:
    """A `claude` stub that mimics the host's install step.

    The real CLI copies the marketplace source into
    ~/.claude/plugins/cache/<marketplace>/<plugin>/<version>. `populate=False`
    reproduces the observed failure: the version directory is created but the
    copy lands nothing, because the source was symlinks.
    """
    copy = 'cp -R "$src"/. "$dst"/\n' if populate else "# deliberately leaves the cache dir empty\n"
    _write_executable(
        path,
        "#!/usr/bin/env bash\n"
        'printf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n'
        'if [ "$1" = "plugin" ] && [ "$2" = "marketplace" ] && [ "$3" = "add" ]; then\n'
        '  printf "%s" "$4" > "$HOME/.fake-marketplace-src"\n'
        "fi\n"
        'if [ "$1" = "plugin" ] && [ "$2" = "install" ]; then\n'
        '  src="$(cat "$HOME/.fake-marketplace-src")"\n'
        '  ver="$(sed -n \'s/.*"version": "\\([^"]*\\)".*/\\1/p\' "$src/.claude-plugin/plugin.json" | head -1)"\n'
        '  dst="$HOME/.claude/plugins/cache/voidmatcha/ui-clone-skills/$ver"\n'
        '  mkdir -p "$dst"\n'
        f"  {copy}"
        "fi\n",
    )


def _claude_probe_env(tmp_path: Path, home: Path, fake_bin: Path, log: Path) -> dict:
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "AGENTS_SKILLS_DIR": str(home / ".agents" / "skills"),
            "UI_CLONE_LOCAL_BIN_DIR": str(home / ".local" / "bin"),
            "COMMAND_LOG": str(log),
            "PATH": f"{fake_bin}:{env['PATH']}",
        }
    )
    env.pop("CLAUDE_CONFIG_DIR", None)
    return env


def _probe_checkout(tmp_path: Path) -> Path:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(INSTALL_SH, checkout / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", checkout / "pyproject.toml")
    shutil.copy2(REPO_ROOT / "uv.lock", checkout / "uv.lock")
    for item in (".claude-plugin", "skills", "bin", "hooks", "ui_clone"):
        shutil.copytree(REPO_ROOT / item, checkout / item, symlinks=True)
    return checkout


def test_install_fails_when_the_host_caches_the_plugin_without_its_hooks(
    tmp_path: Path,
) -> None:
    """The exact incident, as an install-time failure.

    Version 0.7.24 installed 'successfully' while its cache directory held zero
    files, so every session outside the checkout ran with no hooks and no
    skills for weeks. Nothing in the install output said so. An install that
    delivers an empty plugin must fail loudly.
    """
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=False)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=_claude_probe_env(tmp_path, home, fake_bin, log),
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0, (
        "an install that cached an empty plugin must not report success\n"
        f"stdout:\n{result.stdout[-2000:]}"
    )
    combined = result.stdout + result.stderr
    assert "hooks" in combined and "cache" in combined.lower(), (
        f"the failure must name the empty cache; got:\n{combined[-2000:]}"
    )


def test_install_runs_an_installed_hook_from_the_host_cache(tmp_path: Path) -> None:
    """Counting cached files is not enough — hooks load by directory
    convention, with no manifest field to verify. The installer must actually
    run one the way the host does and require it to succeed."""
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    uv_log = tmp_path / "uv.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(
        fake_bin / "uv",
        '#!/usr/bin/env bash\nprintf "uv %s\\n" "$*" >> "$UV_LOG"\nexit 0\n',
    )
    env = _claude_probe_env(tmp_path, home, fake_bin, log)
    env["UV_LOG"] = str(uv_log)

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"stdout:\n{result.stdout[-2000:]}\nstderr:\n{result.stderr[-2000:]}"
    )

    assert uv_log.is_file(), "the installer never executed a hook from the cache"
    invocations = uv_log.read_text(encoding="utf-8")
    cache = home / ".claude" / "plugins" / "cache" / "voidmatcha" / "ui-clone-skills"
    assert "ui_clone.hooks.default_done" in invocations, (
        f"probe must run a real hook module; got:\n{invocations}"
    )
    assert str(cache) in invocations, (
        f"probe must run the hook from the host cache, not the checkout; got:\n{invocations}"
    )


@pytest.mark.parametrize(
    ("cache_relative", "detects_staleness"),
    [
        ("skills/ui-capture/SKILL.md", True),
        ("ui_clone/removed_module.py", True),
        ("skills/removed-skill/SKILL.md", True),
        (".venv/lib/python/site-packages/runtime.py", False),
        ("ui_clone/__pycache__/runtime.cpython-313.pyc", False),
        (".host-install-metadata.json", False),
    ],
)
def test_install_self_heals_stale_same_version_claude_cache(
    tmp_path: Path, cache_relative: str, detects_staleness: bool
) -> None:
    """A same-version cache directory holding immutable stale bytes (the
    known `claude plugin update` bug this whole probe exists to catch) must
    not be silently reported as refreshed. install.sh's recovery — evict the
    exact version-keyed cache directory, then fall back to a raw `plugin
    install` — must self-heal it into a clean, successful install rather
    than requiring a human to bump all six version files."""
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")

    version = json.loads((checkout / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))[
        "version"
    ]
    cache_dir = home / ".claude" / "plugins" / "cache" / "voidmatcha" / "ui-clone-skills" / version
    cache_file = cache_dir / cache_relative

    first = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=_claude_probe_env(tmp_path, home, fake_bin, log),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert first.returncode == 0, first.stdout + first.stderr

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text("stale same-version bytes\n", encoding="utf-8")
    # Reports the plugin as already installed (forcing install.sh down the
    # `plugin update` path, where the staleness bug lives) but — like the
    # real bug — `update` itself is unimplemented here, a no-op that leaves
    # the stale byte in place. `plugin install` IS implemented (re-copies
    # from the recorded marketplace source), simulating that a raw install
    # reliably re-populates a cache directory the way `update` does not —
    # the fallback install.sh's recovery now depends on.
    _write_executable(
        fake_bin / "claude",
        "#!/usr/bin/env bash\n"
        'printf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n'
        'if [ "$1" = "plugin" ] && [ "$2" = "list" ]; then\n'
        '  printf "  ui-clone-skills@voidmatcha\\n"\n'
        "fi\n"
        'if [ "$1" = "plugin" ] && [ "$2" = "install" ]; then\n'
        '  src="$(cat "$HOME/.fake-marketplace-src")"\n'
        '  dst="$HOME/.claude/plugins/cache/voidmatcha/ui-clone-skills/' + version + '"\n'
        '  mkdir -p "$dst"\n'
        '  cp -R "$src"/. "$dst"/\n'
        "fi\n",
    )
    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=_claude_probe_env(tmp_path, home, fake_bin, log),
        capture_output=True,
        text=True,
        timeout=30,
    )

    combined = result.stdout + result.stderr
    assert result.returncode == 0, combined
    if detects_staleness:
        assert "Detected stale cached bytes" in combined, combined
        # A recovered "changed" file has new (real) content; a recovered
        # "unexpected" file (removed from the real source entirely) is gone.
        assert (
            not cache_file.exists()
            or cache_file.read_text(encoding="utf-8") != "stale same-version bytes\n"
        )
    else:
        # Not a real source file (runtime/build residue or host metadata) —
        # the probe must not flag it, and the corrupted extra file is left
        # alone (no eviction triggered) rather than silently deleted.
        assert "Detected stale cached bytes" not in combined, combined
        assert cache_file.read_text(encoding="utf-8") == "stale same-version bytes\n"


def test_install_refuses_a_claude_source_that_resolves_inside_the_checkout(
    tmp_path: Path,
) -> None:
    """Staging must never land inside the repo, even via a symlinked parent.

    Observed live: `~/.local/share/ui-clone-skills` was a symlink to the
    checkout, left by an earlier curl-pipe install whose INSTALL_DIR defaults
    there. The staging path resolved to <repo>/claude-src, so the installer
    copied 5860 files into the working tree — untracked and not gitignored —
    and aimed its `rm -rf` at a path inside the repo. Refusing only the repo
    ROOT is not enough; any descendant is equally wrong.
    """
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_executable(
        fake_bin / "claude",
        '#!/usr/bin/env bash\nprintf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n',
    )
    env = _claude_probe_env(tmp_path, home, fake_bin, log)
    # A symlinked parent is how this happens in the wild; point straight at a
    # descendant of the checkout to assert the property directly.
    env["UI_CLONE_CLAUDE_SRC_DIR"] = str(checkout / "claude-src")

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0, (
        f"staging inside the checkout must fail the install\nstdout:\n{result.stdout[-1500:]}"
    )
    assert not (checkout / "claude-src").exists(), (
        "the installer must not leave a staged copy inside the working tree"
    )


def test_install_prunes_superseded_cache_versions(tmp_path: Path) -> None:
    """A verified install reclaims cache directories nothing points at.

    The host caches the plugin per version under
    ~/.claude/plugins/cache/<marketplace>/<plugin>/<version>, and the hook
    probe materialises a ~220MB uv venv inside the live one. Nothing reclaims
    superseded versions, so a few releases reach multiple GB. Only versions
    absent from installed_plugins.json are removed — the live installPath is
    read from the host's own record rather than guessed.
    """
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")

    cache = home / ".claude" / "plugins" / "cache" / "voidmatcha" / "ui-clone-skills"
    stale = cache / "0.7.1"
    stale.mkdir(parents=True)
    (stale / "filler.txt").write_text("superseded\n", encoding="utf-8")
    # An unrelated plugin's cache must never be touched.
    other = home / ".claude" / "plugins" / "cache" / "someone-else" / "other-plugin" / "1.0.0"
    other.mkdir(parents=True)
    (other / "keep.txt").write_text("not ours\n", encoding="utf-8")

    version = json.loads((checkout / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))[
        "version"
    ]
    installed = home / ".claude" / "plugins" / "installed_plugins.json"
    installed.parent.mkdir(parents=True, exist_ok=True)
    installed.write_text(
        json.dumps(
            {
                "plugins": {
                    "ui-clone-skills@voidmatcha": [
                        {
                            "scope": "user",
                            "version": version,
                            "installPath": str(cache / version),
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=_claude_probe_env(tmp_path, home, fake_bin, log),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    assert not stale.exists(), "superseded cache version must be reclaimed"
    assert (cache / version).is_dir(), "the installed version must survive"
    assert other.is_dir(), "another plugin's cache must never be touched"


def test_install_never_reclaims_the_version_it_just_verified(tmp_path: Path) -> None:
    """The prune reads the live set from installed_plugins.json alone, so a host
    record that still names only the PREVIOUS version authorises deleting the
    directory the delivery probe just ran a hook out of. `claude plugin update`
    is warn-and-continue, so a half-applied update — new version copied into
    cache, record not yet rewritten — reaches the prune with exactly that
    shape, and the installer then reports both "delivery probe passed" and
    "reclaimed 1 superseded version" about the same directory. The manifest
    version is verified evidence and must survive regardless of the record."""
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")

    cache = home / ".claude" / "plugins" / "cache" / "voidmatcha" / "ui-clone-skills"
    version = json.loads((checkout / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))[
        "version"
    ]
    # The host record lags: it still names only the previous version.
    previous = cache / "0.7.1"
    previous.mkdir(parents=True)
    (previous / "filler.txt").write_text("previous\n", encoding="utf-8")
    installed = home / ".claude" / "plugins" / "installed_plugins.json"
    installed.parent.mkdir(parents=True, exist_ok=True)
    installed.write_text(
        json.dumps(
            {
                "plugins": {
                    "ui-clone-skills@voidmatcha": [
                        {
                            "scope": "user",
                            "version": "0.7.1",
                            "installPath": str(previous),
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=_claude_probe_env(tmp_path, home, fake_bin, log),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    assert (cache / version).is_dir(), (
        "the manifest version the probe just verified was reclaimed as superseded"
    )


def test_install_keeps_cache_versions_when_the_host_record_is_unreadable(
    tmp_path: Path,
) -> None:
    """Without the host's own record of what is installed, removing anything
    is a guess. Fail safe: keep every version."""
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")

    cache = home / ".claude" / "plugins" / "cache" / "voidmatcha" / "ui-clone-skills"
    stale = cache / "0.7.1"
    stale.mkdir(parents=True)
    installed = home / ".claude" / "plugins" / "installed_plugins.json"
    installed.parent.mkdir(parents=True, exist_ok=True)
    installed.write_text("{ this is not json", encoding="utf-8")

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=_claude_probe_env(tmp_path, home, fake_bin, log),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert stale.exists(), "an unreadable host record must not authorise deletion"


def test_install_warns_when_the_plugin_is_installed_but_not_enabled(
    tmp_path: Path,
) -> None:
    """Installed and enabled are different states, and only one of them runs.

    Observed live: after a `plugin marketplace remove` + reinstall recovery,
    installed_plugins.json listed the plugin while settings.json enabledPlugins
    no longer did. Hooks silently stopped firing in every session, and the
    delivery probe still passed — it runs the hook straight from the cache, so
    it proves DELIVERY, never ACTIVATION. The installer must say so; it must
    not silently enable, because a deliberate user disable has to be respected.
    """
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")

    settings = home / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"enabledPlugins": {}}), encoding="utf-8")

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path,
        env=_claude_probe_env(tmp_path, home, fake_bin, log),
        capture_output=True,
        text=True,
    )

    combined = result.stdout + result.stderr
    assert "not enabled" in combined.lower(), combined[-1500:]
    assert "plugin enable" in combined, "must name the exact recovery command"


def test_refresh_updates_user_scope_and_keeps_a_user_disable(tmp_path: Path) -> None:
    """A refresh must not re-enable the plugin: a user-scope disable (enabled
    only per project) has to survive every reinstall. It must also update the
    user-scope install, not the project-local one of the cwd."""
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")
    env = _claude_probe_env(tmp_path, home, fake_bin, log)

    first = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    assert first.returncode == 0, first.stdout + first.stderr

    stub = (fake_bin / "claude").read_text(encoding="utf-8")
    listing = (
        'if [ "$1" = "plugin" ] && [ "$2" = "list" ]; then\n'
        '  printf "  ui-clone-skills@voidmatcha\\n"\n'
        "fi\n"
    )
    _write_executable(fake_bin / "claude", stub + listing)
    log.write_text("", encoding="utf-8")

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    commands = log.read_text(encoding="utf-8")
    assert "plugin update ui-clone-skills@voidmatcha --scope user" in commands, commands
    assert "plugin enable" not in commands, commands


def test_stale_cache_recovery_keeps_a_user_disable(tmp_path: Path) -> None:
    """The stale-cache recovery reinstalls with `plugin install`, which enables
    the plugin at user scope. A user-scope disable must survive it, as it
    survives a plain refresh."""
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_cache_faking_claude(fake_bin / "claude", populate=True)
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")
    env = _claude_probe_env(tmp_path, home, fake_bin, log)

    first = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    assert first.returncode == 0, first.stdout + first.stderr

    version = json.loads((checkout / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))[
        "version"
    ]
    cache_dir = home / ".claude" / "plugins" / "cache" / "voidmatcha" / "ui-clone-skills" / version
    (cache_dir / "skills" / "ui-capture" / "SKILL.md").write_text("stale\n", encoding="utf-8")
    settings = home / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    key = "ui-clone-skills@voidmatcha"
    settings.write_text(json.dumps({"enabledPlugins": {key: False}}), encoding="utf-8")

    # `plugin install` re-copies the cache AND enables, like the real CLI;
    # `plugin disable --scope user` writes the disable back.
    set_enabled = (
        '  python3 -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); '
        "d.setdefault('enabledPlugins', {})['" + key + "']=sys.argv[2]=='1'; "
        'json.dump(d, open(p, \'w\'))" "$HOME/.claude/settings.json" '
    )
    _write_executable(
        fake_bin / "claude",
        "#!/usr/bin/env bash\n"
        'printf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n'
        'if [ "$1" = "plugin" ] && [ "$2" = "list" ]; then\n'
        '  printf "  ui-clone-skills@voidmatcha\\n"\n'
        "fi\n"
        'if [ "$1" = "plugin" ] && [ "$2" = "install" ]; then\n'
        '  src="$(cat "$HOME/.fake-marketplace-src")"\n'
        '  dst="$HOME/.claude/plugins/cache/voidmatcha/ui-clone-skills/' + version + '"\n'
        '  mkdir -p "$dst"\n'
        '  cp -R "$src"/. "$dst"/\n'
        + set_enabled + "1\n"
        "fi\n"
        'if [ "$1" = "plugin" ] && [ "$2" = "disable" ]; then\n'
        + set_enabled + "0\n"
        "fi\n",
    )
    log.write_text("", encoding="utf-8")

    result = subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    combined = result.stdout + result.stderr
    assert result.returncode == 0, combined
    assert "Detected stale cached bytes" in combined, combined
    assert json.loads(settings.read_text(encoding="utf-8"))["enabledPlugins"][key] is False
    assert "plugin disable ui-clone-skills@voidmatcha --scope user" in log.read_text(encoding="utf-8")


_KEY = "ui-clone-skills@voidmatcha"


def _write_listing_claude(path: Path, *, listing: str, list_status: int = 0, update_status: int = 0) -> None:
    """A `claude` stub whose `plugin list` output/status is scripted.

    `plugin install` copies the source into the (CLAUDE_CONFIG_DIR-aware)
    cache and writes enabledPlugins[key]=true; `plugin disable` writes false.
    """
    cfg = '"${CLAUDE_CONFIG_DIR:-$HOME/.claude}"'
    set_enabled = (
        '  mkdir -p ' + cfg + '; f=' + cfg + '/settings.json; [ -f "$f" ] || echo "{}" > "$f"; '
        'python3 -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); '
        "d.setdefault('enabledPlugins', {})['" + _KEY + "']=sys.argv[2]=='1'; "
        'json.dump(d, open(p, \'w\'))" "$f" '
    )
    _write_executable(
        path,
        "#!/usr/bin/env bash\n"
        'printf "claude %s\\n" "$*" >> "$COMMAND_LOG"\n'
        'if [ "$1" = "plugin" ] && [ "$2" = "marketplace" ] && [ "$3" = "add" ]; then\n'
        '  printf "%s" "$4" > "$HOME/.fake-marketplace-src"\n'
        "fi\n"
        'if [ "$1" = "plugin" ] && [ "$2" = "list" ]; then\n'
        f"  cat <<'LISTING'\n{listing}\nLISTING\n"
        f"  exit {list_status}\n"
        "fi\n"
        f'if [ "$1" = "plugin" ] && [ "$2" = "update" ]; then exit {update_status}; fi\n'
        'if [ "$1" = "plugin" ] && [ "$2" = "install" ]; then\n'
        '  src="$(cat "$HOME/.fake-marketplace-src")"\n'
        '  ver="$(sed -n \'s/.*"version": "\\([^"]*\\)".*/\\1/p\' "$src/.claude-plugin/plugin.json" | head -1)"\n'
        '  dst=' + cfg + '/plugins/cache/voidmatcha/ui-clone-skills/$ver\n'
        '  mkdir -p "$dst"; cp -R "$src"/. "$dst"/\n'
        + set_enabled + "1\n"
        "fi\n"
        'if [ "$1" = "plugin" ] && [ "$2" = "disable" ]; then\n'
        + set_enabled + "0\n"
        "fi\n"
        'if [ "$1" = "plugin" ] && [ "$2" = "enable" ]; then\n'
        + set_enabled + "1\n"
        "fi\n",
    )


def _run_claude_only(tmp_path: Path, env: dict, checkout: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(checkout / "install.sh"), "--no-deps", "--claude-only"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )


def _listing_setup(tmp_path: Path, **stub: object) -> tuple[Path, Path, Path, dict]:
    checkout = _probe_checkout(tmp_path)
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "commands.log"
    _write_python_wrapper(fake_bin / "python3")
    _write_listing_claude(fake_bin / "claude", **stub)  # type: ignore[arg-type]
    _write_executable(fake_bin / "uv", "#!/usr/bin/env bash\nexit 0\n")
    return checkout, home, log, _claude_probe_env(tmp_path, home, fake_bin, log)


def test_failed_plugin_list_refreshes_without_enabling(tmp_path: Path) -> None:
    """A failed/timed-out `plugin list` is not "not installed": the installer
    must not take the fresh-install path that asserts an enable."""
    checkout, home, log, env = _listing_setup(tmp_path, listing="", list_status=1)
    result = _run_claude_only(tmp_path, env, checkout)
    assert result.returncode == 0, result.stdout + result.stderr
    commands = log.read_text(encoding="utf-8")
    assert f"plugin update {_KEY} --scope user" in commands, commands
    assert "plugin enable" not in commands, commands
    assert "plugin install" not in commands, commands


def test_failed_plugin_list_and_update_install_keeps_a_user_disable(tmp_path: Path) -> None:
    checkout, home, log, env = _listing_setup(tmp_path, listing="", list_status=1, update_status=1)
    settings = home / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"enabledPlugins": {_KEY: False}}), encoding="utf-8")
    result = _run_claude_only(tmp_path, env, checkout)
    commands = log.read_text(encoding="utf-8")
    assert f"plugin install {_KEY} --scope user" in commands, commands
    assert "plugin enable" not in commands, commands
    assert json.loads(settings.read_text(encoding="utf-8"))["enabledPlugins"][_KEY] is False, (
        result.stdout + result.stderr
    )


def test_project_scope_only_install_still_gets_a_user_scope_install(tmp_path: Path) -> None:
    """`plugin list` also prints project/local-scope installs; only a user-scope
    entry may route to `update --scope user`, which fails against the others."""
    listing = json.dumps([{"id": _KEY, "scope": "project", "enabled": True, "projectPath": "/p"}])
    checkout, home, log, env = _listing_setup(tmp_path, listing=listing)
    result = _run_claude_only(tmp_path, env, checkout)
    assert result.returncode == 0, result.stdout + result.stderr
    commands = log.read_text(encoding="utf-8")
    assert f"plugin install {_KEY} --scope user" in commands, commands
    assert "plugin update" not in commands, commands


def test_user_scope_json_listing_refreshes(tmp_path: Path) -> None:
    listing = json.dumps(
        [
            {"id": _KEY, "scope": "project", "enabled": False, "projectPath": "/p"},
            {"id": _KEY, "scope": "user", "enabled": True},
        ]
    )
    checkout, home, log, env = _listing_setup(tmp_path, listing=listing)
    result = _run_claude_only(tmp_path, env, checkout)
    assert result.returncode == 0, result.stdout + result.stderr
    commands = log.read_text(encoding="utf-8")
    assert f"plugin update {_KEY} --scope user" in commands, commands
    assert "plugin install" not in commands, commands


def test_user_enabled_state_honors_claude_config_dir(tmp_path: Path) -> None:
    """With CLAUDE_CONFIG_DIR set, the user settings live there, not in
    ~/.claude: the stale-cache recovery must read the disable from it."""
    checkout, home, log, env = _listing_setup(tmp_path, listing="", list_status=1, update_status=1)
    cfg = tmp_path / "cfg"
    env["CLAUDE_CONFIG_DIR"] = str(cfg)
    cfg.mkdir()
    (cfg / "settings.json").write_text(json.dumps({"enabledPlugins": {_KEY: False}}), encoding="utf-8")
    decoy = home / ".claude" / "settings.json"
    decoy.parent.mkdir(parents=True, exist_ok=True)
    decoy.write_text(json.dumps({"enabledPlugins": {_KEY: True}}), encoding="utf-8")
    result = _run_claude_only(tmp_path, env, checkout)
    commands = log.read_text(encoding="utf-8")
    assert f"plugin disable {_KEY} --scope user" in commands, result.stdout + result.stderr
    assert json.loads((cfg / "settings.json").read_text(encoding="utf-8"))["enabledPlugins"][_KEY] is False


def _bootstrap_fixture(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Run the real installer against a local Git source and an isolated home."""
    source = tmp_path / "source"
    source.mkdir()
    shutil.copy2(INSTALL_SH, source / "install.sh")
    shutil.copy2(REPO_ROOT / "pyproject.toml", source / "pyproject.toml")
    (source / ".claude-plugin").mkdir()
    shutil.copy2(REPO_ROOT / ".claude-plugin/plugin.json", source / ".claude-plugin/plugin.json")
    env = os.environ.copy()
    home = tmp_path / "home"
    env.update(
        HOME=str(home),
        CODEX_HOME=str(home / ".codex"),
        CLAUDE_CONFIG_DIR=str(home / ".claude"),
        AGENTS_SKILLS_DIR=str(home / ".agents/skills"),
        UI_CLONE_LOCAL_BIN_DIR=str(home / ".local/bin"),
        UI_CLONE_PYTHON_CANDIDATES="",
        UI_CLONE_REPO=source.as_uri(),
        INSTALL_DIR=str(tmp_path / "installed"),
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
    )
    env.pop("UI_CLONE_REF", None)
    for args in (
        ["init", "-q", str(source)],
        ["-C", str(source), "add", "."],
        ["-C", str(source), "-c", "user.name=Installer Test", "-c", "user.email=test@example.com",
         "-c", "commit.gpgsign=false", "commit", "-qm", "Installer fixture"],
        ["-C", str(source), "tag", "installer-fixture"],
    ):
        subprocess.run(["git", *args], env=env, check=True, capture_output=True, timeout=15)
    return source, env


@pytest.mark.parametrize("mode", ["temporary-file", "stdin", "partial-directory", "foreign-directory"])
def test_downloaded_installer_bootstraps_a_checkout(tmp_path: Path, mode: str) -> None:
    source, env = _bootstrap_fixture(tmp_path)
    download = tmp_path / "download"
    download.mkdir()
    script = download / "downloaded-installer"
    shutil.copy2(INSTALL_SH, script)
    if mode == "partial-directory":
        (download / ".claude-plugin").mkdir()
        shutil.copy2(source / ".claude-plugin/plugin.json", download / ".claude-plugin/plugin.json")
    if mode == "foreign-directory":
        (download / "pyproject.toml").write_text('[project]\nname = "another-project"\n')
        (download / ".claude-plugin").mkdir()
        (download / ".claude-plugin/plugin.json").write_text('{"name":"another-plugin"}')
    env["UI_CLONE_REF"] = "installer-fixture"
    flags = ["--no-deps", "--no-marketplace", "--codex-only"]
    result = subprocess.run(
        ["bash", "-s", "--", *flags] if mode == "stdin" else ["bash", str(script), *flags],
        input=script.read_text() if mode == "stdin" else None,
        cwd=download, env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    target = Path(env["INSTALL_DIR"])
    marker = Path(env["HOME"]) / ".config/ui-clone-skills/root"
    assert marker.read_text().strip() == str(target)
    assert (target / "install.sh").read_bytes() == INSTALL_SH.read_bytes()
    head = subprocess.check_output(
        ["git", "-C", str(target), "rev-parse", "HEAD"], env=env, text=True, timeout=15,
    )
    selected = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "installer-fixture"], env=env, text=True, timeout=15,
    )
    assert head == selected
    assert "--no-deps: skipping" in result.stdout
    assert not (download / ".git").exists()


@pytest.mark.parametrize("existing", ["file", "partial-directory", "dangling-symlink"])
def test_downloaded_installer_preserves_occupied_targets(tmp_path: Path, existing: str) -> None:
    _, env = _bootstrap_fixture(tmp_path)
    target = Path(env["INSTALL_DIR"])
    if existing == "file":
        target.write_text("user file\n")
    elif existing == "partial-directory":
        (target / ".claude-plugin").mkdir(parents=True)
        (target / ".claude-plugin/plugin.json").write_text('{"name":"ui-clone-skills"}')
        (target / "notes").write_text("user notes\n")
    else:
        target.symlink_to(tmp_path / "unrelated-missing-directory")
    script = tmp_path / "downloaded-installer"
    shutil.copy2(INSTALL_SH, script)
    result = subprocess.run(
        ["bash", str(script), "--no-deps", "--no-marketplace"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode != 0
    assert "Refusing to clone" in result.stderr
    if existing == "file":
        assert target.read_text() == "user file\n"
    elif existing == "partial-directory":
        assert (target / "notes").read_text() == "user notes\n"
    else:
        assert target.is_symlink()
        assert os.readlink(target) == str(tmp_path / "unrelated-missing-directory")
    assert not (Path(env["HOME"]) / ".config/ui-clone-skills/root").exists()


def test_downloaded_installer_preserves_dirty_checkout(tmp_path: Path) -> None:
    source, env = _bootstrap_fixture(tmp_path)
    target = Path(env["INSTALL_DIR"])
    subprocess.run(["git", "clone", "-q", str(source), str(target)], env=env, check=True, timeout=15)
    edited = target / "pyproject.toml"
    edited.write_text(edited.read_text() + "\n# local changes\n")
    script = tmp_path / "downloaded-installer"
    shutil.copy2(INSTALL_SH, script)
    result = subprocess.run(
        ["bash", str(script), "--no-deps", "--no-marketplace"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode != 0
    assert "has local changes" in result.stderr
    assert edited.read_text().endswith("# local changes\n")
    assert not (Path(env["HOME"]) / ".config/ui-clone-skills/root").exists()


def _absent_editable_python(tmp_path: Path) -> str:
    python = tmp_path / "absent-python"
    _write_executable(
        python,
        '#!/usr/bin/env bash\n'
        'if [ "$1" = "-c" ] && [[ "$2" == *"sys.version_info >= (3, 11)"* ]]; then\n'
        f'  printf "%s\\n" {shlex.quote(str(python))}\n'
        'elif [ "$1" = "-" ]; then cat >/dev/null; printf "absent\\n"\n'
        'else exit 1; fi\n',
    )
    return str(python)


_RETIRED_CODEX_AGENTS = (
    "bundle-analyzer", "generation-planner", "mismatch-diagnoser", "source-forensics",
    "visual-debug-iterator", "visual-debug-reviewer",
)


@pytest.mark.parametrize("operation", ["install", "uninstall"])
def test_installer_removes_only_owned_retired_agent_links(tmp_path: Path, operation: str) -> None:
    source, env = _bootstrap_fixture(tmp_path)
    agents = Path(env["CODEX_HOME"]) / "agents"
    agents.mkdir(parents=True)
    for name in _RETIRED_CODEX_AGENTS:
        (agents / f"{name}.toml").symlink_to(source / ".codex/agents" / f"{name}.toml")
    unrelated = agents / "other-agent.toml"
    unrelated.symlink_to(source / ".codex/agents/other-agent.toml")
    if operation == "uninstall":
        env["UI_CLONE_PYTHON_CANDIDATES"] = _absent_editable_python(tmp_path)
    for _ in range(2):
        result = subprocess.run(
            ["bash", str(source / "install.sh"),
             *(["--uninstall"] if operation == "uninstall" else ["--no-deps", "--no-marketplace"])],
            env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert all(not (agents / f"{name}.toml").is_symlink() for name in _RETIRED_CODEX_AGENTS)
        assert unrelated.is_symlink()


@pytest.mark.parametrize("kind", ["file", "foreign-symlink", "relative-symlink", "retained-source"])
def test_installer_preserves_user_agents_and_retained_adapters(tmp_path: Path, kind: str) -> None:
    source, env = _bootstrap_fixture(tmp_path)
    agents = Path(env["CODEX_HOME"]) / "agents"
    agents.mkdir(parents=True)
    link = agents / "bundle-analyzer.toml"
    expected = source / ".codex/agents/bundle-analyzer.toml"
    if kind == "file":
        link.write_text("user agent\n")
    elif kind == "foreign-symlink":
        link.symlink_to(tmp_path / "foreign/.codex/agents/bundle-analyzer.toml")
    elif kind == "relative-symlink":
        link.symlink_to(os.path.relpath(expected, agents))
    else:
        expected.parent.mkdir(parents=True)
        expected.write_text("retained adapter\n")
        link.symlink_to(expected)
    before = os.readlink(link) if link.is_symlink() else link.read_text()
    for flags in (["--no-deps", "--no-marketplace"], ["--uninstall"]):
        if "--uninstall" in flags:
            env["UI_CLONE_PYTHON_CANDIDATES"] = _absent_editable_python(tmp_path)
        result = subprocess.run(
            ["bash", str(source / "install.sh"), *flags],
            env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert (os.readlink(link) if link.is_symlink() else link.read_text()) == before


def test_downloaded_installer_refreshes_a_selected_branch(tmp_path: Path) -> None:
    source, env = _bootstrap_fixture(tmp_path)
    env["UI_CLONE_REF"] = subprocess.check_output(
        ["git", "-C", str(source), "symbolic-ref", "--short", "HEAD"], env=env, text=True, timeout=15,
    ).strip()
    script = tmp_path / "downloaded-installer"
    shutil.copy2(INSTALL_SH, script)
    command = ["bash", str(script), "--no-deps", "--no-marketplace"]
    first = subprocess.run(command, env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert first.returncode == 0, first.stdout + first.stderr
    (source / "release-note").write_text("new revision\n")
    subprocess.run(["git", "-C", str(source), "add", "."], env=env, check=True, timeout=15)
    subprocess.run(
        ["git", "-C", str(source), "-c", "user.name=Installer Test", "-c", "user.email=test@example.com",
         "-c", "commit.gpgsign=false", "commit", "-qm", "Update fixture"],
        env=env, check=True, timeout=15,
    )
    second = subprocess.run(command, env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert second.returncode == 0, second.stdout + second.stderr
    assert (Path(env["INSTALL_DIR"]) / "release-note").read_text() == "new revision\n"
