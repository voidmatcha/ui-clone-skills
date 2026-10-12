"""Default-flow "done" guard: no done without a passing, fresh fast QA.

Default clone mode (skills/ui-reverse-engineering/SKILL.md) runs
`python -m ui_clone.fast recon` (writes `tmp/ref/<component>/recon.json`) and
closes out with `python -m ui_clone.fast qa ... --impl-root impl` (writes
`tmp/ref/<component>/fast-qa.json` with a top-level `"pass"` boolean). A
default-flow ref is identified by `recon.json`
(`ui_clone.hooks._default.is_default_mode_ref`). This is the only completion
guard for the default flow and never fires outside a clone project (no
`tmp/ref/` at all).

Two call sites:
  - `main()` — a Stop hook. Blocks the stop ONCE per turn (never loops: a
    re-entrant stop, `stop_hook_active` true, is always allowed) when any
    default-mode ref this session touched has missing, failing, or stale fast
    QA.
  - `declaration_block_reason()` — called from `pre_bash.main()` on every Bash
    command. Denies a
    declaration command (`git commit`/`git push`, `gh pr create`/`merge`)
    under the same condition, including through `git -C <dir>`, `git -c k=v`,
    and `command`/`env` wrappers (handled by `_is_declaration_command`'s
    `CMD_WRAPPED_POSITION_PREFIX`).

A report that did not fully pass is accepted only at tier PASS_WITH_CHECKER_LIMITS
(`ui_clone.fast.checker_limits.completion_tier` combined with
`ui_clone.fast.motion_receipts.motion_coverage`): zero failing rows, every
non-passing row carrying a receipt the hook re-validates, and every applicable
motion check run with its failing rows covered by a validated receipt. Any
unexplained unmeasurable row, health, GPU, opaque-frame problem, or failed or
unrun applicable motion check still blocks. Both outcomes name what the tier
covered (Fast QA only, or Fast QA plus motion checks).

Escape hatch: `UI_RE_SKIP_DEFAULT_DONE=1` disables both call sites.

Usage: python -m ui_clone.hooks.default_done
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from ui_clone.fast.checker_limits import TIER_LIMITS, completion_tier, with_motion
from ui_clone.fast.motion_receipts import motion_coverage
from ui_clone.hooks._default import (
    CMD_WRAPPED_POSITION_PREFIX,
    _flag_value,
    _shell_tokens,
    fast_invocation_args,
    find_project_root,
    is_default_mode_ref,
    load_json_safe,
    sanitize_command_for_deny,
    session_id_from_payload,
    should_enforce_ref_for_session,
    target_ref_dir_for_ui_re_command,
)
from ui_clone.impl_inputs import implementation_files, snapshot_impl_inputs

IMPL_ROOT_MARKER_NAME = ".default-done-impl-root"

_GIT_GLOBAL_OPTS = (
    r"(?:(?:-C|-c|--git-dir|--work-tree|--namespace|--exec-path)\s+\S+\s+"
    r"|--?[\w-]+(?:=\S+)?\s+)*"
)
_DECLARATION_PATTERNS = re.compile(
    rf"{CMD_WRAPPED_POSITION_PREFIX}(?:"
    rf"git\s+{_GIT_GLOBAL_OPTS}(?:commit|push)\b"
    r"|gh\s+pr\s+(?:create|merge|close)\b"
    r")"
)


def _is_declaration_command(cmd: str) -> bool:
    """Return whether *cmd* publishes or declares completion.

    Quoted arguments and heredoc bodies are blanked before matching so prose
    such as a commit message containing ``git push`` cannot trigger the guard.
    """
    if not cmd:
        return False
    if _DECLARATION_PATTERNS.search(sanitize_command_for_deny(cmd).lstrip()):
        return True
    return any(_DECLARATION_PATTERNS.search(inner) for inner in _shell_wrapped_commands(cmd))


def _shell_wrapped_commands(cmd: str) -> list[str]:
    """Inner scripts of ``sh|bash|zsh -c/-lc '<script>'`` (one level, sanitized)."""
    tokens = _shell_tokens(cmd)
    inner: list[str] = []
    for index, token in enumerate(tokens[:-1]):
        if token.rsplit("/", 1)[-1] not in {"sh", "bash", "zsh"}:
            continue
        for offset, flag in enumerate(tokens[index + 1 : index + 4]):
            if flag.startswith("-") and not flag.startswith("--") and "c" in flag:
                pos = index + 2 + offset
                if pos < len(tokens):
                    inner.append(sanitize_command_for_deny(tokens[pos]).lstrip())
                break
            if not flag.startswith("-"):
                break
    return inner


def record_fast_impl_root(cmd: str, project_root: Path, cwd: Path | None = None) -> None:
    """Remember the `--impl-root` passed to a `ui_clone.fast qa` command.

    Older reports lack implementation input fingerprints. Keep an absolute
    root marker for their freshness fallback. Bookkeeping is best-effort and
    never raises from the Bash PreToolUse hook.
    """
    tokens = _shell_tokens(cmd)
    if not tokens:
        return
    fast_args = fast_invocation_args(tokens)
    if not fast_args or fast_args[0] != "qa":
        return
    impl_root = _flag_value(fast_args[1:], "--impl-root")
    if not impl_root:
        return
    if any(char in impl_root for char in "$`"):
        return
    ref_dir = target_ref_dir_for_ui_re_command(cmd, project_root, cwd=cwd)
    if ref_dir is None:
        return
    try:
        implementation = Path(impl_root).expanduser()
        if not implementation.is_absolute():
            implementation = (cwd or project_root) / implementation
        ref_dir.mkdir(parents=True, exist_ok=True)
        (ref_dir / IMPL_ROOT_MARKER_NAME).write_text(str(implementation.resolve()), encoding="utf-8")
    except OSError:
        pass


def _resolve_impl_root(ref_dir: Path, project_root: Path) -> Path:
    """Priority: UI_CLONE_IMPL_ROOT env, the recorded `--impl-root` marker,
    else the default-mode convention `<project>/impl`."""
    env_root = os.environ.get("UI_CLONE_IMPL_ROOT", "").strip()
    if env_root:
        candidate = Path(env_root)
        if candidate.is_dir():
            return candidate
    marker = ref_dir / IMPL_ROOT_MARKER_NAME
    if marker.is_file():
        try:
            value = marker.read_text(encoding="utf-8").strip()
        except OSError:
            value = ""
        if value:
            candidate = Path(value)
            if not candidate.is_absolute():
                candidate = project_root / candidate
            return candidate
    return project_root / "impl"


def _newest_impl_mtime(impl_root: Path) -> float | None:
    """Legacy report fallback: include assets and config as well as source."""
    try:
        files = implementation_files(impl_root)
    except (OSError, RuntimeError):
        return None
    newest: float | None = None
    for path in files:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if newest is None or mtime > newest:
            newest = mtime
    return newest


def _stale_motion_results(ref_dir: Path, project_root: Path, report: dict[str, Any], families: dict[str, Any]) -> str:
    """Motion result files last written before the newest implementation file, as a comma list ('' when fresh)."""
    inputs = report.get("implementationInputs")
    root = inputs.get("root") if isinstance(inputs, dict) else None
    impl_root = Path(root) if isinstance(root, str) else _resolve_impl_root(ref_dir, project_root)
    newest = _newest_impl_mtime(impl_root) if impl_root.is_dir() else None
    if newest is None:
        return ""
    stale = []
    for name in sorted({str(f.get("resultFile")) for f in families.values() if isinstance(f, dict) and f.get("resultFile")}):
        try:
            if (ref_dir / name).stat().st_mtime < newest:
                stale.append(name)
        except OSError:
            stale.append(name)
    return ", ".join(stale)


def _qa_problem(ref_dir: Path, project_root: Path) -> str | None:
    """Blocking reason for `ref_dir`'s fast QA, or None when it is clean."""
    component = ref_dir.name
    qa_path = ref_dir / "fast-qa.json"
    if not qa_path.is_file():
        return (
            f"'{component}': fast QA has not been run ({qa_path} is missing). "
            f"Run: python -m ui_clone.fast qa <ref-url> <impl-url> {component} <session> "
            f"--ref-root {ref_dir.parent} --impl-root impl"
        )
    report: dict[str, Any] | None = load_json_safe(qa_path)
    if report is None:
        return (
            f"'{component}': fast QA report at {qa_path} is unreadable/corrupt. "
            f"Re-run: python -m ui_clone.fast qa <ref-url> <impl-url> {component} <session> "
            f"--ref-root {ref_dir.parent} --impl-root impl"
        )
    if report.get("pass") is not True:
        # PASS_WITH_CHECKER_LIMITS is re-derived from the stored rows, never read from the stored label.
        derived = with_motion(completion_tier(report), motion_coverage(ref_dir))
        stored = report.get("completion")
        stored_fast = (stored.get("fastQaTier") or stored.get("tier")) if isinstance(stored, dict) else None
        if derived["tier"] == TIER_LIMITS and stored_fast == TIER_LIMITS:
            stale = _stale_motion_results(ref_dir, project_root, report, derived["motionFamilies"])
            if stale:
                return (
                    f"'{component}': motion results are older than the implementation they cover ({stale}). "
                    "Re-run the applicable motion checks, then fast qa."
                )
        else:
            reasons = "; ".join(derived["incompleteReasons"][:3])
            return (
                f"'{component}': fast QA did not pass (pass={report.get('pass')!r}, tier={derived['tier']}, "
                f"covers: {derived['coverageText']}) at {qa_path}"
                + (f": {reasons}" if reasons else "")
                + ". Fix the reported diffs, then re-run fast qa and the applicable motion checks."
            )
    scope = report.get("scope")
    if not isinstance(scope, dict) or scope.get("acceptanceEligible") is not True:
        return (
            f"'{component}': {qa_path} is an iteration-only QA report, not final acceptance evidence. "
            "Run fast qa without --widths so the complete canonical sweep is recorded."
        )
    inputs = report.get("implementationInputs")
    if inputs is not None:
        if (not isinstance(inputs, dict) or not isinstance(inputs.get("root"), str)
                or not Path(inputs["root"]).is_absolute() or not isinstance(inputs.get("files"), dict)
                or inputs.get("error")):
            return f"'{component}': implementation inputs are unmeasurable. Re-run fast qa with --impl-root."
        excluded = inputs.get("excludedPaths", [])
        if not isinstance(excluded, list) or not all(isinstance(path, str) for path in excluded):
            return f"'{component}': implementation input exclusions are unreadable. Re-run fast qa."
        current = snapshot_impl_inputs(Path(inputs["root"]), (Path(path) for path in excluded))
        if current.get("error"):
            return (
                f"'{component}': implementation inputs are unmeasurable: {current['error']}. "
                "Re-run fast qa with --impl-root."
            )
        if current != inputs:
            return (
                f"'{component}': fast QA is stale or implementation inputs are unavailable — "
                "source, assets or configuration changed. Re-run fast qa with --impl-root."
            )
        return None
    impl_root = _resolve_impl_root(ref_dir, project_root)
    if (ref_dir / IMPL_ROOT_MARKER_NAME).is_file() and not impl_root.is_dir():
        return f"'{component}': recorded implementation directory is missing ({impl_root}). Re-run fast qa."
    if impl_root.is_dir():
        try:
            qa_mtime = qa_path.stat().st_mtime
        except OSError:
            qa_mtime = None
        newest = _newest_impl_mtime(impl_root)
        if qa_mtime is not None and newest is not None and newest > qa_mtime:
            return (
                f"'{component}': fast QA at {qa_path} is stale — implementation source under "
                f"{impl_root} changed after it was written. Re-run: python -m ui_clone.fast qa "
                f"<ref-url> <impl-url> {component} <session> --ref-root {ref_dir.parent} "
                f"--impl-root {impl_root}"
            )
    return None


