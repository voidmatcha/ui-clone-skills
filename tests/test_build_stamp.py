"""Checker build stamp: a deterministic hash of the verdict-bearing code, recorded in reports."""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone import build_stamp
from ui_clone.fast import __main__ as fast_main
from ui_clone.fast import recon

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

FILES = {
    "ui_clone/__init__.py": '__version__ = "1.0.0"\n',
    "ui_clone/fast/qa.py": "VALUE = 1\n",
    "scripts/verify/guard.sh": "#!/usr/bin/env bash\necho guard\n",
    "scripts/verify/lib/helper.sh": "echo helper\n",
    "scripts/lib/run.py": "RUN = 1\n",
    "skills/visual-debug/scripts/ae-compare.sh": "echo ae\n",
    "skills/visual-debug/scripts/lib/probe.js": "(() => 1)()\n",
    "skills/visual-debug/prompts/section-spec.md": "prompt\n",
    "skills/ui-reverse-engineering/scripts/probes/motion-probe.js": "(() => 2)()\n",
}
OUTSIDE = {
    "tests/test_x.py": "assert True\n",
    "docs/agent-cli.md": "# docs\n",
    "README.md": "readme\n",
    "scripts/ci/ci-local.sh": "echo ci\n",
    "skills/ui-capture/SKILL.md": "skill\n",
    "ui_clone/notes.md": "not python\n",
    "ui_clone/data.json": "{}\n",
}


def write_tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def tree_hash(root: Path) -> str:
    return str(build_stamp.checker_stamp(root)["treeSha256"])


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True, timeout=60)


def test_stamp_shape_and_determinism(tmp_path: Path) -> None:
    root = write_tree(tmp_path / "root", FILES)
    first = build_stamp.checker_stamp(root)
    assert first["schema"] == 1 and first["fileCount"] == len(FILES)
    assert len(first["treeSha256"]) == 64
    assert "gitHead" not in first and "dirty" not in first  # no .git: the keys are absent, not null
    assert build_stamp.checker_stamp(root) == first

    for path in root.rglob("*"):  # mtime is not part of the hash
        if path.is_file():
            os.utime(path, (1_000_000, 1_000_000))
    assert build_stamp.checker_stamp(root) == first

    (root / "ui_clone/fast/qa.py").write_text("VALUE = 2\n")
    assert tree_hash(root) != first["treeSha256"]


@pytest.mark.parametrize("rel", [
    "skills/ui-reverse-engineering/scripts/probes/motion-probe.js",
    "skills/visual-debug/prompts/section-spec.md",
    "skills/visual-debug/scripts/lib/probe.js",
])
def test_probe_and_prompt_edits_change_the_stamp(tmp_path: Path, rel: str) -> None:
    root = write_tree(tmp_path / "root", FILES)
    before = tree_hash(root)
    (root / rel).write_text("edited\n")
    assert tree_hash(root) != before


def test_new_probe_and_prompt_files_are_covered(tmp_path: Path) -> None:
    root = write_tree(tmp_path / "root", FILES)
    before = tree_hash(root)
    write_tree(root, {"skills/ui-reverse-engineering/scripts/probes/future-probe.js": "x\n"})
    mid = tree_hash(root)
    write_tree(root, {"skills/visual-debug/prompts/new.md": "x\n"})
    assert len({before, mid, tree_hash(root)}) == 3


def test_path_and_content_are_not_interchangeable(tmp_path: Path) -> None:
    a = write_tree(tmp_path / "a", {"ui_clone/a.py": "bb", "ui_clone/ab.py": "b"})
    b = write_tree(tmp_path / "b", {"ui_clone/a.py": "b", "ui_clone/ab.py": "bb"})
    assert tree_hash(a) != tree_hash(b)


def test_skipped_files_do_not_change_the_hash_and_hashed_ones_do(tmp_path: Path) -> None:
    root = write_tree(tmp_path / "root", FILES)
    base = build_stamp.checker_stamp(root)

    write_tree(root, OUTSIDE)
    write_tree(root, {
        "ui_clone/__pycache__/qa.cpython-314.pyc": "x",
        "ui_clone/fast/__pycache__/qa.py": "cache",
        "ui_clone/.venv/lib.py": "venv",
        "ui_clone/stale.pyc": "pyc",
        "scripts/verify/.DS_Store": "ds",
        "scripts/verify/node_modules/pkg/index.js": "nm",
        "scripts/lib/__pycache__/run.cpython-314.pyc": "x",
        "skills/visual-debug/scripts/.mypy_cache/meta.json": "{}",
        "skills/visual-debug/SKILL.md": "outside the scripts tree\n",
    })
    assert build_stamp.checker_stamp(root) == base

    for rel in ("ui_clone/new.py", "scripts/verify/new.sh", "scripts/verify/lib/data.txt",
                "scripts/lib/new.json", "skills/visual-debug/scripts/new.sh"):
        write_tree(root, {rel: "x\n"})
        changed = tree_hash(root)
        assert changed != base["treeSha256"], rel
        (root / rel).unlink()
        assert tree_hash(root) == base["treeSha256"]


