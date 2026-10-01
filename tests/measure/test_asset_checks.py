from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ._helpers import _project_root


def test_scaffold_to_jsx_rewrites_cdn_optimizer_srcset_to_local_assets(tmp_path: Path) -> None:
    """Loop-55 regression: preserving ref `/cdn-cgi/image/...` src/srcset
    makes the local impl request a Cloudflare optimizer route that Next does
    not serve. The deterministic scaffold must rewrite both src and srcset
    candidates to transferred public asset paths.
    """
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    ref.mkdir()
    (ref / "structure.json").write_text(json.dumps({
        "tag": "main",
        "children": [
            {
                "tag": "section",
                "class": "hero",
                "children": [
                    {
                        "tag": "img",
                        "class": "hero-img",
                        "alt": "Foo",
                        "src": "https://cdn.example.com/cdn-cgi/image/width=640,quality=90/images/foo.webp",
                        "srcset": (
                            "https://cdn.example.com/cdn-cgi/image/width=256,quality=90/images/foo.webp 256w, "
                            "https://cdn.example.com/cdn-cgi/image/width=640,quality=90/images/foo.webp 640w"
                        ),
                    }
                ],
            }
        ],
    }))
    (ref / "section-map.json").write_text(json.dumps({
        "sections": [{"index": 0, "tag": "section", "cls": "hero"}],
    }))

    script = _project_root() / "skills" / "visual-debug" / "scripts" / "scaffold-to-jsx.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr

    generated = "\n".join(p.read_text(encoding="utf-8") for p in (impl / "src" / "components").glob("*.tsx"))
    assert "/cdn-cgi/image/" not in generated
    assert 'src="/images/foo.webp"' in generated
    assert 'srcSet="/images/foo.webp 256w, /images/foo.webp 640w"' in generated