def _tier_notice(ref_dir: Path) -> str | None:
    """One line saying which tier a clean ref was accepted at and what that tier covered."""
    report = load_json_safe(ref_dir / "fast-qa.json")
    if not isinstance(report, dict):
        return None
    derived = with_motion(completion_tier(report), motion_coverage(ref_dir))
    tier = derived["tier"]
    if tier == TIER_LIMITS:
        measured = "; ".join(f"not measured: {item}" for item in derived["notMeasured"])
        return f"'{ref_dir.name}': PASS_WITH_CHECKER_LIMITS (not a complete pass; covers: {derived['coverageText']}; {measured})"
    return f"'{ref_dir.name}': {tier} (covers: {derived['coverageText']})"


def _touched_default_mode_refs(project_root: Path, session_id: str) -> list[Path]:
    """Default-mode refs this session touched (session ownership markers)."""
    search_root = project_root / "tmp" / "ref"
    if not search_root.is_dir():
        return []
    refs: list[Path] = []
    for entry in sorted(search_root.iterdir()):
        if not entry.is_dir() or not is_default_mode_ref(entry):
            continue
        if should_enforce_ref_for_session(entry, session_id):
            refs.append(entry)
    return refs


def _skip_enforcement() -> bool:
    return os.environ.get("UI_RE_SKIP_DEFAULT_DONE", "").strip() == "1"


