"""Default-flow completion and declaration guards."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from ui_clone.hooks._default import mark_ref_session

from ._helpers import run_hook

SESSION = "sess-default-done"


def _recon_ref(root: Path, component: str = "site") -> Path:
    ref = root / "tmp" / "ref" / component
    ref.mkdir(parents=True)
    (ref / "recon.json").write_text(json.dumps({"url": "https://example.org"}))
    return ref


def _mark(ref: Path, session_id: str = SESSION) -> None:
    mark_ref_session(ref, session_id, source="test")


def _impl_dir(root: Path) -> Path:
    impl = root / "impl" / "src" / "components"
    impl.mkdir(parents=True)
    return impl


def _write_passing_qa(ref: Path, *, mtime: float | None = None) -> Path:
    qa = ref / "fast-qa.json"
    qa.write_text(
        json.dumps(
            {
                "pass": True,
                "component": ref.name,
                "scope": {"mode": "final", "acceptanceEligible": True,
                          "executedWidths": [1440, 768, 390, 1024, 1280, 1600]},
            }
        )
    )
    if mtime is not None:
        os.utime(qa, (mtime, mtime))
    return qa


def _write_failing_qa(ref: Path) -> Path:
    qa = ref / "fast-qa.json"
    qa.write_text(json.dumps({"pass": False, "component": ref.name}))
    return qa


def _stop_env(root: Path) -> dict:
    return {"CLAUDE_PROJECT_DIR": str(root)}


def _stop_payload(session_id: str = SESSION, stop_hook_active: bool = False) -> str:
    return json.dumps({"session_id": session_id, "stop_hook_active": stop_hook_active})


def _decl_payload(cmd: str, session_id: str = SESSION) -> str:
    return json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": session_id}
    )


def _blocked(out: str) -> bool:
    return '"decision": "block"' in out or '"decision":"block"' in out


# ── Stop hook ──────────────────────────────────────────────────────────────


def test_stop_blocks_once_when_fast_qa_missing(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "fast QA has not been run" in r.stdout and "wait for it" in r.stdout


def test_stop_blocks_when_fast_qa_failing(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _write_failing_qa(ref)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "did not pass" in r.stdout


def test_stop_blocks_iteration_only_fast_qa(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    (ref / "fast-qa.json").write_text(
        json.dumps({"pass": True, "scope": {"mode": "iteration", "acceptanceEligible": False}})
    )
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "iteration-only" in r.stdout


def test_stop_rederives_scope_from_executed_widths(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    qa = _write_passing_qa(ref)
    report = json.loads(qa.read_text())
    report["scope"]["executedWidths"] = [1440, 768, 390]
    qa.write_text(json.dumps(report))
    stopped = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(stopped.stdout) and "iteration-only" in stopped.stdout


def test_stop_blocks_when_fast_qa_stale(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    qa = _write_passing_qa(ref, mtime=time.time() - 3600)
    impl = _impl_dir(tmp_path)
    (impl / "Hero.tsx").write_text("export const Hero = () => null;")
    assert (impl / "Hero.tsx").stat().st_mtime > qa.stat().st_mtime
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "stale" in r.stdout


def test_stop_allows_when_fast_qa_passes_fresh(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    impl = _impl_dir(tmp_path)
    (impl / "Hero.tsx").write_text("export const Hero = () => null;")
    time.sleep(0.01)
    _write_passing_qa(ref)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert not _blocked(r.stdout), r.stdout[:400]
    assert r.returncode == 0


def test_stop_and_declarations_block_stored_pass_with_failed_splash(tmp_path: Path) -> None:
    from ui_clone.hooks.default_done import declaration_block_reason

    ref = _recon_ref(tmp_path)
    _mark(ref)
    _write_passing_qa(ref)
    _splash_motion(ref, SPLASH_FAILED)
    stopped = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(stopped.stdout)
    for command in ("git push origin main", "gh pr create --fill"):
        assert declaration_block_reason(command, tmp_path, SESSION) is not None


def test_stop_blocks_stored_pass_with_unrun_splash(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _write_passing_qa(ref)
    _splash_motion(ref, None)
    stopped = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(stopped.stdout)


def test_stop_blocks_stored_pass_with_click_failure_and_hover_unmeasurable(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _write_passing_qa(ref)
    transitions = ref / "transitions"
    transitions.mkdir()
    (transitions / "click-state-result.txt").write_text(
        "## Click state\n❌ nav-card divergence [single]\n"
        "❌ 1/1 click target-run(s) diverged, 0/1 UNMEASURABLE; discovery incomplete=0\n")
    (transitions / "hover-state-result.txt").write_text(
        "## .nav-link [single]\n⚠️ .nav-link unmeasurable-after-retry [single] — status 2\n"
        "⚠️ 1/1 hover target-run(s) unmeasurable\n")
    stopped = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(stopped.stdout)
    assert "motion click" in stopped.stdout and "motion hover" in stopped.stdout


def test_stop_blocks_malformed_gpu_instead_of_crashing(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    qa = _write_passing_qa(ref)
    report = json.loads(qa.read_text())
    report.update({"pass": False, "gpu": [None]})
    qa.write_text(json.dumps(report))
    stopped = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert stopped.returncode == 0 and _blocked(stopped.stdout), stopped.stdout + stopped.stderr


def test_completion_derivation_exception_blocks_declaration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ui_clone.hooks import default_done

    ref = _recon_ref(tmp_path)
    _mark(ref)
    _write_passing_qa(ref)

    def broken(*_args: object) -> None:
        raise RuntimeError("bad motion evidence")

    monkeypatch.setattr(default_done, "final_completion", broken)
    reason = default_done.declaration_block_reason("git push", tmp_path, SESSION)
    assert reason is not None and "completion could not be derived: bad motion evidence" in reason


def test_stored_fast_pass_accepts_a_derived_motion_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ui_clone.hooks import default_done

    ref = _recon_ref(tmp_path)
    _write_passing_qa(ref)
    monkeypatch.setattr(default_done, "final_completion", lambda *_args: {
        "tier": "PASS_WITH_CHECKER_LIMITS", "fastQaTier": "PASS",
        "motionFamilies": {"click": {"status": "limit"}}, "coverageText": "Fast QA plus motion checks (click limit)",
        "incompleteReasons": [], "notMeasured": ["click timing"],
    })
    assert default_done._qa_problem(ref, tmp_path) is None


def test_stop_hook_active_never_loops(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    # Missing fast-qa.json would normally block...
    r1 = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r1.stdout)
    # ...but a re-entrant stop (stop_hook_active=true) is always allowed, so
    # the same unresolved failure can never loop the turn.
    r2 = run_hook(
        "ui_clone.hooks.default_done",
        _stop_payload(stop_hook_active=True),
        env=_stop_env(tmp_path),
    )
    assert not _blocked(r2.stdout), r2.stdout[:400]


def test_stop_allows_ref_untouched_by_this_session(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref, session_id="other-session")
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(SESSION), env=_stop_env(tmp_path))
    assert not _blocked(r.stdout), r.stdout[:400]


def test_legacy_pipeline_state_does_not_disable_default_guard(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    (ref / "pipeline-state.json").write_text(json.dumps({"current_gate": "reference"}))
    _mark(ref)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]


def test_stop_allows_non_clone_project(tmp_path: Path) -> None:
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert not _blocked(r.stdout), r.stdout[:400]
    assert r.returncode == 0


def test_stop_skip_env_disables_enforcement(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    env = _stop_env(tmp_path)
    env["UI_RE_SKIP_DEFAULT_DONE"] = "1"
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=env)
    assert not _blocked(r.stdout), r.stdout[:400]


# ── Declaration commands (via the pre_bash dispatcher) ──────────────────────


def test_declaration_blocked_when_fast_qa_missing(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("git commit -m done"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert _blocked(out), out[:400]
    assert "fast QA" in out


def test_declaration_blocked_with_git_dashC_wrapper(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload(f"git -C {tmp_path / 'impl'} push origin main"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert _blocked(out), out[:400]


def test_declaration_blocked_with_git_dashc_config_wrapper(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("git -c user.name=x commit -m done"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert _blocked(out), out[:400]


def test_declaration_blocked_with_command_wrapper(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("command git push origin main"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert _blocked(out), out[:400]


def test_declaration_blocked_with_env_wrapper(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("env FOO=1 git push origin main"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert _blocked(out), out[:400]


def test_declaration_blocked_for_gh_pr_create(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("gh pr create --fill"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert _blocked(out), out[:400]


def test_declaration_allowed_when_fast_qa_passes_fresh(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    impl = _impl_dir(tmp_path)
    (impl / "Hero.tsx").write_text("export const Hero = () => null;")
    time.sleep(0.01)
    _write_passing_qa(ref)
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("git commit -m done"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert not _blocked(out), out[:400]


def test_non_declaration_bash_command_unaffected(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("git status"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert not _blocked(out), out[:400]


def test_declaration_allowed_non_clone_project(tmp_path: Path) -> None:
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("git commit -m done"),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert not _blocked(out), out[:400]


# ── record_fast_impl_root / --impl-root resolution ──────────────────────────


def test_fast_qa_command_marks_session_and_records_impl_root(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    cmd = (
        f"python -m ui_clone.fast qa https://ref.example https://impl.example "
        f"{ref.name} {SESSION} --ref-root tmp/ref --impl-root impl"
    )
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload(cmd),
        env=_stop_env(tmp_path),
    )
    out = r.stdout + r.stderr
    assert not _blocked(out), out[:400]
    assert (ref / ".ui-re-sessions").is_dir()
    marker = ref / ".default-done-impl-root"
    assert marker.is_file()
    assert marker.read_text(encoding="utf-8").strip() == str(tmp_path / "impl")


def test_unexpanded_shell_values_never_become_ref_dirs(tmp_path: Path) -> None:
    """PreToolUse sees command text before the shell expands it; a literal
    `--ref-root $R` once created a directory named `$R` in the project."""
    from ui_clone.hooks._default import target_ref_dir_for_ui_re_command

    for cmd in (
        "uv run python -m ui_clone.fast qa https://r http://i fe s --ref-root $R",
        "python -m ui_clone.fast recon https://r $COMP s",
        "python -m ui_clone.fast qa https://r http://i fe s --ref-root `pwd`/x",
    ):
        assert target_ref_dir_for_ui_re_command(cmd, tmp_path) is None, cmd
    resolved = target_ref_dir_for_ui_re_command(
        "python -m ui_clone.fast recon https://r fe s", tmp_path
    )
    assert resolved == tmp_path / "tmp" / "ref" / "fe"


def test_capture_and_decode_recon_do_not_register_clone_completion(tmp_path: Path) -> None:
    for intent in ("capture", "decode"):
        component = f"only-{intent}"
        r = run_hook(
            "ui_clone.hooks.pre_bash",
            _decl_payload(
                f"python -m ui_clone.fast recon https://r {component} s --intent {intent}"
            ),
            env=_stop_env(tmp_path),
        )
        assert not _blocked(r.stdout + r.stderr)
        assert not (tmp_path / "tmp" / "ref" / component / ".ui-re-sessions").exists()


def test_clone_recon_registers_completion_by_default(tmp_path: Path) -> None:
    r = run_hook(
        "ui_clone.hooks.pre_bash",
        _decl_payload("python -m ui_clone.fast recon https://r clone-site s"),
        env=_stop_env(tmp_path),
    )
    assert not _blocked(r.stdout + r.stderr)
    assert (tmp_path / "tmp" / "ref" / "clone-site" / ".ui-re-sessions").is_dir()


def test_default_hooks_do_not_import_pipeline_state() -> None:
    code = """
