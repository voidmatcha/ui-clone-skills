"""Offline checks for the actual Tessl export and its scenario inputs."""

from __future__ import annotations

import io
import json
import runpy
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API = runpy.run_path(str(ROOT / "scripts/verify/tessl-check.py"))
PROJECT = Path("skills/ui-reverse-engineering/references/project")
SKILLS = {"ui-capture", "ui-reverse-engineering", "visual-debug"}


@pytest.fixture(scope="module")
def plugin(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("tessl-package") / "plugin"
    originals = {p: p.read_bytes() for p in (ROOT / "skills").glob("*/SKILL.md")}
    API["stage"](ROOT, directory, "local")
    assert all(path.read_bytes() == data for path, data in originals.items())
    return directory


def _pack(plugin: Path, archive: Path, omit: str = "", changed: str = "") -> None:
    paths = [plugin / ".tessl-plugin/plugin.json"]
    paths.extend(p for p in (plugin / "skills").rglob("*") if p.is_file())
    with tarfile.open(archive, "w:gz") as pack:
        for path in paths:
            name = path.relative_to(plugin).as_posix()
            if name == omit:
                continue
            content = b"changed" if name == changed else path.read_bytes()
            info = tarfile.TarInfo(name)
            info.size = len(content)
            pack.addfile(info, io.BytesIO(content))


def test_unstaged_guide_move_does_not_hide_missing_or_redirected_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(key, raising=False)
    root = tmp_path.resolve()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, timeout=15)
    guide = root / "skills/ui-capture/detection.md"
    moved = guide.parent / "references" / guide.name
    moved.parent.mkdir(parents=True)
    guide.write_text("# Capture\n")
    subprocess.run(
        ["git", "add", "--", str(guide.relative_to(root))], cwd=root, check=True, timeout=15
    )
    guide.rename(moved)
    assert API["inputs"](root) == [moved.relative_to(root)]
    guide.symlink_to("missing.md")
    with pytest.raises(ValueError, match="Missing or redirected input"):
        API["inputs"](root)
    guide.unlink()
    moved.unlink()
    with pytest.raises(ValueError, match="Missing or redirected input"):
        API["inputs"](root)


def test_export_contains_public_skills_scripts_and_rebased_guides(
    plugin: Path, tmp_path: Path
) -> None:
    assert {path.name for path in (plugin / "skills").iterdir()} == SKILLS
    for name in SKILLS:
        entry = plugin / "skills" / name / "SKILL.md"
        text = entry.read_text()
        assert list(entry.parent.glob("*.md")) == [entry]
        guides = (ROOT / "skills" / name / "references").glob("*.md")
        expected = {p.name for p in guides}
        assert expected and expected == {p.name for p in (entry.parent / "references").glob("*.md")}
        assert "](../../docs/" not in text
        assert not (entry.parent / "evals").exists()
    for relative in (
        "skills/ui-capture/scripts/capture-ready/cli.mjs",
        "skills/ui-reverse-engineering/scripts/ui-clone.mjs",
        "skills/ui-reverse-engineering/scripts/skill-modules.json",
        "skills/visual-debug/scripts/motion-fit/cli.mjs",
        "skills/visual-debug/scripts/timed-motion.mjs",
        "skills/visual-debug/scripts/motion-fit/frame-gap.js",
        "skills/visual-debug/scripts/motion-fit/timing.js",
        "skills/visual-debug/scripts/motion-fit/timing.d.ts",
        "skills/visual-debug/scripts/grain-diagnostics.mjs",
        "skills/visual-debug/references/variable-motion.md",
        "skills/visual-debug/references/choose-measurement.md",
        "skills/visual-debug/scripts/auto-diagnose.sh",
        "skills/visual-debug/scripts/section-compare.sh",
        "skills/visual-debug/scripts/batch-compare.sh",
        str(PROJECT / "skills/ui-capture/scripts/capture-ready/README.md"),
        str(PROJECT / "skills/visual-debug/scripts/motion-fit/README.md"),
        str(PROJECT / "skills/visual-debug/scripts/motion-fit/guide/checking.md"),
        "skills/visual-debug/scripts/check-motion.mjs",
        "skills/visual-debug/scripts/find-motion.mjs",
        str(PROJECT / "skills/visual-debug/scripts/page-clock.mjs"),
        "skills/visual-debug/scripts/page-clock.mjs",
        str(PROJECT / "scripts/extract/canvas2d-rebuild.mjs"),
        str(PROJECT / "scripts/extract/clock-face.mjs"),
        str(PROJECT / "scripts/extract/captured-layout.mjs"),
        str(PROJECT / "scripts/extract/protect_paragraphs.py"),
        str(PROJECT / "docs/motion.md"),
        *(str(PROJECT / path.relative_to(ROOT)) for path in (ROOT / "docs").glob("motion-*.md")),
        str(PROJECT / "docs/agent-cli.md"),
        str(PROJECT / "README_detail/install.md"),
    ):
        assert (plugin / relative).is_file(), relative
    example = Path("skills/ui-capture/scripts/capture-ready/examples/after-failure.mjs")
    assert (plugin / PROJECT / example).read_bytes() == (ROOT / example).read_bytes()
    files = [p.relative_to(plugin) for p in plugin.rglob("*") if p.is_file()]
    assert all(p.parts[0] in {"skills", "evals", ".tessl-plugin"} for p in files)
    assert not any(
        set(p.parts) & {".git", ".claude", ".codex", "tmp", "node_modules"} for p in files
    )
    manifest = json.loads((plugin / ".tessl-plugin/plugin.json").read_text())
    assert manifest["name"] == "local/ui-clone-skills"
    assert manifest["private"] is True
    guide = plugin / PROJECT / "docs/agent-cli.md"
    link = "../../stateful-experience.md#native-virtual-scroll-recordings"
    assert f"]({link})" in guide.read_text()
    assert (guide.parent / link.split("#")[0]).resolve() == (
        plugin / "skills/ui-reverse-engineering/references/stateful-experience.md"
    )
    assert manifest["version"] == json.loads((ROOT / "package.json").read_text())["version"]
    archive = tmp_path / "plugin.tgz"
    _pack(plugin, archive)
    report = API["audit"](plugin, archive)
    assert report["packedFiles"] == sum(p.parts[0] == "skills" for p in files)
    assert report["localLinks"] > 0 and report["scenarios"] == 9
    isolated = report["unavailableWithSkillOnly"]
    assert set(isolated) == SKILLS
    # Optional checkout material is packed once. No local link may depend on
    # a peer when the evaluator selects a single skill.
    assert all(
        row == {"entryLinks": 0, "allLinks": 0, "targets": []} for row in isolated.values()
    )
    API["write_report"](tmp_path, report)
    assert json.loads((tmp_path / "result.json").read_text()) == report
    assert (plugin / PROJECT / "docs/motion-scroll.md").is_file()


