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
    assert text.index('bash "$ASSET_METADATA"') < text.index('bash "$VD/extract-dom.sh"')
    assert 'agent-browser --session "$SESSION"' in text
    assert "trap cleanup EXIT INT TERM" in text
