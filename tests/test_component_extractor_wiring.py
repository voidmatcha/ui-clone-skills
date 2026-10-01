from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "ui-reverse-engineering" / "scripts" / "extract-components.sh"


def test_component_extractor_uses_canonical_measured_producers() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    for producer in (
        "extract-dom.sh",
        "extract-section-map.sh",
        "extract-styles.sh",
        "dom-scaffold.sh",
        "scaffold-to-jsx.sh",
    ):
        assert f'$VD/{producer}' in text
    assert 'scripts/extract/extract-asset-metadata.sh' in text
    assert '[ -x "$PROJECT_ROOT/.venv/bin/python" ]' in text
    assert 'export PYTHON_BIN' in text
    assert 'from ui_clone.shell import bash_bin' in text
    assert 'PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}"' in text
    assert text.index('"$BASH_BIN" "$ASSET_METADATA"') < text.index(
        '"$BASH_BIN" "$VD/extract-dom.sh"'
    )
    assert 'bash "$ASSET_METADATA"' not in text
    assert 'agent-browser --session "$SESSION"' in text
    assert "trap cleanup EXIT INT TERM" in text
