"""ui_clone.fast.qa_motion — compact motion/runtime checks for Fast QA.

Three runtime-behavior checks cover failures that the fast flow's
``ui_clone.fast.qa`` slice-compare does not reach: a
class-toggle keyframe that renders identically at rest but is wired to the
wrong ``@keyframes`` body, a scroll reveal that never fires (or a clone that
shows everything statically at load), and a CSS ``:hover``/``:focus``
transition that is declared but produces no measurable style change. Before
This module keeps their detection logic independent of the removed pipeline
plumbing (no ``transition-spec.json`` or bundle dump is required):

  keyframes-diff    (skills/visual-debug/scripts/keyframes-diff.sh)
  reveal-trigger    (skills/visual-debug/scripts/reveal-trigger-check.sh,
                     skills/visual-debug/scripts/scroll-state-machine-check.sh)
  transition-fires  (skills/visual-debug/scripts/transition-fires-check.sh)

Each check returns a row ``{"name", "pass", "detail", ...}``. All three run on
the two already-open, settled ref/impl agent-browser sessions
``run_motion_checks`` is handed — they scroll as needed and restore scroll
position to 0 before returning (mirrors ``ui_clone.fast.qa``'s per-width
convention of leaving sessions in a known state for the next phase).
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------------
# tunables — small enough to keep a "quick" QA pass bounded, large enough to
# catch the failure classes the strict scripts were built for.
# --------------------------------------------------------------------------

MAX_REVEAL_CANDIDATES = 60
MAX_SCROLL_STEPS = 12
MAX_TRANSITION_TARGETS = 15
MAX_TEXT_CANDIDATES = 800

REVEAL_SETTLE_S = 0.35
HOVER_SETTLE_S = 0.4

# Small enough to catch a real
# animation, above sub-pixel/float noise so a static element does not fire.
OPACITY_EPS = 0.02
NUMERIC_TOLERANCE = 0.08
HIDDEN_OPACITY_THRESHOLD = 0.15

IDENTITY_TRANSFORMS = {
    "",
    "none",
    "matrix(1,0,0,1,0,0)",
    "matrix(1, 0, 0, 1, 0, 0)",
    "matrix3d(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)",
}

HOVER_STYLE_FIELDS = (
    "color",
    "backgroundColor",
    "borderColor",
    "outlineColor",
    "textDecorationColor",
    "boxShadow",
    "filter",
    "opacity",
    "transform",
)


# --------------------------------------------------------------------------
# shared helpers
# --------------------------------------------------------------------------


def _normalize_transform(value: str | None) -> str:
    if value is None:
        return "none"
    stripped = re.sub(r"\s+", "", value)
    return "none" if stripped in IDENTITY_TRANSFORMS or not stripped else stripped


def _is_hidden_style(opacity: float | None, transform: str | None) -> bool:
    """Same shape reveal-trigger-check.sh probes for: opacity effectively 0,
    or a transform holding the element off its resting position."""
    if opacity is not None and opacity <= HIDDEN_OPACITY_THRESHOLD:
        return True
    return _normalize_transform(transform) != "none"


def normalize_text(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _extract_numbers(value: str) -> list[float]:
    return [float(match) for match in re.findall(r"-?\d+(?:\.\d+)?", value or "")]


def values_equivalent(ref_value: str, impl_value: str, prop: str, tol: float) -> bool:
    """Exact match for most CSS properties; numeric-tolerant for the two
    properties keyframes almost always vary continuously (transform/opacity),
    where a clone re-authoring the same easing in slightly different units
    should not read as a content diff."""
    if ref_value == impl_value:
        return True
    if prop == "stroke-dashoffset":
        # SVG user units and px serialize differently but denote the same
        # length here. Percentages, calc(), and other units need context.
        number = r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:px)?"
        ref_length = re.fullmatch(number, ref_value.strip())
        impl_length = re.fullmatch(number, impl_value.strip())
        return bool(ref_length and impl_length and float(ref_length[1]) == float(impl_length[1]))
    if prop not in ("transform", "opacity"):
        return False
    ref_nums = _extract_numbers(ref_value)
    impl_nums = _extract_numbers(impl_value)
    if not ref_nums or len(ref_nums) != len(impl_nums):
        return False
    return all(abs(r - i) <= tol for r, i in zip(ref_nums, impl_nums, strict=True))


# --------------------------------------------------------------------------
# 1. keyframes-diff — port of skills/visual-debug/scripts/keyframes-diff.sh
# --------------------------------------------------------------------------

_KEYFRAMES_EXTRACT_JS = (
    "(() => { const used = new Set(); document.querySelectorAll('*').forEach((el) => {"
    " const n = getComputedStyle(el).animationName; if (n && n !== 'none') n.split(',').forEach((x) => used.add(x.trim())); });"
    " const kf = {}; for (const sheet of document.styleSheets) { let rules; try { rules = sheet.cssRules; } catch (e) { continue; }"
    " if (!rules) continue; for (const rule of rules) { if (rule.type !== CSSRule.KEYFRAMES_RULE) continue; const steps = [];"
    " for (const kfRule of rule.cssRules) { const obj = { stop: kfRule.keyText }; const decl = kfRule.style;"
    " for (let i = 0; i < decl.length; i++) { const prop = decl[i]; obj[prop] = decl.getPropertyValue(prop).trim(); } steps.push(obj); }"
    " kf[rule.name] = steps; } } return JSON.stringify({ keyframes: kf, used: Array.from(used) }); })()"
)


def _steps_by_stop(steps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(step.get("stop")): step for step in steps if isinstance(step, dict)}


def keyframe_step_diffs(
    ref_steps: list[dict[str, Any]], impl_steps: list[dict[str, Any]], tol: float = NUMERIC_TOLERANCE
) -> list[dict[str, Any]]:
    """Property-level diffs between one shared @keyframes rule's steps."""
    ref_by_stop = _steps_by_stop(ref_steps)
    impl_by_stop = _steps_by_stop(impl_steps)
    diffs: list[dict[str, Any]] = []
    for stop in sorted(set(ref_by_stop) | set(impl_by_stop)):
        ref_step = ref_by_stop.get(stop, {})
        impl_step = impl_by_stop.get(stop, {})
        for prop in sorted((set(ref_step) | set(impl_step)) - {"stop"}):
            ref_value = str(ref_step.get(prop, ""))
            impl_value = str(impl_step.get(prop, ""))
            if not values_equivalent(ref_value, impl_value, prop, tol):
                diffs.append({"stop": stop, "prop": prop, "ref": ref_value, "impl": impl_value})
    return diffs


