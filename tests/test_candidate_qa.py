"""Fresh QA nomination must keep build provenance and regression decisions intact."""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import candidate_qa, completion, qa


def put(path: Path, value: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def observation(tmp: Path, name: str, score: float, *, uncertain: bool = False) -> Path:
    root = (tmp / name).resolve()
    root.mkdir(parents=True)
    (root / "dist").mkdir()
    (root / "dist/index.html").write_text("<html>" + name + "</html>")
    files = {"dist/index.html": candidate_qa._sha(root / "dist/index.html")}
    build = put(root / "build.json", files)
    path = root / "observation.json"
    put(
        path,
        dict(
            site="https://example.org/",
            profile="desktop",
            build=build,
            rows=[
                dict(
                    id=k,
                    group="motion",
                    ref="a" * 64,
                    ssim=score,
                    ae=50,
                    issues=["pending-image"] if uncertain and k == "early" else [],
                )
                for k in ("early", "settled")
            ],
            actions={"down": True},
            distances={"lag": None if uncertain else 5},
            errors=[],
        ),
    )
    return path


@pytest.fixture
def runs(tmp_path: Path) -> tuple[Path, str, Path, Path]:
    baseline = observation(tmp_path, "A", 0.5)
    candidate = observation(tmp_path, "long-candidate-O", 0.9)
    protocol = tmp_path / "protocol.json"
    digest = put(
        protocol,
        dict(
            site="https://example.org/",
            profile="desktop",
            frames={"early": "motion", "settled": "motion"},
            actions=["down"],
            distances=["lag"],
        ),
    )
    return protocol, digest, baseline, candidate


def edit(path: Path, **changes: Any) -> None:
    doc = json.loads(path.read_bytes())
    doc.update(changes)
    put(path, doc)


def test_arbitrary_candidates_nominate_best_without_adoption(tmp_path: Path, runs: tuple) -> None:
    protocol, digest, baseline, candidate = runs
    extra = [observation(tmp_path, "v" + str(i), 0.6 + i / 100) for i in range(6)]
    result = candidate_qa.nominate(protocol, baseline, extra + [candidate], digest)
    assert result["nomination"]["observation"] == str(candidate)
    assert not result["nomination"]["provisional"]
    assert not result["adopted"] and not result["acceptanceEligible"]
    assert not result["wholeCloneCertified"]


def test_hold_with_known_losses_is_not_nominated(runs: tuple) -> None:
    protocol, digest, baseline, candidate = runs
    a = json.loads(baseline.read_bytes())
    b = json.loads(candidate.read_bytes())
    for run in (a, b):
        run["rows"][0]["issues"] = ["fonts-not-ready"]
        run["distances"]["lag"] = None
    b["rows"][0]["ssim"] = 0.4
    put(baseline, a)
    put(candidate, b)
    result = candidate_qa.nominate(protocol, baseline, [candidate], digest)
    assert result["nomination"] is None
    rejected = result["candidates"][0]
    assert rejected["provisional"] and rejected["comparison"]["decision"] == "HOLD"
    assert rejected["losses"] == ["frame-loss:motion:early:" + "a" * 64]
    assert not rejected["eligible"] and rejected["diagnosticOnly"]
    assert rejected["nominationReason"] == "known paired losses prevent nomination"
    assert result["adoptionReason"] == "no eligible candidate was nominated"


def test_loss_free_hold_wins_over_larger_gain_with_distance_loss(
    tmp_path: Path, runs: tuple
) -> None:
    protocol, digest, baseline, candidate = runs
    safe = observation(tmp_path, "safe", 0.6)
    for path in (baseline, candidate, safe):
        data = json.loads(path.read_bytes())
        data["rows"][0]["issues"] = ["fonts-not-ready"]
        put(path, data)
    data = json.loads(candidate.read_bytes())
    data["distances"]["lag"] = 6
    put(candidate, data)
    result = candidate_qa.nominate(protocol, baseline, [candidate, safe], digest)
    assert result["nomination"]["observation"] == str(safe)
    assert result["nomination"]["diagnosticOnly"] and result["nomination"]["provisional"]
    assert result["candidates"][0]["losses"] == ["distance-loss:lag"]
    assert result["candidates"][0]["meanSsimGain"] > result["nomination"]["meanSsimGain"]


def test_capture_errors_cannot_outrank_loss_free_hold(tmp_path: Path, runs: tuple) -> None:
    protocol, digest, baseline, candidate = runs
    safe = observation(tmp_path, "safe", 0.6)
    for path in (baseline, safe):
        data = json.loads(path.read_bytes())
        data["distances"]["lag"] = None
        put(path, data)
    edit(candidate, errors=["pageerror"])
    result = candidate_qa.nominate(protocol, baseline, [candidate, safe], digest)
    assert result["nomination"]["observation"] == str(safe)
    rejected = result["candidates"][0]
    assert not rejected["eligible"] and rejected["diagnosticOnly"]
    assert (
        "errors" in rejected["rejected"]
        and "invalid candidate evidence" in rejected["nominationReason"]
    )


@pytest.mark.parametrize(
    "change", ["coverage", "action", "reference", "errors", "hash", "bad-number"]
)
def test_invalid_candidates_are_rejected(runs: tuple, change: str) -> None:
    protocol, digest, baseline, candidate = runs
    data = json.loads(candidate.read_bytes())
    if change == "coverage":
        data["rows"].pop()
    elif change == "action":
        data["actions"]["down"] = False
    elif change == "reference":
        data["rows"][0]["ref"] = "b" * 64
    elif change == "errors":
        data["errors"] = ["pageerror"]
    elif change == "hash":
        (candidate.parent / "dist/index.html").write_text("changed")
    else:
        data["rows"][0]["ssim"] = float("nan")
    put(candidate, data)
    result = candidate_qa.nominate(protocol, baseline, [candidate], digest)
    assert result["nomination"] is None


def test_lost_valid_coverage_is_rejected(runs: tuple) -> None:
    protocol, digest, baseline, candidate = runs
    data = json.loads(candidate.read_bytes())
    data["rows"][0]["issues"] = ["video"]
    put(candidate, data)
    assert candidate_qa.nominate(protocol, baseline, [candidate], digest)["nomination"] is None


@pytest.mark.parametrize(
    "name", ["../secret", "/absolute", "dist/../secret", "dist\\secret", "dist//entry"]
)
def test_unsafe_manifest_names_are_rejected(runs: tuple, name: str) -> None:
    _, _, _, candidate = runs
    manifest = candidate.parent / "build.json"
    files = json.loads(manifest.read_bytes())
    files[name] = "a" * 64
    digest = put(manifest, files)
    with pytest.raises(ValueError, match="unsafe"):
        candidate_qa.verify_build(candidate, digest)


def test_symlink_and_undeclared_static_files_are_not_served(runs: tuple) -> None:
    _, _, _, candidate = runs
    run = json.loads(candidate.read_bytes())
    root, manifest = candidate_qa.verify_build(candidate, run["build"])
    (root / "dist/secret").write_text("private")
    with candidate_qa.preview(root, manifest) as base:
        assert urllib.request.urlopen(base).read().startswith(b"<html>")
        for path in ("secret", "../build.json", "%2e%2e/build.json", "%5csecret", "dist/"):
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(base + path)
            assert error.value.code == 404
        target = root / "dist/index.html"
        target.unlink()
        target.symlink_to(root / "build.json")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base)
    with pytest.raises(ValueError):
        candidate_qa.verify_build(candidate, run["build"])


