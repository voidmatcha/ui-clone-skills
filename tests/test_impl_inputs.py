"""QA fingerprints retain authored inputs and detect content/path changes."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ui_clone.impl_inputs import snapshot_impl_inputs


def test_snapshot_includes_assets_entries_config_and_excludes_outputs(tmp_path: Path) -> None:
    for name in ("src/App.tsx", "public/hero.png", "index.html", "vite.config.ts", "package.json"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    before = snapshot_impl_inputs(tmp_path)
    assert set(before["files"]) == {
        "src/App.tsx", "public/hero.png", "index.html", "vite.config.ts", "package.json",
    }
    for name in ("dist/app.js", "node_modules/dep.js", "tmp/ref/fast-qa.json"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("generated")
    assert snapshot_impl_inputs(tmp_path) == before


def test_same_mtime_modification_addition_and_deletion_change_snapshot(tmp_path: Path) -> None:
    asset = tmp_path / "hero.png"
    asset.write_bytes(b"before")
    before = snapshot_impl_inputs(tmp_path)
    timestamp = asset.stat().st_mtime
    asset.write_bytes(b"after!")
    os.utime(asset, (timestamp, timestamp))
    assert snapshot_impl_inputs(tmp_path) != before
    asset.write_bytes(b"before")
    assert snapshot_impl_inputs(tmp_path) == before
    added = tmp_path / "new.png"
    added.write_bytes(b"added")
    assert snapshot_impl_inputs(tmp_path) != before
    added.unlink()
    asset.unlink()
    assert snapshot_impl_inputs(tmp_path) != before


def test_missing_implementation_is_not_a_valid_empty_snapshot(tmp_path: Path) -> None:
    assert "error" in snapshot_impl_inputs(tmp_path / "missing")


def test_external_symlinks_are_skipped_and_internal_cycles_fail_closed(tmp_path: Path) -> None:
    impl = tmp_path / "impl"
    impl.mkdir()
    assets = tmp_path / "assets"
    assets.mkdir()
    asset = assets / "hero.png"
    asset.write_bytes(b"original")
    (impl / "public").symlink_to(assets, target_is_directory=True)
    (impl / "hero.png").symlink_to(asset)
    assert snapshot_impl_inputs(impl)["files"] == {}
    inside = impl / "assets"
    inside.mkdir()
    (inside / "hero.png").write_bytes(b"inside")
    (impl / "linked").symlink_to(inside, target_is_directory=True)
    assert "linked/hero.png" in snapshot_impl_inputs(impl)["files"]
    (inside / "loop").symlink_to(impl, target_is_directory=True)
    assert "error" in snapshot_impl_inputs(impl)


def test_large_media_uses_size_mtime_fallback_without_error(tmp_path: Path) -> None:
    import ui_clone.impl_inputs as inputs

    # Sparse media must never be opened when its size already exceeds the limit.
    media = tmp_path / "hero.mp4"
    with media.open("wb") as stream:
        stream.truncate(inputs.MAX_FILE_HASH_BYTES + 1)
    (tmp_path / "index.html").write_text("authored")
    first = snapshot_impl_inputs(tmp_path)
    assert "error" not in first
    assert first["files"]["hero.mp4"] == {
        "size": media.stat().st_size, "mtimeNs": media.stat().st_mtime_ns,
    }
    assert isinstance(first["files"]["index.html"], str)
    assert snapshot_impl_inputs(tmp_path) == first
    with media.open("r+b") as stream:
        stream.truncate(inputs.MAX_FILE_HASH_BYTES + 2)
    assert snapshot_impl_inputs(tmp_path) != first


def test_total_hash_budget_is_deterministic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import ui_clone.impl_inputs as inputs

    monkeypatch.setattr(inputs, "MAX_HASH_BYTES", 8)
    (tmp_path / "a.txt").write_text("12345")
    (tmp_path / "b.txt").write_text("67890")
    first = snapshot_impl_inputs(tmp_path)
    assert isinstance(first["files"]["a.txt"], str)
    assert isinstance(first["files"]["b.txt"], dict)
    assert "error" not in first
    assert snapshot_impl_inputs(tmp_path) == first


def test_time_budget_overrun_is_unmeasurable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import ui_clone.impl_inputs as inputs

    (tmp_path / "index.html").write_text("authored")
    monkeypatch.setattr(inputs, "SNAPSHOT_TIMEOUT_SECONDS", 0.0)
    assert "unmeasurable" in snapshot_impl_inputs(tmp_path)["error"]


def test_active_evidence_path_is_excluded_without_excluding_other_inputs(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("authored")
    artifacts = tmp_path / "artifacts/demo"
    artifacts.mkdir(parents=True)
    before = snapshot_impl_inputs(tmp_path, (artifacts,))
    (artifacts / "fast-qa.json").write_text("generated")
    (artifacts / "capture.png").write_bytes(b"generated")
    assert snapshot_impl_inputs(tmp_path, (artifacts,)) == before
    (tmp_path / "index.html").write_text("changed")
    assert snapshot_impl_inputs(tmp_path, (artifacts,)) != before
    assert "error" in snapshot_impl_inputs(tmp_path, (tmp_path,))
