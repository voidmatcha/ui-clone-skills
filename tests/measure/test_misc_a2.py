from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from ._helpers import (
    _project_root,
)


def test_runtime_env_check_script_present() -> None:
    """2026-05-22 empirical (codex-19 NODE_ENV trap, codex-18 orphan port):
    runtime-env gate must exist and document both failure modes.
    """
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "runtime-env-check.sh"
    assert script.is_file(), "runtime-env-check.sh missing"
    body = script.read_text(encoding="utf-8")
    # Must reference both failure modes
    assert "$RefreshSig$" in body, "must catch Vite Fast Refresh trap"
    assert "PORT_OWNER_MISMATCH" in body or "port-routing" in body, (
        "must check port-routing"
    )
    # Must write canonical artifact
    assert "runtime-env.json" in body



def test_hydration_check_fails_fatal_client_exceptions() -> None:
    """Hydration check must fail fatal client errors, not only text mismatches."""
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "hydration-check.sh"
    body = script.read_text(encoding="utf-8")
    assert "FATAL_PATTERNS" in body
    assert "fatalErrors" in body
    assert "crypto\\.randomUUID is not a function" in body
    assert "Minified React error #418" in body



def test_fix18_extract_dom_captures_pseudo_elements() -> None:
    """Fix 18 — extract-dom.sh must capture ::before / ::after computed
    styles + content per node so the transpiler can synthesize the
    pseudo-element layer that drives realfood.gov's glow rings, divider
    decorations, gradient overlays, etc. Without this the impl misses an
    entire visual layer — dominant cause of the "전체 레이아웃 못 잡는다"
    feedback after V15.
    """
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "lib" / "extract-dom.js"
    text = script.read_text(encoding="utf-8")
    assert "capturePseudo" in text, (
        "extract-dom.sh must define a capturePseudo helper for ::before/::after (Fix 18)"
    )
    assert "'::before'" in text and "'::after'" in text, (
        "capturePseudo must read both ::before and ::after computed styles"
    )
    assert "out.before_styles" in text and "out.after_styles" in text, (
        "extract() must attach before_styles/after_styles to each node when present"
    )



def test_fix18_scaffold_to_jsx_emits_pseudo_spans() -> None:
    """Fix 18 — scaffold-to-jsx.sh must turn before_styles/after_styles into
    visible JSX. The transpiler synthesizes <span data-pseudo="before"|"after">
    children with the pseudo's content + styles so the impl reproduces the
    decoration layer the ref draws via CSS pseudo-elements.
    """
    script = (
        _project_root()
        / "skills"
        / "visual-debug"
        / "scripts"
        / "lib"
        / "scaffold_to_jsx.py"
    )
    text = script.read_text(encoding="utf-8")
    assert 'data-pseudo="' in text, (
        "scaffold-to-jsx.sh must emit <span data-pseudo=...> for captured pseudos (Fix 18)"
    )
    assert "before_styles" in text and "after_styles" in text, (
        "transpiler must read both before_styles and after_styles fields"
    )
    assert "_render_pseudo" in text, (
        "scaffold-to-jsx.sh must define _render_pseudo helper"
    )



def test_fix17_extract_dom_accepts_viewport_flag() -> None:
    """Fix 17 — extract-dom.sh accepts --viewport WIDTHxHEIGHT so the bench
    can sweep mobile + desktop in a single pipeline. Mobile capture (e.g.
    375x812) writes to structure_375x812.json so both structures live on
    disk for the transpiler / agent to diff. Without this the impl is
    desktop-only and breaks at small viewports — one of the two original
    gaps the user surfaced after V12 (the other was transitions, Fix 16).
    """
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "extract-dom.sh"
    text = script.read_text(encoding="utf-8")
    assert "--viewport" in text, "extract-dom.sh must accept --viewport flag (Fix 17)"
    assert "structure_${VIEWPORT}.json" in text, (
        "viewport-scoped output path must use the WxH suffix (Fix 17)"
    )
    assert "agent-browser --session \"$SESSION\" set viewport" in text, (
        "extract-dom.sh must resize the agent-browser session via `set viewport W H` before extracting (Fix 17)"
    )
    # Schema-guard the WxH form so a typo can't silently produce desktop styles.
    assert "^[0-9]+x[0-9]+$" in text, (
        "viewport value must be validated against WIDTHxHEIGHT pattern (Fix 17)"
    )



