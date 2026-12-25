#!/usr/bin/env python3
"""Build an isolated local Tessl plugin, lint scenarios and audit the actual pack."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SUITES = {
    "ui-capture": {"capture-states", "capture-dialog", "capture-scroll"},
    "ui-reverse-engineering": {"rebuild-section", "decode-transition", "decode-scroll"},
    "visual-debug": {"diagnose-motion", "diagnose-layout", "diagnose-coverage"},
}
SKILLS = set(SUITES)
SCENARIOS = set.union(*SUITES.values())
PROJECT = Path("skills/ui-reverse-engineering/references/project")
LINK = re.compile(r"\]\(([^\s)#]+)(?:#[^\s)]*)?\)")
# Project guides are staged under one skill. Keep their linked resources
# local there too when a single-skill evaluation omits the other skills.
PROJECT_LINKS = (
    "skills/ui-capture/scripts/capture-ready/README.md",
    "skills/ui-capture/scripts/capture-ready/examples/after-failure.mjs",
    "skills/visual-debug/scripts/motion-fit/README.md",
    "skills/visual-debug/scripts/motion-fit/guide/checking.md",
    "skills/visual-debug/scripts/motion-fit/guide/clocks.md",
    "skills/visual-debug/scripts/motion-fit/guide/input.md",
    "skills/visual-debug/scripts/motion-fit/guide/reference.md",
    "skills/visual-debug/scripts/page-clock.mjs",
)
SUPPORT = (
    "scripts/extract/canvas2d-rebuild.mjs",
    "scripts/extract/clock-face.mjs",
    "scripts/extract/captured-layout.mjs",
    "scripts/extract/protect_paragraphs.py",
    "docs/agent-cli.md",
    "docs/compare-website-animations.md",
    "docs/motion.md",
    "docs/motion-checks.md",
    "docs/motion-element.md",
    "docs/motion-entry.md",
    "docs/motion-gpu.md",
    "docs/motion-input.md",
    "docs/motion-repair.md",
    "docs/motion-repeat.md",
    "docs/motion-scroll.md",
    "docs/motion-timing.md",
    "docs/motion-demo.html",
    "docs/motion-example.svg",
    "docs/motion-pilot.md",
    "docs/motion-pilot.json",
    "docs/referral-measurement.md",
    "scripts/verify/compare-referrals.py",
    "docs/comparative-benchmark-run-procedure.md",
    "README_detail/install.md",
    "tests/fixtures/motion_benchmark",
    "tests/integration/test_motion_controls.py",
    "CHANGELOG.md",
    "CHANGELOG_archive",
)


def inputs(root: Path) -> list[Path]:
    # Never pass the developer's working directory to a pack or upload command.
    files = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            *(f"skills/{name}" for name in sorted(SKILLS)),
            "evals",
            *SUPPORT,
        ],
        cwd=root,
        timeout=30,
    )
    paths = {Path(name) for name in os.fsdecode(files).split("\0") if name}
    result = []
    for path in sorted(paths):
        if path.parts[0] == "skills" and "evals" in path.parts:
            continue
        source = root / path
        # A locally moved guide can still have its old name in the index.
        # Only skip it when its replacement will also be validated and packed.
        if (
            path.match("skills/*/*.md")
            and path.name != "SKILL.md"
            and not os.path.lexists(source)
            and path.parent / "references" / path.name in paths
        ):
            continue
        if source.resolve() != source or not source.is_file():
            raise ValueError(f"Missing or redirected input: {path}")
        result.append(path)
    return result


def _rebase_links(text: str, source: Path, packed: dict[Path, Path]) -> str:
    def rewrite(match: re.Match[str]) -> str:
        original = Path(posixpath.normpath(source.parent / match[1]))
        if original not in packed:
            return match[0]
        href = posixpath.relpath(packed[original], packed[source].parent)
        return match[0].replace(match[1], href, 1)

    return LINK.sub(rewrite, text)


def stage(root: Path, output: Path, workspace: str, suite: str | None = None) -> None:
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", workspace):
        raise ValueError("Use a workspace slug")
    manifest = json.loads((root / ".claude-plugin/plugin.json").read_text())
    version = json.loads((root / "package.json").read_text())["version"]
    if version != manifest["version"] or {Path(p).name for p in manifest["skills"]} != SKILLS:
        raise ValueError("Inconsistent public skills or versions")
    selected = SUITES[suite] if suite else SCENARIOS
    sources = inputs(root)
    if {p.parts[1] for p in sources if p.parts[0] == "evals"} != SCENARIOS:
        raise ValueError("Unexpected scenario inventory")
    output.mkdir()
    (output / ".tessl-plugin").mkdir()
    config = dict(
        name=f"{workspace}/ui-clone-skills",
        private=True,
        version=version,
        description=manifest["description"],
        skills="skills",
    )
    (output / ".tessl-plugin/plugin.json").write_text(json.dumps(config, indent=2) + "\n")
    packed = {
        path: path if path.parts[0] in {"skills", "evals"} else PROJECT / path
        for path in sources
        if path.parts[0] != "evals" or path.parts[1] in selected
    }
    guide_links = dict(packed)
    for path in map(Path, PROJECT_LINKS):
        if path not in packed:
            raise ValueError(f"Missing linked resource: {path}")
        guide_links[path] = PROJECT / path
        target = output / PROJECT / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / path, target)
    for source, relative in packed.items():
        # Tessl only packs plugin content roots. Keep one copy of the linked
        # project guides inside the plugin and rebase links in the staged copy.
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == ".md" and source.parts[0] != "evals":
            links = packed if source.parts[0] == "skills" else guide_links
            target.write_text(_rebase_links((root / source).read_text(), source, links))
        else:
            shutil.copyfile(root / source, target)
        shutil.copymode(root / source, target)
    for skill in SKILLS:
        if not (output / "skills" / skill / "SKILL.md").is_file():
            raise ValueError(f"Missing skill entrypoint: {skill}")
    scenarios = output / "evals"
    if {p.name for p in scenarios.iterdir()} != selected:
        raise ValueError("Unexpected scenario inventory")
    for name in selected:
        directory = scenarios / name
        if not (directory / "task.md").read_text().strip():
            raise ValueError(f"Empty task for {name}")
        if not (directory / "criteria.json").is_file():
            raise ValueError(f"Missing rubric for {name}")


def audit(plugin: Path, archive: Path) -> dict[str, object]:
    expected = {
        p.relative_to(plugin).as_posix(): p for p in (plugin / "skills").rglob("*") if p.is_file()
    }
    manifest = ".tessl-plugin/plugin.json"
    required = {**expected, manifest: plugin / manifest}
    seen = set()
    with tarfile.open(archive, "r:gz") as pack:
        for item in pack:
            if item.isdir():
                continue
            if (
                item.name in seen
                or not item.isfile()
                or (item.name not in required and item.name != "tile.json")
            ):
                raise ValueError(f"Unexpected archive member: {item.name}")
            seen.add(item.name)
            if item.name in required:
                stream = pack.extractfile(item)
                if stream is None or stream.read() != required[item.name].read_bytes():
                    raise ValueError(f"Pack differs at {item.name}")
    missing = set(required).difference(seen)
    if missing:
        raise ValueError(f"Missing plugin content: {sorted(missing)}")
    links = 0
    # A valid plugin link can disappear when eval run --skill keeps one directory.
    peer_links: dict[str, list[tuple[str, str]]] = {skill: [] for skill in sorted(SKILLS)}
    for name, path in expected.items():
        if path.suffix != ".md":
            continue
        for match in LINK.finditer(path.read_text()):
            href = match[1]
            if href.startswith(("http:", "https:", "mailto:")):
                continue
            dest = posixpath.normpath(posixpath.join(posixpath.dirname(name), href))
            if dest not in expected and not any(k.startswith(dest + "/") for k in expected):
                raise ValueError(f"Broken packed link in {name}: {href}")
            skill = Path(name).parts[1]
            if not dest.startswith(f"skills/{skill}/"):
                peer_links[skill].append((name, dest))
            links += 1
    return {
        "packedFiles": len(expected),
        "localLinks": links,
        "scenarios": len(list((plugin / "evals").iterdir())),
        "unavailableWithSkillOnly": {
            skill: {
                "entryLinks": sum(src == f"skills/{skill}/SKILL.md" for src, _ in pairs),
                "allLinks": len(pairs),
                "targets": sorted({dest for _, dest in pairs}),
            }
            for skill, pairs in peer_links.items()
        },
    }


def write_report(output: Path, report: dict[str, Any]) -> None:
    """Keep the audit available even when a standalone skill would lose a link."""
    (output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    failures = [
        f"{skill} -> {target}"
        for skill, row in report["unavailableWithSkillOnly"].items()
        for target in row["targets"]
    ]
    if failures:
        raise SystemExit("Links unavailable in single-skill runs: " + ", ".join(failures))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument("--workspace", default="local", help="Only sets the staged manifest name")
    parser.add_argument(
        "--suite", choices=sorted(SKILLS), help="Stage only this skill's evaluation tasks"
    )
    args = parser.parse_args()
    output = args.out.resolve()
    plugin, archive = output / "plugin", output / "ui-clone-skills.tgz"
    output.mkdir()
    stage(ROOT, plugin, args.workspace, args.suite)
    for command in (
        ["eval", "lint", "evals"],
        ["plugin", "lint", "."],
        ["plugin", "pack", ".", "--output", str(archive)],
    ):
        subprocess.run(["tessl", *command], cwd=plugin, check=True, timeout=90)
    report = dict(
        **audit(plugin, archive),
        sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        suite=args.suite,
        scenarioNames=sorted(p.name for p in (plugin / "evals").iterdir()),
        remoteEvaluation=False,
        published=False,
    )
    write_report(output, report)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