def _block_reason(project_root: Path, session_id: str) -> str | None:
    """Combined blocking reason across every touched default-mode ref, or None."""
    problems = [
        problem
        for ref_dir in _touched_default_mode_refs(project_root, session_id)
        if (problem := _qa_problem(ref_dir, project_root)) is not None
    ]
    if not problems:
        return None
    header = (
        "⛔ UI-RE default-mode done guard: fast QA is not clean for this clone. "
        "Declaring done (or stopping) before it passes ships an unverified clone."
    )
    return "\n\n".join([header, *problems])


def declaration_block_reason(cmd: str, project_root: Path, session_id: str) -> str | None:
    """Block reason for a declaration command (commit/push/PR), or None to allow.

    Called from `pre_bash.main()` on every Bash command;
    `_is_declaration_command` already recognizes `git -C <dir>`, `git -c k=v`,
    and `command`/`env` wrapper forms.
    """
    if _skip_enforcement() or not _is_declaration_command(cmd):
        return None
    return _block_reason(project_root, session_id)


def _coerce_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def main() -> None:
    if _skip_enforcement():
        sys.exit(0)

    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    data: dict[str, Any] = {}
    if raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            data = parsed

    # Re-entrancy guard: never loop. A stop hook re-invoked because THIS (or
    # any other) Stop hook already blocked once carries stop_hook_active=true;
    # allow it through unconditionally rather than blocking a second time.
    if _coerce_bool(data.get("stop_hook_active")):
        sys.exit(0)

    project_root = find_project_root()
    if not (project_root / "tmp" / "ref").is_dir():
        # Not a clone project at all — no enforcement.
        sys.exit(0)

    session_id = session_id_from_payload(data)
    reason = _block_reason(project_root, session_id)
    if reason is None:
        notices = [n for ref in _touched_default_mode_refs(project_root, session_id) if (n := _tier_notice(ref))]
        if notices:
            print(json.dumps({"systemMessage": "default-done accepted: " + " | ".join(notices)}, ensure_ascii=False))
        sys.exit(0)
    print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))


if __name__ == "__main__":
    main()