def test_fix16b_scaffold_to_jsx_consumes_subtrees() -> None:
    """Fix 16b — scaffold-to-jsx.sh must not assign the same DOM subtree to
    multiple sections. V13 (11672af) regressed to ae_avg 881k because
    find_subtree_for_section returned the first match per section, so
    multiple sections sharing a CSS-Module class prefix all collapsed onto
    one subtree and rendered identical JSX. The `consumed` set tracks
    id(node) of already-assigned subtrees.
    """
    script = (
        _project_root()
        / "skills"
        / "visual-debug"
        / "scripts"
        / "lib"
        / "scaffold_to_jsx.py"
    )
    body = script.read_text(encoding="utf-8")
    assert "consumed = set()" in body, (
        "scaffold-to-jsx.sh must initialize a consumed set before the section loop (Fix 16b)"
    )
    assert "id(node) in consumed" in body, (
        "find_subtree_for_section must skip subtrees already assigned (Fix 16b)"
    )
    assert "consumed.add(id(found))" in body, (
        "find_subtree_for_section must mark the assigned subtree consumed (Fix 16b)"
    )
    assert re.search(
        r"find_subtree_for_section\(\s*structure,\s*sec,\s*consumed\b",
        body,
    ), (
        "section loop must pass consumed into find_subtree_for_section (Fix 16b; "
        "formatting may keep the call on one line or split it across lines)"
    )



def test_fix15_scaffold_to_jsx_emits_page_tsx() -> None:
    """Fix 15 — scaffold-to-jsx.sh must also emit impl/src/app/page.tsx that
    composes the generated section components. V11 (220c969) showed 3 sections
    (hero/lineInTheSand/stats) stuck at ~900k AE because agent-written
    page.tsx wrapped components incorrectly; transpiler-generated page.tsx
    eliminates that wiring drift by mirroring the ref structure root.
    """
    script = (
        _project_root()
        / "skills"
        / "visual-debug"
        / "scripts"
        / "lib"
        / "scaffold_to_jsx.py"
    )
    body = script.read_text(encoding="utf-8")
    assert 'page.tsx' in body, "scaffold-to-jsx.sh must write page.tsx (Fix 15)"
    # Mirrors structure.json root tag (not hardcoded to <main>).
    assert 'root_tag' in body, "page.tsx must use structure.json root tag dynamically"
    # Dedup component names — collisions across sections common when
    # ref has repeated class names (e.g., 4× dga_section).
    assert "seen_names" in body, "must dedup component names for unique imports"



def test_fix13_scaffold_to_jsx_script_present() -> None:
    """Fix 13 — scaffold-to-jsx.sh is the deterministic transpiler that
    replaces the LLM-interpretation step in Phase 4. Locks the script + its
    invocation contract.
    """
    script = _project_root() / "skills" / "visual-debug" / "scripts" / "scaffold-to-jsx.sh"
    assert script.is_file(), "scaffold-to-jsx.sh missing — Fix 13 incomplete"
    helper = script.parent / "lib" / "scaffold_to_jsx.py"
    assert helper.is_file(), "scaffold_to_jsx.py helper missing — Fix 13 incomplete"
    shell = script.read_text(encoding="utf-8")
    assert 'python3 "$SCRIPT_DIR/lib/scaffold_to_jsx.py"' in shell
    body = helper.read_text(encoding="utf-8")
    # Reads structure.json + section-map.json.
    assert "structure.json" in body
    assert "section-map.json" in body
    # Writes .tsx files.
    assert ".tsx" in body
    # JSX semantics: void tags, class→className, for→htmlFor.
    assert "VOID_TAGS" in body, "must handle void elements"
    assert "ATTR_RENAMES" in body or '"class": "className"' in body, "must rename class→className"
    # Inline style emission.
    assert "style_to_jsx" in body, "must emit JSX-format style objects"
    # Per-section component file.
    assert "section_component_name" in body, "must derive component name per section"