def test_scope_audit_counts_link_occurrences_and_distinct_targets(tmp_path: Path) -> None:
    plugin = tmp_path / "plugin"
    (plugin / ".tessl-plugin").mkdir(parents=True)
    (plugin / ".tessl-plugin/plugin.json").write_text("{}")
    (plugin / "evals").mkdir()
    for skill in SKILLS:
        entry = plugin / "skills" / skill / "SKILL.md"
        entry.parent.mkdir(parents=True)
        entry.write_text("# Test\n")
    debug = plugin / "skills/visual-debug"
    peer = "[handoff](../ui-capture/SKILL.md#states)"
    (debug / "SKILL.md").write_text(f"[local](guide.md) {peer} {peer}")
    (debug / "guide.md").write_text(f"{peer} [outside](https://example.com)")
    archive = tmp_path / "plugin.tgz"
    _pack(plugin, archive)
    report = API["audit"](plugin, archive)
    assert report["localLinks"] == 4
    isolated = report["unavailableWithSkillOnly"]
    assert isolated["visual-debug"] == {
        "entryLinks": 2,
        "allLinks": 3,
        "targets": ["skills/ui-capture/SKILL.md"],
    }
    with pytest.raises(SystemExit, match="visual-debug -> skills/ui-capture/SKILL.md"):
        API["write_report"](tmp_path, report)
    assert json.loads((tmp_path / "result.json").read_text()) == report
    assert isolated["ui-capture"]["allLinks"] == 0


def test_scenarios_have_complete_rubrics_and_local_fixtures(plugin: Path) -> None:
    scenarios = plugin / "evals"
    assert {p.name for p in scenarios.iterdir()} == {
        "capture-states",
        "rebuild-section",
        "diagnose-motion",
        "decode-transition",
        "decode-scroll",
        "diagnose-layout",
        "diagnose-coverage",
        "capture-scroll",
        "capture-dialog",
    }
    for directory in scenarios.iterdir():
        assert (directory / "task.md").read_text().strip()
        rubric = json.loads((directory / "criteria.json").read_text())
        assert rubric["type"] == "weighted_checklist" and rubric["context"].strip()
        items = rubric["checklist"]
        assert len({item["name"] for item in items}) == len(items)
        assert all(item["description"].strip() and item["max_score"] > 0 for item in items)
        assert sum(item["max_score"] for item in items) == 100
        includes = json.loads((directory / "scenario.json").read_text())["include"]
        assert includes
        for included in includes:
            path = directory / included
            assert path.resolve().is_relative_to(directory.resolve())
            assert path.is_dir() and any(path.iterdir())


