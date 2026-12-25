"""Version-bump enforcement in scripts/hooks/pre-push-guard.sh (release tier).

Both Claude Code's and Codex's plugin caches are version-keyed, so a
release-branch push with real content must carry a new version. The version
is checked against upstream only: it must be exactly one release step above
upstream's (next patch, minor, or major). This machine's install record is not
consulted -- an unpushed release is reinstalled locally at that one version,
and install.sh replaces a stale same-version cache.

These tests run the hook against an ISOLATED throwaway git repo (not this
repo), so scripts/ci/pre-push-security.sh and ci-local.sh (Tier 1) are absent
there and silently no-op, letting us exercise Tier 2's version-bump check in
isolation without paying the real CI cost or touching the real
~/.claude/plugins/installed_plugins.json.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


GUARD = _project_root() / "scripts" / "hooks" / "pre-push-guard.sh"

_VERSION_FILES = {
    ".claude-plugin/plugin.json": lambda v: json.dumps({"version": v}),
    ".claude-plugin/marketplace.json": lambda v: json.dumps({"plugins": [{"version": v}]}),
    ".codex-plugin/plugin.json": lambda v: json.dumps({"version": v}),
    "package.json": lambda v: json.dumps({"version": v}),
    "pyproject.toml": lambda v: f'[project]\nversion = "{v}"\n',
    "ui_clone/__init__.py": lambda v: f'__version__ = "{v}"\n',
}


def _write_versions(root: Path, version: str) -> None:
    for rel, render in _VERSION_FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(version))


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, timeout=20, check=True
    )


def _make_repo_pushed_at(tmp_path: Path, version: str) -> Path:
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    origin.mkdir()
    work.mkdir()
    _git(origin, "init", "--bare", "-q")
    _git(work, "init", "-q", "-b", "main")
    _git(work, "config", "user.email", "test@example.com")
    _git(work, "config", "user.name", "Test")
    _git(work, "remote", "add", "origin", str(origin))
    _write_versions(work, version)
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "init")
    _git(work, "push", "-q", "-u", "origin", "main")
    return work


def _run_guard(
    work: Path,
    installed_plugins_json: Path | None,
    command: str = "git push origin main",
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ}
    if installed_plugins_json is not None:
        env["UI_CLONE_INSTALLED_PLUGINS_JSON"] = str(installed_plugins_json)
    else:
        # Point at a definitely-absent path so the real machine's actual
        # installed_plugins.json is never consulted by these tests.
        env["UI_CLONE_INSTALLED_PLUGINS_JSON"] = str(work / "does-not-exist.json")
    # Compact (no spaces after separators) — matches the real Claude Code
    # PreToolUse hook payload shape the guard's `grep -qE '"command":"...'`
    # match requires.
    stdin = json.dumps({"tool_input": {"command": command}}, separators=(",", ":"))
    return subprocess.run(
        ["bash", str(GUARD)],
        cwd=cwd or work,
        input=stdin,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _installed(tmp_path: Path, version: str) -> Path:
    path = tmp_path / "installed_plugins.json"
    path.write_text(
        json.dumps(
            {
                "plugins": {
                    "ui-clone-skills@voidmatcha": [
                        {"scope": "user", "version": version}
                    ]
                }
            }
        )
    )
    return path


def test_blocks_unbumped_version_still_live_on_origin(tmp_path: Path) -> None:
    # fable-20260911 follow-up review (MAJOR): this is now the PRIMARY,
    # machine-independent check — origin/main's own current version is the
    # deterministic ground truth for "is this push actually a new release",
    # unlike the local installed_plugins.json state (which can go stale
    # forever, see test_blocks_unbumped_version_already_installed_locally_only
    # below and the "no local record at all" case here).
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")

    proc = _run_guard(work, None)  # no local install record at all
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr
    assert "already the version live on origin/main" in proc.stderr
    assert "prepare-release.py --base origin/main" in proc.stderr


@pytest.mark.parametrize("missing", _VERSION_FILES)
def test_blocks_partial_version_set(tmp_path: Path, missing: str) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _write_versions(work, "1.0.1")
    (work / missing).unlink()
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "incomplete release metadata")

    proc = _run_guard(work, None)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "Version mismatch" in proc.stderr


def test_blocks_noncanonical_step(tmp_path: Path) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _write_versions(work, "1.0.01")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "ambiguous patch number")

    proc = _run_guard(work, None)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "Cannot verify the version step" in proc.stderr


@pytest.mark.parametrize("form", ["dash_c", "no_pager", "git_dir_sep", "work_tree_sep", "namespace_sep"])
def test_push_with_git_global_options_is_still_guarded(tmp_path: Path, form: str) -> None:
    # `git -C <dir> push` / `git --no-pager push` used to bypass the guard: the
    # detection regex required `git` immediately followed by `push`. -C must
    # also retarget the checked repo (hook cwd here is NOT a git repo).
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")
    if form == "dash_c":
        outside = tmp_path / "outside"
        outside.mkdir()
        proc = _run_guard(work, None, f"git -C {work} push origin main", cwd=outside)
    elif form == "git_dir_sep":
        proc = _run_guard(work, None, "git --git-dir .git push origin main")
    elif form == "work_tree_sep":
        proc = _run_guard(work, None, f"git --work-tree {work} push origin main")
    elif form == "namespace_sep":
        proc = _run_guard(work, None, "git --namespace ns -c core.pager=cat push origin main")
    else:
        proc = _run_guard(work, None, "git --no-pager push origin main")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


def test_allows_next_version_already_installed_locally(tmp_path: Path) -> None:
    # An unpushed release is installed and reinstalled locally at origin + 1;
    # this machine's install record must not demand another bump.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _write_versions(work, "1.0.1")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "next patch, already installed here")
    installed = _installed(tmp_path, "1.0.1")

    proc = _run_guard(work, installed)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("version", ["1.1.0", "2.0.0"])
def test_allows_next_minor_or_major(tmp_path: Path, version: str) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _write_versions(work, version)
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "next minor or major")

    proc = _run_guard(work, None)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("version", ["1.0.2", "1.2.0", "1.1.1", "3.0.0"])
def test_blocks_version_more_than_one_step_above_origin(tmp_path: Path, version: str) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _write_versions(work, version)
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "skipped a release")

    proc = _run_guard(work, None)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr
    assert "not one release step above 1.0.0" in proc.stderr


def test_allows_push_when_version_was_bumped(tmp_path: Path) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _write_versions(work, "1.0.1")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "bump and change")
    installed = _installed(tmp_path, "1.0.0")

    proc = _run_guard(work, installed)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_allows_push_when_nothing_installed_locally_but_version_was_bumped(
    tmp_path: Path,
) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _write_versions(work, "1.0.1")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "bump, no local install record")

    proc = _run_guard(work, None)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_allows_push_with_no_content_change(tmp_path: Path) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    installed = _installed(tmp_path, "1.0.0")
    # Nothing committed since the initial push — base == HEAD.
    proc = _run_guard(work, installed)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_feature_branch_push_skips_version_bump_check(tmp_path: Path) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _git(work, "checkout", "-q", "-b", "feature")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "feature work, no bump")
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps({"tool_input": {"command": "git push origin feature"}}, separators=(",", ":"))
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize(
    "push_command",
    ["git push origin HEAD:main", "git push origin feature:main"],
)
def test_refspec_push_to_main_from_a_feature_branch_still_enforces_bump(
    tmp_path: Path, push_command: str
) -> None:
    # fable-20260910 follow-up review (Codex dev-hook parity review, finding
    # 4): the release-push comparison base used to be @{upstream} of whatever
    # branch is checked out locally, which tracks origin/feature (or
    # nothing) here — NOT origin/main, the actual push target. That silently
    # let `git push origin HEAD:main` / `git push origin feature:main` land
    # real, unbumped content on main. The base must follow $target_branch
    # (parsed from the refspec), not the local branch's own upstream.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _git(work, "checkout", "-q", "-b", "feature")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "feature work, no bump")
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps({"tool_input": {"command": push_command}}, separators=(",", ":"))
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


def test_all_push_enforces_bump_on_master_when_only_main_is_synced(
    tmp_path: Path,
) -> None:
    # fable-20260911 round 6 follow-up review (MINOR): --all used to check
    # only the FIRST of main/master with both a local branch and a remote-
    # tracking ref, returning immediately -- an unbumped, real change on the
    # SECOND one (master, here) went unchecked as long as main itself
    # happened to be in sync with origin/main.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _git(work, "branch", "master")
    _git(work, "push", "-q", "-u", "origin", "master")
    _git(work, "checkout", "-q", "master")
    (work / "README.md").write_text("changed on master\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change on master without bump")
    _git(work, "checkout", "-q", "main")  # main stays exactly synced with origin/main
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps({"tool_input": {"command": "git push --all"}}, separators=(",", ":"))
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


def test_non_origin_remote_name_is_used_for_base_resolution(tmp_path: Path) -> None:
    # fable-20260911 round 6 follow-up review ("also re-check the
    # non-generic parts"): the release-check base used to hardcode "origin"
    # regardless of which remote was actually named on the command line.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _git(work, "remote", "rename", "origin", "upstream")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps({"tool_input": {"command": "git push upstream main"}}, separators=(",", ":"))
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


def test_missing_version_files_at_source_skips_gracefully(tmp_path: Path) -> None:
    # fable-20260911 round 6 follow-up review (MINOR): when the pushed
    # source commit has none of the 6 version files at all (rather than a
    # genuine bump mismatch), all six reads come back empty and `unique`
    # was 0 -- printing a confusing all-blank "Version mismatch" block
    # instead of a clear "cannot read version files" skip.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _git(work, "checkout", "-q", "--orphan", "no-version-files")
    _git(work, "rm", "-rf", "-q", ".")
    (work / "README.md").write_text("no version files on this branch\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "orphan commit with no version files")
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps(
        {"tool_input": {"command": "git push origin no-version-files:main"}},
        separators=(",", ":"),
    )
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Cannot read any of the 6 version files" in proc.stderr


def test_another_repository_with_its_own_package_json_is_not_checked(tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q", "-b", "main")
    _git(other, "config", "user.email", "test@example.com")
    _git(other, "config", "user.name", "Test")
    (other / "package.json").write_text('{"version": "0.0.1"}')
    _git(other, "add", "-A")
    _git(other, "commit", "-q", "-m", "init")
    result = _run_guard(other, None, f"cd {other} && git push origin main", cwd=tmp_path)
    assert result.returncode == 0, result.stderr


def test_removing_the_version_files_does_not_switch_the_checks_off(tmp_path: Path) -> None:
    work = _make_repo_pushed_at(tmp_path, "0.7.7")
    _git(work, "rm", "-q", "-r", "ui_clone", ".claude-plugin", ".codex-plugin", "pyproject.toml")
    _git(work, "commit", "-q", "-m", "drop manifests")
    result = _run_guard(work, None)
    assert result.returncode == 2
    assert "Version mismatch" in result.stderr


def test_url_remote_still_enforces_bump(tmp_path: Path) -> None:
    # fable-20260911 round 6 follow-up review (MAJOR): the round-5 remote-
    # name validation (added to catch `-o ci.skip origin main`) rejected any
    # remote that isn't a NAMED configured remote -- including a direct URL
    # or SCP-style destination (`git push git@host:repo.git main`,
    # `git push https://... main`), both completely legitimate and common.
    # That misparse used to fall through to the "unparseable" fallback,
    # which defaults to the CHECKED-OUT branch -- silently skipping the
    # release tier entirely when checked out on a non-release branch while
    # still pushing real content to "main" by direct URL.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")
    _git(work, "checkout", "-q", "-b", "feature")  # checked out on a non-release branch
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps(
        {"tool_input": {"command": "git push git@example.com:owner/repo.git main"}},
        separators=(",", ":"),
    )
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


def test_push_option_flag_with_separate_argument_still_enforces_bump(
    tmp_path: Path,
) -> None:
    # fable-20260911 round 5 follow-up review (MINOR): `-o ci.skip origin
    # main` -- a flag that takes its own separate argument -- was not
    # matched by the flag-skipping regex group, so "origin" got misread as
    # the refspec (one token early) and "main" was never seen as the target
    # at all, silently skipping the whole release tier.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps(
        {"tool_input": {"command": "git push -o ci.skip origin main"}},
        separators=(",", ":"),
    )
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


def test_pushing_a_different_local_branch_than_checked_out_still_enforces_bump(
    tmp_path: Path,
) -> None:
    # fable-20260911 round 5 follow-up review (MAJOR): `git push origin main`
    # pushes the LOCAL branch literally named "main" -- not necessarily HEAD.
    # The guard used to diff/read everything against hardcoded HEAD, so
    # running this exact command while a DIFFERENT branch (synced with
    # origin/main, no diff) was checked out silently checked the wrong
    # branch's content and never blocked.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump, still on main")
    # Switch to a branch that matches origin/main exactly (no diff from
    # HEAD's perspective) -- only "main" itself carries the unbumped change.
    _git(work, "checkout", "-q", "-b", "other", "origin/main")
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps({"tool_input": {"command": "git push origin main"}}, separators=(",", ":"))
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


def test_all_push_enforces_bump_on_local_main_even_when_checked_out_elsewhere(
    tmp_path: Path,
) -> None:
    # fable-20260911 round 5 follow-up review (MAJOR): --all always includes
    # local main/master. The ALL fallback used to resolve to the checked-out
    # branch's own upstream, so being checked out on a SEPARATE, synced
    # branch while local main carried an unbumped change bypassed the check.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump on main")
    _git(work, "checkout", "-q", "-b", "feat2", "origin/main")
    _git(work, "push", "-q", "-u", "origin", "feat2")  # feat2 synced with its own upstream
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps({"tool_input": {"command": "git push --all"}}, separators=(",", ":"))
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


@pytest.mark.parametrize("push_command", ["git push --all", "git push --mirror"])
def test_all_and_mirror_push_still_enforces_bump(tmp_path: Path, push_command: str) -> None:
    # fable-20260911 follow-up review (MAJOR): target_branch resolves to the
    # literal sentinel "ALL" for --all/--mirror (not a real branch), and the
    # refspec-base fix above made `_release_push_base` return "origin/ALL"
    # for it -- a ref that never exists -- silently disabling BOTH the
    # version-bump check and the skills/CHANGELOG coupling check on every
    # --all/--mirror push. Must fall back to the checked-out branch's own
    # upstream (or origin/<branch>) for the ALL case instead.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")
    installed = _installed(tmp_path, "1.0.0")

    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(installed)}
    stdin = json.dumps({"tool_input": {"command": push_command}}, separators=(",", ":"))
    proc = subprocess.run(
        ["bash", str(GUARD)], cwd=work, input=stdin, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "decision: block" in proc.stderr


def _walker_source() -> str:
    text = GUARD.read_text(encoding="utf-8")
    start = text.index("_GIT_PUSH_PY='") + len("_GIT_PUSH_PY='")
    return text[start : text.index("\n'\n", start)]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("git push origin main", ("", ["origin", "main"])),
        ("git -C /a -C b push origin x", ("/a/b", ["origin", "x"])),
        ("git --git-dir .git push origin main", ("", ["origin", "main"])),
        ("git --work-tree /w --namespace ns push -u origin x", ("", ["-u", "origin", "x"])),
        ("git -c k=v --config-env a=B --super-prefix p/ push", ("", [])),
        ("git commit -m x && git -C /r push --all; echo done", ("/r", ["--all"])),
        ("git --work-tree push status", None),
        ("git -C push log", None),
        ("git --exec-path /x push", None),
        ("git log push", None),
        # A leading `cd <dir> &&` is the base for a relative -C only.
        ("cd /r && git -C sub push origin x", ("/r/sub", ["origin", "x"])),
        ("cd /r && git -C /abs push", ("/abs", [])),
        # ...and, without -C, the directory git runs in.
        ("cd /r && git push", ("/r", [])),
        ("cd - && git -C sub push", ("sub", [])),
        ("cd /r; cd sub && git push origin x", ("/r/sub", ["origin", "x"])),
        ("cd sub && git push", ("sub", [])),
        ("echo cd /x && git push", ("", [])),
        ("cd /r && bash -c 'git push'", ("/r", [])),
        # Redirections are not push arguments: `2>&1` lexes as `2`, `>&`, `1`.
        ("git push 2>&1 | tail -5", ("", [])),
        ("git push origin x 2>&1", ("", ["origin", "x"])),
        ("git push origin x >/dev/null 2>&1", ("", ["origin", "x"])),
        ("git push origin x &> log; echo", ("", ["origin", "x"])),
        ("git push origin x <&0 >> log", ("", ["origin", "x"])),
        ("git push origin x |& tee log", ("", ["origin", "x"])),
        ("git 2>/dev/null push origin x", ("", ["origin", "x"])),
        # A push inside a shell string or eval is walked, not skipped.
        ('bash -lc "git push origin main"', ("", ["origin", "main"])),
        ("sh -c 'git -C /r push'", ("/r", [])),
        ("/bin/zsh -e -c 'cd /r && git push' zsh", ("/r", [])),
        ("eval 'git push origin main 2>&1'", ("", ["origin", "main"])),
        ("bash -c \"sh -c 'git push --all'\"", ("", ["--all"])),
        ("bash -o pipefail -c 'git push'", ("", [])),
        ("bash deploy.sh 'git push'", None),
        ("bash -c 'echo hi'", None),
        # Unbalanced quotes fall back to a split that still peels operators.
        ("cd /r; git push origin x 'oops", ("/r", ["origin", "x", "'oops"])),
    ],
)
def test_git_push_word_walker(command: str, expected: tuple[str, list[str]] | None) -> None:
    ns: dict[str, object] = {}
    exec(_walker_source(), ns)  # noqa: S102 - the guard's own snippet
    result = ns["git_push"](command)  # type: ignore[operator]
    assert result == expected


def _run_guard_env(cwd: Path, command: str, env: dict[str, str], bash: str = "bash") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [bash, str(GUARD)], cwd=cwd, env=env,
        input=json.dumps({"tool_input": {"command": command}}, separators=(",", ":")),
        capture_output=True, text=True, timeout=30,
    )


@pytest.mark.parametrize("form", ["tilde", "env_var", "braced_env_var"])
def test_dash_c_with_tilde_or_env_var_is_expanded_and_guarded(tmp_path: Path, form: str) -> None:
    # shlex returns `-C "$dir"` / `-C ~/x` literally; cd used to fail and the
    # guard exited 0, skipping every check.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")
    outside = tmp_path / "outside"
    outside.mkdir()
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "GUARD_TEST_WORK": str(work),
        "UI_CLONE_INSTALLED_PLUGINS_JSON": str(work / "does-not-exist.json"),
    }
    command = {
        "tilde": "git -C ~/work push origin main",
        "env_var": 'git -C "$GUARD_TEST_WORK" push origin main',
        "braced_env_var": "git -C ${GUARD_TEST_WORK} push origin main",
    }[form]
    proc = _run_guard_env(outside, command, env)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "already the version live on origin/main" in proc.stderr


def test_dash_c_directory_that_cannot_be_entered_blocks(tmp_path: Path) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    proc = _run_guard(work, None, 'd=/x; git -C "$GUARD_TEST_UNSET_DIR" push origin main')
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "cannot enter the push's directory" in proc.stderr
    assert "decision: block" in proc.stderr


def _no_python_env(tmp_path: Path) -> dict[str, str]:
    # PATH with the tools the guard needs before its python3 check, and no python3.
    fake = tmp_path / "nopy-bin"
    fake.mkdir()
    for tool in ("cat", "grep", "sed", "git"):
        found = shutil.which(tool)
        assert found
        (fake / tool).symlink_to(found)
    return {"PATH": str(fake), "HOME": str(tmp_path)}


@pytest.mark.parametrize(
    "command",
    ['git commit -m "say \\"hi\\"" && git push origin main', "git -C /r push origin main"],
)
def test_without_python3_a_push_is_blocked_past_escaped_quotes(tmp_path: Path, command: str) -> None:
    # The grep fallback used `[^"]*` and stopped at the first escaped quote.
    proc = _run_guard_env(tmp_path, command, _no_python_env(tmp_path), bash="/bin/bash")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "python3 not found" in proc.stderr


def test_without_python3_a_non_push_passes(tmp_path: Path) -> None:
    proc = _run_guard_env(tmp_path, 'git commit -m "a \\" push"', _no_python_env(tmp_path), bash="/bin/bash")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_walker_expands_tilde_and_env_in_dash_c(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", "/home/u")
    monkeypatch.setenv("REPO_DIR", "/srv/repo")
    ns: dict[str, object] = {}
    exec(_walker_source(), ns)  # noqa: S102 - the guard's own snippet
    walker = ns["git_push"]
    assert walker("git -C ~/repo push") == ("/home/u/repo", [])  # type: ignore[operator]
    assert walker('git -C "$REPO_DIR" push origin main') == ("/srv/repo", ["origin", "main"])  # type: ignore[operator]
    assert walker('cd "$REPO_DIR" && git push') == ("/srv/repo", [])  # type: ignore[operator]
    assert walker("cd && git push") == ("/home/u", [])  # type: ignore[operator]


def test_walker_nesting_is_bounded() -> None:
    ns: dict[str, object] = {}
    exec(_walker_source(), ns)  # noqa: S102 - the guard's own snippet
    walker = ns["git_push"]
    script = "git push origin main"
    for _ in range(3):
        script = "eval " + shlex.quote(script)
    assert walker(script) == ("", ["origin", "main"])  # type: ignore[operator]
    assert walker("eval " + shlex.quote(script)) is None  # type: ignore[operator]


def test_relative_dash_c_after_leading_cd_is_guarded(tmp_path: Path) -> None:
    # `cd <dir> && git -C <rel> push` used to resolve <rel> against the hook
    # cwd, fail to enter it, and block with a misleading message.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")
    outside = tmp_path / "outside"
    outside.mkdir()
    env = {**os.environ, "UI_CLONE_INSTALLED_PLUGINS_JSON": str(work / "does-not-exist.json")}
    proc = _run_guard_env(outside, f"cd {work.parent} && git -C {work.name} push origin main", env)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "already the version live on origin/main" in proc.stderr


def _commit_unbumped_change(work: Path) -> None:
    (work / "README.md").write_text("changed\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "change without bump")


@pytest.mark.parametrize(
    "command",
    [
        "git push origin feature 2>&1",
        "git push origin feature 2>&1 | tail -5",
        "git push 2>&1",
        "git push origin feature >/dev/null 2>&1",
        "git push origin feature &> push.log",
    ],
)
def test_feature_branch_push_with_redirection_is_not_misread_as_main(
    tmp_path: Path, command: str
) -> None:
    # shlex splits `2>&1` into `2`, `>&`, `1`: `2` was read as the remote,
    # failed the configured-remote check, and fell back to target=main,
    # falsely blocking an ordinary feature-branch push.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _git(work, "checkout", "-q", "-b", "feature")
    _commit_unbumped_change(work)
    proc = _run_guard(work, None, command)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_main_push_with_redirection_still_enforces_bump(tmp_path: Path) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _commit_unbumped_change(work)
    proc = _run_guard(work, None, "git push origin main 2>&1 | tail -5")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "already the version live on origin/main" in proc.stderr


@pytest.mark.parametrize(
    "command",
    [
        'bash -lc "git push origin main"',
        "sh -c 'git push origin main'",
        "zsh -c 'git push origin main 2>&1'",
        "eval 'git push origin main'",
        "bash -c \"eval 'git push origin main'\"",
    ],
)
def test_push_wrapped_in_a_shell_string_is_guarded(tmp_path: Path, command: str) -> None:
    # The whole string is one shlex word, so the walker returned None and the
    # guard exited 0 without running any check.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _commit_unbumped_change(work)
    proc = _run_guard(work, None, command)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "already the version live on origin/main" in proc.stderr


@pytest.mark.parametrize("form", ["and", "semicolon", "shell_string"])
def test_leading_cd_retargets_the_checked_repo(tmp_path: Path, form: str) -> None:
    # `cd X && git push` pushes X's repo: from a non-git cwd every tier used
    # to be skipped.
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    _commit_unbumped_change(work)
    outside = tmp_path / "outside"
    outside.mkdir()
    command = {
        "and": f"cd {work} && git push origin main",
        "semicolon": f"cd {work.parent}; cd {work.name} && git push origin main",
        "shell_string": f"cd {work} && bash -lc 'git push origin main'",
    }[form]
    proc = _run_guard(work, None, command, cwd=outside)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "already the version live on origin/main" in proc.stderr


def test_leading_cd_to_another_repo_does_not_check_the_hook_cwd(tmp_path: Path) -> None:
    # Hook cwd holds an unbumped main; the command pushes a clean, different
    # repo. Checking the hook cwd's repo falsely blocked it.
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    dirty = _make_repo_pushed_at(tmp_path / "a", "1.0.0")
    _commit_unbumped_change(dirty)
    clean = _make_repo_pushed_at(tmp_path / "b", "1.0.0")
    proc = _run_guard(dirty, None, f"cd {clean} && git push origin main")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_leading_cd_directory_that_cannot_be_entered_blocks(tmp_path: Path) -> None:
    work = _make_repo_pushed_at(tmp_path, "1.0.0")
    proc = _run_guard(work, None, 'cd "$GUARD_TEST_UNSET_DIR" && git push origin main')
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "cannot enter the push's directory" in proc.stderr
    assert "decision: block" in proc.stderr
