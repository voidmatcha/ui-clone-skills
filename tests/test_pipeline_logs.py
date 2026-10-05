from pathlib import Path

from ui_clone.pipeline_logs import label_slug, log_tail_lines, tail_text, write_process_log


def test_retries_preserve_each_attempt(tmp_path: Path) -> None:
    first = write_process_log(tmp_path, "run", "capture", "first failure", exit_code=3)
    second = write_process_log(tmp_path, "run", "capture", "retry passed", exit_code=0)
    assert first == second
    assert "retry passed" in second.read_text()
    attempts = list((second.parent / "attempts").glob("capture-*.log"))
    assert len(attempts) == 2
    assert any("first failure" in p.read_text() for p in attempts)
    assert any("retry passed" in p.read_text() for p in attempts)


def test_log_tail_lines_env_parsing() -> None:
    assert log_tail_lines({}) == 120
    assert log_tail_lines({"UI_CLONE_LOG_TAIL_LINES": "0"}) == 0
    assert log_tail_lines({"UI_CLONE_LOG_TAIL_LINES": "3"}) == 3
    assert log_tail_lines({"UI_CLONE_LOG_TAIL_LINES": "bogus"}) == 120


def test_write_process_log_and_tail_text(tmp_path: Path) -> None:
    log_path = write_process_log(
        tmp_path,
        "run",
        "Phase 2.5 — asset metadata extraction",
        "one\ntwo\nthree\n",
        command=["python", "-m", "demo"],
        exit_code=0,
    )

    assert log_path == tmp_path / "logs" / "run" / "phase-2-5-asset-metadata-extraction.log"
    text = log_path.read_text()
    assert "$ python -m demo" in text
    assert "exit: 0" in text
    assert "one\ntwo\nthree" in text
    assert tail_text(text, 2) == "two\nthree"
    assert tail_text(text, 0) == ""
    assert label_slug("section-compare") == "section-compare"


def test_process_log_header_shell_quotes_command(tmp_path: Path) -> None:
    log_path = write_process_log(tmp_path, "run", "quoted", "out", command=["echo", "a b", "c;d"])
    assert "$ echo 'a b' 'c;d'" in log_path.read_text()
