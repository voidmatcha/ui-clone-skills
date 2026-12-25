"""Check maintainer synchronization without touching the real upstream checkout."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/verify/skill-modules.mjs")
LOCK = Path("scripts/verify/matchakit-lock.json")
MODULES = Path("skills/ui-reverse-engineering/scripts")
OWNERS = {"motion-fit": "visual-debug", "capture-ready": "ui-capture"}


@pytest.fixture
def checkout(tmp_path: Path) -> tuple[Path, Path]:
    repo, upstream = tmp_path / "checkout", tmp_path / "matchakit"
    for relative in (SCRIPT, LOCK, MODULES / "skill-modules.mjs", MODULES / "skill-modules.json"):
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    for name, owner in OWNERS.items():
        local = repo / "skills" / owner / "scripts" / name
        shutil.copytree(ROOT / "skills" / owner / "scripts" / name, local)
        package = upstream / "packages" / name
        (package / "src").mkdir(parents=True)
        for path in local.iterdir():
            if path.name.endswith((".js", ".d.ts")):
                shutil.copy2(path, package / "src" / path.name)
        (package / "package.json").write_text(json.dumps({
            "name": f"@matchakit/{name}", "version": "0.0.1", "type": "module",
        }))
    (upstream / "packages/motion-fit/src/public-probe.js").write_text("throw Error('npm only');")
    return repo, upstream


def run(repo: Path, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["node", str(SCRIPT), *map(str, args)], cwd=repo,
                          capture_output=True, text=True, timeout=20)


def snapshot(repo: Path) -> dict[str, bytes]:
    return {str(p.relative_to(repo)): p.read_bytes() for p in repo.rglob("*") if p.is_file()}


def test_offline_and_idempotent_sync_preserve_adapters(checkout: tuple[Path, Path]) -> None:
    repo, upstream = checkout
    before = snapshot(repo)
    for args in [(), ("--write",), ("--matchakit", upstream), ("--matchakit", upstream, "--write")]:
        result = run(repo, *args)
        assert result.returncode == 0, result.stderr
    assert snapshot(repo) == before
    assert not list(repo.rglob("public-probe.js"))


@pytest.mark.parametrize("change", ["js", "types", "extra", "name", "version", "symlink"])
def test_source_drift_and_invalid_metadata_are_detected(
    checkout: tuple[Path, Path], change: str,
) -> None:
    repo, upstream = checkout
    source = upstream / "packages/motion-fit/src/index.js"
    manifest = upstream / "packages/motion-fit/package.json"
    if change in {"js", "types", "extra"}:
        source = source.with_name({"js": "index.js", "types": "index.d.ts", "extra": "new.js"}[change])
        source.write_text(source.read_text() + "\n// Changed upstream.\n" if source.exists() else "export {};\n")
    elif change == "symlink":
        external = upstream / "external.js"
        source.rename(external)
        source.symlink_to(external)
    else:
        data = json.loads(manifest.read_text())
        data[change] = "wrong" if change == "name" else "9.0.0"
        manifest.write_text(json.dumps(data))
    before = snapshot(repo)
    assert run(repo).returncode == 0
    assert run(repo, "--matchakit", upstream).returncode != 0
    if change in {"name", "version", "symlink"}:
        assert run(repo, "--matchakit", upstream, "--write").returncode != 0
    assert snapshot(repo) == before


@pytest.mark.parametrize("filename", ["index.js", "index.d.ts", "extra.js", "cli.mjs", "symlink"])
def test_local_edits_cannot_be_overwritten(checkout: tuple[Path, Path], filename: str) -> None:
    repo, upstream = checkout
    local = repo / "skills/visual-debug/scripts/motion-fit" / filename
    if filename == "symlink":
        local = local.with_name("index.js")
        local.unlink()
        local.symlink_to(upstream / "packages/motion-fit/src/index.js")
    else:
        local.write_text(local.read_text() + "\n// Local edit.\n" if local.exists() else "export {};\n")
    before = snapshot(repo)
    assert run(repo).returncode != 0
    assert run(repo, "--matchakit", upstream, "--write").returncode != 0
    assert snapshot(repo) == before
    refreshed = run(repo, "--write")
    assert refreshed.returncode == (0 if filename == "cli.mjs" else 1), refreshed.stderr


def test_clean_source_update_refreshes_lock_without_importing_code(checkout: tuple[Path, Path]) -> None:
    repo, upstream = checkout
    before = snapshot(repo)
    source = upstream / "packages/motion-fit/src"
    marker = upstream / "executed"
    with (source / "index.js").open("a") as stream:
        stream.write(f"\nimport {{writeFileSync}} from 'node:fs'; writeFileSync({json.dumps(str(marker))}, 'ran');\n")
    with (source / "index.d.ts").open("a") as stream:
        stream.write("\nexport declare const added: number;\n")
    result = run(repo, "--matchakit", upstream, "--write")
    assert result.returncode == 0, result.stderr
    assert not marker.exists()
    after = snapshot(repo)
    changed = {name for name in before if before[name] != after[name]}
    assert changed == {str(LOCK), str(MODULES / "skill-modules.json"),
                       "skills/visual-debug/scripts/motion-fit/index.js",
                       "skills/visual-debug/scripts/motion-fit/index.d.ts"}
    for args in [(), ("--matchakit", upstream), ("--matchakit", upstream, "--write")]:
        assert run(repo, *args).returncode == 0
    assert snapshot(repo) == after