import builtins
real_import = builtins.__import__
def guarded(name, *args, **kwargs):
    if name == 'ui_clone.state':
        raise AssertionError('default hooks imported ui_clone.state')
    return real_import(name, *args, **kwargs)
builtins.__import__ = guarded
import ui_clone.hooks.default_done
import ui_clone.hooks.pre_bash
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


# --- invocation forms, cwd, positionals, wrappers (review fixes) ---------------

import pytest  # noqa: E402

from ui_clone.hooks import _default  # noqa: E402
from ui_clone.hooks.default_done import (  # noqa: E402
    _is_declaration_command,
    _newest_impl_mtime,
    _qa_problem,
    record_fast_impl_root,
)
from ui_clone.impl_inputs import snapshot_impl_inputs  # noqa: E402


@pytest.mark.parametrize("name", ["public/hero.png", "index.html", "vite.config.ts"])
def test_legacy_guard_detects_changed_assets_and_entry_inputs(tmp_path: Path, name: str) -> None:
    ref = _recon_ref(tmp_path)
    _impl_dir(tmp_path)
    qa = _write_passing_qa(ref, mtime=200)
    path = tmp_path / "impl" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("changed after QA")
    os.utime(path, (300, 300))
    assert qa.stat().st_mtime < path.stat().st_mtime
    assert "stale" in (_qa_problem(ref, tmp_path) or "")