def cli_args(tmp_path: Path, runs: tuple) -> list[str]:
    protocol, digest, baseline, candidate = runs
    put(tmp_path / "ref/story/recon.json", {"url": "https://example.org/"})
    return [
        str(protocol),
        str(baseline),
        str(candidate),
        "--protocol-sha256",
        digest,
        "--component",
        "story",
        "--session",
        "story-test",
        "--scope",
        "responsive",
        "--ref-root",
        str(tmp_path / "ref"),
        "--out",
        str(tmp_path / "decision.json"),
    ]


def test_final_qa_runs_on_nominated_build_and_rechecks_report(
    tmp_path: Path, runs: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, runs) + ["--entry-selector", ".opening button"]
    calls = []

    def measured(argv: list[str]) -> int:
        calls.append(argv)
        with urllib.request.urlopen(argv[1]) as response:
            assert response.read() == (runs[3].parent / "dist/index.html").read_bytes()
        assert argv[argv.index("--impl-root") + 1] == str(runs[3].parent)
        put(
            tmp_path / "ref/story/fast-qa.json",
            dict(acceptance={"accepted": True}, completion={"tier": "PASS"}),
        )
        return 0

    monkeypatch.setattr(qa, "main", measured)
    monkeypatch.setattr(completion, "main", lambda argv: 0)
    assert candidate_qa.main(args) == 0
    result = json.loads((tmp_path / "decision.json").read_bytes())
    assert result["adopted"] and result["qaPassed"]
    assert result["qa"]["sha256"] == candidate_qa._sha(tmp_path / "ref/story/fast-qa.json")
    assert calls[0][-2:] == ["--entry-selector", ".opening button"]
    assert result["adoptionReasons"] == []
    assert result["adoptionReason"] == "fresh QA passed with a loss-free paired improvement"
    before = (tmp_path / "decision.json").read_bytes()
    assert candidate_qa.main(args) == 2
    assert (tmp_path / "decision.json").read_bytes() == before


