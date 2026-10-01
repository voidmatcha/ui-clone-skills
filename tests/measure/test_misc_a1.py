from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from ._helpers import (
    _project_root,
)


def test_fix8_dom_scaffold_script_present() -> None:
    """Fix 8 — dom-scaffold.sh produces the source-of-truth scaffold for
    Phase 4 generation. Locks the script + its key responsibilities so a
    future refactor can't silently remove the determinism layer that
    closed the V4 (avg ~463k AE) → expected-V5 fidelity gap.
    """
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "dom-scaffold.sh"
    assert script.is_file(), "dom-scaffold.sh missing — Fix 8 incomplete"
    body = script.read_text(encoding="utf-8")
    # Reads the three Phase-2 artifacts.
    for input_name in ("structure.json", "styles.json", "section-map.json"):
        assert input_name in body, f"dom-scaffold.sh must read {input_name}"
    # Writes the canonical output path.
    assert "dom-scaffold.json" in body, "dom-scaffold.sh must write dom-scaffold.json"
    # Style keys carried through to the scaffold tree.
    for key in ("bg", "color", "ff", "fs", "fw", "lh"):
        assert f'"{key}"' in body, f"dom-scaffold.sh must carry styles.{key}"



def test_fix8_text_fidelity_check_script_present() -> None:
    """Fix 8 — text-fidelity-check.sh is the post-Phase-4 gate that blocks
    JSX text-position strings not present in the scaffold allowlist. Locks
    the script + the canonical fabrication-detection regex patterns.
    """
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    helper = script.with_name("text_fidelity_check.py")
    assert script.is_file(), "text-fidelity-check.sh missing — Fix 8 incomplete"
    assert helper.is_file(), "text_fidelity_check.py missing — Fix 8 incomplete"
    body = script.read_text(encoding="utf-8")
    helper_body = helper.read_text(encoding="utf-8")
    # Reads dom-scaffold as the allowlist source.
    assert "dom-scaffold.json" in body
    # Emits the canonical output artifact.
    assert "text-fidelity-check" in body  # appears in OUT name + identity
    # Has the fabrication-detection logic ("status": "fail" branch).
    assert "fabrications" in helper_body, "must enumerate fabrications"


def test_text_fidelity_shell_wrapper_avoids_python_heredoc() -> None:
    """Homebrew Bash can block while writing a large heredoc to Python."""
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    body = script.read_text(encoding="utf-8")

    assert "<<" not in body
    assert "python3 -" not in body
    assert 'python3 "$SCRIPT_DIR/text_fidelity_check.py"' in body