@pytest.mark.parametrize("changed", [False, True], ids=["missing-guide", "changed-guide"])
def test_archive_rejects_missing_or_changed_motion_guide(
    plugin: Path,
    tmp_path: Path,
    changed: bool,
) -> None:
    guide = (PROJECT / "docs/motion.md").as_posix()
    archive = tmp_path / "damaged.tgz"
    _pack(plugin, archive, omit="" if changed else guide, changed=guide if changed else "")
    with pytest.raises(ValueError, match="Pack differs|Missing plugin content"):
        API["audit"](plugin, archive)


def test_archive_rejects_unexpected_members(plugin: Path, tmp_path: Path) -> None:
    archive = tmp_path / "unexpected.tgz"
    with tarfile.open(archive, "w:gz") as pack:
        info = tarfile.TarInfo("../private.txt")
        info.size = 1
        pack.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(ValueError, match="Unexpected archive member"):
        API["audit"](plugin, archive)


def test_stage_rejects_existing_output_and_invalid_workspace(plugin: Path, tmp_path: Path) -> None:
    with pytest.raises(FileExistsError):
        API["stage"](ROOT, plugin, "local")
    output = tmp_path / "invalid"
    with pytest.raises(ValueError, match="workspace slug"):
        API["stage"](ROOT, output, "../../other")
    assert not output.exists()


def test_archive_rejects_changed_manifest(plugin: Path, tmp_path: Path) -> None:
    archive = tmp_path / "changed.tgz"
    _pack(plugin, archive, changed=".tessl-plugin/plugin.json")
    with pytest.raises(ValueError, match="Pack differs"):
        API["audit"](plugin, archive)


@pytest.mark.parametrize("suite", sorted(SKILLS))
def test_suite_scopes_tasks_without_losing_linked_guides(tmp_path: Path, suite: str) -> None:
    plugin = tmp_path / "pilot"
    API["stage"](ROOT, plugin, "local", suite)
    tasks = {p.name for p in (plugin / "evals").iterdir()}
    assert len(tasks) == 3 and tasks == API["SUITES"][suite]
    assert all(
        not tasks.intersection(other) for name, other in API["SUITES"].items() if name != suite
    )
    assert {p.name for p in (plugin / "skills").iterdir()} == SKILLS
    archive = tmp_path / "pilot.tgz"
    _pack(plugin, archive)
    assert API["audit"](plugin, archive)["scenarios"] == 3


def test_saved_evidence_contains_the_rubric_discrepancies(plugin: Path) -> None:
    import csv

    def rows(path: str) -> list[dict[str, str]]:
        return list(csv.DictReader((plugin / "evals" / path).read_text().splitlines()))

    frames = rows("diagnose-coverage/fixtures/frames.csv")
    assert len(frames) == 10
    assert all(row["ref_a_y"] == row["ref_b_y"] for row in frames)
    diffs = {
        (row["direction"], int(row["t_ms"])): (
            int(row["candidate_y"]) - int(row["ref_a_y"]) if row["candidate_y"] else None
        )
        for row in frames
    }
    assert len(diffs) == 10
    assert {k: v for k, v in diffs.items() if v != 0} == {
        ("return", 100): -30,
        ("return", 200): None,
        ("return", 300): -30,
    }
    boxes = rows("diagnose-layout/fixtures/boxes.csv")

    def deltas(width: str, field: str) -> dict[str, int]:
        by_key = {(r["page"], r["selector"]): int(r[field]) for r in boxes if r["width"] == width}
        return {
            selector: value - by_key["ref", selector]
            for (page, selector), value in by_key.items()
            if page == "impl"
        }

    for field in ("top", "height", "left", "box_width"):
        assert set(deltas("1280", field).values()) == {0}
    assert deltas("390", "box_width")[".title"] == -48
    assert deltas("390", "height")[".title"] == 32
    assert deltas("390", "top") == {
        ".product": 0,
        ".copy": 0,
        ".title": 0,
        ".price": 32,
        ".checkout": 32,
    }


def test_packed_keyframes_command_uses_explicit_checkout(plugin: Path, tmp_path: Path) -> None:
    import os
    import subprocess

    script = plugin / "skills/visual-debug/scripts/keyframes-diff.sh"
    browser = tmp_path / "agent-browser"
    browser.write_text("""#!/bin/sh
[ "$1" = "--session" ] || exit 2
if [ "$3" = eval ]; then
  case "$4" in *animationName*bindings*) ;; *) exit 3 ;; esac
  printf '%s\\n' '{"used":[],"bindings":{},"keyframes":{}}'
fi
""")
    browser.chmod(0o755)
    dest = tmp_path / "report dir"
    env = {
        **os.environ,
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
        "UI_CLONE_ROOT": str(ROOT),
        "PLUGIN_ROOT": str(plugin),
        "PYTHONPATH": "",
        "PYTHONNOUSERSITE": "1",
    }
    result = subprocess.run(
        ["bash", str(script), "packed-test", "ref", "impl", str(dest)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads((dest / "keyframes-diff.json").read_text())["pass"] is True