def _real_structure() -> dict:
    """Return a structure with substantial node content."""
    leaves = [
        {"tag": "p", "text": f"paragraph {i}", "children": []}
        for i in range(12)
    ]
    return {
        "tag": "main",
        "class": "page",
        "children": [
            {
                "tag": "header",
                "class": "site-head",
                "children": [
                    {"tag": "h1", "text": "Brand Headline", "children": []},
                    {
                        "tag": "nav",
                        "children": [
                            {"tag": "a", "text": "Home", "children": []},
                            {"tag": "a", "text": "About", "children": []},
                        ],
                    },
                ],
            },
            {"tag": "section", "class": "body", "children": leaves},
        ],
    }


def test_dom_scaffold_guards_degenerate_zero_sections(tmp_path: Path) -> None:
    """structure.json has real nodes but section-map yields 0 usable sections
    → dom-scaffold must EXIT NON-ZERO with a guard message and NOT emit a
    silent degenerate scaffold the generator would freehand on."""
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "structure.json").write_text(json.dumps(_real_structure()))
    (ref / "styles.json").write_text(json.dumps({}))
    # section-map extraction incomplete: zero usable sections.
    (ref / "section-map.json").write_text(json.dumps({"sections": []}))

    script = _project_root() / "skills" / "visual-debug" / "scripts" / "dom-scaffold.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref)],
        capture_output=True, text=True, timeout=120,
    )

    assert proc.returncode != 0, (
        f"degenerate (0-section) scaffold over a substantial structure.json "
        f"must fail loud, got rc=0:\n{proc.stdout}\n{proc.stderr}"
    )
    msg = proc.stdout + proc.stderr
    assert "0 usable sections" in msg, f"guard message missing: {msg}"
    assert "extract-section-map" in msg, f"remediation hint missing: {msg}"
    # Fail-loud, do-not-emit: the degenerate scaffold must not be written.
    assert not (ref / "dom-scaffold.json").exists(), (
        "guard must NOT emit a degenerate dom-scaffold.json"
    )


def test_dom_scaffold_passes_with_healthy_section_map(tmp_path: Path) -> None:
    """A healthy section-map (>=1 usable section) must still pass."""
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "structure.json").write_text(json.dumps(_real_structure()))
    (ref / "styles.json").write_text(json.dumps({}))
    (ref / "section-map.json").write_text(json.dumps({
        "sections": [
            {"index": 0, "tag": "header", "cls": "site-head", "top": 0, "height": 80},
            {"index": 1, "tag": "section", "cls": "body", "top": 80, "height": 600},
        ],
    }))

    script = _project_root() / "skills" / "visual-debug" / "scripts" / "dom-scaffold.sh"
    proc = subprocess.run(
        ["bash", str(script), str(ref)],
        capture_output=True, text=True, timeout=120,
    )

    assert proc.returncode == 0, f"healthy section-map must pass:\n{proc.stdout}\n{proc.stderr}"
    doc = json.loads((ref / "dom-scaffold.json").read_text())
    assert len(doc["sections"]) == 2


def test_dom_scaffold_escape_hatch_allows_zero_sections(tmp_path: Path) -> None:
    """DOM_SCAFFOLD_ALLOW_NO_SECTIONS=1 opts genuinely section-less pages out
    of the guard — exits 0 and emits the (empty-section) scaffold."""
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "structure.json").write_text(json.dumps(_real_structure()))
    (ref / "styles.json").write_text(json.dumps({}))
    (ref / "section-map.json").write_text(json.dumps({"sections": []}))

    script = _project_root() / "skills" / "visual-debug" / "scripts" / "dom-scaffold.sh"
    env = dict(**os.environ, DOM_SCAFFOLD_ALLOW_NO_SECTIONS="1")
    proc = subprocess.run(
        ["bash", str(script), str(ref)],
        capture_output=True, text=True, timeout=120, env=env,
    )

    assert proc.returncode == 0, f"escape hatch must pass:\n{proc.stdout}\n{proc.stderr}"
    doc = json.loads((ref / "dom-scaffold.json").read_text())
    assert doc["sections"] == []