def test_text_fidelity_check_fails_when_scaffold_text_is_omitted(tmp_path: Path) -> None:
    """A clone that renders only some scaffold text is still wrong.

    The original Fix 8 gate blocked fabricated text, but an impl could omit
    meaningful source copy and still pass. Scratch clone outputs must preserve
    the user-provided public page's visible text, not just avoid new text.
    """
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "main",
            "children": [
                {"tag": "h1", "text": "Original Brand Headline", "children": []},
                {"tag": "p", "text": "People creating seasonal recipes", "children": []},
            ],
        },
    }))
    (src / "App.tsx").write_text(
        "export default function App() { return <main><h1>Original Brand Headline</h1></main>; }\n"
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 1, f"omitted scaffold text must fail: {proc.stdout}\n{proc.stderr}"
    artifact = json.loads(out.read_text())
    assert artifact["status"] == "fail"
    assert artifact["missing_count"] == 1
    assert artifact["missing"][0]["text"] == "People creating seasonal recipes"


@pytest.mark.parametrize(
    ("reference_copy", "wrong_copy"),
    [
        ("새로운 가능성을 발견하세요", "오늘의 특별한 소식을 만나보세요"),
        ("새로운 가능성을 발견하세요", "가능성을 새로운 발견하세요"),
        ("新しい可能性を見つけよう", "今日のおすすめを確認しよう"),
        ("探索全新的可能性", "查看今天的精彩内容"),
    ],
)
def test_text_fidelity_check_rejects_wrong_cjk_copy(
    tmp_path: Path,
    reference_copy: str,
    wrong_copy: str,
) -> None:
    """Visible CJK copy must be checked rather than discarded as non-meaningful."""
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(
        json.dumps({
            "tree": {
                "tag": "main",
                "children": [
                    {"tag": "h1", "text": reference_copy, "children": []},
                ],
            },
        }),
        encoding="utf-8",
    )
    (src / "App.tsx").write_text(
        f"export default function App() {{ return <h1>{wrong_copy}</h1>; }}\n",
        encoding="utf-8",
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 1, f"wrong CJK copy must fail: {proc.stdout}\n{proc.stderr}"
    artifact = json.loads(out.read_text(encoding="utf-8"))
    assert artifact["required_meaningful_strings"] == 1
    assert artifact["fabrications"] == [{"component": "App.tsx", "text": wrong_copy}]
    assert artifact["missing"] == [{"text": reference_copy}]


@pytest.mark.parametrize(
    ("reference_copy", "leading_copy", "trailing_copy"),
    [
        ("새로운 가능성을 발견하세요", "새로운 가능성을", "발견하세요"),
        ("새로운 가능성을 발견하세요!", "새로운 가능성을 발견하세요", "!"),
        ("새로운 가능성을 발견하세요✨", "새로운 가능성을 발견하세요", "✨"),
        (
            "새로운 가능성을 발견하세요?",
            '{"새로운 가능성을 발견하세요"}',
            "?",
        ),
        ("新しい可能性を見つけよう", "新しい可能性を", "見つけよう"),
        ("探索全新的可能性", "探索全新的", "可能性"),
        ("哈哈", "哈", "哈"),
    ],
)
def test_text_fidelity_check_accepts_cjk_copy_split_across_jsx_nodes(
    tmp_path: Path,
    reference_copy: str,
    leading_copy: str,
    trailing_copy: str,
) -> None:
    """Adjacent JSX nodes may split faithful CJK copy without adding source spaces."""
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(
        json.dumps({
            "tree": {
                "tag": "main",
                "children": [
                    {"tag": "p", "text": reference_copy, "children": []},
                ],
            },
        }),
        encoding="utf-8",
    )
    (src / "App.tsx").write_text(
        "export default function App() { return "
        f"<p><span>{leading_copy}</span><span>{trailing_copy}</span></p>; }}\n",
        encoding="utf-8",
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 0, f"split faithful CJK copy must pass: {proc.stdout}\n{proc.stderr}"
    artifact = json.loads(out.read_text(encoding="utf-8"))
    assert artifact["required_meaningful_strings"] == 1
    assert artifact["missing_count"] == 0
    assert artifact["fabrications"] == []


def test_text_fidelity_cjk_dom_order_ignores_intervening_attribute(
    tmp_path: Path,
) -> None:
    """Accessible attributes are evidence, not rendered DOM-text fragments."""
    reference_copy = "새로운 가능성을 발견하세요"
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(
        json.dumps({
            "tree": {
                "tag": "main",
                "children": [
                    {"tag": "p", "text": reference_copy, "children": []},
                ],
            },
        }),
        encoding="utf-8",
    )
    (src / "App.tsx").write_text(
        "export default function App() { return "
        '<p><span>새로운</span><img alt="가능성을" />'
        "<span> 가능성을 발견하세요</span></p>; }\n",
        encoding="utf-8",
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    artifact = json.loads(out.read_text(encoding="utf-8"))
    assert artifact["status"] == "pass"
    assert artifact["missing"] == []
    assert artifact["fabrications"] == []


def test_text_fidelity_intervening_attribute_remains_fabrication_evidence(
    tmp_path: Path,
) -> None:
    reference_copy = "새로운 가능성을 발견하세요"
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(
        json.dumps({
            "tree": {
                "tag": "main",
                "children": [
                    {"tag": "p", "text": reference_copy, "children": []},
                ],
            },
        }),
        encoding="utf-8",
    )
    (src / "App.tsx").write_text(
        "export default function App() { return "
        '<p><span>새로운</span><img aria-label="지금 시작하세요" />'
        "<span> 가능성을 발견하세요</span></p>; }\n",
        encoding="utf-8",
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 1, proc.stdout + proc.stderr
    artifact = json.loads(out.read_text(encoding="utf-8"))
    assert artifact["missing"] == []
    assert artifact["fabrications"] == [
        {"component": "App.tsx", "text": "지금 시작하세요"},
    ]


def test_text_fidelity_cjk_dom_order_ignores_intervening_custom_prop(
    tmp_path: Path,
) -> None:
    """Custom-component props are evidence, not rendered DOM-text fragments."""
    reference_copy = "새로운 가능성을 발견하세요"
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(
        json.dumps({
            "tree": {
                "tag": "main",
                "children": [
                    {"tag": "p", "text": reference_copy, "children": []},
                ],
            },
        }),
        encoding="utf-8",
    )
    (src / "App.tsx").write_text(
        "function Meta(_props: { heading: string }) { return null; }\n"
        "export default function App() { return "
        '<p><span>새로운</span><Meta heading="가능성을" />'
        "<span> 가능성을 발견하세요</span></p>; }\n",
        encoding="utf-8",
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    artifact = json.loads(out.read_text(encoding="utf-8"))
    assert artifact["status"] == "pass"
    assert artifact["missing"] == []
    assert artifact["fabrications"] == []


def test_text_fidelity_intervening_custom_prop_remains_fabrication_evidence(
    tmp_path: Path,
) -> None:
    """Prop-only invented copy must still participate in fabrication checks."""
    reference_copy = "새로운 가능성을 발견하세요"
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(
        json.dumps({
            "tree": {
                "tag": "main",
                "children": [
                    {"tag": "p", "text": reference_copy, "children": []},
                ],
            },
        }),
        encoding="utf-8",
    )
    (src / "App.tsx").write_text(
        "function Meta(_props: { heading: string }) { return null; }\n"
        "export default function App() { return "
        '<p><span>새로운</span><Meta heading="지금 시작하세요" />'
        "<span> 가능성을 발견하세요</span></p>; }\n",
        encoding="utf-8",
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 1, proc.stdout + proc.stderr
    artifact = json.loads(out.read_text(encoding="utf-8"))
    assert artifact["missing"] == []
    assert artifact["fabrications"] == [
        {"component": "App.tsx", "text": "지금 시작하세요"},
    ]


@pytest.mark.parametrize(
    "implementation_copy",
    [
        "새로운 가능성을 발견하세요 지금 시작하세요",
        "지금 시작하세요 새로운 가능성을 발견하세요",
    ],
)
def test_text_fidelity_check_rejects_extra_cjk_copy_around_reference(
    tmp_path: Path,
    implementation_copy: str,
) -> None:
    """Matching reference copy does not authorize extra visible CJK text."""
    reference_copy = "새로운 가능성을 발견하세요"
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(
        json.dumps({
            "tree": {
                "tag": "main",
                "children": [
                    {"tag": "h1", "text": reference_copy, "children": []},
                ],
            },
        }),
        encoding="utf-8",
    )
    (src / "App.tsx").write_text(
        f"export default function App() {{ return <h1>{implementation_copy}</h1>; }}\n",
        encoding="utf-8",
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 1, f"extra CJK copy must fail: {proc.stdout}\n{proc.stderr}"
    artifact = json.loads(out.read_text(encoding="utf-8"))
    assert artifact["fabrications"] == [
        {"component": "App.tsx", "text": implementation_copy},
    ]
    assert artifact["missing"] == []


# ── mid-text-span scaffold artifact (loop-e2e-9 self-fail evidence) ─────────
#
# tmp/ref/realfood-e2e-9/brief/new-gate-self-fail-evidence.json: structure
# extraction stores a paragraph's DIRECT text nodes joined ("treating —much")
# while the live ref renders "treating chronic disease—much" — the inline
# <span> sits MID-TEXT. Enforcing the joined string verbatim is unsatisfiable
# by any faithful impl. The extractor now stores the live-rendered order as
# `textFull`; text-fidelity requires textFull (live order) and keeps the
# fragment-joined `text` as allowlist-only evidence.

_E2E9_ARTIFACT_TEXT = (
    "90% of U.S. healthcare spending goes to treating "
    "—much of which is linked to diet and lifestyle"
)
_E2E9_LIVE_TEXT = (
    "90% of U.S. healthcare spending goes to treating chronic disease"
    "—much of which is linked to diet and lifestyle"
)


def _mid_text_span_ref(tmp_path: Path) -> tuple[Path, Path]:
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    (impl / "src").mkdir(parents=True)
    ref.mkdir()
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "main",
            "children": [{
                "tag": "p",
                "text": _E2E9_ARTIFACT_TEXT,
                "textFull": _E2E9_LIVE_TEXT,
                "children": [
                    {"tag": "span", "text": "chronic disease", "children": []},
                ],
            }],
        },
    }, ensure_ascii=False))
    return ref, impl


def test_text_fidelity_mid_text_span_live_order_passes(tmp_path: Path) -> None:
    """A faithful impl renders the LIVE order (text + <span> + tail). The
    gate must pass: textFull is the required string, and the leading JSX
    fragment ending in whitespace before the inline child must be captured."""
    ref, impl = _mid_text_span_ref(tmp_path)
    (impl / "src" / "App.tsx").write_text(
        "export default function App() { return (<main>"
        "<p> 90% of U.S. healthcare spending goes to treating "
        "<span>chronic disease</span>—much of which is linked to diet and lifestyle</p>"
        "</main>); }\n",
        encoding="utf-8",
    )
    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    artifact = json.loads(out.read_text())
    assert proc.returncode == 0, f"faithful live-order impl must pass: {json.dumps(artifact, ensure_ascii=False)}"
    assert artifact["status"] == "pass"


def test_text_fidelity_textfull_still_required_when_absent(tmp_path: Path) -> None:
    """Anti-weakening guard: an impl that omits the sentence entirely must
    still fail — textFull is required, not advisory."""
    ref, impl = _mid_text_span_ref(tmp_path)
    (impl / "src" / "App.tsx").write_text(
        "export default function App() { return (<main>"
        "<p>Some entirely different filler paragraph copy</p>"
        "</main>); }\n",
        encoding="utf-8",
    )
    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 1, proc.stdout
    artifact = json.loads(out.read_text())
    assert artifact["status"] == "fail"
    assert any("healthcare spending" in m["text"] for m in artifact["missing"])


def test_text_fidelity_captures_fragment_with_trailing_space(tmp_path: Path) -> None:
    """JSX text positions ending in whitespace before an inline child tag
    (`treating <span>`) must be captured — the old regex required a
    non-space char immediately before `<` and silently dropped the whole
    leading fragment from both the fabrication and missing-side word sets."""
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    (impl / "src").mkdir(parents=True)
    ref.mkdir()
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "main",
            "children": [
                {"tag": "p", "text": "Seasonal harvest recipes everyone loves", "children": []},
            ],
        },
    }))
    (impl / "src" / "App.tsx").write_text(
        "export default function App() { return ("
        "<p>Seasonal harvest recipes everyone loves <span>!</span></p>); }\n"
    )
    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    artifact = json.loads(out.read_text())
    assert proc.returncode == 0, json.dumps(artifact)
    assert artifact["status"] == "pass"