def keyframes_diff_result(
    ref_keyframes: dict[str, list[dict[str, Any]]],
    ref_used: set[str],
    impl_keyframes: dict[str, list[dict[str, Any]]],
    tol: float = NUMERIC_TOLERANCE,
) -> dict[str, Any]:
    """Pure decision: only keyframes actually referenced by a visible ref
    element's animation-name are checked — an unused @keyframes block (dead
    CSS, a different breakpoint, a disabled variant) is not a fidelity gap."""
    used_and_defined = sorted(name for name in ref_used if name in ref_keyframes)
    missing = [name for name in used_and_defined if name not in impl_keyframes]
    different: list[dict[str, Any]] = []
    for name in used_and_defined:
        if name in missing:
            continue
        diffs = keyframe_step_diffs(ref_keyframes[name], impl_keyframes[name], tol)
        if diffs:
            different.append({"name": name, "diffs": diffs})
    ok = not missing and not different
    if ok:
        detail = f"{len(used_and_defined)} used keyframe rule(s) match" if used_and_defined else "no keyframe rules in use on ref"
    else:
        parts = []
        if missing:
            parts.append(f"missing from impl: {', '.join(missing[:6])}")
        if different:
            parts.append(f"{len(different)} shared rule(s) differ: {', '.join(d['name'] for d in different[:6])}")
        detail = "; ".join(parts)
    return {
        "name": "keyframes-diff",
        "pass": ok,
        "detail": detail,
        "missing": missing,
        "different": different,
    }


def _run_keyframes_diff(ref_session: str, impl_session: str, qa: Any) -> dict[str, Any]:
    ref_raw = qa._unwrap_eval_json(qa._eval_text(ref_session, _KEYFRAMES_EXTRACT_JS))
    impl_raw = qa._unwrap_eval_json(qa._eval_text(impl_session, _KEYFRAMES_EXTRACT_JS))
    if not isinstance(ref_raw, dict) or not isinstance(impl_raw, dict):
        return {"name": "keyframes-diff", "pass": False, "detail": "keyframes extraction failed on one or both sides"}
    ref_keyframes_raw = ref_raw.get("keyframes")
    impl_keyframes_raw = impl_raw.get("keyframes")
    ref_keyframes: dict[str, list[dict[str, Any]]] = ref_keyframes_raw if isinstance(ref_keyframes_raw, dict) else {}
    impl_keyframes: dict[str, list[dict[str, Any]]] = (
        impl_keyframes_raw if isinstance(impl_keyframes_raw, dict) else {}
    )
    ref_used = set(ref_raw.get("used") or [])
    return keyframes_diff_result(ref_keyframes, ref_used, impl_keyframes)


# --------------------------------------------------------------------------
# 2. reveal-trigger — port of reveal-trigger-check.sh + scroll-state-machine-
# check.sh's "hidden becomes visible on scroll" shape.
# --------------------------------------------------------------------------