def test_symlinks_are_followed_like_cp_dash_RL_and_loops_terminate(tmp_path: Path) -> None:
    root = write_tree(tmp_path / "root", FILES)
    plain = write_tree(tmp_path / "plain", {**FILES, "scripts/lib/link.sh": FILES["scripts/verify/guard.sh"]})
    (root / "scripts/lib/link.sh").symlink_to("../verify/guard.sh")
    (root / "scripts/lib/loop").symlink_to(root / "scripts/lib")
    assert tree_hash(root) == tree_hash(plain)
    assert build_stamp.checker_stamp(root)["skippedUnreadable"] == 0
    (root / "scripts/lib/broken.sh").symlink_to("../verify/missing.sh")  # skipped, counted, never fatal
    stamp = build_stamp.checker_stamp(root)
    assert stamp["treeSha256"] == tree_hash(plain) and stamp["skippedUnreadable"] == 1
    assert stamp["fileCount"] == build_stamp.checker_stamp(plain)["fileCount"]


@needs_git
def test_git_archive_and_cp_dash_RL_snapshot_hash_like_the_checkout(tmp_path: Path) -> None:
    checkout = write_tree(tmp_path / "checkout", {**FILES, **OUTSIDE})
    (checkout / "scripts/lib/link.sh").symlink_to("../verify/guard.sh")
    (checkout / ".gitignore").write_text("__pycache__/\n")
    git(checkout, "init", "-q")
    git(checkout, "add", "-A")
    git(checkout, "commit", "-q", "-m", "init")
    write_tree(checkout, {"ui_clone/__pycache__/qa.pyc": "cache"})

    archive = tmp_path / "head.tar"
    subprocess.run(["git", "-C", str(checkout), "archive", "HEAD", "-o", str(archive)], check=True, timeout=60)
    extracted = tmp_path / "archive"
    extracted.mkdir()
    subprocess.run(["tar", "-x", "-f", str(archive), "-C", str(extracted)], check=True, timeout=60)

    # install.sh stages items with `cp -RL` and then prunes caches
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    for item in ("scripts", "ui_clone", "skills", "README.md"):
        subprocess.run(["cp", "-RL", str(checkout / item), str(snapshot / item)], check=True, timeout=60)
    for cache in snapshot.rglob("__pycache__"):
        shutil.rmtree(cache)
    shutil.rmtree(snapshot / "skills" / "ui-capture")  # the snapshot ships only the public skills it names

    stamps = [build_stamp.checker_stamp(root) for root in (checkout, extracted, snapshot)]
    assert len({s["treeSha256"] for s in stamps}) == 1
    assert len({s["fileCount"] for s in stamps}) == 1 and stamps[0]["fileCount"] == len(FILES) + 1
    assert "gitHead" in stamps[0] and "gitHead" not in stamps[1] and "gitHead" not in stamps[2]


@needs_git
def test_git_head_and_dirty_come_from_the_hashed_paths_only(tmp_path: Path) -> None:
    root = write_tree(tmp_path / "root", {**FILES, **OUTSIDE})
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True,
                          text=True, timeout=60).stdout.strip()

    clean = build_stamp.checker_stamp(root)
    assert clean["gitHead"] == head and clean["dirty"] is False

    (root / "README.md").write_text("changed\n")  # outside the hashed trees
    assert build_stamp.checker_stamp(root)["dirty"] is False
    (root / "ui_clone/fast/qa.py").write_text("VALUE = 9\n")
    dirty = build_stamp.checker_stamp(root)
    assert dirty["dirty"] is True and dirty["treeSha256"] != clean["treeSha256"]


def test_git_failures_are_never_fatal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = write_tree(tmp_path / "root", FILES)
    (root / ".git").mkdir()  # a .git that is not a repository

    def boom(*_a: Any, **_k: Any) -> Any:
        raise FileNotFoundError("git")

    stamp = build_stamp.checker_stamp(root)
    assert "gitHead" not in stamp and "dirty" not in stamp and stamp["fileCount"] == len(FILES)
    monkeypatch.setattr(build_stamp.subprocess, "run", boom)
    assert build_stamp.checker_stamp(root) == stamp
    assert build_stamp.checker_stamp(tmp_path / "missing")["fileCount"] == 0


def test_non_utf8_file_names_hash_instead_of_aborting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = write_tree(tmp_path / "root", FILES)
    plain = build_stamp.tree_files(root)
    odd = [*plain, ("ui_clone/bad-\udcff.py", root / "ui_clone/fast/qa.py")]  # os.walk's form of a non-UTF-8 name
    monkeypatch.setattr(build_stamp, "tree_files", lambda _root: odd)
    stamp = build_stamp.checker_stamp(root)
    assert "error" not in stamp and stamp["fileCount"] == len(plain) + 1
    assert build_stamp.checker_stamp(root) == stamp  # deterministic
    json.dumps(stamp)


