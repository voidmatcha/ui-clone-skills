"""Tests for scripts/ci/skill_read_graph.py and the skill-reads review budget."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CI_DIR = ROOT / "scripts" / "ci"
if str(CI_DIR) not in sys.path:
    sys.path.insert(0, str(CI_DIR))

GRAPH_SPEC = importlib.util.spec_from_file_location(
    "skill_read_graph", CI_DIR / "skill_read_graph.py"
)
assert GRAPH_SPEC is not None and GRAPH_SPEC.loader is not None
skill_read_graph = importlib.util.module_from_spec(GRAPH_SPEC)
sys.modules["skill_read_graph"] = skill_read_graph
GRAPH_SPEC.loader.exec_module(skill_read_graph)

CHECKS_SPEC = importlib.util.spec_from_file_location("review_checks", CI_DIR / "review_checks.py")
assert CHECKS_SPEC is not None and CHECKS_SPEC.loader is not None
review_checks = importlib.util.module_from_spec(CHECKS_SPEC)
CHECKS_SPEC.loader.exec_module(review_checks)


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _link_classes(root: Path, doc: str) -> dict[str, str]:
    return {
        Path(link.target).name: link.klass for link in skill_read_graph.extract_links(root / doc)
    }


def test_classifies_links_by_sentence_and_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("setup", "cond", "step", "role", "index", "pointer", "wrapped"):
        _write(tmp_path, f"skills/demo/{name}.md", f"# {name}\n\nbody words here\n")
    _write(
        tmp_path,
        "skills/demo/SKILL.md",
        "\n".join(
            [
                "# Demo",
                "",
                "Read [setup](setup.md) once per session. If the gate fails, consult [cond](cond.md).",
                "See [pointer](pointer.md) for background.",
                "",
                "| Phase | Step | Do |",
                "|---|---|---|",
                "| 1 | A | `step.md` → `out.json` |",
                "",
                "| Role | Contract |",
                "|---|---|",
                "| worker | [role](role.md) |",
                "",
                "| File | When |",
                "|---|---|",
                "| `index.md` | whenever |",
                "",
                "Resolve the environment through",
                "[wrapped](wrapped.md) before any browser work.",
                "",
                "```bash",
                "echo 'not a link: `setup.md`'",
                "```",
            ]
        )
        + "\n",
    )
    monkeypatch.chdir(tmp_path)

    classes = _link_classes(tmp_path, "skills/demo/SKILL.md")
    assert classes == {
        "setup.md": "always",
        "cond.md": "conditional",
        "pointer.md": "pointer",
        "step.md": "step",
        "role.md": "role",
        "index.md": "index",
        "wrapped.md": "always",
    }


def test_bare_doc_names_and_run_verbs_are_detected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = ("measure", "capture", "classify", "branch", "cited", "aside", "other")
    for name in names:
        _write(tmp_path, f"skills/demo/{name}.md", f"# {name}\n\nbody\n")
    _write(tmp_path, "skills/peer/remote.md", "# remote\n\nbody\n")
    _write(
        tmp_path,
        "skills/demo/SKILL.md",
        "\n".join(
            [
                "# Demo",
                "",
                "```",
                "Step T-1: Multi-point measurement  — measurement.md and measure.md. ⛔ Gate.",
                "Step T0:  Capture frames — capture.md or ../peer/remote.md",
                "```",
                "",
                "Run the classifier eval from `classify.md` Step T1 to detect type.",
                "",
                "| Signal | Next step |",
                "|---|---|",
                "| `canvases > 0` | **Run the extraction pipeline** → branch.md |",
                "",
                "On lazy pages run a warmup first (`cited.md` triage row D).",
                "Warm up the cache — see aside.md for background.",
                "Mentions https://example.com/other.md and not-a-doc.md only.",
            ]
        )
        + "\n",
    )
    monkeypatch.chdir(tmp_path)

    classes = _link_classes(tmp_path, "skills/demo/SKILL.md")
    assert classes == {
        "measure.md": "step",  # bare name in a Step T-* row (measurement.md does not exist)
        "capture.md": "step",
        "remote.md": "step",  # bare relative path into a sibling skill
        "classify.md": "always",  # "Run ... from X" is an unconditional read order
        "branch.md": "conditional",  # decision-table row keyed on a detected signal
        "cited.md": "pointer",  # parenthetical citation, not a read order
        "aside.md": "pointer",  # "— see X" mid-sentence
    }


def test_scenario_measure_counts_mandatory_and_reachable_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(
        tmp_path, "skills/demo/SKILL.md", "# Demo\n\nRead [a](a.md). Only if X read [b](b.md).\n"
    )
    _write(tmp_path, "skills/demo/a.md", "one two three\n\nRead [c](c.md) next.\n")
    _write(tmp_path, "skills/demo/b.md", "four five six seven\n")
    _write(tmp_path, "skills/demo/c.md", "eight nine\n")
    monkeypatch.chdir(tmp_path)

    scenario = skill_read_graph.Scenario(
        name="demo",
        entry="skills/demo/SKILL.md",
        description="demo",
        mandatory_classes=frozenset({"always"}),
    )
    graph = skill_read_graph.build_graph([scenario.entry])
    result = skill_read_graph.measure(scenario, graph, top=5)

    assert result["mandatory_docs"] == 3  # SKILL + a (always) + c (always from a)
    assert result["mandatory_words"] == 9 + 6 + 2
    assert result["reachable_docs"] == 4
    assert result["reachable_words"] == 9 + 6 + 2 + 4
    assert [row["doc"] for row in result["top_conditional"]] == ["skills/demo/b.md"]


def test_repo_scenarios_stay_within_read_budgets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression guard: the measured mandatory path must not regrow past its budget."""
    monkeypatch.chdir(ROOT)
    results = {row["scenario"]: row for row in skill_read_graph.measure_all(top=3)}

    assert set(results) == set(review_checks.SKILL_READ_BUDGETS)
    for name, budget in review_checks.SKILL_READ_BUDGETS.items():
        words = results[name]["mandatory_words"]
        assert words <= budget, (
            f"{name}: mandatory path is {words} words, budget {budget}; heaviest docs: "
            f"{results[name]['top_mandatory']}"
        )
    default = results["reverse-engineering-default-clone"]
    required = {row["doc"] for row in default["mandatory"]}
    # A broken mandatory link must not look like a successful budget reduction.
    assert {
        f"skills/ui-reverse-engineering/references/{name}.md"
        for name in ("session-setup", "recon-routing", "dom-track", "compositing", "final-qa")
    } <= required
    assert "skills/ui-reverse-engineering/references/gpu-track.md" not in required
    assert "skills/ui-reverse-engineering/references/stateful-experience.md" not in required
    assert "skills/ui-reverse-engineering/references/section-spec-coverage.md" not in required