def test_hold_stays_unadopted_even_after_qa_pass(
    tmp_path: Path, runs: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, runs)
    for path in runs[2:]:
        data = json.loads(path.read_bytes())
        data["distances"]["lag"] = None
        put(path, data)

    def measured(argv: list[str]) -> int:
        put(
            tmp_path / "ref/story/fast-qa.json",
            dict(acceptance={"accepted": True}, completion={"tier": "PASS"}),
        )
        return 0

    monkeypatch.setattr(qa, "main", measured)
    monkeypatch.setattr(completion, "main", lambda argv: 0)
    assert candidate_qa.main(args) == 1
    result = json.loads((tmp_path / "decision.json").read_bytes())
    assert result["qaPassed"] and not result["adopted"] and result["nomination"]["provisional"]
    assert result["nomination"]["diagnosticOnly"]
    assert result["adoptionReasons"] == ["provisional comparison is diagnostic-only"]


def test_recon_mismatch_stops_before_browser(
    tmp_path: Path, runs: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, runs)
    put(tmp_path / "ref/story/recon.json", {"url": "https://different.org/"})
    monkeypatch.setattr(qa, "main", lambda argv: pytest.fail("QA must not run"))
    assert candidate_qa.main(args) == 2
    assert not (tmp_path / "decision.json").exists()


def test_mutation_during_qa_prevents_adoption(
    tmp_path: Path, runs: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, runs)

    def measured(argv: list[str]) -> int:
        put(
            tmp_path / "ref/story/fast-qa.json",
            dict(acceptance={"accepted": True}, completion={"tier": "PASS"}),
        )
        (runs[3].parent / "dist/index.html").write_text("changed during QA")
        return 0

    monkeypatch.setattr(qa, "main", measured)
    monkeypatch.setattr(completion, "main", lambda argv: 0)
    assert candidate_qa.main(args) == 2
    assert not (tmp_path / "decision.json").exists()