@pytest.mark.parametrize("change", ["modify", "delete", "add"])
def test_guard_checks_snapshot_even_without_newer_mtime(tmp_path: Path, change: str) -> None:
    ref = _recon_ref(tmp_path)
    _impl_dir(tmp_path)
    impl = tmp_path / "impl"
    asset = impl / "public/hero.png"
    asset.parent.mkdir()
    asset.write_bytes(b"original")
    os.utime(asset, (100, 100))
    qa = _write_passing_qa(ref, mtime=200)
    report = json.loads(qa.read_text())
    report["implementationInputs"] = snapshot_impl_inputs(impl)
    qa.write_text(json.dumps(report))
    assert _qa_problem(ref, tmp_path) is None
    if change == "delete":
        asset.unlink()
    else:
        changed = asset if change == "modify" else impl / "index.html"
        changed.write_bytes(b"changed")
        os.utime(changed, (100, 100))
    assert "stale" in (_qa_problem(ref, tmp_path) or "")


def test_nested_execution_records_absolute_impl_root_and_detects_staleness(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    cwd = tmp_path / "nested"
    src = cwd / "impl/src"
    src.mkdir(parents=True)
    _write_passing_qa(ref, mtime=200)
    cmd = "python -m ui_clone.fast qa https://r http://i site s --ref-root ../tmp/ref --impl-root impl"
    record_fast_impl_root(cmd, tmp_path, cwd=cwd)
    assert (ref / ".default-done-impl-root").read_text() == str(cwd / "impl")
    changed = src / "App.tsx"
    changed.write_text("changed after QA")
    os.utime(changed, (300, 300))
    assert "stale" in (_qa_problem(ref, tmp_path) or "")


def test_recorded_missing_impl_directory_blocks_completion(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _write_passing_qa(ref)
    record_fast_impl_root(
        "python -m ui_clone.fast qa https://r http://i site s --impl-root missing", tmp_path,
    )
    assert "missing" in (_qa_problem(ref, tmp_path) or "")


@pytest.mark.parametrize(
    "cmd",
    [
        "python -m ui_clone.fast recon https://x.test site s1",
        "node bin/ui-clone recon https://x.test site s1",
        "node bin/ui-clone fast recon https://x.test site s1",
        "node .agents/skills/ui-reverse-engineering/scripts/ui-clone.mjs recon https://x.test site s1",
        "npx ui-clone-cli recon https://x.test site s1",
        "npx -y ui-clone-cli@latest fast recon https://x.test site s1",
        "ui-clone recon https://x.test site s1",
    ],
)
def test_all_cli_forms_resolve_ref_dir(tmp_path: Path, cmd: str) -> None:
    assert _default.target_ref_dir_for_ui_re_command(cmd, tmp_path) == tmp_path / "tmp/ref/site"


def test_qa_and_gpu_forms_resolve(tmp_path: Path) -> None:
    qa = "node bin/ui-clone qa https://a https://b comp s1"
    assert _default.target_ref_dir_for_ui_re_command(qa, tmp_path) == tmp_path / "tmp/ref/comp"
    bridge = "node .agents/skills/ui-reverse-engineering/scripts/ui-clone.mjs"
    assert _default.target_ref_dir_for_ui_re_command(f"{bridge} qa a b comp s", tmp_path) == tmp_path / "tmp/ref/comp"
    assert _default.fast_invocation_args(["node", "other/ui-clone.mjs", "qa"]) is None
    gpu = "ui-clone gpu https://b comp s1"
    assert _default.target_ref_dir_for_ui_re_command(gpu, tmp_path) == tmp_path / "tmp/ref/comp"


def test_options_before_positionals(tmp_path: Path) -> None:
    cmd = "python -m ui_clone.fast qa --ref-root out --jobs 1 --impl-root=impl https://a https://b comp s1"
    assert _default.target_ref_dir_for_ui_re_command(cmd, tmp_path) == tmp_path / "out/comp"


def test_relative_ref_root_uses_payload_cwd(tmp_path: Path) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    cmd = "python -m ui_clone.fast recon https://x site s1 --ref-root r"
    assert _default.target_ref_dir_for_ui_re_command(cmd, tmp_path, cwd=sub) == sub / "r/site"
    outside = tmp_path.parent
    assert (
        _default.target_ref_dir_for_ui_re_command(cmd, tmp_path, cwd=outside) == tmp_path / "r/site"
    )
    escape = "python -m ui_clone.fast recon https://x site s1 --ref-root ../../etc"
    assert _default.target_ref_dir_for_ui_re_command(escape, tmp_path, cwd=sub) is None


@pytest.mark.parametrize("component", ["..", "../x", "a..b", "a\\b", "a/b"])
def test_bad_components_rejected(tmp_path: Path, component: str) -> None:
    cmd = f"python -m ui_clone.fast recon https://x '{component}' s1"
    assert _default.target_ref_dir_for_ui_re_command(cmd, tmp_path) is None


def test_extract_command_accepts_list() -> None:
    data = {"tool_input": {"command": ["git", "commit", "-m", "a b"]}}
    assert _default.extract_tool_command(data) == "git commit -m 'a b'"


def test_shell_wrapped_declaration_detected() -> None:
    assert _is_declaration_command("bash -lc 'git commit -m x'")
    assert _is_declaration_command('sh -c "git push origin main"')
    assert not _is_declaration_command("bash -c 'echo hi'")


def test_newest_mtime_prunes_and_ignores_absolute_excluded_parts(tmp_path: Path) -> None:
    src = tmp_path / "build" / "impl" / "src"  # 'build' in the absolute path must not exclude
    (src / "node_modules").mkdir(parents=True)
    (src / "a.tsx").write_text("x")
    os.utime(src / "a.tsx", (100, 100))
    (src / "node_modules" / "b.js").write_text("x")
    assert _newest_impl_mtime(src.parent) == 100


def test_shim_activates_for_node_and_npx_forms(tmp_path: Path) -> None:
    shim = Path(__file__).resolve().parents[2] / "hooks" / "shim.sh"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "ran"
    uv = fake_bin / "uv"
    uv.write_text(f"#!/bin/sh\ntouch {marker}\n")
    uv.chmod(0o755)
    env = {
        **os.environ,
        "CLAUDE_PROJECT_DIR": str(tmp_path),
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
    }
    for cmd, expect in [
        ("node bin/ui-clone recon u c s", True),
        ("npx ui-clone-cli qa a b c s", True),
        ("ui-clone recon u c s", True),
        ("ls", False),
    ]:
        marker.unlink(missing_ok=True)
        payload = json.dumps({"tool_input": {"command": cmd}})
        subprocess.run(
            ["bash", str(shim), "ui_clone.hooks.pre_bash"],
            input=payload,
            text=True,
            env=env,
            capture_output=True,
        )
        assert marker.exists() is expect, cmd


def test_guard_reports_budget_exhaustion_as_unmeasurable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ui_clone.impl_inputs as inputs

    ref = _recon_ref(tmp_path)
    _impl_dir(tmp_path)
    (tmp_path / "impl/index.html").write_text("authored")
    qa = _write_passing_qa(ref)
    report = json.loads(qa.read_text())
    report["implementationInputs"] = snapshot_impl_inputs(tmp_path / "impl")
    qa.write_text(json.dumps(report))
    monkeypatch.setattr(inputs, "SNAPSHOT_TIMEOUT_SECONDS", 0.0)
    assert "unmeasurable" in (_qa_problem(ref, tmp_path) or "")


# ── PASS_WITH_CHECKER_LIMITS ───────────────────────────────────────────────


def _limit_qa(ref: Path, *, extra_check: bool = False, tamper: bool = False, stored_tier: str = "PASS_WITH_CHECKER_LIMITS") -> None:
    samples = [
        {"cloneDiff": 0.0, "cloneSsim": 1.0, "baselineDiff": 0.0586, "baselineSsim": 0.8824} for _ in range(3)
    ]
    if tamper:
        samples[1]["cloneDiff"] = 0.2
    row = {
        "offset": 6300, "pass": False, "status": "noise-bound",
        "checkerLimit": {"reason": "reference-baseline-outlier", "receipt": {
            "requested": 3, "sliceThreshold": 0.03, "ssimThreshold": 0.9, "samples": samples}},
        "independentCalibration": {"source": "independentReload", "samples": {"count": 3, "requested": 3,
            "shortfall": 0, "items": [{"cloneDiff": item["cloneDiff"], "cloneSsim": item["cloneSsim"],
                                    "diffFraction": item["baselineDiff"], "ssim": item["baselineSsim"]}
                                   for item in samples]}},
    }
    checks = [{"name": "reveal-trigger", "pass": False, "status": "unmeasurable"}] if extra_check else []
    (ref / "fast-qa.json").write_text(json.dumps({
        "pass": False, "completion": {"tier": stored_tier}, "health": {"pass": True, "checks": []},
        "opaqueFrames": {"pass": True}, "gpu": [],
        "widths": {"1440": {"width": 1440, "pass": False, "heightPass": True, "checks": checks,
                            "sections": [], "slices": [row]}},
        "scope": {"mode": "final", "acceptanceEligible": True,
                  "executedWidths": [1440, 768, 390, 1024, 1280, 1600]},
    }))


def test_stop_allows_a_receipted_checker_limit_tier(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert not _blocked(r.stdout), r.stdout[:400]


def test_stop_blocks_a_limit_tier_beside_an_unexplained_unmeasurable_row(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref, extra_check=True)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "reveal-trigger" in r.stdout and "tier=INCOMPLETE" in r.stdout


def test_stop_blocks_a_limit_tier_whose_receipt_no_longer_holds(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref, tamper=True)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]


def test_stop_blocks_when_the_stored_tier_label_is_missing(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref, stored_tier="INCOMPLETE")
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]


def test_stop_blocks_a_limit_tier_that_is_not_final_scope(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref)
    report = json.loads((ref / "fast-qa.json").read_text())
    report["scope"] = {"mode": "iteration", "acceptanceEligible": False}
    (ref / "fast-qa.json").write_text(json.dumps(report))
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "iteration-only" in r.stdout


# ── motion coverage of the limit tier ──────────────────────────────────────


def _splash_motion(ref: Path, result: str | None) -> None:
    (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {"hasTransientOverlay": True}}))
    if result is not None:
        (ref / "transitions").mkdir(exist_ok=True)
        (ref / "transitions" / "video-motion-result.txt").write_text(result)