def test_dom_scaffold_carries_textfull_through_compaction(tmp_path: Path) -> None:
    """dom-scaffold.sh must not drop the extractor's textFull field — it is
    the live-rendered text order text-fidelity keys on for mid-text-span
    paragraphs."""
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "structure.json").write_text(json.dumps({
        "tag": "main",
        "children": [{
            "tag": "p",
            "text": "alpha —gamma",
            "textFull": "alpha beta—gamma",
            "children": [{"tag": "span", "text": "beta", "children": []}],
        }],
    }, ensure_ascii=False))
    (ref / "styles.json").write_text("{}")
    (ref / "section-map.json").write_text(json.dumps({"sections": []}))
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "dom-scaffold.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref)],
        capture_output=True,
        text=True,
        timeout=15,
        env={**os.environ, "DOM_SCAFFOLD_ALLOW_NO_SECTIONS": "1"},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    scaffold = json.loads((ref / "dom-scaffold.json").read_text())
    p = scaffold["tree"]["children"][0]
    assert p.get("textFull") == "alpha beta—gamma", p


def test_extract_dom_captures_textfull_for_mid_text_spans() -> None:
    """Contract: the in-browser extractor stores the live-rendered full text
    alongside the joined direct-text fragments when inline element children
    interleave with text (textContent-based, mid-text-span detection)."""
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "lib" / "extract-dom.js"
    body = script.read_text(encoding="utf-8")
    assert "textFull" in body, (
        "extract-dom.sh must store textFull (live-rendered order) for "
        "mid-text-span elements — the joined direct-text string alone is an "
        "extraction artifact no faithful impl can satisfy (loop-e2e-9)"
    )


