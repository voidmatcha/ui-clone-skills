from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import quick


def wire(monkeypatch: pytest.MonkeyPatch, status: int = 0) -> tuple[list[list[str]], list[dict[str, Any]]]:
    recon_calls: list[list[str]] = []
    qa_calls: list[dict[str, Any]] = []
    def inspect(args: list[str]) -> int:
        recon_calls.append(args)
        return status
    def compare(*args: Any, **kwargs: Any) -> int:
        qa_calls.append(kwargs)
        return 1
    monkeypatch.setattr(quick.recon, 'main', inspect)
    monkeypatch.setattr(quick.qa, 'run_qa', compare)
    return recon_calls, qa_calls


def test_inspect_fresh_decode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    recon_calls, qa_calls = wire(monkeypatch)
    out = tmp_path / 'new'
    assert quick.main(['inspect', 'https://example.com', '--out', str(out)]) == 0
    args = recon_calls[0]
    assert args[args.index('--intent') + 1] == 'decode'
    assert args[2].startswith('quick-')
    assert qa_calls == []
    assert json.loads((out / 'result.json').read_text())['wholeCloneCertified'] is False


@pytest.mark.parametrize('command', ['inspect', 'recon'])
def test_removed_discovery_option_fails_before_capture(command: str) -> None:
    from ui_clone.fast import recon

    args = ['https://example.com', '--webmcp']
    with pytest.raises(SystemExit) as exc:
        if command == 'inspect':
            quick.parser().parse_args([command, *args])
        else:
            recon.parse_args(['https://example.com', 'page', 'removed-option', '--webmcp'])
    assert exc.value.code == 2


@pytest.mark.parametrize('source', [False, True])
def test_compare_scope_and_source_binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: bool) -> None:
    recon_calls, qa_calls = wire(monkeypatch)
    out = tmp_path / 'new'
    args = ['compare', 'https://example.com', 'http://127.0.0.1:3000', '--scope', 'responsive', '--out', str(out)]
    if source:
        args += ['--impl-root', str(tmp_path)]
    assert quick.main(args) == 1
    assert recon_calls[0][-1] == '1440,768,390'
    assert qa_calls[0]['diagnostic_only'] is (not source)
    assert qa_calls[0]['impl_root'] == (tmp_path if source else None)
    assert qa_calls[0]['band_widths'] == [1024, 1280, 1600]
    assert qa_calls[0]['jobs'] == 1
    record = json.loads((out / 'result.json').read_text())
    assert record['diagnosticOnly'] is (not source)
    assert record['artifacts']['comparison'].endswith('fast-qa.json' if source else 'fast-qa-iteration.json')


def test_failed_recon_does_not_run_comparison(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, qa_calls = wire(monkeypatch, status=1)
    assert quick.main(['compare', 'https://example.com', 'https://clone.test', '--out', str(tmp_path / 'new')]) == 1
    assert qa_calls == []


def test_existing_output_is_preserved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls, _ = wire(monkeypatch)
    marker = tmp_path / 'keep'
    marker.write_text('evidence')
    assert quick.main(['inspect', 'https://example.com', '--out', str(tmp_path)]) == 2
    assert marker.read_text() == 'evidence'
    assert calls == []


@pytest.mark.parametrize('args', [
    ['inspect', 'file:///etc/passwd'],
    ['inspect', 'https://example.com', '--widths', '0'],
    ['compare', 'https://example.com', 'file:///etc/passwd'],
    ['compare', 'https://example.com', 'https://clone.test', '--impl-root', '/no/such/directory'],
])
def test_invalid_inputs_fail_before_capture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    calls, _ = wire(monkeypatch)
    out = tmp_path / 'new'
    assert quick.main(args + ['--out', str(out)]) == 2
    assert calls == []
    assert not out.exists()


@pytest.mark.parametrize('section,expected', [('hero', 0), ('0', 0), ('#hero', 0), ('missing', 2)])
def test_clone_handoff_requires_measured_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, section: str, expected: int,
) -> None:
    def inspect(args: list[str]) -> int:
        assert args[args.index('--intent') + 1] == 'clone'
        root = Path(args[args.index('--ref-root') + 1]) / 'page'
        root.mkdir(parents=True)
        (root / 'recon.json').write_text(json.dumps({'sections': [
            {'selector': '#hero', 'slug': 'hero', 'index': 0, 'specPath': 'hero.json'}
        ]}))
        return 0
    monkeypatch.setattr(quick.recon, 'main', inspect)
    output = tmp_path / 'output'
    assert quick.main(['clone', 'https://example.com', '--section', section, '--out', str(output)]) == expected
    result = json.loads((output / 'result.json').read_text())
    assert result['wholeCloneCertified'] is False
    if not expected:
        assert result['implementationBuilt'] is False
        assert result['sections'][0]['selector'] == '#hero'


def test_url_diagnostic_cannot_claim_completion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    report: dict[str, Any] = {'scope': {'diagnosticOnly': True}, 'pass': True}
    monkeypatch.setattr(quick.qa.motion_receipts, 'final_completion', lambda *args: {'tier': 'PASS'})
    quick.qa.refresh_completion(report, tmp_path, graded_by={'test': True})
    assert report['verdict'] == report['scope']['completionTier'] == 'INCOMPLETE'
    assert report['pass'] is True