SPLASH_CLEAN = "## Splash / intro (splash)\n\n✅ Splash / intro clean\n\n✅ all 1 mode(s) within SSIM threshold\n# video-motion-compare: COMPLETE\n"
SPLASH_FAILED = ("## Splash / intro (splash)\n\n❌ Splash / intro divergence — inspect x\n\n"
                 "❌ 1/1 mode(s) diverged\n# video-motion-compare: COMPLETE\n")


def test_stop_blocks_a_limit_tier_when_an_applicable_motion_check_never_ran(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref)
    _splash_motion(ref, None)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "motion splash" in r.stdout and "tier=INCOMPLETE" in r.stdout and "Fast QA plus motion checks" in r.stdout


def test_stop_blocks_a_limit_tier_when_a_motion_check_failed_without_a_receipt(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref)
    _splash_motion(ref, SPLASH_FAILED)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "without a validated receipt" in r.stdout


def test_stop_allows_a_limit_tier_with_passing_motion_and_says_what_it_covered(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref)
    _splash_motion(ref, SPLASH_CLEAN)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert not _blocked(r.stdout), r.stdout[:400]
    message = json.loads(r.stdout)["systemMessage"]
    assert "PASS_WITH_CHECKER_LIMITS" in message and "not a complete pass" in message
    assert "Fast QA plus motion checks (splash pass)" in message and "not measured" in message