def test_skill_reads_command_reports_and_flags_budget(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(ROOT)
    assert review_checks.COMMANDS["skill-reads"] is review_checks.report_skill_reads

    assert review_checks.report_skill_reads() == 0
    out = capsys.readouterr().out
    assert "reverse-engineering-default-clone: mandatory path" in out
    assert "WARNING:" not in out

    monkeypatch.setattr(
        review_checks,
        "SKILL_READ_BUDGETS",
        {**review_checks.SKILL_READ_BUDGETS, "capture-baseline-only": 1},
    )
    assert review_checks.report_skill_reads() == 1
    assert "WARNING: capture-baseline-only mandatory path grew" in capsys.readouterr().out


def test_skill_context_report_includes_scenario_lines(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(ROOT)
    assert review_checks.report_public_skill_sizes() == 0
    out = capsys.readouterr().out
    assert "TOTAL:" in out
    assert "visual-debug-single-mismatch: mandatory path" in out


def test_transcript_sampler_counts_skill_doc_reads_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    project = tmp_path / ".claude" / "projects" / "-repo-ui-clone-skills"
    project.mkdir(parents=True)
    lines = [
        '{"message":{"content":[{"type":"tool_use","name":"Read","input":{"file_path":"/x/skills/ui-capture/SKILL.md"}}]}}',
        '{"message":{"content":[{"type":"tool_use","name":"Read","input":{"file_path":"/x/ui-clone-skills/docs/agent-cli.md"}}]}}',
        '{"message":{"content":[{"type":"tool_use","name":"Read","input":{"file_path":"/x/skills/ui-capture/SKILL.md"}}]}}',
        '{"message":{"content":"secret prose that must never be echoed"}}',
        "not json",
    ]
    (project / "s.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    sample = skill_read_graph.sample_transcripts("*ui-clone-skills*")

    assert sample["sessions"] == 1
    assert sample["sessions_with_skill_reads"] == 1
    assert sample["reads"] == [{"doc": "ui-capture/SKILL.md", "count": 2}]


def test_linked_project_docs_are_measured_transitively_without_promoting_optional_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(
        tmp_path,
        "skills/demo/SKILL.md",
        "Read [setup](../../docs/setup.md). If motion fails, read [motion](../../docs/motion.md#scroll).\n",
    )
    _write(tmp_path, "docs/setup.md", "Read [shared](docs/shared.md).\n")
    _write(tmp_path, "docs/shared.md", "See [entry](../skills/demo/SKILL.md).\n")
    _write(tmp_path, "docs/motion.md", "Read [details](motion-detail.md).\n")
    _write(tmp_path, "docs/motion-detail.md", "one two three four five\n")
    monkeypatch.chdir(tmp_path)
    scenario = skill_read_graph.Scenario(
        name="demo",
        entry="skills/demo/SKILL.md",
        description="demo",
        mandatory_classes=frozenset({"always"}),
    )
    graph = skill_read_graph.build_graph([scenario.entry])
    result = skill_read_graph.measure(scenario, graph, top=8)
    mandatory = {row["doc"] for row in result["mandatory"]}
    assert mandatory == {"skills/demo/SKILL.md", "docs/setup.md", "docs/shared.md"}
    assert result["reachable_docs"] == 5
    assert result["by_root"]["skills"]["mandatory_docs"] == 1
    assert result["by_root"]["docs"]["mandatory_docs"] == 2
    assert result["by_root"]["docs"]["reachable_docs"] == 4
    assert result["mandatory_words"] == sum(
        skill_read_graph.word_count(tmp_path / doc) for doc in mandatory
    )
    assert result["reachable_words"] == sum(
        group["reachable_words"] for group in result["by_root"].values()
    )
    assert (
        result["by_root"]["docs"]["reachable_words"] > result["by_root"]["docs"]["mandatory_words"]
    )
    assert {row["doc"] for row in result["top_conditional"]} == {
        "docs/motion.md",
        "docs/motion-detail.md",
    }
    assert all(row["mandatory"] == (row["doc"] in mandatory) for row in result["reachable"])


def test_project_doc_links_reject_symlink_escape_and_other_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _write(tmp_path, "outside.md", "private outside text\n")
    _write(project, "README.md", "outside allowed document roots\n")
    _write(project, "docs/evals/case.md", "fixture\n")
    _write(project, "docs/kept.md", "project documentation\n")
    (project / "docs" / "escaped.md").symlink_to(tmp_path / "outside.md")
    _write(
        project,
        "skills/demo/SKILL.md",
        "Read [outside](../../../outside.md), [escaped](../../docs/escaped.md), "
        "[fixture](../../docs/evals/case.md), [readme](../../README.md), "
        "[remote](https://example.com/docs/remote.md) and [kept](../../docs/kept.md).\n",
    )
    monkeypatch.chdir(project)
    links = skill_read_graph.extract_links(Path("skills/demo/SKILL.md"))
    assert [link.target for link in links] == ["docs/kept.md"]


def test_printed_graph_exposes_project_doc_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "skills/demo/SKILL.md", "If needed, read [guide](../../docs/guide.md).\n")
    _write(tmp_path, "docs/guide.md", "one two three\n")
    monkeypatch.chdir(tmp_path)
    scenario = skill_read_graph.Scenario(
        name="demo",
        entry="skills/demo/SKILL.md",
        description="demo",
        mandatory_classes=frozenset({"always"}),
    )
    result = skill_read_graph.measure(
        scenario, skill_read_graph.build_graph([scenario.entry]), top=3
    )
    skill_read_graph._print_report([result], None)
    out = capsys.readouterr().out
    assert "docs/: mandatory 0 words / 0 docs; reachable 3 words / 1 docs" in out
    assert "docs/guide.md" in out