def scroll_offsets(doc_height: float, viewport_height: int, max_steps: int = MAX_SCROLL_STEPS) -> list[int]:
    """Evenly spaced scroll offsets covering the document, capped to
    ``max_steps`` so a very tall page does not blow the QA time budget."""
    total = max(int(doc_height), 0)
    if total <= viewport_height:
        return [0]
    step = max(viewport_height, -(-total // max_steps))  # ceil division
    offsets = list(range(0, total, step))
    if offsets[-1] != total:
        offsets.append(total)
    return offsets[:max_steps]


def _candidate_size(candidate: dict[str, Any]) -> tuple[float, float]:
    try:
        return float(candidate.get("w") or 0.0), float(candidate.get("h") or 0.0)
    except (TypeError, ValueError):
        return 0.0, 0.0


def _size_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return float(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5)


def _candidate_identity(candidate: dict[str, Any], candidates: list[dict[str, Any]]) -> str:
    """Return a reload-stable identity for one reveal candidate.

    Browser probes provide a DOM path when possible. Older/synthetic payloads
    fall back to the occurrence of the normalized text plus document geometry,
    which still keeps same-text wrapper/child candidates distinct.
    """
    text = normalize_text(candidate.get("text"))
    signature = candidate.get("signature") or candidate.get("path")
    if isinstance(signature, str) and signature:
        return f"text={text}|path={signature}"

    occurrence = candidate.get("textOccurrence")
    if not isinstance(occurrence, int):
        ordered = sorted(candidates, key=lambda item: int(item.get("idx", 0)))
        occurrence = next(
            (
                position
                for position, item in enumerate(
                    item for item in ordered if normalize_text(item.get("text")) == text
                )
                if int(item.get("idx", -1)) == int(candidate.get("idx", -1))
            ),
            -1,
        )
    geometry = ",".join(
        str(candidate.get(field, "")) for field in ("x", "y", "w", "h")
    )
    return f"text={text}|occurrence={occurrence}|geometry={geometry}"


def _reveal_failure_category(reason: str) -> str:
    if "statically at load" in reason:
        return "static-at-load"
    if "never reveals" in reason:
        return "never-reveals"
    return "reveal-parity"


def match_reveal_by_text(
    ref_candidates: list[dict[str, Any]], impl_candidates: list[dict[str, Any]]
) -> dict[int, int]:
    """Join exact text within semantic sections, refusing ambiguous pairs.

    Section identity takes precedence over geometry. Size and reveal state
    disambiguate wrapper/child duplicates only inside compatible sections.
    DOM order is not evidence that repeated labels denote the same content.
    """

    def compatible(ref: dict[str, Any], impl: dict[str, Any]) -> bool:
        for field in ("sectionKey", "sectionHeading"):
            left, right = normalize_text(ref.get(field)), normalize_text(impl.get(field))
            if left and right:
                return left == right
        return not any(ref.get(field) or impl.get(field) for field in ("sectionKey", "sectionHeading"))

    def score(ref: dict[str, Any], impl: dict[str, Any]) -> tuple[float, int, int]:
        hidden = _is_hidden_style(impl.get("opacity"), impl.get("transform"))
        return (
            _size_distance(_candidate_size(ref), _candidate_size(impl)),
            0 if hidden or impl.get("opacity") is None else 1,
            int(ref.get("ariaHidden") != impl.get("ariaHidden")),
        )

    choices: dict[int, tuple[int, tuple[float, int, int]]] = {}
    for ref in ref_candidates:
        text = normalize_text(ref.get("text"))
        pool = [
            impl
            for impl in impl_candidates
            if text and normalize_text(impl.get("text")) == text and compatible(ref, impl)
        ]
        if not pool:
            continue
        best_score = min(score(ref, impl) for impl in pool)
        best = [impl for impl in pool if score(ref, impl) == best_score]
        if len(best) == 1:
            choices[int(ref["idx"])] = (int(best[0]["idx"]), best_score)

    matches: dict[int, int] = {}
    for ref_idx, (impl_idx, best_score) in choices.items():
        competitors = [(idx, value[1]) for idx, value in choices.items() if value[0] == impl_idx]
        winners = [
            idx for idx, value in competitors if value == min(value for _, value in competitors)
        ]
        if winners == [ref_idx]:
            matches[ref_idx] = impl_idx
    return matches


_SPAN_SEGMENT_RE = re.compile(r"^span:nth-of-type\(\d+\)$")
_NO_COUNTERPART = "no unambiguous semantic/text counterpart"


def split_text_parent(candidate: dict[str, Any]) -> str | None:
    """Signature of the text-bearing parent a split-text fragment sits under; None for any other candidate.

    The probe reports ``parentSignature`` for a leaf span holding one word or character. A saved
    candidate without it is a fragment only when it is a whitespace-free ``span`` child of its path.
    """
    parent = candidate.get("parentSignature")
    if isinstance(parent, str) and parent:
        return parent
    signature, text = candidate.get("signature"), normalize_text(candidate.get("text"))
    if isinstance(signature, str) and ">" in signature and text and " " not in text:
        head, tail = signature.rsplit(">", 1)
        if _SPAN_SEGMENT_RE.match(tail):
            return head
    return None


def group_split_fragments(
    candidates: list[dict[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Split ``candidates`` into groups of fragments that share a parent (two or more) and everything else.

    A lone fragment is not a split-text group, so it stays an ordinary candidate.
    """
    by_parent: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        parent = split_text_parent(candidate)
        if parent:
            by_parent.setdefault(parent, []).append(candidate)
    groups = {parent: members for parent, members in by_parent.items() if len(members) >= 2}
    grouped = {id(member) for members in groups.values() for member in members}
    return groups, [c for c in candidates if id(c) not in grouped]


def _group_unresolved(parent: str, members: list[dict[str, Any]], reason: str = _NO_COUNTERPART) -> dict[str, Any]:
    text = next((m["parentText"] for m in members if m.get("parentText")), "")
    entry: dict[str, Any] = {"text": text, "signature": parent, "reason": reason, "fragments": len(members)}
    if not text:
        entry["fragmentText"] = "".join(str(m.get("text") or "") for m in members)[:80]
    return entry


def match_split_text_groups(
    groups: dict[str, list[dict[str, Any]]], impl_candidates: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Pair each split-text group with the clone paragraph whose text is identical, refusing ambiguous pairs.

    Returns ``(resolved, unresolved)``. A resolved group carries its reference fragments and the clone
    elements to sample: the matched paragraph's own fragments, else the paragraph itself. A group stays
    unresolved, as one entry naming its fragment count, when the parent text is unknown, no clone paragraph
    matches unambiguously, or the clone candidate list was cut off before any of its fragments.
    """
    resolved: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    for parent, members in groups.items():
        first = members[0]
        if not first.get("parentText"):
            unresolved.append(_group_unresolved(parent, members))
            continue
        paragraph = {"idx": -1, "text": first["parentText"], "sectionKey": first.get("sectionKey"),
                     "sectionHeading": first.get("sectionHeading"), "w": first.get("parentW"), "h": first.get("parentH")}
        match = match_reveal_by_text([paragraph], impl_candidates).get(-1)
        impl_parent = next((c for c in impl_candidates if int(c.get("idx", -1)) == match), None) if match is not None else None
        if impl_parent is None:
            unresolved.append(_group_unresolved(parent, members))
            continue
        prefix = f"{impl_parent.get('signature')}>"
        fragments = [c for c in impl_candidates if str(c.get("signature") or "").startswith(prefix)]
        if not fragments and len(impl_candidates) >= MAX_TEXT_CANDIDATES:
            unresolved.append(_group_unresolved(parent, members, "clone candidate list was cut off before the matched paragraph's fragments"))
            continue
        resolved.append({"parent": parent, "ref": members, "impl_parent": impl_parent, "impl": fragments or [impl_parent]})
    return resolved, unresolved


def aggregate_group_samples(sequences: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One sample sequence for a group: visible at an offset when any member is visible there.

    A group is hidden at load only while every member is, and has revealed once any member has.
    """
    length = max((len(seq) for seq in sequences), default=0)
    merged: list[dict[str, Any]] = []
    for position in range(length):
        states = [seq[position] for seq in sequences if position < len(seq) and seq[position].get("opacity") is not None]
        if not states:
            merged.append({"opacity": None, "transform": None})
            continue
        visible = any(not _is_hidden_style(s.get("opacity"), s.get("transform")) for s in states)
        merged.append({"opacity": 1.0 if visible else 0.0, "transform": "none"})
    return merged


def reveal_verdict(
    ref_samples: list[dict[str, Any]], impl_samples: list[dict[str, Any]]
) -> tuple[str, str]:
    """Decide one matched element pair's reveal parity from a sequence of
    {"opacity","transform"} samples taken at increasing scroll offsets
    (index 0 = at-load state).

    Returns ("pass"|"fail"|"skip", reason). "skip" means the ref sample
    itself never showed a hidden->visible transition inside our sampling
    budget — not a provable reveal pattern either way, so it is not counted
    against the clone (mirrors reveal-trigger-check.sh only judging
    candidates it can prove initiate hidden).
    """
    if not ref_samples or not impl_samples:
        return "skip", "insufficient samples"
    ref_hidden_at_load = _is_hidden_style(ref_samples[0].get("opacity"), ref_samples[0].get("transform"))
    ref_becomes_visible = any(
        not _is_hidden_style(sample.get("opacity"), sample.get("transform")) for sample in ref_samples[1:]
    )
    if not (ref_hidden_at_load and ref_becomes_visible):
        return "skip", "reference did not show a hidden-at-load -> revealed-on-scroll transition in this sample"

    impl_hidden_at_load = _is_hidden_style(impl_samples[0].get("opacity"), impl_samples[0].get("transform"))
    if not impl_hidden_at_load:
        return "fail", "impl shows the element statically at load; ref starts hidden and reveals on scroll"

    impl_becomes_visible = any(
        not _is_hidden_style(sample.get("opacity"), sample.get("transform")) for sample in impl_samples[1:]
    )
    if not impl_becomes_visible:
        return "fail", "impl never reveals the element after scrolling it into view"
    return "pass", "reveal parity observed"


_REVEAL_CANDIDATE_SKIP_TAGS = "'SCRIPT','STYLE','META','LINK','HEAD','TITLE','NOSCRIPT','HTML','BODY'"


_SECTION_IDENTITY_JS = (
    " const sectionOf = (el) => { let section = el.closest('section,[role=region]');"
    "  if (!section) { let node = el; while (node && node.parentElement) {"
    "   if (node.parentElement.matches('main,[role=main]')) { section = node; break; }"
    "   node = node.parentElement; } }"
    "  if (!section) return {sectionKey: '', sectionHeading: ''};"
    "  const classes = Array.from(section.classList).filter(c => /^section[_-]/.test(c)).sort();"
    "  const heading = section.matches('h1,h2,h3') ? section : section.querySelector('h1,h2,h3');"
    "  return {sectionKey: section.id || classes.join(' '),"
    "   sectionHeading: heading ? (heading.textContent || '').trim().slice(0,160).toLowerCase() : ''}; };"
)


# A leaf <span> holding one word or character (split-text animation) names the nearest text-bearing
# ancestor, skipping word-wrapper spans, so its siblings can be compared as one paragraph.
_SPLIT_PARENT_JS = (
    " const splitParentOf = (el, text) => { if (el.tagName !== 'SPAN' || el.children.length || /\\s/.test(text)) return {};"
    "  let p = el.parentElement;"
    "  while (p && p.tagName === 'SPAN' && !/\\s/.test((p.innerText || '').trim())) p = p.parentElement;"
    "  if (!p || SKIP.has(p.tagName)) return {};"
    "  const parentText = (p.innerText || '').trim().slice(0, 80).toLowerCase();"
    "  if (!parentText || parentText === text) return {};"
    "  const pr = p.getBoundingClientRect();"
    "  return {parentSignature: pathOf(p), parentText, parentW: Math.round(pr.width), parentH: Math.round(pr.height)}; };"
)


def _reveal_candidates_js(io_selectors: list[str], max_n: int = MAX_REVEAL_CANDIDATES) -> str:
    io_json = json.dumps(io_selectors[:40])
    return (
        "(() => { const MAX = "
        + str(max_n)
        + "; const SKIP = new Set(["
        + _REVEAL_CANDIDATE_SKIP_TAGS
        + "]);"
        " const out = []; const seen = new Set(); const textCounts = new Map(); let n = 0;"
        " const pathOf = (el) => { const parts = []; let node = el;"
        "  while (node && node.nodeType === 1) { let nth = 1;"
        "   for (let sib = node.previousElementSibling; sib; sib = sib.previousElementSibling)"
        "    if (sib.tagName === node.tagName) nth++;"
        "   parts.push(node.tagName.toLowerCase() + ':nth-of-type(' + nth + ')'); node = node.parentElement; }"
        "  return parts.reverse().join('>'); };"
        + _SECTION_IDENTITY_JS
        + _SPLIT_PARENT_JS
        + " const consider = (el) => { if (n >= MAX || seen.has(el)) return; seen.add(el);"
        "  if (SKIP.has(el.tagName)) return; const cs = getComputedStyle(el);"
        "  if (cs.display === 'none' || cs.visibility === 'hidden') return;"
        "  const r = el.getBoundingClientRect(); if (r.width < 4 || r.height < 4) return;"
        "  const opacity = parseFloat(cs.opacity); const transform = cs.transform;"
        "  const plugins = (el.getAttribute('data-plugin') || '').split(/\\s+/);"
        "  const parallaxOnly = plugins.includes('parallax') && !plugins.includes('reveal')"
        "   && !plugins.includes('appear') && !el.hasAttribute('data-reveal');"
        "  const identity = !transform || transform === 'none' || transform === 'matrix(1, 0, 0, 1, 0, 0)';"
        "  const hidden = opacity <= "
        + str(HIDDEN_OPACITY_THRESHOLD)
        + " || !identity; if (!hidden) return;"
        "  const text = (el.innerText || '').trim().slice(0, 80).toLowerCase(); if (!text) return;"
        "  const textOccurrence = textCounts.get(text) || 0; textCounts.set(text, textOccurrence + 1);"
        "  el.setAttribute('data-ui-clone-reveal-probe', String(n));"
        "  out.push({ idx: n, text, textOccurrence, parallaxOnly, ...sectionOf(el), ...splitParentOf(el, text), signature: pathOf(el),"
        "    ariaHidden: el.getAttribute('aria-hidden'),"
        "    x: Math.round(r.left + scrollX), y: Math.round(r.top + scrollY),"
        "    opacity, transform, w: Math.round(r.width), h: Math.round(r.height) }); n++; };"
        " const ioSelectors = " + io_json + ";"
        " for (const sel of ioSelectors) { try { document.querySelectorAll(sel).forEach(consider); } catch (_) {} }"
        " document.querySelectorAll('*').forEach(consider);"
        " return JSON.stringify(out); })()"
    )


_REVEAL_SAMPLE_JS = (
    "(() => { const out = {}; document.querySelectorAll('[data-ui-clone-reveal-probe]').forEach((el) => {"
    " const idx = el.getAttribute('data-ui-clone-reveal-probe'); const cs = getComputedStyle(el);"
    " out[idx] = { opacity: parseFloat(cs.opacity), transform: cs.transform }; });"
    " return JSON.stringify(out); })()"
)

_REVEAL_CLEANUP_JS = (
    "(() => { document.querySelectorAll('[data-ui-clone-reveal-probe]').forEach((el) =>"
    " el.removeAttribute('data-ui-clone-reveal-probe')); return true; })()"
)

_TEXT_CANDIDATES_JS = (
    "(() => { const MAX = "
    + str(MAX_TEXT_CANDIDATES)
    + "; const out = []; const textCounts = new Map(); let n = 0;"
    " const pathOf = (el) => { const parts = []; let node = el;"
    "  while (node && node.nodeType === 1) { let nth = 1;"
    "   for (let sib = node.previousElementSibling; sib; sib = sib.previousElementSibling)"
    "    if (sib.tagName === node.tagName) nth++;"
    "   parts.push(node.tagName.toLowerCase() + ':nth-of-type(' + nth + ')'); node = node.parentElement; }"
    "  return parts.reverse().join('>'); };"
    + _SECTION_IDENTITY_JS
    + " for (const el of document.querySelectorAll('a,button,h1,h2,h3,h4,p,li,span,div,img')) {"
    "  if (n >= MAX) break;"
    "  const cs = getComputedStyle(el);"
    "  if (cs.display === 'none' || cs.visibility === 'hidden') continue;"
    "  const r = el.getBoundingClientRect(); if (r.width < 4 || r.height < 4) continue;"
    "  const text = (el.innerText || '').trim().slice(0, 80).toLowerCase(); if (!text) continue;"
    "  const textOccurrence = textCounts.get(text) || 0; textCounts.set(text, textOccurrence + 1);"
    "  el.setAttribute('data-ui-clone-reveal-impl', String(n));"
    "  out.push({ idx: n, text, textOccurrence, ...sectionOf(el), signature: pathOf(el), ariaHidden: el.getAttribute('aria-hidden'),"
    "    x: Math.round(r.left + scrollX), y: Math.round(r.top + scrollY),"
    "    w: Math.round(r.width), h: Math.round(r.height),"
    "    opacity: parseFloat(cs.opacity), transform: cs.transform }); n++; }"
    " return JSON.stringify(out); })()"
)

_TEXT_CLEANUP_JS = (
    "(() => { document.querySelectorAll('[data-ui-clone-reveal-impl]').forEach((el) =>"
    " el.removeAttribute('data-ui-clone-reveal-impl')); return true; })()"
)


def _io_selectors_from_motion(motion: dict[str, Any] | None) -> list[str]:
    if not motion:
        return []
    observers = motion.get("intersectionObservers")
    if not isinstance(observers, list):
        return []
    selectors: list[str] = []
    for observer in observers:
        if not isinstance(observer, dict):
            continue
        for target in observer.get("targets") or []:
            if isinstance(target, str) and target.strip():
                selectors.append(target.strip())
    return selectors


def _accumulate_sample(
    samples: dict[str, list[dict[str, Any]]], data: dict[str, Any]
) -> None:
    for idx in set(samples) | set(data):
        samples.setdefault(idx, []).append(data.get(idx, {"opacity": None, "transform": None}))


def _sample_reveal_states_pair(
    ref_session: str,
    impl_session: str,
    offsets: list[int],
    ref_js: str,
    impl_js: str,
    qa: Any,
) -> tuple[dict[str, list[dict[str, Any]]] | None, dict[str, list[dict[str, Any]]]]:
    """Scroll ref and impl to each offset TOGETHER (interleaved: scroll both,
    wait once, sample both), rather than fully sweeping one side through
    every offset before starting the other.

    Root-cause fix for reveal-trigger failing even on a same-site self-compare
    (ref vs. ref): sweeping ref through all offsets first before touching impl
    means, by the time impl's own "offset 0" is sampled, far more wall-clock
    time has elapsed since IMPL's page load than since ref's — enough for a
    reveal driven by a load-relative timer, a stagger delay, or a generous
    IntersectionObserver rootMargin (not a strict "must be scrolled into the
    viewport" trigger) to already have completed on impl while ref, sampled
    first and thus sooner after its own load, is still caught mid-transition
    or pre-trigger. That is a deterministic ordering bias — it reproduced on
    every retry, including the post-reload confirm pass — not a random race,
    so only equalizing elapsed time between the two sides (not more retries)
    fixes it.
    """
    ref_samples: dict[str, list[dict[str, Any]]] = {}
    impl_samples: dict[str, list[dict[str, Any]]] = {}
    ref_sample_failed = False
    for offset in offsets:
        qa._scroll_to(ref_session, offset)
        qa._scroll_to(impl_session, offset)
        time.sleep(REVEAL_SETTLE_S)
        ref_data = qa._unwrap_eval_json(qa._eval_text(ref_session, ref_js))
        impl_data = qa._unwrap_eval_json(qa._eval_text(impl_session, impl_js))
        ref_sample_failed |= not isinstance(ref_data, dict)
        _accumulate_sample(ref_samples, ref_data if isinstance(ref_data, dict) else {})
        _accumulate_sample(impl_samples, impl_data if isinstance(impl_data, dict) else {})
    return (None if ref_sample_failed else ref_samples), impl_samples


CONFIRM_SETTLE_S = 5.0


def _reveal_trigger_pass(
    ref_session: str, impl_session: str, motion: dict[str, Any] | None, qa: Any
) -> dict[str, Any]:
    """One full collect -> match -> scroll-sweep -> verdict pass. Returns
    ``{"checked", "matched", "failures", "outcomes", "note"}``; outcomes
    retain every matched pair, including skipped or missing samples. ``note`` is set only for
    an early exit (no candidates / no matches) where there was nothing to
    verify. Kept separate from ``_run_reveal_trigger`` so a second,
    post-reload pass can be run to confirm a failure before it is reported
    (see that function's docstring)."""
    io_selectors = _io_selectors_from_motion(motion)
    qa._scroll_to(ref_session, 0)
    ref_candidates = qa._unwrap_eval_json(
        qa._eval_text(ref_session, _reveal_candidates_js(io_selectors))
    )
    if not isinstance(ref_candidates, list):
        qa._eval_text(ref_session, _REVEAL_CLEANUP_JS)
        return {
            "checked": 0, "matched": 0, "failures": [], "outcomes": [],
            "note": None, "error": "reveal candidate extraction failed on ref",
        }
    if not ref_candidates:
        qa._eval_text(ref_session, _REVEAL_CLEANUP_JS)
        return {
            "checked": 0,
            "matched": 0,
            "failures": [],
            "outcomes": [],
            "note": "no hidden-at-load candidates found on ref",
        }

    qa._scroll_to(impl_session, 0)
    impl_candidates = qa._unwrap_eval_json(qa._eval_text(impl_session, _TEXT_CANDIDATES_JS))
    if not isinstance(impl_candidates, list):
        impl_candidates = []
    matches = match_reveal_by_text(ref_candidates, impl_candidates)
    # Split-text fragments (one span per character or word) never match one by one: the same letter repeats
    # across the paragraph. Compare each paragraph's text and reveal timing instead.
    groups, loose = group_split_fragments([c for c in ref_candidates if int(c["idx"]) not in matches])
    resolved_groups, group_unresolved = match_split_text_groups(groups, impl_candidates)
    unresolved = [
        {
            "text": candidate.get("text", ""),
            "signature": candidate.get("signature"),
            "reason": _NO_COUNTERPART,
        }
        for candidate in loose
    ] + group_unresolved
    if not matches and not resolved_groups:
        qa._eval_text(ref_session, _REVEAL_CLEANUP_JS)
        qa._eval_text(impl_session, _TEXT_CLEANUP_JS)
        return {
            "checked": 0,
            "matched": 0,
            "failures": [],
            "outcomes": [],
            "note": f"{len(ref_candidates)} ref reveal candidate(s) found, none matched unambiguously",
            "unresolved": unresolved,
        }

    ref_h = qa._doc_height(ref_session)
    impl_h = qa._doc_height(impl_session)
    offsets = scroll_offsets(max(ref_h, impl_h), qa.DEFAULT_VIEWPORT_HEIGHT)

    impl_sample_js = (
        "(() => { const out = {}; document.querySelectorAll('[data-ui-clone-reveal-impl]').forEach((el) => {"
        " const idx = el.getAttribute('data-ui-clone-reveal-impl'); const cs = getComputedStyle(el);"
        " out[idx] = { opacity: parseFloat(cs.opacity), transform: cs.transform }; });"
        " return JSON.stringify(out); })()"
    )
    ref_samples, impl_samples = _sample_reveal_states_pair(
        ref_session, impl_session, offsets, _REVEAL_SAMPLE_JS, impl_sample_js, qa
    )

    qa._eval_text(ref_session, _REVEAL_CLEANUP_JS)
    qa._eval_text(impl_session, _TEXT_CLEANUP_JS)
    qa._scroll_to(ref_session, 0)
    qa._scroll_to(impl_session, 0)
    if ref_samples is None:
        return {
            "checked": 0, "matched": 0, "failures": [], "outcomes": [],
            "note": None, "error": "reveal state sample extraction failed on ref",
        }

    checked = 0
    failures: list[dict[str, Any]] = []
    outcomes: list[dict[str, Any]] = []
    for ref_idx, impl_idx in matches.items():
        ref_candidate: dict[str, Any] = next(
            (c for c in ref_candidates if int(c.get("idx", -1)) == ref_idx), {}
        )
        impl_candidate: dict[str, Any] = next(
            (c for c in impl_candidates if int(c.get("idx", -1)) == impl_idx), {}
        )
        identity = (
            f"ref:{_candidate_identity(ref_candidate, ref_candidates)}"
            f"|impl:{_candidate_identity(impl_candidate, impl_candidates)}"
        )
        ref_seq = ref_samples.get(str(ref_idx))
        impl_seq = impl_samples.get(str(impl_idx))
        if ref_candidate.get("parallaxOnly"):
            status, reason = "routed", "parallax-only motion requires scroll-motion comparison"
        elif not ref_seq or not impl_seq:
            status, reason = "missing", "missing reveal state samples"
        else:
            status, reason = reveal_verdict(ref_seq, impl_seq)
        outcome = {
            "text": ref_candidate.get("text", ""),
            "reason": reason,
            "candidateId": identity,
            "status": status,
        }
        outcomes.append(outcome)
        if status in ("missing", "routed"):
            unresolved.append(dict(outcome))
            continue
        if status == "skip":
            continue
        checked += 1
        if status == "fail":
            outcome["category"] = _reveal_failure_category(reason)
            failures.append({key: value for key, value in outcome.items() if key != "status"})

    for group in resolved_groups:
        ref_ids, impl_ids = [str(m["idx"]) for m in group["ref"]], [str(m["idx"]) for m in group["impl"]]
        identity = (
            f"ref:text-group={normalize_text(group['ref'][0].get('parentText'))}|path={group['parent']}"
            f"|impl:text-group={normalize_text(group['impl_parent'].get('text'))}|path={group['impl_parent'].get('signature')}"
        )
        if all(m.get("parallaxOnly") for m in group["ref"]):
            status, reason = "routed", "parallax-only motion requires scroll-motion comparison"
        else:
            ref_seq = aggregate_group_samples([ref_samples[i] for i in ref_ids if ref_samples.get(i)])
            impl_seq = aggregate_group_samples([impl_samples[i] for i in impl_ids if impl_samples.get(i)])
            status, reason = ("missing", "missing reveal state samples") if not ref_seq or not impl_seq \
                else reveal_verdict(ref_seq, impl_seq)
        outcome = {
            "text": group["ref"][0].get("parentText", ""),
            "reason": reason,
            "candidateId": identity,
            "status": status,
            "fragments": len(group["ref"]),
        }
        outcomes.append(outcome)
        if status in ("missing", "routed"):
            unresolved.append(dict(outcome))
            continue
        if status == "skip":
            continue
        checked += 1
        if status == "fail":
            outcome["category"] = _reveal_failure_category(reason)
            failures.append({key: value for key, value in outcome.items() if key != "status"})

    return {
        "checked": checked,
        "matched": len(matches) + len(resolved_groups),
        "failures": failures,
        "outcomes": outcomes,
        "note": None,
        "unresolved": unresolved,
    }


def unresolved_summary(unresolved: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-reason counts of unresolved reveal candidates, plus how many are single-character texts.

    Diagnosis only: it does not turn an unresolved reason into a checker limit.
    """
    counts: dict[str, int] = {}
    for entry in unresolved:
        reason = str(entry.get("reason") or "unspecified")
        counts[reason] = counts.get(reason, 0) + 1
    return {
        "reasonCounts": dict(sorted(counts.items(), key=lambda item: (-item[1], item[0]))),
        "singleCharacterTexts": sum(1 for e in unresolved if len(normalize_text(e.get("text")) or "") == 1),
    }


def _annotate_reveal_text_variance(
    unresolved: list[dict[str, Any]], ref_session: str, qa: Any
) -> list[dict[str, Any]]:
    """Label changed text only when the same reference node changes on reload.

    A missing implementation counterpart alone cannot distinguish rotating copy
    from a clone omission. This diagnostic preserves the unresolved verdict.
    """
    if not any(entry.get("signature") for entry in unresolved):
        return unresolved
    try:
        qa._reload(ref_session)
        time.sleep(CONFIRM_SETTLE_S)
        candidates = qa._unwrap_eval_json(qa._eval_text(ref_session, _TEXT_CANDIDATES_JS))
        qa._eval_text(ref_session, _TEXT_CLEANUP_JS)
    except Exception:
        return unresolved
    if not isinstance(candidates, list):
        return unresolved
    by_path = {
        candidate["signature"]: candidate
        for candidate in candidates
        if isinstance(candidate, dict) and candidate.get("signature")
    }
    annotated = []
    for entry in unresolved:
        current = by_path.get(entry.get("signature"))
        if (current and normalize_text(current.get("text")) and
                normalize_text(current.get("text")) != normalize_text(entry.get("text"))):
            entry = {
                **entry,
                "reason": "text-differs-per-load",
                "comparisonReason": entry["reason"],
                "referenceReloadText": current["text"],
            }
        annotated.append(entry)
    return annotated


def _run_reveal_trigger(
    ref_session: str, impl_session: str, motion: dict[str, Any] | None, out_dir: Path, qa: Any
) -> dict[str, Any]:
    """Run ``_reveal_trigger_pass`` once; if it reports any failures, reload
    both sessions, let them resettle (~5s), and run a second, independent
    pass. A pair is only reported as a real failure when the same stable
    ref/impl candidate identity fails in the same category on BOTH passes.
    Dismissing an initial failure requires an explicit pass for that same pair;
    absent, skipped, or differently failing confirmation evidence is unresolved.

    This exists because the check is sampled against wall-clock timing: an
    element that is in the initial viewport and reveals shortly after load
    (a "splash" reveal, not a scroll-triggered one) can race with our sample
    timing — ref and impl are measured sequentially, so whichever side we
    happen to sample a beat later than its own page-load event can already
    read "revealed" while the other still reads "hidden", even against the
    exact same site (ref-vs-ref). That race is not reproducible on a second,
    freshly reloaded pass, while a genuine clone defect (an element that
    NEVER reveals, or is shown statically regardless of timing) reproduces
    on every pass. Requiring two independent failures keeps the check
    reliable without giving up on catching a real static-at-load regression.
    """
    first = _reveal_trigger_pass(ref_session, impl_session, motion, qa)
    if first.get("error"):
        return {"name": "reveal-trigger", "pass": False, "status": "unmeasurable", "detail": first["error"]}
    if first.get("unresolved") and not first["failures"]:
        first["unresolved"] = _annotate_reveal_text_variance(first["unresolved"], ref_session, qa)
        return {
            "name": "reveal-trigger",
            "pass": False,
            "status": "unmeasurable",
            "detail": f"{len(first['unresolved'])} reveal candidate(s) lack unambiguous comparison evidence",
            "checked": first["checked"],
            "failures": [],
            "unresolved": first["unresolved"],
            **unresolved_summary(first["unresolved"]),
        }
    if first["note"] is not None:
        return {"name": "reveal-trigger", "pass": True, "detail": first["note"]}
    if not first["failures"]:
        return {
            "name": "reveal-trigger",
            "pass": True,
            "detail": f"{first['checked']} matched reveal(s) parity-checked, all pass",
            "checked": first["checked"],
            "failures": [],
        }

    qa._reload(ref_session)
    qa._reload(impl_session)
    time.sleep(CONFIRM_SETTLE_S)
    second = _reveal_trigger_pass(ref_session, impl_session, motion, qa)
    if second.get("error"):
        return {"name": "reveal-trigger", "pass": False, "status": "unmeasurable", "detail": second["error"]}

    second_failure_keys = (
        {(f["candidateId"], f["category"]) for f in second["failures"]}
        if second["note"] is None
        else set()
    )
    confirmed = [
        failure
        for failure in first["failures"]
        if (failure["candidateId"], failure["category"]) in second_failure_keys
    ]

    checked = first["checked"]
    unresolved = list(first.get("unresolved", []))
    for entry in second.get("unresolved", []):
        if entry not in unresolved:
            unresolved.append(entry)
    second_outcomes = {
        outcome["candidateId"]: outcome for outcome in second.get("outcomes", [])
    }
    for failure in first["failures"]:
        if (failure["candidateId"], failure["category"]) in second_failure_keys:
            continue
        outcome = second_outcomes.get(failure["candidateId"])
        if second["note"] is None and outcome and outcome["status"] == "pass":
            continue
        if outcome and outcome["status"] == "fail":
            reason = "confirmation pair failed in a different category without explicit recovery"
        elif outcome:
            reason = f"confirmation pair lacks comparable samples ({outcome['status']})"
        else:
            reason = "first failing pair absent from confirmation outcomes"
        entry = {
            "text": failure.get("text", ""),
            "candidateId": failure["candidateId"],
            "reason": reason,
        }
        if not any(item.get("candidateId") == failure["candidateId"] for item in unresolved):
            unresolved.append(entry)
    if unresolved:
        return {
            "name": "reveal-trigger",
            "pass": False,
            "status": "unmeasurable",
            "detail": (
                f"{len(confirmed)}/{checked} matched reveal(s) failed on two independent passes; "
                f"{len(unresolved)} reveal comparison(s) unresolved"
            ),
            "checked": checked,
            "failures": confirmed,
            "observedFailures": first["failures"],
            "unresolved": unresolved,
            **unresolved_summary(unresolved),
        }
    ok = not confirmed
    if ok:
        flaky = len(first["failures"])
        detail = (
            f"{checked} matched reveal(s) parity-checked, all pass "
            f"({flaky} failure(s) on first pass did not reproduce after reload — treated as timing noise)"
        )
    else:
        examples = "; ".join(f"{f['text']!r}: {f['reason']}" for f in confirmed[:5])
        detail = f"{len(confirmed)}/{checked} matched reveal(s) failed on two independent passes: {examples}"
    return {
        "name": "reveal-trigger",
        "pass": ok,
        "detail": detail,
        "checked": checked,
        "failures": confirmed,
    }


# --------------------------------------------------------------------------
# 3. transition-fires — port of transition-fires-check.sh's core "measured
# runtime delta" decision, driven from motion.json's `transitions` list
# instead of transition-spec.json (fast flow has no spec).
# --------------------------------------------------------------------------


def hover_style_changed(
    before: dict[str, Any], after: dict[str, Any], fields: tuple[str, ...] = HOVER_STYLE_FIELDS
) -> bool:
    for field in fields:
        b, a = before.get(field), after.get(field)
        if b is None or a is None:
            continue
        if field == "opacity":
            try:
                if abs(float(b) - float(a)) > OPACITY_EPS:
                    return True
            except (TypeError, ValueError):
                continue
        elif field == "transform":
            if _normalize_transform(str(b)) != _normalize_transform(str(a)):
                return True
        elif str(b) != str(a):
            return True
    return False


def select_transition_targets(
    transitions: list[dict[str, Any]], max_targets: int = MAX_TRANSITION_TARGETS
) -> list[dict[str, Any]]:
    """motion.json's `transitions` list is already sorted by element count
    descending; take the top N with a usable selector, deduped."""
    seen: set[str] = set()
    targets: list[dict[str, Any]] = []
    for entry in transitions:
        if not isinstance(entry, dict):
            continue
        selector = entry.get("example")
        if not isinstance(selector, str) or not selector.strip() or selector in seen:
            continue
        seen.add(selector)
        targets.append(entry)
        if len(targets) >= max_targets:
            break
    return targets


def transition_fires_result(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-entry outcomes into the check row. An entry is one of:
    "unmatched" (selector not found on ref — nothing to check), "skip" (ref
    itself showed no measurable delta), "pass"/"fail" (ref fired; impl
    matched and did/did not, including a missing impl selector)."""
    checked = [e for e in entries if e.get("outcome") in ("pass", "fail")]
    failed = [e for e in checked if e.get("outcome") == "fail"]
    ok = not failed
    if not checked:
        detail = f"{len(entries)} candidate transition(s), none had a measurable ref-side hover delta to verify"
    elif ok:
        detail = f"{len(checked)} hover transition(s) fire on impl, matching ref"
    else:
        examples = "; ".join(f"{e.get('selector')!r}" for e in failed[:5])
        detail = f"{len(failed)}/{len(checked)} hover transition(s) declared on ref do not fire on impl: {examples}"
    return {"name": "transition-fires", "pass": ok, "detail": detail, "entries": entries}


def _hover_style_js(selector: str) -> str:
    sel = json.dumps(selector)
    fields = ", ".join(f"{f}: cs.{f}" for f in HOVER_STYLE_FIELDS)
    return (
        f"(() => {{ const el = document.querySelector({sel}); if (!el) return null;"
        " const cs = getComputedStyle(el);"
        f" return JSON.stringify({{ {fields} }}); }})()"
    )


def _measure_hover_delta(session: str, selector: str, qa: Any) -> tuple[bool, dict[str, Any], dict[str, Any]] | None:
    """Unhover, snapshot, hover, wait, snapshot. Returns (fired, before, after)
    or None if the selector does not resolve on this session."""
    qa._run_agent_browser(["agent-browser", "--session", session, "mouse", "move", "-100", "-100"])
    before = qa._unwrap_eval_json(qa._eval_text(session, _hover_style_js(selector)))
    if not isinstance(before, dict):
        return None
    qa._run_agent_browser(["agent-browser", "--session", session, "scrollintoview", selector])
    qa._run_agent_browser(["agent-browser", "--session", session, "hover", selector])
    time.sleep(HOVER_SETTLE_S)
    after = qa._unwrap_eval_json(qa._eval_text(session, _hover_style_js(selector)))
    qa._run_agent_browser(["agent-browser", "--session", session, "mouse", "move", "-100", "-100"])
    if not isinstance(after, dict):
        return None
    return hover_style_changed(before, after), before, after


def _run_transition_fires(
    ref_session: str, impl_session: str, motion: dict[str, Any] | None, qa: Any
) -> dict[str, Any]:
    transitions = (motion or {}).get("transitions")
    if not isinstance(transitions, list) or not transitions:
        return {"name": "transition-fires", "pass": True, "detail": "no CSS transitions recorded on ref", "entries": []}

    targets = select_transition_targets(transitions)
    entries: list[dict[str, Any]] = []
    for target in targets:
        selector = str(target.get("example"))
        entry: dict[str, Any] = {"selector": selector, "property": target.get("property")}
        ref_measurement = _measure_hover_delta(ref_session, selector, qa)
        if ref_measurement is None:
            entry["outcome"] = "unmatched"
            entry["reason"] = "selector not found on ref"
            entries.append(entry)
            continue
        ref_fired, _, _ = ref_measurement
        if not ref_fired:
            entry["outcome"] = "skip"
            entry["reason"] = "no measurable ref-side hover delta"
            entries.append(entry)
            continue
        impl_measurement = _measure_hover_delta(impl_session, selector, qa)
        if impl_measurement is None:
            entry["outcome"] = "fail"
            entry["reason"] = "selector not found on impl"
            entries.append(entry)
            continue
        impl_fired, _, _ = impl_measurement
        entry["outcome"] = "pass" if impl_fired else "fail"
        if not impl_fired:
            entry["reason"] = "ref shows a measured hover delta; impl does not"
        entries.append(entry)

    return transition_fires_result(entries)


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def run_motion_checks(
    ref_session: str,
    impl_session: str,
    *,
    width: int,
    out_dir: Path,
    recon: dict[str, Any] | None,
    motion: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Run the three ported motion/runtime checks against the two
    already-open, settled ref/impl sessions. Scroll is restored to 0 before
    returning regardless of outcome."""
    from ui_clone.fast import qa as _qa

    rows: list[dict[str, Any]] = []
    try:
        rows.append(_run_keyframes_diff(ref_session, impl_session, _qa))
    except Exception as exc:  # noqa: BLE001 - one check's crash must not sink the others
        rows.append({"name": "keyframes-diff", "pass": False, "detail": f"check error: {exc}"})
    try:
        rows.append(_run_reveal_trigger(ref_session, impl_session, motion, out_dir, _qa))
    except Exception as exc:  # noqa: BLE001
        rows.append({"name": "reveal-trigger", "pass": False, "detail": f"check error: {exc}"})
    try:
        rows.append(_run_transition_fires(ref_session, impl_session, motion, _qa))
    except Exception as exc:  # noqa: BLE001
        rows.append({"name": "transition-fires", "pass": False, "detail": f"check error: {exc}"})
    finally:
        try:
            _qa._scroll_to(ref_session, 0)
            _qa._scroll_to(impl_session, 0)
        except Exception:  # noqa: BLE001 - best-effort restore
            pass
    return rows
