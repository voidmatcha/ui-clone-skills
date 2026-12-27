"""Exercise the files that survive copying skill directories without the engine."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROUTER = Path("ui-reverse-engineering/scripts/ui-clone.mjs")
FIT = Path("visual-debug/scripts/motion-fit")
CAPTURE = Path("ui-capture/scripts/capture-ready")
TRACK = [{"ms": i * 100, "px": i * 10} for i in range(5)]
WINDOW = {"requestedMs": 450, "beforeMs": 460, "afterMs": 480, "earlyMs": 5, "lateMs": 100}


def copied(home: Path, *names: str) -> Path:
    skills = home / "installed skills"
    for name in names:
        shutil.copytree(ROOT / "skills" / name, skills / name, ignore=shutil.ignore_patterns("__pycache__"))
    return skills


def run(
    home: Path, script: Path, *args: str, data: object = None, root: Path | None = None,
    path: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    cwd = home / "unrelated project"
    cwd.mkdir(exist_ok=True)
    front = [str(path)] if path else []
    search = os.pathsep.join([*front, str(Path(sys.executable).parent), os.environ["PATH"]])
    env = {"HOME": str(home), "PATH": search, "UI_CLONE_CLI_PYTHON_DIRECT": "1"}
    if root is not None:
        env["UI_CLONE_ROOT"] = str(root)
    return subprocess.run(
        ["node", str(script), *args], cwd=cwd, env=env, text=True, timeout=20,
        capture_output=True, input=json.dumps(data),
    )


def test_owner_skills_run_without_siblings(tmp_path: Path) -> None:
    first = copied(tmp_path, "visual-debug")
    fit = run(tmp_path, first / FIT / "cli.mjs", "--motion", "-", data=TRACK)
    assert fit.returncode == 0, fit.stderr
    assert json.loads(fit.stdout)["validation"]["status"] == "insufficient"
    second = copied(tmp_path / "other", "ui-capture")
    timing = run(tmp_path, second / CAPTURE / "cli.mjs", "-", data=WINDOW)
    assert timing.returncode == 0, timing.stderr
    assert json.loads(timing.stdout)["status"] == "within-window"


def test_automatic_local_dispatch_matches_direct_and_checkout(tmp_path: Path) -> None:
    skills = copied(tmp_path, "ui-reverse-engineering", "visual-debug", "ui-capture")
    doctor = json.loads(run(tmp_path, skills / ROUTER, "doctor").stdout)
    assert doctor["engine"]["status"] == "missing"
    assert set(doctor["modules"]) == {"motion-fit", "capture-ready"}
    assert all(m["status"] == "verified" for m in doctor["modules"].values())
    for data, owner, args, code in [
        (TRACK, FIT, ["--motion"], 0),
        ({"samples": TRACK}, FIT, ["--motion"], 0),
        (WINDOW, CAPTURE, [], 0),
        ({**WINDOW, "afterMs": 610}, CAPTURE, [], 2),
        ({**WINDOW, "beforeMs": None}, CAPTURE, [], 2),
    ]:
        expected = run(tmp_path, skills / owner / "cli.mjs", *args, "-", data=data)
        assert expected.returncode == code, expected.stderr
        record = json.loads(expected.stdout)
        assert record["acceptanceEligible"] is False
        for script in (skills / ROUTER, ROOT / "bin/ui-clone"):
            result = run(tmp_path, script, "diagnose", "-", data=data)
            assert result.returncode == code and result.stdout == expected.stdout, result.stderr
    path = tmp_path / "late sample.json"
    path.write_text(json.dumps({**WINDOW, "afterMs": 610}))
    late = run(tmp_path, skills / ROUTER, "diagnose", str(path))
    assert late.returncode == 2 and json.loads(late.stdout)["reasons"] == ["late-finish"]


@pytest.mark.parametrize("data", [
    {**WINDOW, "samples": TRACK}, {**WINDOW, "unknown": True}, {"url": "https://example.invalid"},
    {"samples": TRACK, "issues": ["missing"]}, [{"ms": 0, "px": 1}, {"ms": 1, "px": 2, "reason": "lost"}],
])
def test_ambiguous_or_unresolved_records_never_succeed(tmp_path: Path, data: object) -> None:
    result = run(tmp_path, ROOT / "skills" / ROUTER, "diagnose", "-", data=data)
    assert result.returncode == 1 and not result.stdout


def test_mixed_copies_cannot_silently_load_other_code(tmp_path: Path) -> None:
    skills = copied(tmp_path, "ui-reverse-engineering", "visual-debug")
    router = skills / ROUTER
    missing = run(tmp_path, router, "diagnose", "-", data=WINDOW)
    assert missing.returncode == 1 and "ui-capture" in missing.stderr
    configured = run(tmp_path, router, "diagnose", "-", data=WINDOW, root=ROOT)
    assert configured.returncode == 0 and json.loads(configured.stdout)["status"] == "within-window"
    cli = skills / FIT / "cli.mjs"
    cli.write_text("console.log('unexpected execution');")
    result = run(tmp_path, router, "diagnose", "-", data=TRACK, root=ROOT)
    assert result.returncode == 1 and "mismatch" in result.stderr and not result.stdout
    cli.unlink()
    cli.symlink_to(ROOT / "skills" / FIT / "cli.mjs")
    assert run(tmp_path, router, "fit-motion", "-", data=TRACK).returncode == 1


def test_full_commands_require_the_configured_matching_engine(tmp_path: Path) -> None:
    router = copied(tmp_path, "ui-reverse-engineering") / ROUTER
    cwd = tmp_path / "unrelated project"
    (cwd / "bin").mkdir(parents=True)
    (cwd / "bin/ui-clone").write_text("console.log('unexpected execution');")
    (cwd / "package.json").write_text(json.dumps({"name": "ui-clone-cli", "version": "0.0.0"}))
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "npx").write_text('#!/bin/sh\nprintf "%s\\n" "$*"\nexit 3\n')
    (shims / "npx").chmod(0o755)
    absent = run(tmp_path, router, "qa", "--help", path=shims)
    version = json.loads((ROOT / "package.json").read_text())["version"]
    assert absent.returncode == 3 and absent.stdout == f"--yes ui-clone-cli@{version} qa --help\n"
    old = run(tmp_path, router, "qa", "--help", root=cwd)
    assert old.returncode == 1 and "version-mismatch" in old.stderr and not old.stdout
    actual = run(tmp_path, router, "qa", "--help", root=ROOT)
    assert actual.returncode == 0 and "--impl-root" in actual.stdout, actual.stderr


def test_doctor_names_each_missing_tool_with_its_install_command(tmp_path: Path) -> None:
    router = copied(tmp_path, "ui-reverse-engineering") / ROUTER
    node = shutil.which("node")
    assert node
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "uv").write_text("#!/bin/sh\n")
    (tools / "uv").chmod(0o755)
    (tools / "ffmpeg").write_text("not executable")
    result = subprocess.run(
        [node, str(router), "doctor"], env={"HOME": str(tmp_path), "PATH": str(tools)},
        capture_output=True, text=True, timeout=20,
    )
    missing = json.loads(result.stdout)["missingTools"]
    assert [row["tool"] for row in missing] == ["agent-browser", "ffmpeg", "imagemagick", "dssim"]
    assert all(row["install"] for row in missing)
    browser = tools / "agent-browser"
    for help_text, named in (("record start <path>", ["agent-browser 0.45.0 or newer"]), ("record start <path> [--fps <n>]", [])):
        browser.write_text(f"#!/bin/sh\necho '{help_text}'\n")
        browser.chmod(0o755)
        result = subprocess.run([node, str(router), "doctor"], env={"HOME": str(tmp_path), "PATH": str(tools)},
                                capture_output=True, text=True, timeout=20)
        rows = json.loads(result.stdout)["missingTools"]
        assert [row["tool"] for row in rows if "agent-browser" in row["tool"]] == named
