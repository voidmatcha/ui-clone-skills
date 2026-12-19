"""Release preparation uses upstream once and preserves local metadata."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/ci/prepare-release.py"
SKILLS = ("ui-capture", "ui-reverse-engineering", "visual-debug")
FILES = (
    ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", ".codex-plugin/plugin.json",
    "package.json", "pyproject.toml", "ui_clone/__init__.py", "package-lock.json", "uv.lock",
    *(f"skills/{skill}/SKILL.md" for skill in SKILLS),
)


def write_versions(root: Path, version: str) -> None:
    contents = {
        **{
            f"skills/{skill}/SKILL.md":
                f'---\nname: {skill}\nmetadata:\n  version: "{version}"\n  priority: "80"\n---\nBody\n'
            for skill in SKILLS
        },
        ".claude-plugin/plugin.json": json.dumps({"name": "ui-clone-skills", "version": version}),
        ".codex-plugin/plugin.json": json.dumps({"version": version, "preserve": "metadata"}),
        ".claude-plugin/marketplace.json": json.dumps({
            "plugins": [{"name": "ui-clone-skills", "version": version}],
        }),
        "package.json": json.dumps({"name": "ui-clone-cli", "version": version}),
        "pyproject.toml": '[project]\nname = "ui-clone-skills"\nversion = "' + version + '"\n',
        "ui_clone/__init__.py": '# Preserve this comment.\n__version__ = "' + version + '"\n',
        "package-lock.json": json.dumps({
            "name": "ui-clone-cli", "version": version, "lockfileVersion": 3,
            "packages": {
                "": {"name": "ui-clone-cli", "version": version},
                "node_modules/example": {"version": "0.8.11", "integrity": "unchanged"},
            },
        }, indent=2) + "\n",
        "uv.lock": 'version = 1\n\n[[package]]\nname = "ui-clone-skills"\nversion = "'
        + version + '"\nsource = { virtual = "." }\n\n[[package]]\nname = "example"\n'
        + 'version = "0.8.11"\nsource = { registry = "https://example.org/simple" }\n',
    }
    for name, text in contents.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True, timeout=15).strip()


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Release fixture")
    git(tmp_path, "config", "user.email", "fixture@example.invalid")
    write_versions(tmp_path, "0.8.11")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "fixture")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    return tmp_path


def snapshot(root: Path) -> dict[str, bytes]:
    return {name: (root / name).read_bytes() for name in FILES}


def command(root: Path, *args: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True, text=True, timeout=10,
    )
    return proc.returncode, json.loads(proc.stdout)


@pytest.mark.parametrize("version", ["0.8.12", "0.9.0", "1.0.0"])
def test_prepared_version_stays_one_step_above_upstream(checkout: Path, version: str) -> None:
    write_versions(checkout, version)
    before = snapshot(checkout)
    for args in [(), ("--apply",)]:
        status, report = command(checkout, *args)
        assert status == 0
        assert report["status"] == "ready"
        assert report["upstream"] == "0.8.11"
        assert report["target"] == version
        assert report["changed"] == []
        assert snapshot(checkout) == before


def test_default_check_is_read_only_and_reports_unprepared_version(checkout: Path) -> None:
    before = snapshot(checkout)
    status, report = command(checkout)
    assert status == 1
    assert report["status"] == "needs-bump"
    assert report["target"] == "0.8.12"
    assert snapshot(checkout) == before


@pytest.mark.parametrize("step,target", [(None, "0.8.12"), ("minor", "0.9.0"), ("major", "1.0.0")])
def test_apply_updates_root_versions_and_preserves_dependency_metadata(
    checkout: Path, step: str | None, target: str,
) -> None:
    before = snapshot(checkout)
    revision = git(checkout, "rev-parse", "origin/main")
    args = ["--apply"] + (["--step", step] if step else [])
    status, report = command(checkout, *args)
    assert status == 0
    assert report["status"] == "applied"
    assert report["current"] == "0.8.11"
    assert report["target"] == target
    assert set(report["changed"]) == set(FILES)
    after = snapshot(checkout)
    for name in FILES:
        if name not in ("package-lock.json", "uv.lock"):
            assert after[name] == before[name].replace(b"0.8.11", target.encode())
    lock = json.loads(after["package-lock.json"])
    assert lock["version"] == lock["packages"][""]["version"] == target
    assert lock["packages"]["node_modules/example"] == {
        "version": "0.8.11", "integrity": "unchanged",
    }
    assert after["uv.lock"] == before["uv.lock"].replace(
        b'name = "ui-clone-skills"\nversion = "0.8.11"',
        b'name = "ui-clone-skills"\nversion = "' + target.encode() + b'"',
    )
    assert git(checkout, "rev-parse", "origin/main") == revision
    assert command(checkout, *args)[1]["status"] == "ready"
    assert snapshot(checkout) == after


@pytest.mark.parametrize("bad", ["0.8.13", "0.9.1", "0.8.10", "0.8", "v0.9.0", "0.9.0-rc.1", "00.9.0"])
def test_invalid_or_multiple_step_versions_cannot_be_applied(checkout: Path, bad: str) -> None:
    write_versions(checkout, bad)
    before = snapshot(checkout)
    assert command(checkout, "--apply")[0] == 2
    assert snapshot(checkout) == before


def test_explicit_step_cannot_change_an_existing_prepared_release(checkout: Path) -> None:
    write_versions(checkout, "0.9.0")
    before = snapshot(checkout)
    status, report = command(checkout, "--apply", "--step", "patch")
    assert status == 2
    assert "conflicts" in report["error"]
    assert snapshot(checkout) == before


@pytest.mark.parametrize("file", ["package.json", "package-lock.json", "uv.lock", "skills/ui-capture/SKILL.md"])
def test_stale_versions_fail_before_any_mutation(checkout: Path, file: str) -> None:
    path = checkout / file
    path.write_text(path.read_text().replace("0.8.11", "0.8.10"), encoding="utf-8")
    before = snapshot(checkout)
    assert command(checkout, "--apply")[0] == 2
    assert snapshot(checkout) == before


def test_missing_ref_is_an_error_and_never_fetches(checkout: Path) -> None:
    before = snapshot(checkout)
    status, report = command(checkout, "--apply", "--base", "origin/missing")
    assert status == 2
    assert "local upstream evidence" in report["error"]
    assert snapshot(checkout) == before


def test_skill_release_preserves_version_examples_in_body(checkout: Path) -> None:
    path = checkout / "skills/visual-debug/SKILL.md"
    example = 'Example\nmetadata:\n  version: "0.8.11"\n'
    path.write_text(path.read_text() + example)
    assert command(checkout, "--apply")[0] == 0
    assert '  version: "0.8.12"' in path.read_text()
    assert path.read_text().endswith(example)


def test_missing_skill_version_cannot_be_satisfied_by_body(checkout: Path) -> None:
    path = checkout / "skills/visual-debug/SKILL.md"
    path.write_text('---\nname: visual-debug\n---\nmetadata:\n  version: "0.8.11"\n')
    before = snapshot(checkout)
    assert command(checkout, "--apply")[0] == 2
    assert snapshot(checkout) == before


def test_upstream_version_disagreement_is_an_error(checkout: Path) -> None:
    package = checkout / "package.json"
    package.write_text(package.read_text().replace("0.8.11", "0.8.12"))
    git(checkout, "add", ".")
    git(checkout, "commit", "-qm", "inconsistent fixture")
    git(checkout, "update-ref", "refs/remotes/origin/main", "HEAD")
    before = snapshot(checkout)
    status, report = command(checkout, "--apply")
    assert status == 2
    assert "six release versions differ" in report["error"]
    assert snapshot(checkout) == before


def test_ambiguous_version_locations_are_not_reformatted(checkout: Path) -> None:
    package = checkout / "package.json"
    package.write_text('{"version":"0.8.11","other":{"version":"0.8.11"}}\n')
    before = snapshot(checkout)
    assert command(checkout)[0] == 2
    status, report = command(checkout, "--apply")
    assert status == 2
    assert "ambiguous" in report["error"]
    assert snapshot(checkout) == before


def test_linked_parent_directory_cannot_write_outside_checkout(checkout: Path, tmp_path: Path) -> None:
    folder = checkout / ".claude-plugin"
    target = tmp_path.parent / (tmp_path.name + "-external-dir")
    folder.rename(target)
    folder.symlink_to(target, target_is_directory=True)
    before = snapshot(checkout)
    assert command(checkout, "--apply")[0] == 2
    assert snapshot(checkout) == before


def test_symlink_input_cannot_write_outside_checkout(checkout: Path, tmp_path: Path) -> None:
    target = tmp_path.parent / (tmp_path.name + "-external.json")
    target.write_bytes((checkout / "package.json").read_bytes())
    (checkout / "package.json").unlink()
    (checkout / "package.json").symlink_to(target)
    before = target.read_bytes()
    status, report = command(checkout, "--apply")
    assert status == 2
    assert "regular files" in report["error"]
    assert target.read_bytes() == before


def test_write_failure_restores_all_release_inputs(checkout: Path) -> None:
    before = snapshot(checkout)
    harness = """
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location('prepare_release', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = module.os.replace
count = 0
def replace(source, target):
    global count
    count += 1
    if count == 2:
        raise OSError('fixture write failure')
    return original(source, target)
module.os.replace = replace
try:
    module.prepare(Path(sys.argv[2]), 'origin/main', None, True)
except OSError as error:
    assert str(error) == 'fixture write failure'
else:
    raise AssertionError('expected write failure')
"""
    subprocess.run(
        [sys.executable, "-c", harness, str(SCRIPT), str(checkout)],
        check=True, timeout=10, capture_output=True,
    )
    assert snapshot(checkout) == before
    assert not list(checkout.rglob(".release-*"))