def test_text_fidelity_check_scans_jsx_components(tmp_path: Path) -> None:
    """Vite/React clones commonly use JSX files, not TSX files."""
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "main",
            "children": [
                {"tag": "h1", "text": "Original Brand Headline", "children": []},
            ],
        },
    }))
    (src / "App.jsx").write_text(
        "export default function App() { return <main><h1>Original Brand Headline</h1></main>; }\n"
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 0, f"JSX components must be scanned: {proc.stdout}\n{proc.stderr}"
    artifact = json.loads(out.read_text())
    assert artifact["status"] == "pass"
    assert artifact["components_checked"] == 1


def test_text_fidelity_check_resolves_static_string_const_jsx_child(
    tmp_path: Path,
) -> None:
    """Hoisted static copy rendered as a JSX child is still visible source text."""
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    copy = (
        "Animated showcase of the design system color palette, with AA and "
        "AAA labels showing supported contrast levels."
    )
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "main",
            "children": [{"tag": "p", "text": copy, "children": []}],
        },
    }))
    (src / "App.tsx").write_text(
        f'const DESCRIPTION = "{copy}";\n'
        "const UNUSED = \"Invented but never rendered supporting copy\";\n"
        "export default function App() {\n"
        "  return <main><p>{DESCRIPTION}</p></main>;\n"
        "}\n"
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    artifact = json.loads(out.read_text())
    assert artifact["status"] == "pass"
    assert artifact["missing_count"] == 0
    assert artifact["fabrications_count"] == 0


def test_text_fidelity_check_uses_element_roles_allowlist_without_cookie_overlay(
    tmp_path: Path,
) -> None:
    """Cookie overlays are not clone targets, but element-role text is source evidence."""
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "body",
            "children": [
                {
                    "tag": "div",
                    "class": "CybotCookiebotDialogContentWrapper",
                    "children": [
                        {"tag": "div", "text": "We use cookies", "children": []},
                        {"tag": "button", "text": "Allow all", "children": []},
                    ],
                }
            ],
        },
    }))
    (ref / "element-roles.json").write_text(json.dumps({
        "elements": [
            {
                "tag": "h1",
                "role": "heading",
                "selector": "h1.view-mode.unstyled",
                "text": "Design and launch outstanding websites",
            }
        ],
    }))
    (src / "App.jsx").write_text(
        "export default function App() { "
        "return <main><h1>Design and launch outstanding websites</h1></main>; }\n"
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    artifact = json.loads(out.read_text())
    assert artifact["status"] == "pass"
    assert artifact["missing_count"] == 0



def test_text_fidelity_check_ignores_script_style_noscript_template_text(tmp_path: Path) -> None:
    """Loop-61 finding: dom-scaffold.json captures text inside <script>/<style>/
    <noscript>/<template> tags (e.g. Next.js RSC `self.__next_f.push(...)`
    payloads, framework polyfill bodies). The impl is not expected to render
    that text, so the bidirectional fidelity check must skip those tags on
    the ref side too — symmetric to the existing impl-side <script> strip.
    Without this filter post-implement converges only when every framework
    runtime body is impossibly reproduced in JSX.
    """
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "main",
            "children": [
                {"tag": "h1", "text": "Real Food Wins", "children": []},
                # RSC payload, framework runtime — should be filtered.
                {"tag": "script", "text": "self.__next_f.push([1, \"long framework runtime body\"])", "children": []},
                {"tag": "style", "text": ".some-class { color: red; }", "children": []},
                {"tag": "noscript", "text": "Long fallback content that exceeds meaningful filter", "children": []},
                {"tag": "template", "text": "Long template literal contents that pass meaningful", "children": []},
            ],
        },
    }))
    (src / "App.tsx").write_text(
        "export default function App() { return <main><h1>Real Food Wins</h1></main>; }\n"
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 0, (
        "script/style/noscript/template text must NOT count as missing: "
        f"{proc.stdout}\n{proc.stderr}"
    )
    artifact = json.loads(out.read_text())
    assert artifact["status"] == "pass"
    assert artifact["missing_count"] == 0


def test_text_fidelity_check_flags_degenerate_empty_scaffold(tmp_path: Path) -> None:
    """A JS-heavy reference site can extract a dom-scaffold with
    structure but ZERO text leaves. Generation then has nothing to transcribe
    verbatim and fabricates the body copy. The bidirectional check is vacuous
    here — scaffold requires nothing (0 missing), and if the fabricated strings
    happen to be in the element-roles allowlist there are 0 fabrications too —
    so the gate FALSE-PASSES a clone built on no text ground truth. The
    degenerate-scaffold guard must fail loudly instead (same class as the
    blank-ref refStd guard for the perceptual section gate).
    """
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    # Scaffold: structure only, NO text leaves (mimics the failed extraction).
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "main",
            "children": [
                {"tag": "section", "children": [{"tag": "div", "children": []}]},
                {"tag": "section", "children": [{"tag": "div", "children": []}]},
            ],
        },
    }))
    impl_lines = [
        "Whole foods nourish the body every day",
        "Ultra processed products harm long term health",
        "America returns to real food choices",
        "The dietary guidelines were carefully reviewed",
        "Eat real food and spread the word",
        "Designed and engineered in the capital",
    ]
    # element-roles allowlist contains every impl string → 0 fabrications, so
    # without the guard the gate would PASS (0 missing + 0 fabrications).
    (ref / "element-roles.json").write_text(json.dumps({
        "elements": [{"tag": "p", "text": s} for s in impl_lines],
    }))
    body = "".join(f"<p>{s}</p>" for s in impl_lines)
    (src / "App.tsx").write_text(
        f"export default function App() {{ return <main>{body}</main>; }}\n"
    )

    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert proc.returncode == 1, (
        "degenerate (0-text) scaffold must fail, not false-pass: "
        f"{proc.stdout}\n{proc.stderr}"
    )
    artifact = json.loads(out.read_text())
    assert artifact["status"] == "fail"
    assert artifact["degenerate_scaffold"] is True
    assert artifact["required_meaningful_strings"] == 0
    assert artifact["fabrications_count"] == 0  # proves it's the guard, not fabrication, that failed it


def test_text_fidelity_check_healthy_scaffold_not_degenerate(tmp_path: Path) -> None:
    """Guard the guard: a healthy scaffold with real text must NOT trip the
    degenerate-scaffold guard (no false-positive on legitimate clones).
    """
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    src = impl / "src"
    ref.mkdir()
    src.mkdir(parents=True)
    (ref / "dom-scaffold.json").write_text(json.dumps({
        "tree": {
            "tag": "main",
            "children": [
                {"tag": "h1", "text": "Real Food Wins", "children": []},
                {"tag": "p", "text": "America is the greatest country on Earth", "children": []},
            ],
        },
    }))
    (src / "App.tsx").write_text(
        "export default function App() { return <main>"
        "<h1>Real Food Wins</h1>"
        "<p>America is the greatest country on Earth</p>"
        "</main>; }\n"
    )
    out = ref / "text-fidelity-check.json"
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "text-fidelity-check.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref), str(impl), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"healthy scaffold must pass: {proc.stdout}\n{proc.stderr}"
    artifact = json.loads(out.read_text())
    assert artifact["status"] == "pass"
    assert artifact["degenerate_scaffold"] is False