def test_stop_names_fast_qa_only_coverage_when_no_motion_check_applies(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert not _blocked(r.stdout), r.stdout[:400]
    assert "covers: Fast QA only" in json.loads(r.stdout)["systemMessage"]


def test_stop_allows_a_stored_limit_label_written_before_motion_ran(tmp_path: Path) -> None:
    # fast-qa.json stores the combined tier at write time (INCOMPLETE while motion was unrun) beside fastQaTier.
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref, stored_tier="INCOMPLETE")
    report = json.loads((ref / "fast-qa.json").read_text())
    report["completion"]["fastQaTier"] = "PASS_WITH_CHECKER_LIMITS"
    (ref / "fast-qa.json").write_text(json.dumps(report))
    _splash_motion(ref, SPLASH_CLEAN)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert not _blocked(r.stdout), r.stdout[:400]


def test_stop_blocks_a_limit_tier_whose_motion_results_predate_the_implementation(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _limit_qa(ref)
    _splash_motion(ref, SPLASH_CLEAN)
    result = ref / "transitions" / "video-motion-result.txt"
    os.utime(result, (time.time() - 3600, time.time() - 3600))
    impl = _impl_dir(tmp_path)
    (impl / "Hero.tsx").write_text("export const Hero = () => null;")
    blocked = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(blocked.stdout), blocked.stdout[:400]
    assert "motion results are older" in blocked.stdout and "video-motion-result.txt" in blocked.stdout
    now = time.time() + 5
    for rerun in (result, ref / "fast-qa.json"):  # both recorders reran after the last edit
        os.utime(rerun, (now, now))
    allowed = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert not _blocked(allowed.stdout), allowed.stdout[:400]


def test_stop_blocks_a_blocked_recon_even_with_passing_qa(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    (ref / "recon.json").write_text(json.dumps({"url": "https://example.org", "captureStatus": "blocked"}))
    _mark(ref)
    _write_passing_qa(ref)
    r = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(r.stdout), r.stdout[:400]
    assert "captureStatus blocked" in r.stdout


def test_stop_blocks_incomplete_and_capture_error_recon(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _write_passing_qa(ref)
    for status in ("incomplete", "error"):
        (ref / "recon.json").write_text(json.dumps({"url": "https://example.org",
            "captureStatus": status, "steps": [{"step": "open", "ok": False}]}))
        result = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
        assert _blocked(result.stdout), result.stdout[:400]
        assert f"captureStatus {status}" in result.stdout


def test_stop_allows_capture_error_only_from_close(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _write_passing_qa(ref)
    (ref / "recon.json").write_text(json.dumps({"url": "https://example.org",
        "captureStatus": "error", "steps": [{"step": "open", "ok": True},
                                             {"step": "close", "ok": False}]}))
    result = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert not _blocked(result.stdout), result.stdout[:400]


def test_stop_blocks_capture_error_without_step_receipts(tmp_path: Path) -> None:
    ref = _recon_ref(tmp_path)
    _mark(ref)
    _write_passing_qa(ref)
    (ref / "recon.json").write_text(json.dumps({"captureStatus": "error"}))
    result = run_hook("ui_clone.hooks.default_done", _stop_payload(), env=_stop_env(tmp_path))
    assert _blocked(result.stdout), result.stdout[:400]


def test_a_subshell_bracket_is_not_part_of_the_ref_root(tmp_path: Path) -> None:
    from ui_clone.hooks._default import target_ref_dir_for_ui_re_command

    qa = "python -m ui_clone.fast qa https://a.test/ http://127.0.0.1:1/ site s --ref-root tmp/diag"
    for command in (f"(time {qa}) > qa.log 2>&1 &", f"{qa}; echo done", f"{qa}|tail"):
        assert target_ref_dir_for_ui_re_command(command, tmp_path) == tmp_path / "tmp/diag/site"