def test_checker_stamp_never_raises_and_says_why(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    root = write_tree(tmp_path / "root", FILES)

    def boom(_root: Path) -> Any:
        raise RuntimeError("walk failed \udcff")

    monkeypatch.setattr(build_stamp, "tree_files", boom)
    stamp = build_stamp.checker_stamp(root)
    assert stamp["schema"] == 1 and "treeSha256" not in stamp and "RuntimeError: walk failed" in stamp["error"]
    json.dumps(stamp, ensure_ascii=False).encode("utf-8")
    assert build_stamp.short_hash(stamp) is None and build_stamp.checker_lines({"checker": stamp}) == []
    assert fast_main.main(["stamp", "--root", str(root)]) == 1
    assert "walk failed" in capsys.readouterr().out


def test_run_stamps_keep_one_run_on_one_stamp_unless_the_tree_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    a, b = {"treeSha256": "a" * 64}, {"treeSha256": "b" * 64}
    monkeypatch.setattr(build_stamp, "checker_stamp", lambda *_a, **_k: dict(a))
    assert build_stamp.run_stamps(a) == (a, a)
    monkeypatch.setattr(build_stamp, "checker_stamp", lambda *_a, **_k: dict(b))
    captured, graded = build_stamp.run_stamps(a)
    assert captured == {**a, "treeChangedDuringRun": True} and graded == b
    assert build_stamp.run_stamps({"schema": 1, "error": "x"}) == ({"schema": 1, "error": "x"},) * 2
    report = {"checker": captured, "completion": {"gradedBy": graded}}
    assert build_stamp.checker_lines(report)[-1] == "checker code changed during the capture run"


def test_default_root_is_the_running_checkout() -> None:
    stamp = build_stamp.checker_stamp()
    assert stamp["fileCount"] > 100 and build_stamp.checker_stamp(build_stamp.package_root())["treeSha256"] == stamp["treeSha256"]


def test_module_stays_python_39_compatible() -> None:
    source = Path(build_stamp.__file__).read_text(encoding="utf-8")
    ast.parse(source, feature_version=(3, 9))  # no match statements, no parenthesized context managers
    assert "from __future__ import annotations" in source
    assert "datetime.UTC" not in source and "import tomllib" not in source


def test_checker_lines_name_the_grader_and_tolerate_older_reports() -> None:
    capture = {"treeSha256": "a" * 64}
    grader = {"treeSha256": "b" * 64}
    assert build_stamp.checker_lines({"checker": capture, "completion": {"gradedBy": capture}}) == ["checker " + "a" * 12]
    assert build_stamp.checker_lines({"checker": capture, "completion": {"gradedBy": grader}}) == [
        "checker " + "b" * 12, f"graded by {'b' * 12} (captured by {'a' * 12})"]
    assert build_stamp.checker_lines({"completion": {"gradedBy": grader}})[1].endswith("(captured by unknown)")
    assert build_stamp.checker_lines({"checker": capture}) == ["checker " + "a" * 12]
    old_reports: list[Any] = [{}, {"completion": {}}, {"completion": "x"}, {"checker": "x", "completion": {"gradedBy": 5}},
                {"checker": {"treeSha256": None}}, None, [], "report"]
    for old in old_reports:
        assert build_stamp.checker_lines(old) == []


def test_stamp_command_prints_the_json_of_any_root(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = write_tree(tmp_path / "root", FILES)
    assert fast_main.main(["stamp", "--root", str(root)]) == 0
    assert json.loads(capsys.readouterr().out) == build_stamp.checker_stamp(root)
    assert fast_main.main(["stamp"]) == 0
    assert json.loads(capsys.readouterr().out)["treeSha256"] == build_stamp.checker_stamp()["treeSha256"]
    assert fast_main.main(["stamp", "--root", str(tmp_path / "nope")]) == 2
    assert "stamp [--root" in fast_main.USAGE


def test_recon_manifest_records_the_checker_on_success_and_on_error(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    expected = build_stamp.checker_stamp()
    monkeypatch.setattr(recon, "run_recon", lambda *a, **k: {"captureStatus": "ok", "component": "demo"})
    assert recon.main(["https://example.com", "demo", "sess", "--ref-root", str(tmp_path)]) == 0
    assert json.loads((tmp_path / "demo" / "recon.json").read_text())["checker"] == expected

    def failing(*_a: Any, **_k: Any) -> Any:
        raise recon.ReconError("no browser")

    monkeypatch.setattr(recon, "run_recon", failing)
    assert recon.main(["https://example.com", "demo", "sess", "--ref-root", str(tmp_path)]) == 1
    failed = json.loads((tmp_path / "demo" / "recon.json").read_text())
    assert failed["captureStatus"] == "error" and failed["checker"] == expected


def test_recon_still_writes_its_manifest_when_the_stamp_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_root: Path) -> Any:
        raise OSError("walk failed")

    monkeypatch.setattr(build_stamp, "tree_files", boom)
    monkeypatch.setattr(recon, "run_recon", lambda *a, **k: {"captureStatus": "ok", "component": "demo"})
    assert recon.main(["https://example.com", "demo", "sess", "--ref-root", str(tmp_path)]) == 0
    manifest = json.loads((tmp_path / "demo" / "recon.json").read_text())
    assert manifest["captureStatus"] == "ok" and "walk failed" in manifest["checker"]["error"]