def test_baseline_build_mutation_during_qa_prevents_adoption(
    tmp_path: Path, runs: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, runs)

    def measured(argv: list[str]) -> int:
        put(
            tmp_path / "ref/story/fast-qa.json",
            dict(acceptance={"accepted": True}, completion={"tier": "PASS"}),
        )
        (runs[2].parent / "dist/index.html").write_text("baseline changed during QA")
        return 0

    monkeypatch.setattr(qa, "main", measured)
    monkeypatch.setattr(completion, "main", lambda argv: 0)
    assert candidate_qa.main(args) == 2
    assert not (tmp_path / "decision.json").exists()
    assert not (tmp_path / "ref/story/.candidate-qa.lock").exists()


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf"), True])
def test_invalid_distance_is_not_an_uncertainty(runs: tuple, value: Any) -> None:
    protocol, digest, baseline, candidate = runs
    data = json.loads(candidate.read_bytes())
    data["distances"]["lag"] = value
    put(candidate, data)
    assert candidate_qa.nominate(protocol, baseline, [candidate], digest)["nomination"] is None


def test_concurrent_owner_is_preserved(
    tmp_path: Path, runs: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, runs)
    lock = tmp_path / "ref/story/.candidate-qa.lock"
    lock.mkdir()
    monkeypatch.setattr(qa, "main", lambda argv: pytest.fail("QA must not run"))
    assert candidate_qa.main(args) == 2
    assert lock.is_dir()


def test_qa_failure_is_saved_without_adoption(
    tmp_path: Path, runs: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, runs)

    def measured(argv: list[str]) -> int:
        put(
            tmp_path / "ref/story/fast-qa.json",
            dict(acceptance={"accepted": False}, completion={"tier": "INCOMPLETE"}),
        )
        return 1

    monkeypatch.setattr(qa, "main", measured)
    monkeypatch.setattr(completion, "main", lambda argv: 1)
    assert candidate_qa.main(args) == 1
    report = json.loads((tmp_path / "decision.json").read_bytes())
    assert report["qa"]["exit"] == 1 and not report["adopted"] and not report["qaPassed"]
    assert report["adoptionReasons"] == [
        "fresh QA did not pass",
        "completion check did not pass",
        "fresh QA acceptance was not granted",
        "fresh completion tier is not PASS",
    ]
    assert not (tmp_path / "ref/story/.candidate-qa.lock").exists()


def test_no_gain_saves_rejection_without_starting_qa(
    tmp_path: Path, runs: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = cli_args(tmp_path, runs)
    data = json.loads(runs[3].read_bytes())
    for row in data["rows"]:
        row["ssim"] = 0.5
    put(runs[3], data)
    monkeypatch.setattr(qa, "main", lambda argv: pytest.fail("QA must not run"))
    assert candidate_qa.main(args) == 1
    report = json.loads((tmp_path / "decision.json").read_bytes())
    assert report["nomination"] is None and not report["adopted"]
    assert report["candidates"][0]["nominationReason"] == "no positive paired improvement"
    assert report["adoptionReason"] == "no eligible candidate was nominated"


@pytest.mark.parametrize(
    ("qa_exit", "completion_exit", "accepted", "tier", "reason"),
    [
        (2, 0, True, "PASS", "fresh QA did not pass"),
        (0, 2, True, "PASS", "completion check did not pass"),
        (0, 0, False, "PASS", "fresh QA acceptance was not granted"),
        (0, 0, True, "INCOMPLETE", "fresh completion tier is not PASS"),
    ],
)
def test_each_fresh_qa_requirement_explains_adoption_hold(
    tmp_path: Path,
    runs: tuple,
    monkeypatch: pytest.MonkeyPatch,
    qa_exit: int,
    completion_exit: int,
    accepted: bool,
    tier: str,
    reason: str,
) -> None:
    args = cli_args(tmp_path, runs)

    def measured(argv: list[str]) -> int:
        put(
            tmp_path / "ref/story/fast-qa.json",
            dict(acceptance={"accepted": accepted}, completion={"tier": tier}),
        )
        return qa_exit

    monkeypatch.setattr(qa, "main", measured)
    monkeypatch.setattr(completion, "main", lambda argv: completion_exit)
    assert candidate_qa.main(args) == 1
    report = json.loads((tmp_path / "decision.json").read_bytes())
    assert not report["adopted"] and not report["qaPassed"]
    assert report["adoptionReasons"] == [reason]
    assert report["adoptionReason"] == reason
