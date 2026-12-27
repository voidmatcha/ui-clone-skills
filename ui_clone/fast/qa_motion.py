"""ui_clone.fast.qa_motion — compact motion/runtime checks for Fast QA.

Three runtime-behavior checks cover failures that the fast flow's
``ui_clone.fast.qa`` slice-compare does not reach: a
class-toggle keyframe that renders identically at rest but is wired to the
wrong ``@keyframes`` body, a scroll reveal that never fires (or a clone that
shows everything statically at load), and a CSS ``:hover``/``:focus``
transition that is declared but produces no measurable style change.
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

import hashlib
import json
import math
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import css_color
from .keyframes import EXTRACT_JS as _KEYFRAMES_EXTRACT_JS
from .keyframes import (
    NUMERIC_TOLERANCE as NUMERIC_TOLERANCE,
)
from .keyframes import (
    compare_captures,
)
from .keyframes import (
    keyframe_step_diffs as keyframe_step_diffs,
)
from .keyframes import (
    keyframes_diff_result as keyframes_diff_result,
)
from .keyframes import (
    values_equivalent as values_equivalent,
)

# --------------------------------------------------------------------------
# tunables — small enough to keep a "quick" QA pass bounded, large enough to
# catch the failure classes the strict scripts were built for.
# --------------------------------------------------------------------------

MAX_REVEAL_CANDIDATES = 60
# The limit doubles on each attempt, so this stops at 1,920. A long page with split text holds over 480.
REVEAL_INVENTORY_ATTEMPTS = 6
MAX_SCROLL_STEPS = 12
MAX_TRANSITION_TARGETS = 15
MAX_TEXT_CANDIDATES = 800

REVEAL_SETTLE_S = 0.35
HOVER_SETTLE_S = 0.4

# Small enough to catch a real
# animation, above sub-pixel/float noise so a static element does not fire.
OPACITY_EPS = 0.02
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


def _run_keyframes_diff(ref_session: str, impl_session: str, qa: Any) -> dict[str, Any]:
    ref_raw = qa._unwrap_eval_json(qa._eval_text(ref_session, _KEYFRAMES_EXTRACT_JS))
    impl_raw = qa._unwrap_eval_json(qa._eval_text(impl_session, _KEYFRAMES_EXTRACT_JS))
    return compare_captures(ref_raw, impl_raw)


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


def _candidate_tag(candidate: dict[str, Any]) -> str:
    tag = normalize_text(candidate.get("tag"))
    if tag:
        return tag
    # Older retained probes already contain the measured tag in their DOM path.
    tail = str(candidate.get("signature") or "").rsplit(">", 1)[-1]
    match = re.fullmatch(r"([a-z][\w-]*):nth-of-type\(\d+\)", tail)
    return match[1] if match else ""


def match_reveal_by_text(
    ref_candidates: list[dict[str, Any]], impl_candidates: list[dict[str, Any]],
    *, geometry_evidence: dict[str, Any] | None = None,
) -> dict[int, int]:
    """Join exact text within semantic sections, refusing ambiguous pairs.

    Section/article identity and node kind take precedence over geometry. Size and reveal state
    disambiguate wrapper/child duplicates only inside compatible sections.
    DOM order is not evidence that repeated labels denote the same content.

    Exact geometry can break a tie only with complete, contemporaneous per-side
    inventory receipts. Coordinates are the probes' document CSS pixels. Each
    receipt carries viewport/scroll measurements and a nonempty observedState
    map of numeric phase/travel measurements; matching native scroll offsets
    alone cannot establish virtual-page alignment. Callers must capture these
    measurements with the inventory, not infer them from requested offsets.
    Existing callers without such evidence retain their conservative behavior.
    """

    def finite(value: Any) -> bool:
        return type(value) in (int, float) and -float("inf") < value < float("inf")

    def geometry(candidate: dict[str, Any]) -> tuple[Any, ...] | None:
        values: tuple[Any, ...] = tuple(candidate.get(field) for field in ("x", "y", "w", "h"))
        return values if all(finite(v) for v in values) and values[2] > 0 and values[3] > 0 else None

    def aligned_geometry() -> bool:
        if not isinstance(geometry_evidence, dict):
            return False
        receipts = [geometry_evidence.get(side) for side in ("ref", "impl")]
        for receipt, candidates in zip(receipts, (ref_candidates, impl_candidates), strict=True):
            if not isinstance(receipt, dict) or receipt.get("inventoryComplete") is not True:
                return False
            if type(receipt.get("candidateCount")) is not int or receipt["candidateCount"] != len(candidates):
                return False
            if receipt.get("coordinateSpace") != "document-css-px":
                return False
            for field in ("viewportWidth", "viewportHeight", "scrollX", "scrollY"):
                if not finite(receipt.get(field)):
                    return False
            if receipt["viewportWidth"] <= 0 or receipt["viewportHeight"] <= 0:
                return False
            state = receipt.get("observedState")
            if not isinstance(state, dict) or not state or not all(
                isinstance(key, str) and key and finite(value) for key, value in state.items()
            ):
                return False
        left, right = receipts
        if not isinstance(left, dict) or not isinstance(right, dict):
            return False
        return all(left[field] == right[field] for field in (
            "viewportWidth", "viewportHeight", "scrollX", "scrollY", "observedState",
        ))

    geometry_allowed = aligned_geometry()

    def compatible(ref: dict[str, Any], impl: dict[str, Any]) -> bool:
        article_ref = normalize_text(ref.get("articleHeading"))
        article_impl = normalize_text(impl.get("articleHeading"))
        if (article_ref or article_impl) and article_ref != article_impl:
            return False
        for field in ("sectionKey", "sectionHeading"):
            left, right = normalize_text(ref.get(field)), normalize_text(impl.get(field))
            if left and right:
                return left == right
        return not any(ref.get(field) or impl.get(field) for field in ("sectionKey", "sectionHeading"))

    def score(ref: dict[str, Any], impl: dict[str, Any]) -> tuple[int, float, int, int]:
        hidden = _is_hidden_style(impl.get("opacity"), impl.get("transform"))
        tag = _candidate_tag(ref)
        return (
            int(bool(tag) and tag != _candidate_tag(impl)),
            _size_distance(_candidate_size(ref), _candidate_size(impl)),
            0 if hidden or impl.get("opacity") is None else 1,
            int(ref.get("ariaHidden") != impl.get("ariaHidden")),
        )

    choices: dict[int, tuple[int, tuple[int, float, int, int]]] = {}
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
        if len(best) > 1 and geometry_allowed and geometry(ref) is not None:
            exact = [impl for impl in best if geometry(impl) == geometry(ref)
                     and _candidate_tag(ref) and _candidate_tag(ref) == _candidate_tag(impl)]
            if len(exact) == 1:
                reciprocal = [candidate for candidate in ref_candidates
                              if normalize_text(candidate.get("text")) == text
                              and compatible(candidate, exact[0])
                              and _candidate_tag(candidate) == _candidate_tag(exact[0])
                              and geometry(candidate) == geometry(exact[0])]
                if len(reciprocal) == 1:
                    best = exact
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
    groups: dict[str, list[dict[str, Any]]], impl_candidates: list[dict[str, Any]],
    *, inventory_complete: bool = False,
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
        paragraph = {"idx": -1, "text": first["parentText"], "signature": parent, "articleHeading": first.get("articleHeading"), "sectionKey": first.get("sectionKey"),
                     "sectionHeading": first.get("sectionHeading"), "w": first.get("parentW"), "h": first.get("parentH")}
        match = match_reveal_by_text([paragraph], impl_candidates).get(-1)
        if match is None:
            # A paragraph shown twice, in a menu and in the footer, is told apart by an equal full path. Order alone is no proof.
            match = match_reveal_by_text([paragraph], [c for c in impl_candidates if c.get("signature") == parent]).get(-1)
        impl_parent = next((c for c in impl_candidates if int(c.get("idx", -1)) == match), None) if match is not None else None
        if impl_parent is None:
            unresolved.append(_group_unresolved(parent, members))
            continue
        prefix = f"{impl_parent.get('signature')}>"
        fragments = [c for c in impl_candidates if str(c.get("signature") or "").startswith(prefix)]
        # A word wrapper stays visible while its letters are hidden, so only the innermost elements count.
        wrappers = {path.rsplit(">", depth)[0] for path in (str(c["signature"]) for c in fragments)
                    for depth in range(1, path.count(">") - prefix.count(">") + 1)}
        fragments = [c for c in fragments if c["signature"] not in wrappers]
        if not fragments and not inventory_complete and len(impl_candidates) >= MAX_TEXT_CANDIDATES:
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


_ARTICLE_IDENTITY_JS = (
    " const articleOf = (el) => { const article = el.closest('article,[role=article]');"
    "  const heading = article && article.querySelector('h1,h2,h3,h4');"
    "  return {tag: el.tagName.toLowerCase(),"
    "   articleHeading: heading ? (heading.textContent || '').trim().replace(/\\s+/g, ' ').slice(0,160).toLowerCase() : ''}; };"
)


# A leaf <span>, or an inline <div> as GSAP SplitText writes, holding one word or character names the nearest
# text-bearing ancestor, skipping word wrappers, so its siblings can be compared as one paragraph.
_SPLIT_PARENT_JS = (
    " const inlinePiece = (el) => el.tagName === 'SPAN' || (el.tagName === 'DIV' && getComputedStyle(el).display.startsWith('inline'));"
    " const splitParentOf = (el, text) => { if (!inlinePiece(el) || el.children.length || /\\s/.test(text)) return {};"
    "  let p = el.parentElement;"
    "  while (p && inlinePiece(p) && !/\\s/.test((p.innerText || '').trim())) p = p.parentElement;"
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
        + _ARTICLE_IDENTITY_JS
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
        "  out.push({ idx: n, text, textOccurrence, parallaxOnly, ...sectionOf(el), ...articleOf(el), ...splitParentOf(el, text), signature: pathOf(el),"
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
    + "; const SKIP = new Set(["
    + _REVEAL_CANDIDATE_SKIP_TAGS
    + "]); const out = []; const textCounts = new Map(); let n = 0;"
    " const pathOf = (el) => { const parts = []; let node = el;"
    "  while (node && node.nodeType === 1) { let nth = 1;"
    "   for (let sib = node.previousElementSibling; sib; sib = sib.previousElementSibling)"
    "    if (sib.tagName === node.tagName) nth++;"
    "   parts.push(node.tagName.toLowerCase() + ':nth-of-type(' + nth + ')'); node = node.parentElement; }"
    "  return parts.reverse().join('>'); };"
    + _SECTION_IDENTITY_JS
    + _ARTICLE_IDENTITY_JS
    + " for (const el of document.querySelectorAll('*')) {"
    "  if (n >= MAX) break;"
    "  if (SKIP.has(el.tagName)) continue;"
    "  const cs = getComputedStyle(el);"
    "  if (cs.display === 'none' || cs.visibility === 'hidden') continue;"
    "  const r = el.getBoundingClientRect(); if (r.width < 4 || r.height < 4) continue;"
    "  const text = (el.innerText || '').trim().slice(0, 80).toLowerCase(); if (!text) continue;"
    "  const textOccurrence = textCounts.get(text) || 0; textCounts.set(text, textOccurrence + 1);"
    "  el.setAttribute('data-ui-clone-reveal-impl', String(n));"
    "  out.push({ idx: n, text, textOccurrence, ...sectionOf(el), ...articleOf(el), signature: pathOf(el), ariaHidden: el.getAttribute('aria-hidden'),"
    "    x: Math.round(r.left + scrollX), y: Math.round(r.top + scrollY),"
    "    w: Math.round(r.width), h: Math.round(r.height),"
    "    opacity: parseFloat(cs.opacity), transform: cs.transform }); n++; }"
    " return JSON.stringify(out); })()"
)

_TEXT_CLEANUP_JS = (
    "(() => { document.querySelectorAll('[data-ui-clone-reveal-impl]').forEach((el) =>"
    " el.removeAttribute('data-ui-clone-reveal-impl')); return true; })()"
)


def _reveal_observers(config: Any) -> dict[str, dict[str, Any]]:
    """Validate explicit caller-authored observers; hashes bind code, not its purity."""
    if (not isinstance(config, dict) or type(config.get("schemaVersion")) is not int
            or config["schemaVersion"] != 1):
        raise ValueError("reveal state observer configuration is missing or invalid")
    observers = {}
    for side in ("ref", "impl"):
        observer = config.get(side)
        if not isinstance(observer, dict):
            raise ValueError(f"{side} reveal state observer missing")
        expression, provenance = observer.get("expression"), observer.get("provenance")
        if (not isinstance(expression, str) or not expression.strip()
                or len(expression) > 65536 or observer.get("readOnly") is not True
                or not isinstance(provenance, str) or not provenance.strip()):
            raise ValueError(f"{side} observer requires bounded code, provenance and read-only attestation")
        digest = hashlib.sha256(expression.encode("utf-8")).hexdigest()
        if observer.get("sha256") != digest:
            raise ValueError(f"{side} reveal state observer SHA-256 mismatch")
        observers[side] = observer
    return observers


def _state_capture_js(observer: dict[str, Any], candidates_js: str | None = None) -> str:
    # Both reads occur synchronously in the same evaluation/frame as the inventory.
    # The caller attests observer purity; an arbitrary JS getter cannot be sandboxed here.
    collect = f"JSON.parse({candidates_js})" if candidates_js else "null"
    return (
        "(() => { const observe = () => (" + str(observer["expression"]) + ");"
        " const capture = () => ({coordinateSpace:'document-css-px',"
        " viewportWidth:innerWidth,viewportHeight:innerHeight,scrollX,scrollY,"
        " hidden:document.hidden,timeOrigin:performance.timeOrigin,"
        " sampledAt:performance.now(),observedState:observe()});"
        " const before = capture(); const candidates = " + collect + ";"
        " return JSON.stringify({candidates,before,captureState:capture()}); })()"
    )


def _validated_state_capture(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("state capture envelope unavailable")
    before, after = value.get("before"), value.get("captureState")
    for capture in (before, after):
        if not isinstance(capture, dict) or capture.get("hidden") is not False:
            raise ValueError("state capture hidden or unavailable")
        for field in ("viewportWidth", "viewportHeight", "scrollX", "scrollY", "timeOrigin", "sampledAt"):
            number: Any = capture.get(field)
            if type(number) not in (int, float) or not math.isfinite(number):
                raise ValueError(f"state capture has invalid {field}")
        if (capture["viewportWidth"] <= 0 or capture["viewportHeight"] <= 0
                or capture["sampledAt"] < 0 or capture.get("coordinateSpace") != "document-css-px"):
            raise ValueError("state capture coordinate system invalid")
        state = capture.get("observedState")
        if not isinstance(state, dict) or not state or not all(
            isinstance(key, str) and key and type(number) in (int, float) and math.isfinite(number)
            for key, number in state.items()
        ):
            raise ValueError("observer must return a nonempty map of finite measured numbers")
    assert isinstance(before, dict) and isinstance(after, dict)
    if not _same_capture_state(before, after) or after["sampledAt"] < before["sampledAt"]:
        raise ValueError("state changed during candidate extraction")
    return after


def _same_capture_state(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return all(left.get(field) == right.get(field) for field in (
        "coordinateSpace", "viewportWidth", "viewportHeight", "scrollX", "scrollY",
        "hidden", "timeOrigin", "observedState",
    ))


def _candidate_inventory(
    session: str, qa: Any, script: Callable[[int], str], cleanup: str, initial_limit: int,
    *, observer: dict[str, Any] | None = None, receipt: dict[str, Any] | None = None, attempts: int = 4,
) -> tuple[list[dict[str, Any]] | None, int, bool]:
    """Retry a saturated inventory, never treating a bounded prefix as complete."""
    limit = initial_limit
    candidates = None
    for attempt in range(attempts):
        if attempt:
            qa._eval_text(session, cleanup)
        code = script(limit)
        value = qa._unwrap_eval_json(qa._eval_text(session, _state_capture_js(observer, code) if observer else code))
        if observer is not None:
            if receipt is not None:
                receipt.clear()
                receipt.update(rawCapture=value, observerSha256=observer["sha256"],
                               observerProvenance=observer["provenance"], inventoryComplete=False)
            capture = _validated_state_capture(value)
            value = value.get("candidates")
            if receipt is not None:
                receipt.clear()
                receipt.update(capture, observerSha256=observer["sha256"],
                               observerProvenance=observer["provenance"], inventoryComplete=False)
        if not isinstance(value, list):
            if observer is not None:
                raise ValueError("state-bound candidate inventory unavailable")
            return None, limit, False
        candidates = value
        if len(candidates) < limit:
            if observer is not None and receipt is not None:
                receipt.update(candidateCount=len(candidates), inventoryComplete=True)
            return candidates, limit, True
        if attempt < attempts - 1:
            limit *= 2
    return candidates, limit, False


def _reveal_traversal(config: dict[str, Any], root: Path | None) -> dict[str, Any] | None:
    """Resolve only from the caller's sidecar location; never infer a cwd plan."""
    from ui_clone.fast import scroll_input

    if "traversal" not in config:
        return None
    declaration = config["traversal"]
    if not isinstance(declaration, dict):
        raise ValueError("declared reveal traversal must be an object")
    path = declaration.get("planPath")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("reveal traversal plan path missing")
    plan_path = Path(path)
    if not plan_path.is_absolute():
        if root is None:
            raise ValueError("relative traversal plan requires observer configuration directory")
        plan_path = root / plan_path
    plan_path = plan_path.resolve(strict=True)
    if plan_path.stat().st_size > 1024 * 1024:
        raise ValueError("reveal traversal plan exceeds byte budget")
    plan_hash = scroll_input.digest(plan_path)
    if declaration.get("planSha256") != plan_hash:
        raise ValueError("reveal traversal plan SHA-256 mismatch")
    plan = scroll_input.read(plan_path)
    files = plan.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= 128:
        raise ValueError("reveal traversal dependencies exceed file budget")
    if sum(Path(item["path"]).stat().st_size for item in files) > 64 * 1024 * 1024:
        raise ValueError("reveal traversal dependencies exceed byte budget")
    scroll_input.verify_plan(plan)
    period = scroll_input.number(declaration.get("samplePeriodMs"))
    gap = scroll_input.number(declaration.get("maxSampleGapMs"))
    samples, size = declaration.get("maxSamples"), declaration.get("maxBytes")
    if (not 16 <= period <= 1000 or not period <= gap <= 5000
            or type(samples) is not int or not 2 <= samples <= 10000
            or type(size) is not int or not 1024 <= size <= 64 * 1024 * 1024):
        raise ValueError("reveal traversal sampling/resource bounds invalid")
    if "checkpointObservers" in declaration:
        phase_observers = declaration["checkpointObservers"]
        if not isinstance(phase_observers, dict) or set(phase_observers) != {"ref", "impl"}:
            raise ValueError("checkpoint observers require explicit ref and impl declarations")
        _reveal_observers({"schemaVersion": 1, **phase_observers})
    encoded = json.dumps(config, sort_keys=True, allow_nan=False).encode("utf-8")
    if len(encoded) > 256 * 1024:
        raise ValueError("reveal traversal configuration exceeds byte budget")
    return {**declaration, "planPath": str(plan_path), "plan": plan,
            "configurationSha256": hashlib.sha256(encoded).hexdigest()}


_TRAVERSAL_KEY = "__uiCloneRevealTraversal"


def _traversal_start_js(
    observer: dict[str, Any], attribute: str, ids: list[str], traversal: dict[str, Any], token: str,
    *, checkpoint_observer: dict[str, Any] | None = None,
) -> str:
    """Retain original node references, bounded frames and independently measured state."""
    options = json.dumps({"key": _TRAVERSAL_KEY, "token": token, "attribute": attribute, "ids": ids,
                          "period": traversal["samplePeriodMs"], "maxSamples": traversal["maxSamples"],
                          "maxBytes": traversal["maxBytes"],
                          "duration": traversal["plan"]["contract"]["durationSeconds"] * 1000})
    return """(() => {
const o = OPTIONS;
if (window[o.key]) throw new Error('reveal sampler already installed');
const observe = () => (OBSERVER);
PHASE_DECLARATION
const capture = () => ({coordinateSpace:'document-css-px',viewportWidth:innerWidth,
  viewportHeight:innerHeight,scrollX,scrollY,hidden:document.hidden,
  timeOrigin:performance.timeOrigin,sampledAt:performance.now(),observedState:observe() PHASE_CAPTURE});
const nodes = new Map();
const matches = () => {
  const found = new Map();
  for (const el of document.querySelectorAll('['+o.attribute+']')) {
    const id=el.getAttribute(o.attribute);
    if (!o.ids.includes(id)) continue;
    if (found.has(id)) throw new Error('duplicate reveal sample identity');
    found.set(id,el);
  }
  if(found.size !== o.ids.length) throw new Error('missing reveal sample identity');
  return found;
};
for (const [id,el] of matches()) nodes.set(id,el);
const result={token:o.token,frames:[],bytes:2,error:null,complete:false};
let timer,deadline;
const stopTimers=()=>{clearInterval(timer);clearTimeout(deadline);};
const sample=()=>{
  if(result.error) return;
  try {
    if(result.frames.length >= o.maxSamples) throw new Error('reveal sample count budget exceeded');
    const before=capture(), found=matches(), values={};
    for(const [id,el] of nodes) {
      if(found.get(id)!==el || !el.isConnected) throw new Error('reveal sample node replaced');
      const own=getComputedStyle(el), rect=el.getBoundingClientRect();
      let opacity=1,displayed=true,exposureKnown=true,left=0,top=0,right=innerWidth,bottom=innerHeight;
      for(let node=el;node;node=node.parentElement) {
        const cs=getComputedStyle(node);
        opacity*=parseFloat(cs.opacity);
        if ((cs.clipPath && cs.clipPath!=='none') || (cs.maskImage && cs.maskImage!=='none') ||
            (cs.webkitMaskImage && cs.webkitMaskImage!=='none') || (cs.clip && cs.clip!=='auto')) exposureKnown=false;
        displayed=displayed && cs.display!=='none' && cs.visibility!=='hidden' && cs.visibility!=='collapse';
        if(node!==el && (/(hidden|clip|scroll|auto)/.test(cs.overflowX)||/(hidden|clip|scroll|auto)/.test(cs.overflowY))) {
          const r=node.getBoundingClientRect();
          if(/(hidden|clip|scroll|auto)/.test(cs.overflowX)){left=Math.max(left,r.left);right=Math.min(right,r.right);}
          if(/(hidden|clip|scroll|auto)/.test(cs.overflowY)){top=Math.max(top,r.top);bottom=Math.min(bottom,r.bottom);}
        }
      }
      values[id]={opacity,transform:own.transform,filter:own.filter,displayed,exposureKnown,
        rect:{x:rect.x,y:rect.y,w:rect.width,h:rect.height},
        inViewport:rect.width>0 && rect.height>0 && Math.min(rect.right,right)>Math.max(rect.left,left) && Math.min(rect.bottom,bottom)>Math.max(rect.top,top)};
    }
    const frame={before,captureState:capture(),nodes:values};
    const bytes=new TextEncoder().encode(JSON.stringify(frame)).length+1;
    if(result.bytes+bytes>o.maxBytes) throw new Error('reveal sample byte budget exceeded');
    result.bytes+=bytes; result.frames.push(frame);
  } catch(error) {result.error=String(error);stopTimers();}
};
window[o.key]={token:o.token,stop:()=>{stopTimers();sample();result.complete=!result.error;return result;},
  cancel:stopTimers};
sample();
if(!result.error){timer=setInterval(sample,o.period);deadline=setTimeout(()=>{
  result.error='reveal sampler deadline exceeded';stopTimers();},o.duration);}
return JSON.stringify({token:o.token,error:result.error,frame:result.frames[0] || null});
})()""".replace("OPTIONS", options).replace("OBSERVER", str(observer["expression"])).replace(
        "PHASE_DECLARATION", "const phase=()=> (" + str(checkpoint_observer["expression"]) + ");" if checkpoint_observer else ""
    ).replace("PHASE_CAPTURE", ",observedPhase:phase()" if checkpoint_observer else "")


def _traversal_stop_js(token: str, *, cancel: bool = False) -> str:
    operation = "entry.cancel(); const result=true;" if cancel else "const result=entry.stop();"
    return ("(() => { const key=" + json.dumps(_TRAVERSAL_KEY) + ";const entry=window[key];"
            "if(!entry || entry.token!==" + json.dumps(token) + ") throw new Error('reveal sampler identity lost');"
            + operation + "delete window[key];return JSON.stringify(result); })()")


def _validated_checkpoint_phase(value: Any) -> dict[str, bool]:
    if not isinstance(value, dict) or not value or not all(
        isinstance(key, str) and key and type(flag) is bool for key, flag in value.items()
    ):
        raise ValueError("checkpoint phase must be a nonempty map of measured boolean lifecycle states")
    return value


def _validate_traversal_samples(
    raw: Any, ids: list[str], traversal: dict[str, Any], baseline: dict[str, Any],
    action: dict[str, Any], input_state: dict[str, Any],
    start_bracket: tuple[float, float], stop_bracket: tuple[float, float], token: str,
) -> dict[str, Any]:
    """Bind browser frames to actual input intervals using conservative clock brackets."""
    from ui_clone.fast import scroll_input

    if (not isinstance(raw, dict) or raw.get("token") != token or raw.get("error")
            or raw.get("complete") is not True or not isinstance(raw.get("frames"), list)):
        raise ValueError(f"reveal traversal sampler incomplete: {raw.get('error') if isinstance(raw, dict) else raw}")
    frames = raw["frames"]
    if not 2 <= len(frames) <= traversal["maxSamples"]:
        raise ValueError("reveal traversal sample count invalid")
    if len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()) > traversal["maxBytes"]:
        raise ValueError("reveal traversal sample bytes exceed budget")
    states = [_validated_state_capture(frame) for frame in frames]
    first, last = states[0], states[-1]
    use_phase = "checkpointObservers" in traversal
    if use_phase:
        phases: list[dict[str, bool]] = []
        for frame in frames:
            before_phase = _validated_checkpoint_phase(frame["before"].get("observedPhase"))
            phase = _validated_checkpoint_phase(frame["captureState"].get("observedPhase"))
            if before_phase != phase or (phases and set(phase) != set(phases[0])):
                raise ValueError("checkpoint phase changed within capture or its schema changed")
            phases.append(phase)
        if all(phase == phases[0] for phase in phases[1:]):
            raise ValueError("checkpoint observer measured no lifecycle phase change")
    if not _same_capture_state(first, baseline):
        raise ValueError("reveal traversal no longer starts at the inventoried state")
    viewport = traversal["plan"]["viewport"]
    previous = first["sampledAt"]
    samples: dict[str, list[dict[str, Any]]] = {idx: [] for idx in ids}
    for frame, state in zip(frames, states, strict=True):
        if (state["timeOrigin"] != first["timeOrigin"] or state["viewportWidth"] != viewport["width"]
                or state["viewportHeight"] != viewport["height"]
                or not 0 <= state["sampledAt"] - previous <= traversal["maxSampleGapMs"]
                or set(state["observedState"]) != set(first["observedState"])):
            raise ValueError("reveal traversal frame cadence/document/viewport/state schema changed")
        previous = state["sampledAt"]
        values = frame.get("nodes")
        if not isinstance(values, dict) or set(values) != set(ids):
            raise ValueError("reveal traversal candidate inventory changed")
        for idx, value in values.items():
            if (not isinstance(value, dict) or type(value.get("displayed")) is not bool
                    or type(value.get("inViewport")) is not bool or type(value.get("exposureKnown")) is not bool
                    or not isinstance(value.get("transform"), str) or not isinstance(value.get("filter"), str)
                    or not isinstance(value.get("rect"), dict)):
                raise ValueError("reveal traversal style/geometry missing")
            opacity = scroll_input.number(value.get("opacity"))
            if not 0 <= opacity <= 1 or any(scroll_input.number(value["rect"].get(k)) < 0 for k in ("w", "h")):
                raise ValueError("reveal traversal style/geometry invalid")
            for key in ("x", "y"):
                scroll_input.number(value["rect"].get(key))
            samples[idx].append({**value, "sampledAt": state["sampledAt"],
                                 "observedState": state["observedState"],
                                 **({"observedPhase": state["observedPhase"]} if use_phase else {})})
    elapsed = (last["sampledAt"] - first["sampledAt"]) / 1000
    if (elapsed <= 0 or elapsed > traversal["plan"]["contract"]["durationSeconds"]
            or start_bracket[1] > action["startedMonotonicSeconds"]
            or stop_bracket[0] < action["finishedMonotonicSeconds"]
            or max(start_bracket[0] + elapsed, stop_bracket[0]) > min(start_bracket[1] + elapsed, stop_bracket[1])):
        raise ValueError("reveal traversal browser/action clock window cannot be established")
    # Both clock anchors constrain each frame. Never select the nearest state.
    lower = max(start_bracket[0], stop_bracket[0] - elapsed)
    upper = min(start_bracket[1], stop_bracket[1] - elapsed)
    for index, state in enumerate(states):
        delta = (state["sampledAt"] - first["sampledAt"]) / 1000
        input_phase = [sum(event["finishedMonotonicSeconds"] <= lower + delta for event in input_state["inputs"]),
                 sum(event["startedMonotonicSeconds"] <= upper + delta for event in input_state["inputs"])]
        for sequence in samples.values():
            sequence[index].update(inputPhaseRange=input_phase, checkpointIds=[])
    checkpoints = []
    for declared in traversal["plan"]["contract"]["requiredCheckpoints"]:
        check = next(c for c in input_state["checkpoints"] if c["id"] == declared["id"])
        observed = check["state"]
        if set(observed) != set(first["observedState"]) or not all(
            type(value) in (int, float) and math.isfinite(value) for value in observed.values()
        ):
            raise ValueError("input checkpoint must report the exact numeric observer schema")
        index = declared["afterInput"]
        begin = input_state["inputs"][index - 1]["finishedMonotonicSeconds"]
        end = (input_state["inputs"][index]["startedMonotonicSeconds"]
               if index < len(input_state["inputs"]) else action["finishedMonotonicSeconds"])
        observed_phase = _validated_checkpoint_phase(check.get("phase")) if use_phase else None
        if use_phase and observed_phase is not None and set(observed_phase) != set(first["observedPhase"]):
            raise ValueError("input checkpoint phase schema differs from canonical observer")
        field, expected = ("observedPhase", observed_phase) if use_phase else ("observedState", observed)
        indices = [i for i, state in enumerate(states) if state[field] == expected
                   and begin <= lower + (state["sampledAt"] - first["sampledAt"]) / 1000
                   and upper + (state["sampledAt"] - first["sampledAt"]) / 1000 <= end]
        if not indices:
            raise ValueError(f"no canonical same-state frame inside input checkpoint {declared['id']}")
        for sequence in samples.values():
            for index in indices:
                sequence[index]["checkpointIds"].append(declared["id"])
        checkpoints.append({**declared, "observedState": observed, "sampleIndices": indices,
                            **({"observedPhase": observed_phase} if use_phase else {})})
    if use_phase and any(
        left["direction"] != right["direction"] and left["observedPhase"] == right["observedPhase"]
        for left in checkpoints for right in checkpoints
    ):
        raise ValueError("checkpoint phases do not distinguish declared forward and reverse states")
    return {"samples": samples, "frames": frames, "checkpoints": checkpoints,
            "hostStartBracket": start_bracket, "hostStopBracket": stop_bracket,
            "clockAnchorBounds": [lower, upper]}


def _sample_reveal_traversal(
    sessions: dict[str, str], ids: dict[str, list[str]], observers: dict[str, dict[str, Any]],
    baselines: dict[str, Any], traversal: dict[str, Any], directory: Path, qa: Any,
    receipts: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    from ui_clone.fast import scroll_input

    for side in ("ref", "impl"):
        if not ids[side] or len(ids[side]) > 512 or len(set(ids[side])) != len(ids[side]):
            raise ValueError("reveal traversal candidate count/identity outside bounded contract")
        session = sessions[side]
        token = hashlib.sha256(f"{session}:{time.monotonic_ns()}".encode()).hexdigest()
        receipt: dict[str, Any] = {"session": session, "token": token, "status": "incomplete"}
        receipts[side] = receipt
        action: dict[str, Any] = {"status": "incomplete", "session": session,
                                  "contractHash": traversal["plan"]["contractHash"]}
        receipt["action"] = action
        attribute = "data-ui-clone-reveal-probe" if side == "ref" else "data-ui-clone-reveal-impl"
        try:
            before = time.monotonic()
            started = qa._unwrap_eval_json(qa._eval_text(session, _traversal_start_js(
                observers[side], attribute, ids[side], traversal, token,
                checkpoint_observer=traversal.get("checkpointObservers", {}).get(side))))
            start_bracket = (before, time.monotonic())
            receipt["start"] = started
            if not isinstance(started, dict) or started.get("error") or started.get("token") != token:
                raise ValueError("reveal traversal sampler installation failed")
            _validated_state_capture(started.get("frame"))
            if "checkpointObservers" in traversal:
                frame = started["frame"]
                before_phase = _validated_checkpoint_phase(frame["before"].get("observedPhase"))
                if before_phase != _validated_checkpoint_phase(frame["captureState"].get("observedPhase")):
                    raise ValueError("checkpoint phase changed during sampler installation")
            if scroll_input.digest(Path(traversal["planPath"])) != traversal["planSha256"]:
                raise ValueError("reveal traversal plan changed before action")
            raw = scroll_input.execute_action(traversal["plan"], session, directory / side,
                                             receipt=action, max_state_bytes=traversal["maxBytes"])
            receipt["inputState"] = raw
            before = time.monotonic()
            captured = qa._unwrap_eval_json(qa._eval_text(session, _traversal_stop_js(token)))
            stop_bracket = (before, time.monotonic())
            receipt["rawCapture"] = captured
            if scroll_input.digest(Path(traversal["planPath"])) != traversal["planSha256"]:
                raise ValueError("reveal traversal plan changed during action")
            validated = _validate_traversal_samples(captured, ids[side], traversal, baselines[side],
                                                   action, raw, start_bracket, stop_bracket, token)
            receipt.update(validated, status="complete")
            del receipt["rawCapture"]
        finally:
            try:
                qa._eval_text(session, _traversal_stop_js(token, cancel=True))
            except Exception:  # noqa: BLE001 - already stopped or unavailable; preserve original failure
                pass
    for ref, impl in zip(receipts["ref"]["checkpoints"], receipts["impl"]["checkpoints"], strict=True):
        field = "observedPhase" if "checkpointObservers" in traversal else "observedState"
        if ref[field] != impl[field]:
            raise ValueError(f"reference/implementation measured checkpoint states differ: {ref['id']}")
    return receipts["ref"]["samples"], receipts["impl"]["samples"]


def _traversal_reveal_observation(samples: list[dict[str, Any]]) -> dict[str, Any]:
    def released(sample: dict[str, Any]) -> bool:
        return bool(sample["displayed"] and not _is_hidden_style(sample["opacity"], sample["transform"]))

    def exposed(sample: dict[str, Any]) -> bool:
        return bool(released(sample) and sample["inViewport"] and sample["exposureKnown"])

    def phase_interval(index: int | None, predicate: Callable[[dict[str, Any]], bool]) -> list[int] | None:
        if index is None:
            return None
        previous = next((i for i in range(index - 1, -1, -1) if not predicate(samples[i])), None)
        if previous is None:
            return None
        before, after = samples[previous].get("inputPhaseRange"), samples[index].get("inputPhaseRange")
        if not isinstance(before, list) or not isinstance(after, list):
            return None
        return [before[0], after[1]]

    initially_hidden = not released(samples[0])
    release = next((i for i, sample in enumerate(samples[1:], 1) if released(sample)), None)
    exposure = (next((i for i in range(release, len(samples)) if exposed(samples[i])), None)
                if release is not None else None)
    checkpoint_states: dict[str, list[tuple[bool, bool | None]]] = {}
    for sample in samples:
        for checkpoint in sample.get("checkpointIds", []):
            checkpoint_states.setdefault(checkpoint, []).append(
                (released(sample), exposed(sample) if sample["exposureKnown"] else None))
    checkpoints = {key: list(states[0]) if all(state == states[0] for state in states) else None
                   for key, states in checkpoint_states.items()}
    return {"initiallyHidden": initially_hidden, "styleReleaseIndex": release,
            "viewportExposureIndex": exposure,
            "releasedOffscreen": release is not None and not samples[release]["inViewport"],
            "exposureUnknown": any(not sample["exposureKnown"] and sample["inViewport"] for sample in samples),
            "releaseInputInterval": phase_interval(release, released),
            "exposureInputInterval": phase_interval(exposure, exposed), "checkpoints": checkpoints}


def _traversal_observation_verdict(ref: dict[str, Any], impl: dict[str, Any]) -> tuple[str, str]:
    if not ref["initiallyHidden"] or ref["styleReleaseIndex"] is None:
        return "missing", "reference hidden-to-released style transition not measured during real input"
    if ref["exposureUnknown"] or impl["exposureUnknown"]:
        return "missing", "viewport exposure contains unsupported CSS clipping or masking"
    if ref["viewportExposureIndex"] is None:
        return "missing", "reference style released but later viewport exposure was not measured"
    if not impl["initiallyHidden"]:
        return "fail", "impl shows the element statically at load; ref starts hidden and reveals on scroll"
    if impl["styleReleaseIndex"] is None:
        return "fail", "impl never releases hidden style during the verified real-input traversal"
    if impl["viewportExposureIndex"] is None:
        return "fail", "impl releases style but never reaches the viewport during the verified traversal"
    for field in ("releaseInputInterval", "exposureInputInterval"):
        left, right = ref[field], impl[field]
        if left is None or right is None or max(left[1]-left[0], right[1]-right[0]) > 1:
            return "missing", "reveal event cannot be bounded to one real-input phase"
        if left != right:
            if left[1] < right[0] or right[1] < left[0]:
                return "fail", "reveal event occurs in a different verified real-input phase"
            return "missing", "reveal event phase intervals overlap without exact correspondence"
    left, right = ref["checkpoints"], impl["checkpoints"]
    if not left or set(left) != set(right) or any(
        value is None or None in value for value in [*left.values(), *right.values()]
    ):
        return "missing", "reveal checkpoint style/exposure state is not stable and comparable"
    if left != right:
        return "fail", "reveal style or viewport exposure differs at the same measured checkpoint state"
    return "pass", "style release and viewport exposure observed at corresponding verified input phases"


def _traversal_reveal_verdict(
    ref_samples: list[dict[str, Any]], impl_samples: list[dict[str, Any]],
) -> tuple[str, str, dict[str, Any]]:
    measured = {"ref": _traversal_reveal_observation(ref_samples),
                "impl": _traversal_reveal_observation(impl_samples)}
    status, reason = _traversal_observation_verdict(measured["ref"], measured["impl"])
    return status, reason, measured


def _traversal_group_verdict(
    ref_sequences: list[list[dict[str, Any]]], impl_sequences: list[list[dict[str, Any]]],
) -> tuple[str, str]:
    # Every fragment must satisfy the obligation. Cross-pairing fragments with
    # differing phases is not evidence of correspondence; leave that unresolved.
    ref = [_traversal_reveal_observation(sequence) for sequence in ref_sequences]
    impl = [_traversal_reveal_observation(sequence) for sequence in impl_sequences]
    fields = ("initiallyHidden", "styleReleaseIndex", "viewportExposureIndex", "exposureUnknown",
              "releaseInputInterval", "exposureInputInterval", "checkpoints")
    for observations in (ref, impl):
        if not observations:
            return "missing", "text fragment traversal observations missing"
        # Indices can differ by stagger while actual input phase remains the same.
        signatures = [{key: value for key, value in observation.items()
                       if key in fields and key not in ("styleReleaseIndex", "viewportExposureIndex")}
                      for observation in observations]
        if any(signature != signatures[0] for signature in signatures[1:]):
            return "missing", "text fragments have different phases without individual correspondence"
        if any(o["styleReleaseIndex"] is None or o["viewportExposureIndex"] is None for o in observations):
            return "missing", "not every text fragment has measured release and viewport exposure"
    return _traversal_observation_verdict(ref[0], impl[0])



def _text_candidates_js(limit: int) -> str:
    return _TEXT_CANDIDATES_JS.replace(f"const MAX = {MAX_TEXT_CANDIDATES};", f"const MAX = {limit};", 1)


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


# One look REVEAL_SETTLE_S after a scroll cannot support "never reveals": a 0.9 s transition with a
# stagger is still hidden then. When only one side has revealed, look again before moving on.
REVEAL_LATE_POLL_S = 0.25
REVEAL_LATE_POLLS = 8
REVEAL_LATE_POLLS_TOTAL = 40


def _one_sided_reveals(
    pairs: list[tuple[list[str], list[str]]],
    ref_samples: dict[str, list[dict[str, Any]]],
    impl_samples: dict[str, list[dict[str, Any]]],
) -> set[int]:
    """Positions of the pairs where one side has revealed so far and the other has not, whichever side it is."""
    lagging: set[int] = set()
    for position, (ref_ids, impl_ids) in enumerate(pairs):
        ref_seq = aggregate_group_samples([ref_samples[i] for i in ref_ids if ref_samples.get(i)])
        impl_seq = aggregate_group_samples([impl_samples[i] for i in impl_ids if impl_samples.get(i)])
        if not ref_seq or not impl_seq:
            continue
        if any(_reveal_failure_category(reveal_verdict(first, second)[1]) == "never-reveals"
               for first, second in ((ref_seq, impl_seq), (impl_seq, ref_seq))):
            lagging.add(position)
    return lagging


def _sample_reveal_states_pair(
    ref_session: str,
    impl_session: str,
    offsets: list[int],
    ref_js: str,
    impl_js: str,
    qa: Any,
    pairs: list[tuple[list[str], list[str]]] | None = None,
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

    ``pairs`` lists the matched ref/impl indices. Where just one side of a pair
    has revealed, both sides are sampled again, equally often, for at most
    REVEAL_LATE_POLLS looks. Each pair gets that wait once. A side that stays
    hidden is still judged "never reveals"; this check does not judge delay.
    """
    ref_samples: dict[str, list[dict[str, Any]]] = {}
    impl_samples: dict[str, list[dict[str, Any]]] = {}
    ref_sample_failed = False
    waited: set[int] = set()
    polls_left = REVEAL_LATE_POLLS_TOTAL

    def sample_both() -> None:
        nonlocal ref_sample_failed
        ref_data = qa._unwrap_eval_json(qa._eval_text(ref_session, ref_js))
        impl_data = qa._unwrap_eval_json(qa._eval_text(impl_session, impl_js))
        ref_sample_failed |= not isinstance(ref_data, dict)
        _accumulate_sample(ref_samples, ref_data if isinstance(ref_data, dict) else {})
        _accumulate_sample(impl_samples, impl_data if isinstance(impl_data, dict) else {})

    for offset in offsets:
        qa._scroll_to(ref_session, offset)
        qa._scroll_to(impl_session, offset)
        time.sleep(REVEAL_SETTLE_S)
        sample_both()
        lagging = _one_sided_reveals(pairs or [], ref_samples, impl_samples) - waited
        for _ in range(min(REVEAL_LATE_POLLS, polls_left)):
            if not lagging or ref_sample_failed:
                break
            polls_left -= 1
            time.sleep(REVEAL_LATE_POLL_S)
            sample_both()
            lagging &= _one_sided_reveals(pairs or [], ref_samples, impl_samples)
        waited |= lagging
    return (None if ref_sample_failed else ref_samples), impl_samples


CONFIRM_SETTLE_S = 5.0


def _reveal_trigger_pass(
    ref_session: str, impl_session: str, motion: dict[str, Any] | None, qa: Any,
    *, state_observers: dict[str, dict[str, Any]] | None = None,
    state_receipts: dict[str, Any] | None = None,
    traversal: dict[str, Any] | None = None,
    traversal_directory: Path | None = None,
) -> dict[str, Any]:
    """One full collect -> match -> scroll-sweep -> verdict pass. Returns
    ``{"checked", "matched", "failures", "outcomes", "note"}``; outcomes
    retain every matched pair, including skipped or missing samples. ``note`` is set only for
    an early exit (no candidates / no matches) where there was nothing to
    verify. Kept separate from ``_run_reveal_trigger`` so a second,
    post-reload pass can be run to confirm a failure before it is reported
    (see that function's docstring)."""
    geometry_evidence: dict[str, Any] = state_receipts if state_receipts is not None else {"ref": {}, "impl": {}}
    io_selectors = _io_selectors_from_motion(motion)
    qa._scroll_to(ref_session, 0)
    ref_candidates, ref_limit, ref_complete = _candidate_inventory(
        ref_session, qa, lambda limit: _reveal_candidates_js(io_selectors, limit),
        _REVEAL_CLEANUP_JS, MAX_REVEAL_CANDIDATES, attempts=REVEAL_INVENTORY_ATTEMPTS,
        **({"observer": state_observers["ref"], "receipt": geometry_evidence["ref"]} if state_observers else {}),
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
            **({"diagnostics": {"geometryEvidence": geometry_evidence}} if state_observers else {}),
        }
    if not ref_complete:
        qa._eval_text(ref_session, _REVEAL_CLEANUP_JS)
        return {
            "checked": 0, "matched": 0, "failures": [], "outcomes": [], "note": None,
            "error": f"reference reveal candidate inventory remains truncated at {ref_limit}",
            "diagnostics": {"refCandidates": ref_candidates, "candidateLimits": {"ref": ref_limit}},
        }

    qa._scroll_to(impl_session, 0)
    impl_candidates, impl_limit, impl_complete = _candidate_inventory(
        impl_session, qa, _text_candidates_js, _TEXT_CLEANUP_JS, MAX_TEXT_CANDIDATES,
        **({"observer": state_observers["impl"], "receipt": geometry_evidence["impl"]} if state_observers else {}),
    )
    impl_extracted = isinstance(impl_candidates, list)
    if not isinstance(impl_candidates, list):
        impl_candidates = []
    if impl_extracted and not impl_complete:
        qa._eval_text(ref_session, _REVEAL_CLEANUP_JS)
        qa._eval_text(impl_session, _TEXT_CLEANUP_JS)
        return {
            "checked": 0, "matched": 0, "failures": [], "outcomes": [], "note": None,
            "error": f"implementation text candidate inventory remains truncated at {impl_limit}",
            "diagnostics": {"refCandidates": ref_candidates, "implCandidates": impl_candidates,
                            "candidateLimits": {"ref": ref_limit, "impl": impl_limit}},
        }
    if state_observers:
        time.sleep(REVEAL_SETTLE_S)
        for side, session in (("ref", ref_session), ("impl", impl_session)):
            raw = qa._unwrap_eval_json(qa._eval_text(session, _state_capture_js(state_observers[side])))
            stable = _validated_state_capture(raw)
            captured = geometry_evidence[side]
            captured["stabilityCapture"] = stable
            if not _same_capture_state(captured, stable) or stable["sampledAt"] <= captured["sampledAt"]:
                return {"checked": 0, "matched": 0, "failures": [], "outcomes": [], "note": None,
                        "error": f"{side} reveal inventory state did not remain stable",
                        "diagnostics": {"geometryEvidence": geometry_evidence}}
        if any(geometry_evidence["ref"][field] != geometry_evidence["impl"][field] for field in (
            "coordinateSpace", "viewportWidth", "viewportHeight", "scrollX", "scrollY", "observedState",
        )):
            return {"checked": 0, "matched": 0, "failures": [], "outcomes": [], "note": None,
                    "error": "reference and implementation reveal inventories have different measured states",
                    "diagnostics": {"geometryEvidence": geometry_evidence}}
    matches = match_reveal_by_text(ref_candidates, impl_candidates,
                                  **({"geometry_evidence": geometry_evidence} if state_observers else {}))
    # Split-text fragments (one span per character or word) never match one by one: the same letter repeats
    # across the paragraph. Compare each paragraph's text and reveal timing instead.
    groups, loose = group_split_fragments([c for c in ref_candidates if int(c["idx"]) not in matches])
    resolved_groups, group_unresolved = match_split_text_groups(groups, impl_candidates, inventory_complete=impl_complete)
    unresolved = [
        {
            "text": candidate.get("text", ""),
            "signature": candidate.get("signature"),
            "reason": _NO_COUNTERPART,
        }
        for candidate in loose
    ] + group_unresolved
    diagnostics: dict[str, Any] = {
        "refCandidates": ref_candidates,
        "implCandidates": impl_candidates,
        "implCandidateExtractionSucceeded": impl_extracted,
        "candidateLimits": {"ref": ref_limit, "impl": impl_limit},
        "candidateInventoryComplete": {"ref": ref_complete, "impl": impl_complete},
        "matches": [{"refIdx": ref_idx, "implIdx": impl_idx} for ref_idx, impl_idx in matches.items()],
        "groupMatches": [
            {"parent": group["parent"], "refIndices": [c["idx"] for c in group["ref"]],
             "implParentIdx": group["impl_parent"]["idx"], "implIndices": [c["idx"] for c in group["impl"]]}
            for group in resolved_groups
        ],
        "requestedScrollOffsets": [],
        "refSamples": {},
        "implSamples": {},
    }
    if state_observers:
        diagnostics["geometryEvidence"] = geometry_evidence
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
            "diagnostics": diagnostics,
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
    ref_samples: dict[str, list[dict[str, Any]]] | None
    if traversal is not None:
        if state_observers is None or traversal_directory is None:
            raise ValueError("reveal traversal requires observers and an evidence directory")
        traversal_receipts: dict[str, Any] = {}
        diagnostics["traversal"] = {"configuration": traversal, "sides": traversal_receipts}
        # Retain partial samples/action receipts if either side fails.
        geometry_evidence["traversal"] = diagnostics["traversal"]
        selected_impl_ids = set(matches.values()) | {int(c["idx"]) for group in resolved_groups for c in group["impl"]}
        ref_samples, impl_samples = _sample_reveal_traversal(
            {"ref": ref_session, "impl": impl_session},
            {"ref": [str(c["idx"]) for c in ref_candidates], "impl": [str(i) for i in sorted(selected_impl_ids)]},
            state_observers, geometry_evidence, traversal, traversal_directory, qa, traversal_receipts,
        )
        offsets = []  # Real input has its own retained events; native offsets are not a substitute.
    else:
        ref_samples, impl_samples = _sample_reveal_states_pair(
            ref_session, impl_session, offsets, _REVEAL_SAMPLE_JS, impl_sample_js, qa,
            [([str(ref_idx)], [str(impl_idx)]) for ref_idx, impl_idx in matches.items()]
            + [([str(m["idx"]) for m in group["ref"]], [str(m["idx"]) for m in group["impl"]])
               for group in resolved_groups],
        )
    diagnostics.update({
        "requestedScrollOffsets": offsets, "refSamples": ref_samples, "implSamples": impl_samples,
    })

    qa._eval_text(ref_session, _REVEAL_CLEANUP_JS)
    qa._eval_text(impl_session, _TEXT_CLEANUP_JS)
    qa._scroll_to(ref_session, 0)
    qa._scroll_to(impl_session, 0)
    if ref_samples is None:
        return {
            "checked": 0, "matched": 0, "failures": [], "outcomes": [],
            "note": None, "error": "reveal state sample extraction failed on ref",
            "diagnostics": diagnostics,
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
        observation: dict[str, Any] = {}
        if ref_candidate.get("parallaxOnly"):
            status, reason = "routed", "parallax-only motion requires scroll-motion comparison"
        elif not ref_seq or not impl_seq:
            status, reason = "missing", "missing reveal state samples"
        elif traversal is not None:
            status, reason, observation = _traversal_reveal_verdict(ref_seq, impl_seq)
        else:
            status, reason = reveal_verdict(ref_seq, impl_seq)
        outcome = {
            "text": ref_candidate.get("text", ""),
            "reason": reason,
            "candidateId": identity,
            "status": status,
            **({"traversalObservation": observation} if observation else {}),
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
        elif traversal is not None:
            if any(not ref_samples.get(i) for i in ref_ids) or any(not impl_samples.get(i) for i in impl_ids):
                status, reason = "missing", "missing reveal fragment traversal samples"
            else:
                status, reason = _traversal_group_verdict(
                    [ref_samples[i] for i in ref_ids], [impl_samples[i] for i in impl_ids])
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

    if state_observers and checked == 0:
        unresolved.append({"text": "", "reason": "no reference reveal transition measured at sampled states"})
    return {
        "checked": checked,
        "matched": len(matches) + len(resolved_groups),
        "failures": failures,
        "outcomes": outcomes,
        "note": None,
        "unresolved": unresolved,
        "diagnostics": diagnostics,
    }


def _retain_reveal_evidence(
    row: dict[str, Any], out_dir: Path, passes: list[dict[str, Any]]
) -> dict[str, Any]:
    """Keep measured matching inputs out of the report body without changing its verdict."""
    path = out_dir / "reveal-trigger-evidence.json"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schemaVersion": 1, "passes": passes}, indent=2), encoding="utf-8")
    except OSError as exc:
        row["evidenceError"] = f"could not retain reveal evidence: {exc}"
    else:
        row["evidencePath"] = str(path)
    return row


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
    ref_session: str, impl_session: str, motion: dict[str, Any] | None, out_dir: Path, qa: Any,
    *, reveal_state_observers: Any = None, reveal_state_observer_root: Path | None = None,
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
    pass_number = 0

    def measured_pass() -> dict[str, Any]:
        nonlocal pass_number
        pass_number += 1
        if reveal_state_observers is None:
            return _reveal_trigger_pass(ref_session, impl_session, motion, qa)
        receipts: dict[str, Any] = {"ref": {}, "impl": {}}
        try:
            observers = _reveal_observers(reveal_state_observers)
            traversal = _reveal_traversal(reveal_state_observers, reveal_state_observer_root)
            traversal_kwargs: dict[str, Any] = ({"traversal": traversal,
                "traversal_directory": out_dir / f"reveal-traversal-{pass_number}"} if traversal is not None else {})
            result = _reveal_trigger_pass(ref_session, impl_session, motion, qa,
                                         state_observers=observers, state_receipts=receipts,
                                         **traversal_kwargs)
            result.setdefault("diagnostics", {})["stateObservers"] = observers
            if result.get("checked") == 0 and not result.get("error") and not result.get("unresolved"):
                result["unresolved"] = [{
                    "text": "", "reason": "no reference reveal transition measured at sampled states",
                }]
            return result
        except Exception as exc:  # noqa: BLE001 - declared measurement failures remain incomplete
            return {"checked": 0, "matched": 0, "failures": [], "outcomes": [], "note": None,
                    "error": f"reveal state observation failed: {exc}",
                    "diagnostics": {"stateObservers": reveal_state_observers, "geometryEvidence": receipts}}
        finally:
            for session, cleanup in ((ref_session, _REVEAL_CLEANUP_JS), (impl_session, _TEXT_CLEANUP_JS)):
                try:
                    qa._eval_text(session, cleanup)
                except Exception:  # noqa: BLE001 - cleanup cannot turn missing evidence into a pass
                    pass

    first = measured_pass()
    if first.get("error"):
        return _retain_reveal_evidence(
            {"name": "reveal-trigger", "pass": False, "status": "unmeasurable", "detail": first["error"]},
            out_dir, [first],
        )
    if first.get("unresolved") and not first["failures"]:
        first["unresolved"] = _annotate_reveal_text_variance(first["unresolved"], ref_session, qa)
        return _retain_reveal_evidence({
            "name": "reveal-trigger",
            "pass": False,
            "status": "unmeasurable",
            "detail": f"{len(first['unresolved'])} reveal candidate(s) lack unambiguous comparison evidence",
            "checked": first["checked"],
            "failures": [],
            "unresolved": first["unresolved"],
            **unresolved_summary(first["unresolved"]),
        }, out_dir, [first])
    if first["note"] is not None:
        return {"name": "reveal-trigger", "pass": True, "detail": first["note"]}
    if not first["failures"]:
        row = {
            "name": "reveal-trigger",
            "pass": True,
            "detail": f"{first['checked']} matched reveal(s) parity-checked, all pass",
            "checked": first["checked"],
            "failures": [],
        }
        return _retain_reveal_evidence(row, out_dir, [first]) if reveal_state_observers is not None else row

    qa._reload(ref_session)
    qa._reload(impl_session)
    time.sleep(CONFIRM_SETTLE_S)
    second = measured_pass()
    if second.get("error"):
        return _retain_reveal_evidence(
            {"name": "reveal-trigger", "pass": False, "status": "unmeasurable", "detail": second["error"]},
            out_dir, [first, second],
        )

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
        return _retain_reveal_evidence({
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
        }, out_dir, [first, second])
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
    row = {
        "name": "reveal-trigger",
        "pass": ok,
        "detail": detail,
        "checked": checked,
        "failures": confirmed,
    }
    return _retain_reveal_evidence(row, out_dir, [first, second]) if reveal_state_observers is not None else row


# --------------------------------------------------------------------------
# 3. transition-fires — port of transition-fires-check.sh's core "measured
# runtime delta" decision, driven from motion.json's `transitions` list
# instead of transition-spec.json (fast flow has no spec).
# --------------------------------------------------------------------------


def _declared_values(sample: dict[str, Any]) -> dict[str, Any]:
    values = sample.get("_transitionValues")
    return values if isinstance(values, dict) else {}


def _hover_fields(before: dict[str, Any], after: dict[str, Any]) -> tuple[str, ...]:
    return tuple(dict.fromkeys((*HOVER_STYLE_FIELDS, *_declared_values(before), *_declared_values(after))))


def _incomplete_endpoints(before: dict[str, Any], after: dict[str, Any]) -> bool:
    # A property added by :hover may have no pre-hover measurement.
    first, last = _declared_values(before), _declared_values(after)
    return any(first.get(key, before.get(key)) is None or last.get(key, after.get(key)) is None
               for key in first.keys() | last.keys())


def hover_style_changed(
    before: dict[str, Any], after: dict[str, Any], fields: tuple[str, ...] | None = None
) -> bool:
    before_declared, after_declared = _declared_values(before), _declared_values(after)
    comparing_endpoints = fields is not None
    if fields is None:
        fields = _hover_fields(before, after)
    for field in fields:
        b, a = before_declared.get(field, before.get(field)), after_declared.get(field, after.get(field))
        if b is None or a is None:
            if comparing_endpoints and (field in before_declared or field in after_declared):
                return True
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
        elif str(b) != str(a) and not css_color.same_color(str(b), str(a)):
            return True
    return False


def _transition_selector(entry: dict[str, Any]) -> str | None:
    # Recon emits target; older captures used example.
    for key in ("target", "example"):
        selector = entry.get(key)
        if isinstance(selector, str) and selector.strip():
            return selector.strip()
    return None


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
        selector = _transition_selector(entry)
        if selector is None or selector in seen:
            continue
        seen.add(selector)
        targets.append(entry)
        if len(targets) >= max_targets:
            break
    return targets


def transition_fires_result(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep failed actions and unresolved hover states outside acceptance."""
    checked = [e for e in entries if e.get("outcome") in ("pass", "fail")]
    failed = [e for e in checked if e.get("outcome") == "fail"]
    unresolved = [e for e in entries if e.get("outcome") == "unmeasurable"]
    ok = not failed and not unresolved
    if unresolved:
        detail = f"{len(unresolved)} hover comparison(s) unmeasurable; {len(failed)} measured failure(s)"
    elif not checked:
        detail = f"{len(entries)} candidate transition(s), none had a measurable ref-side hover delta to verify"
    elif ok:
        detail = f"{len(checked)} hover transition(s) fire on impl, matching ref"
    else:
        examples = "; ".join(f"{e.get('selector')!r}" for e in failed[:5])
        detail = f"{len(failed)}/{len(checked)} hover transition(s) differ on impl: {examples}"
    row: dict[str, Any] = {"name": "transition-fires", "pass": ok, "detail": detail, "entries": entries}
    if unresolved:
        row["status"] = "unmeasurable"
    elif not checked:
        row["status"] = "not-measured"
    row["coverage"] = {
        "endpointComparisons": len(checked),
        "timingMatched": sum(e.get("coverage", {}).get("timing") == "matched" for e in entries),
        "trajectory": "not-measured",
    }
    row["covers"] = "settled hover endpoints and observed CSS transition timing metadata; no trajectory comparison"
    return row


def _hover_prepare_js(
    selector: str, reference: dict[str, Any] | None = None, *, route: dict[str, Any] | None = None,
) -> str:
    return r"""(async () => {
      const [selector,reference,route] = ARGS;
      if(route && location.href!==route.url)return {status:'unmeasurable',reason:'hover route URL mismatch'};
      // A previous probe may still be returning to the top via a smooth
      // scroller. Select a target only after that independent input is quiet.
      // Keep the two post-selection baselines and native action checks intact.
      const landing=[scrollY];
      if(scrollY!==0 && !route?.phase){
        for(let i=0;i<18;i++){
          await new Promise(resolve=>setTimeout(resolve,100));
          landing.push(scrollY);
          if(landing.length>=4 && landing.slice(-4).every(y=>y===scrollY))break;
        }
        if(!landing.slice(-4).every(y=>y===scrollY))
          return {status:'unmeasurable',reason:'scroll still moving before target selection',landing};
      }
      const marker = 'data-ui-clone-hover-probe';
      const inputMarker = 'data-ui-clone-hover-input';
      for (const attr of [marker,inputMarker]) document.querySelectorAll('['+attr+']').forEach(el => el.removeAttribute(attr));
      const nodes = Array.from(document.querySelectorAll(selector)).filter(n=>!route?.phase || n.closest(route.phase.selector));
      if(route?.phase && nodes.length!==1)return {status:'unmeasurable',reason:'active phase changed'};
      if (!nodes.length) return null;
      const displayHidden = el => {
        for(let n=el;n;n=n.parentElement) if(getComputedStyle(n).display==='none') return true;
        return false;
      };
      if(nodes.every(displayHidden)) return {status:'not-applicable',reason:'all matching targets are display:none at this viewport'};
      const semantic = el => {
        const owner = el.closest('button,a,[role="button"],label') || el;
        return {tag:el.tagName, owner:owner.tagName,
          name:(owner.getAttribute('aria-label') || owner.textContent || (route?.phase && owner.querySelector('img')?.alt) || '').replace(/\s+/g,' ').trim().slice(0,160)};
      };
      const anchor = el => {
        const r=el.getBoundingClientRect();
        if(r.width<2 || r.height<2) return null;
        for(let n=el;n;n=n.parentElement){const s=getComputedStyle(n);
          if(s.display==='none'||s.visibility!=='visible'||Number(s.opacity)<.15) return false;}
        const candidates=reference?.anchor ? [reference.anchor] :
          [[.5,.5],[.2,.5],[.8,.5],[.5,.2],[.5,.8],[.2,.2],[.8,.2],[.2,.8],[.8,.8]];
        return candidates.find(([u,v])=>{
          const x=Math.floor(r.x+r.width*u), y=Math.floor(r.y+r.height*v);
          if(x<0||x>=innerWidth||y<0||y>=innerHeight)return false;
          const hit=document.elementFromPoint(x,y);return !!hit && (el===hit || el.contains(hit));
        });
      };
      const visible = el => !!anchor(el);
      const passive = el => {
        if(!el || !['IMG','VIDEO'].includes(el.tagName) || getComputedStyle(el).pointerEvents!=='none') return null;
        const r=el.getBoundingClientRect(), points=[.2,.5,.8].flatMap(x=>[.2,.5,.8].map(y=>({x:r.x+x*r.width,y:r.y+y*r.height})));
        if(r.width<2||r.height<2||points.some(p=>p.x<0||p.x>=innerWidth||p.y<0||p.y>=innerHeight)) return null;
        if(points.some(p=>{const hit=document.elementFromPoint(p.x,p.y);return el===hit||el.contains(hit);})) return null;
        const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
        const interactive='button,a[href],[role="button"],label';
        let input=hit?.closest(interactive);
        if(route?.foreground){
          const elements=document.querySelectorAll(route.foreground), section=el.closest('section');
          if(input || elements.length!==1 || hit!==elements[0] || el.tagName!=='IMG' ||
             el.getAttribute('alt')!=='' || !el.closest('[aria-hidden="true"]') || el.closest(interactive) ||
             !section || hit.closest('section')!==section || !hit.textContent.trim())return null;
          input=hit;
        }
        if(!input || !visible(input) || input===el || el.contains(input)) return null;
        const identity=semantic(input);
        if(reference && (!reference.passive || ['tag','owner','name'].some(key=>identity[key]!==reference.inputIdentity?.[key]))) return null;
        el.setAttribute(marker,'1');input.setAttribute(inputMarker,'1');
        return {status:'ready',passive:true,index:nodes.indexOf(el),identity:semantic(el),scrollY,
          inputIdentity:identity,anchor:anchor(input),selector:'['+marker+'="1"]',inputSelector:'['+inputMarker+'="1"]'};
      };
      const settle = () => new Promise(resolve => setTimeout(resolve,600));
      // scrollIntoView also scrolls overflow:hidden ancestors. Those offsets
      // can persist at window.scrollY=0 and corrupt later hero screenshots.
      // Preserve each clipped axis while allowing real scroll panels to move.
      const restoredOverflow=[];
      const centerForHover = async node => {
        const clips=[];
        for(let p=node.parentElement;p && p!==document.scrollingElement;p=p.parentElement){
          const cs=getComputedStyle(p);
          const x=cs.overflowX==='hidden', y=cs.overflowY==='hidden';
          if(x||y)clips.push({p,x,y,left:p.scrollLeft,top:p.scrollTop});
        }
        node.scrollIntoView({block:'center',behavior:'instant'});
        for(const {p,x,y,left,top} of clips){
          const dx=x?p.scrollLeft-left:0, dy=y?p.scrollTop-top:0;
          if(!dx && !dy)continue;
          restoredOverflow.push({dx,dy});
          p.scrollTo({left:x?left:p.scrollLeft,top:y?top:p.scrollTop,behavior:'instant'});
          if((x && p.scrollLeft!==left)||(y && p.scrollTop!==top))
            throw Error('clipped ancestor moved during hover preparation');
        }
        await settle();
      };
      const align = async top => {
        for(let attempt=0;attempt<3;attempt++){
          scrollTo({top,behavior:'instant'});await settle();
          if(Math.abs(scrollY-top)<=1) return true;
        }
        return false;
      };
      if(route?.foreground){
        const el=nodes[reference?.index ?? 0];
        if(el && !displayHidden(el)){
          if(reference)await align(reference.scrollY);
          else {await centerForHover(el);}
          const prepared=passive(el);
          if(prepared && (!reference || ['tag','owner','name'].every(k=>prepared.identity[k]===reference.identity[k])))
            return prepared;
        }
        return {status:'unmeasurable',reason:'no verified decorative media beneath the declared foreground'};
      }
      if(route?.owner || route?.control){
        // Measure the subject, but send the pointer to its actual trigger.
        // Allow only an enclosing interactive ancestor or a link in the same navigation.
        const controls=route.control && document.querySelectorAll(route.control);
        const candidates=reference?[nodes[reference.index]]:nodes;
        for(const subject of candidates){
          if(!subject || displayHidden(subject))continue;
          const input=route.owner ? subject.closest(route.owner) : controls.length===1 && controls[0];
          if(!input || subject===input || !input.matches('a,button,[role="button"]'))continue;
          const nav=subject.closest('nav,[role="navigation"]');
          if(route.control && (!nav || nav!==input.closest('nav,[role="navigation"]')))continue;
          if(reference){
            if(!await align(reference.scrollY))break;
          }else if(!visible(input)){
            await centerForHover(input);
          }
          const point=anchor(input);
          if(!point)continue;
          const identity=semantic(subject), inputIdentity=semantic(input);
          if(reference && (!reference.routed || ['tag','owner','name'].some(k=>
              identity[k]!==reference.identity[k] || inputIdentity[k]!==reference.inputIdentity[k])))break;
          subject.setAttribute(marker,'1');input.setAttribute(inputMarker,'1');
          return {status:'ready',routed:true,index:nodes.indexOf(subject),identity,inputIdentity,
            anchor:point,scrollY,selector:'['+marker+'="1"]',inputSelector:'['+inputMarker+'="1"]'};
        }
        return {status:'unmeasurable',reason:'no matching visible hover trigger for subject'};
      }
      const prepareOwner = subject => {
        if(route || !subject || nodes.length!==1 || displayHidden(subject))return null;
        const input=subject.closest('a[href],button,[role="button"]');
        if(!input || input===subject || !visible(input))return null;
        const identity=semantic(subject),inputIdentity=semantic(input),point=anchor(input);
        if(reference && (!reference.automaticOwner || ['tag','owner','name'].some(k=>
            identity[k]!==reference.identity?.[k] || inputIdentity[k]!==reference.inputIdentity?.[k])))return null;
        subject.setAttribute(marker,'1');input.setAttribute(inputMarker,'1');
        return {status:'ready',automaticOwner:true,index:nodes.indexOf(subject),identity,inputIdentity,
          anchor:point,scrollY,selector:'['+marker+'="1"]',inputSelector:'['+inputMarker+'="1"]'};
      };
      if(reference?.automaticOwner){
        await align(reference.scrollY);
        return prepareOwner(nodes[reference.index]) || {status:'unmeasurable',reason:'enclosing hover owner does not match reference'};
      }
      let el, centered=null;
      if(reference){
        el=nodes[reference.index];
        if(!el || ['tag','owner','name'].some(key=>semantic(el)[key]!==reference.identity[key]))
          return {status:'unmeasurable',reason:'no matching hover target identity'};
        // Window scroll alone cannot reveal a clipped control in an
        // overflow panel. Replay the same preparation on its matched node.
        if(reference.centered){
          await centerForHover(el);
          centered=el;
        }
        await align(reference.scrollY);
        if(reference.passive){const prepared=passive(el);if(prepared)return prepared;
          return {status:'unmeasurable',reason:'passive media input route does not match reference'};}
      } else {
        el=nodes.find(visible);
        if(!el){
          const candidate=nodes.find(n=>{const r=n.getBoundingClientRect();return r.width>=2&&r.height>=2;});
          if(candidate){
            await centerForHover(candidate);el=nodes.find(visible);
            if(el===candidate)centered=candidate;
            if(!el){for(const node of nodes){const prepared=passive(node);if(prepared)return prepared;}}}
        }
        if(!el){
          const end=Math.max(0,document.documentElement.scrollHeight-innerHeight);
          for(const fraction of [0,.2,.4,.6,.8,1]){
            scrollTo({top:end*fraction,behavior:'instant'});await settle();el=nodes.find(visible);if(el)break;
          }
        }
      }
      if(!el || !visible(el)){const prepared=prepareOwner(nodes[0]);if(prepared)return prepared;}
      // A custom cursor follows the pointer in a fixed layer that the pointer passes through, so no hover can start on it.
      // A closed menu can be such a layer too, but it holds controls.
      const passesThrough = node => {
        const controls='a[href],button,[role="button"],summary';
        if(node.closest(controls))return false;
        for(let n=node;n && getComputedStyle(n).pointerEvents==='none';n=n.parentElement)
          if(getComputedStyle(n).position==='fixed')return !n.querySelector(controls);
        return false;
      };
      if(!reference && !el && nodes.length && nodes.every(passesThrough))
        return {status:'not-applicable',reason:'every match lies in a fixed layer that the pointer passes through'};
      // No pointer reaches a decorative drawing that lets it pass, unless the hover of an element around it styles it.
      const styledByHover = node => {
        const reaches = rules => [...rules].some(rule => {
          if(rule.selectorText?.includes(':hover')){
            if(rule.parentRule?.selectorText || rule.cssRules?.length)return true;
            if(node.matches(rule.selectorText.replaceAll(':hover',':is(*)')))return true;
          }
          return !!rule.cssRules && reaches(rule.cssRules);
        });
        try{return [...document.styleSheets,...(document.adoptedStyleSheets||[])].some(sheet=>reaches(sheet.cssRules));}
        catch(_){return true;}
      };
      if(!reference && !el && nodes.length && nodes.every(node=>node.tagName==='CANVAS'
          && getComputedStyle(node).pointerEvents==='none' && !node.closest('a[href],button,[role="button"],summary')
          && !styledByHover(node)))
        return {status:'not-applicable',reason:'the pointer passes through every matching canvas and no hover rule styles it'};
      if(!el || !visible(el)) return {status:'unmeasurable',reason:'no visible hittable hover target',
        candidates:nodes.slice(0,12).map(node=>{
          const r=node.getBoundingClientRect(),s=getComputedStyle(node);
          const owner=node.closest('a[href],button,[role="button"],summary');
          const hidden=displayHidden(node);
          return {identity:semantic(node),bounds:[r.x,r.y,r.width,r.height],
            displayHidden:hidden,visibility:s.visibility,opacity:s.opacity,pointerEvents:s.pointerEvents,
            hasInteractiveOwner:!!owner,
            category:hidden?'hidden':s.visibility!=='visible'||Number(s.opacity)<.15?'invisible':
              r.width<2||r.height<2?'zero-area':s.pointerEvents==='none'?'pointer-transparent':
              r.bottom<0||r.top>=innerHeight||r.right<0||r.left>=innerWidth?'outside-viewport':'covered'};
        })};
      const bounds=el.getBoundingClientRect();
      const locationAfterCentering=centered===el ? [bounds.x,bounds.y] : null;
      if(reference?.centered && reference.centered.some((v,i)=>Math.abs(v-locationAfterCentering[i])>2))
        return {status:'unmeasurable',reason:'centered hover target positions differ'};
      el.setAttribute(marker,'1');
      return {status:'ready',anchor:anchor(el),index:nodes.indexOf(el),identity:semantic(el),scrollY,landing,
        centered:locationAfterCentering,restoredOverflow,
        selector:'['+marker+'="1"]'};
    })()""".replace("ARGS", json.dumps([selector, reference, route]), 1)


def _hover_style_js(
    selector: str, input_selector: str | None = None, anchor: list[float] | None = None,
    phase: str | None = None, timing_phase: str = "baseline",
) -> str:
    sel = json.dumps(selector)
    fields = ", ".join(f"{f}: cs.{f}" for f in HOVER_STYLE_FIELDS)
    input_sel = json.dumps(input_selector or selector)
    return (
        # A finished transition can be visible before its transitionrun event is
        # delivered. Read only after a frame, or ask the caller to read again.
        "(async () => { const framed=await new Promise(done=>{"
        "requestAnimationFrame(()=>setTimeout(()=>done(true)));setTimeout(()=>done(false),250);});"
        f" const el = document.querySelector({sel}); if (!el) return null;"
        f" const input = document.querySelector({input_sel}); if (!input) return null;"
        f" const phase={json.dumps(phase)}; if(phase && !el.closest(phase)) return null;"
        " const cs = getComputedStyle(el), r=input.getBoundingClientRect(), sr=el.getBoundingClientRect();"
        " const points=[.2,.5,.8].flatMap(x=>[.2,.5,.8].map(y=>({x:sr.x+x*sr.width,y:sr.y+y*sr.height})));"
        " const valid=points.filter(p=>p.x>=0&&p.x<innerWidth&&p.y>=0&&p.y<innerHeight);"
        " const hits=valid.filter(p=>{const h=document.elementFromPoint(p.x,p.y);return h===el||el.contains(h);});"
        f" const [u,v]={json.dumps(anchor or [0.5, 0.5])};"
        " const x=Math.floor(r.x+r.width*u),y=Math.floor(r.y+r.height*v),hit=document.elementFromPoint(x,y);"
        " const transitioning=!framed || [el,input].some(node=>node.getAnimations().some(a=>"
        " a instanceof CSSTransition && (a.pending || a.playState==='running')));"
        " let observer=window.__uiCloneHoverTiming;"
        " if(!observer || observer.el!==el){"
        "  if(observer)document.removeEventListener('transitionrun',observer.handler,true);"
        "  observer={el,stage:'baseline',enter:[],exit:[]};"
        "  observer.handler=e=>{if(e.target!==el || e.pseudoElement || !['enter','exit'].includes(observer.stage))return;"
        "   for(const a of e.animation?[e.animation]:el.getAnimations())if(a instanceof CSSTransition && a.transitionProperty===e.propertyName){"
        "    const t=a.effect.getTiming();observer[observer.stage].push({property:a.transitionProperty,"
        "     duration:t.duration,delay:t.delay,easing:t.easing,keyframeEasing:a.effect.getKeyframes().map(k=>k.easing)});"
        "   }};window.__uiCloneHoverTiming=observer;document.addEventListener('transitionrun',observer.handler,true);"
        " }"
        f" if(!transitioning)observer.stage={json.dumps(timing_phase)};"
        " const declared=typeof cs.transitionProperty==='string'?cs.transitionProperty.split(',').map(p=>p.trim()):[];"
        # Bound the extra reads for transition:all. The initial CSS duration is zero.
        " if(declared.includes('all') && cs.transitionDuration.split(',').some(d=>parseFloat(d)>0))"
        "  declared.push('height','width','max-height','max-width','font-size','line-height','letter-spacing',"
        "   'fill','stroke','stroke-width','border-radius','clip-path','translate','scale','rotate');"
        " const transitionValues=Object.fromEntries(declared.filter(p=>p && p!=='all' && p!=='none')"
        "  .map(p=>[p,cs.getPropertyValue(p)]));"
        f" return JSON.stringify({{ {fields}, _transitionValues:transitionValues, _timing:{{enter:observer.enter,exit:observer.exit}}, _subject:{{pointerEvents:cs.pointerEvents,hover:el.matches(':hover'),"
        "sampleCount:valid.length,hitCount:hits.length}, _probe:{scrollY,hover:input.matches(':hover'),"
        "hit:input===hit||input.contains(hit),point:[x,y],transitioning,rect:[r.x,r.y,r.width,r.height]}}); })()"
    )


def _hover_unmeasurable(reason: str, receipts: dict[str, Any]) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    return False, {"_hover": {"status": "unmeasurable", "reason": reason, **receipts}}, {}


def _measure_hover_delta(
    session: str, selector: str, qa: Any, *, reference: dict[str, Any] | None = None,
    route: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any], dict[str, Any]] | None:
    """Measure one hittable target after scrolling, retaining native action receipts."""
    receipts: dict[str, Any] = {"actions": []}

    def action(*args: str) -> bool:
        result = qa._run_agent_browser(["agent-browser", "--session", session, *args])
        receipt = {"command": list(args), "returncode": result.returncode,
                   "stderr": str(result.stderr or "")[:500]}
        receipts["actions"].append(receipt)
        return bool(result.returncode == 0)

    if not action("mouse", "move", "-1", "-1"):
        return _hover_unmeasurable("could not reset pointer", receipts)
    from ui_clone.fast import hover_routes

    phase = (route or {}).get("phase")
    if route and phase:
        # An unsuccessful target search may have scrolled only the reference.
        # Start both independent phase observers from the same viewport.
        qa._scroll_to(session, 0)
        receipts["phase"] = hover_routes.await_phase(qa, session, selector, route)
    target = qa._unwrap_eval_json(qa._eval_text(session, _hover_prepare_js(selector, reference, route=route)))
    if target is None:
        return None
    if isinstance(target, dict) and target.get("status") == "not-applicable":
        return False, {"_hover": {**target, **receipts}}, {}
    if not isinstance(target, dict) or target.get("status") != "ready":
        receipts["preparation"] = target
        reason = target.get("reason", "target preparation failed") if isinstance(target, dict) else "target preparation failed"
        return _hover_unmeasurable(str(reason), receipts)
    resolved = target["selector"]

    def snapshot(timing_phase: str = "baseline") -> dict[str, Any] | None:
        script = _hover_style_js(resolved, target.get("inputSelector"), target.get("anchor"),
                                 phase["selector"] if phase else None, timing_phase)
        for attempt in range(13):
            if attempt:
                time.sleep(0.12)
            value = qa._unwrap_eval_json(qa._eval_text(session, script))
            if not isinstance(value, dict):
                return None
            probe = value.get("_probe")
            if not isinstance(probe, dict) or not probe.get("transitioning"):
                return value
            receipts.setdefault("inFlight", []).append(value)
        raise TimeoutError("CSS transition did not settle")

    hovered = False
    reset_pointer = False
    try:
        time.sleep(HOVER_SETTLE_S)
        initial = snapshot()
        time.sleep(HOVER_SETTLE_S)
        before = snapshot("enter")
        receipts.update(target=target, initial=initial, before=before)
        if not initial or not before or not isinstance(before.get("_probe"), dict):
            return _hover_unmeasurable("missing settled baseline receipt", receipts)
        probe = before["_probe"]
        if not probe.get("hit") or probe.get("hover"):
            return _hover_unmeasurable("baseline target is covered or already hovered", receipts)
        if initial.get("_probe", {}).get("scrollY") != probe.get("scrollY") or hover_style_changed(initial, before):
            return _hover_unmeasurable("baseline changes without hover", receipts)
        if reference is not None and abs(float(probe["scrollY"]) - float(reference["scrollY"])) > 1:
            return _hover_unmeasurable("implementation scroll does not match reference", receipts)
        hovered = True
        # Locator hover can scroll even a fixed control. Use the very point
        # checked by elementFromPoint instead of asking it to align the node.
        point = probe.get("point")
        command = (["mouse", "move", str(point[0]), str(point[1])] if point
                   else ["hover", target.get("inputSelector", resolved)])
        if not action(*command):
            return _hover_unmeasurable("native hover action failed", receipts)
        if route and route.get("foreground"):
            window = hover_routes.observe_background(qa, session, target, HOVER_STYLE_FIELDS,
                                                      route["phase"]["settleMs"])
            receipts["foregroundWindow"] = window
            if (window.get("hover") is not True or window.get("samples", 0) < 2
                    or window.get("transition") is not False or window.get("changed") is not False):
                return _hover_unmeasurable("decorative background changed or lost hover", receipts)
        else:
            time.sleep(HOVER_SETTLE_S)
        after = snapshot("exit")
        receipts["after"] = after
        if not after or not isinstance(after.get("_probe"), dict):
            return _hover_unmeasurable("missing hover receipt", receipts)
        after_probe = after["_probe"]
        if not after_probe.get("hover") or not after_probe.get("hit"):
            return _hover_unmeasurable("pointer did not reach target", receipts)
        if probe["scrollY"] != after_probe.get("scrollY"):
            return _hover_unmeasurable("scroll changed during hover", receipts)
        if not action("mouse", "move", "-1", "-1"):
            return _hover_unmeasurable("could not reset hovered target", receipts)
        reset_pointer = True
        time.sleep(HOVER_SETTLE_S)
        reset = snapshot("done")
        receipts["reset"] = reset
        if not reset or reset.get("_probe", {}).get("hover") or hover_style_changed(before, reset):
            return _hover_unmeasurable("hover state did not reset", receipts)
        if target.get("passive"):
            for state in (initial, before, after, reset):
                subject = state.get("_subject", {})
                if subject != {"pointerEvents": "none", "hover": False, "sampleCount": 9, "hitCount": 0}:
                    return _hover_unmeasurable("passive media hit-test evidence is incomplete", receipts)
        receipts["timing"] = reset.get("_timing", {"enter": [], "exit": []})
        before = dict(before)
        before["_hover"] = {**target, **receipts, "status": "measured"}
        return hover_style_changed(before, after), before, after
    except TimeoutError as exc:
        return _hover_unmeasurable(str(exc), receipts)
    finally:
        if hovered and not reset_pointer:
            action("mouse", "move", "-1", "-1")
        qa._eval_text(session, "(() => {const o=window.__uiCloneHoverTiming;"
                      "if(o)document.removeEventListener('transitionrun',o.handler,true);delete window.__uiCloneHoverTiming;"
                      "for(const attr of ['data-ui-clone-hover-probe','data-ui-clone-hover-input'])"
                      "document.querySelectorAll('['+attr+']').forEach(el=>el.removeAttribute(attr));return true;})()")


def _run_transition_fires(
    ref_session: str, impl_session: str, motion: dict[str, Any] | None, qa: Any
) -> dict[str, Any]:
    transitions = (motion or {}).get("transitions")
    if not isinstance(transitions, list) or not transitions:
        return {"name": "transition-fires", "pass": True, "detail": "no CSS transitions recorded on ref", "entries": []}

    from ui_clone.fast import hover_routes

    targets = select_transition_targets(transitions)
    plan = hover_routes.load([str(_transition_selector(t)) for t in targets])
    entries: list[dict[str, Any]] = []
    for target in targets:
        selector = str(_transition_selector(target))
        entry: dict[str, Any] = {"selector": selector, "property": target.get("property")}
        entries.append(entry)
        route = plan["routes"].get(selector) if plan else None
        if not route or not plan:
            _observe_transition(entry, ref_session, impl_session, qa)
            continue
        actions: list[dict[str, Any]] = []
        urls = plan["urls"]
        entry["route"] = {"urls": urls, "configuration": route, "actions": actions}
        sessions = (ref_session, impl_session)
        try:
            if "before" in route:
                hover_routes.apply(qa, sessions, urls, route["before"], actions)
            try:
                _observe_transition(entry, ref_session, impl_session, qa)
            finally:
                if "after" in route:
                    hover_routes.apply(qa, sessions, urls, route["after"], actions)
        except ValueError as exc:
            entry.update(outcome="unmeasurable", reason=str(exc))
    return transition_fires_result(entries)


def _compare_hover_timing(reference: Any, implementation: Any) -> dict[str, Any]:
    """Compare fired transition metadata without claiming intermediate-pixel parity."""
    ref = reference.get("timing", {}) if isinstance(reference, dict) else {}
    impl = implementation.get("timing", {}) if isinstance(implementation, dict) else {}
    differences: list[str] = []
    observed = False
    directions: dict[str, str] = {}
    for direction in ("enter", "exit"):
        expected = ref.get(direction, []) if isinstance(ref, dict) else []
        actual = impl.get(direction, []) if isinstance(impl, dict) else []
        directions[direction] = "matched" if expected and actual else "not-measured"
        if expected or actual:
            observed = True
            # Events for different properties can be delivered in any order.
            ordered_expected = sorted(json.dumps(e, sort_keys=True) for e in expected)
            ordered_actual = sorted(json.dumps(e, sort_keys=True) for e in actual)
            if ordered_expected != ordered_actual:
                differences.append(direction)
                directions[direction] = "fail"
    complete = all(value == "matched" for value in directions.values())
    return {"status": "fail" if differences else "matched" if complete else "partial" if observed else "not-measured",
            "reference": ref, "implementation": impl, "directions": directions, "differentDirections": differences,
            "covers": "observed CSS timing metadata only"}


def _hover_disclosure(qa: Any, session: str, selector: str) -> dict[str, Any] | None:
    """Observe a hidden subject group belonging to one closed local disclosure."""
    script = r"""(() => {
      const nodes=[...document.querySelectorAll(SELECTOR)];
      if(!nodes.length || nodes.length>200)return null;
      const controls=[...document.querySelectorAll('[aria-controls]')];
      const panelFor=target=>{
        for(let e=target;e;e=e.parentElement){
          if(e.id && controls.some(c=>c.getAttribute('aria-controls')===e.id))return e;
        }
        return null;
      };
      const panel=panelFor(nodes[0]);
      if(!panel || nodes.some(node=>panelFor(node)!==panel))return null;
      const hidden=e=>{
        const r=e.getBoundingClientRect();
        if(r.width<2||r.height<2)return true;
        for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);
          if(s.display==='none'||s.visibility!=='visible'||Number(s.opacity)<.15)return true;}
        return false;
      };
      if(nodes.some(node=>!hidden(node)))return null;
      const matches=controls.filter(e=>e.getAttribute('aria-controls')===panel.id);
      if(matches.length!==1)return null;
      const control=matches[0];
      if(control.tagName!=='BUTTON'||control.disabled||control.form||control.hasAttribute('formaction')||control.hasAttribute('formmethod')||
         control.hasAttribute('form')||control.type!=='button'||control.getAttribute('aria-expanded')!=='false'||hidden(control))return null;
      const name=(control.getAttribute('aria-label')||control.textContent||'').replace(/\s+/g,' ').trim();
      if(!name||name.length>160)return null;
      const r=control.getBoundingClientRect(),x=Math.floor(r.x+r.width/2),y=Math.floor(r.y+r.height/2);
      // Offscreen controls are observed here. Paired opt-in preparation must
      // scroll and hit-test them again before any native click is attempted.
      if(x>=0&&y>=0&&x<innerWidth&&y<innerHeight){
        const hit=document.elementFromPoint(x,y);
        if(!hit||hit.closest('button')!==control)return null;
      }
      const id=JSON.stringify(panel.id);
      const button='button[aria-controls='+id+']',panelSelector='[id='+id+']';
      if(document.querySelectorAll(panelSelector).length!==1)return null;
      return {url:location.href,selector:button,panel:panelSelector,name};
    })()""".replace("SELECTOR", json.dumps(selector), 1)
    value = qa._unwrap_eval_json(qa._eval_text(session, script))
    fields = ("url", "selector", "panel", "name")
    if not isinstance(value, dict) or set(value) != set(fields) or not all(
        isinstance(value.get(k), str) and value[k] for k in fields
    ):
        return None
    return value


def _observe_disclosed_transition(
    entry: dict[str, Any], ref_session: str, impl_session: str, qa: Any,
) -> bool:
    """Use matching observed aria-controls relationships and paired native actions."""
    from ui_clone.fast import hover_routes

    reference = _hover_disclosure(qa, ref_session, entry["selector"])
    if reference is None:
        return False
    implementation = _hover_disclosure(qa, impl_session, entry["selector"])
    entry["discovery"] = {"reference": reference, "implementation": implementation,
                          "kind": "aria-controls-disclosure",
                          "actionsEnabled": os.environ.get("UI_CLONE_DISCOVER_DISCLOSURES") == "1"}
    if os.environ.get("UI_CLONE_DISCOVER_DISCLOSURES") != "1":
        entry.update(outcome="unmeasurable", reason="hidden target requires a native disclosure action; discovery actions are disabled")
        return True
    if implementation is None or any(reference[k] != implementation[k] for k in ("selector", "panel", "name")):
        entry.update(outcome="unmeasurable", reason="reference disclosure has no matching closed implementation control")
        return True
    urls = [reference["url"], implementation["url"]]
    step: dict[str, Any] = {key: reference[key] for key in ("selector", "panel", "name")}
    step["_discovered"] = True
    route = {"before": {"action": "open", **step}, "after": {"action": "close", **step}}
    actions: list[dict[str, Any]] = []
    entry["route"] = {"urls": urls, "configuration": route, "actions": actions, "discovered": True}
    opened = False
    try:
        hover_routes.apply(qa, (ref_session, impl_session), urls, route["before"], actions)
        opened = True
        if actions and "closeName" in actions[-1]:
            # Use the paired expanded label only for this same observed disclosure.
            route["after"].update(name=actions[-1]["closeName"], _closedName=step["name"])
        _observe_transition(entry, ref_session, impl_session, qa)
    except ValueError as exc:
        entry.update(outcome="unmeasurable", reason=str(exc))
        if not opened:
            entry["restoration"] = {"status": "unmeasurable", "reason": "disclosure opening did not complete; inspect native action receipts before further input"}
    finally:
        if opened:
            try:
                hover_routes.apply(qa, (ref_session, impl_session), urls, route["after"], actions)
            except ValueError as exc:
                entry.update(outcome="unmeasurable", reason=str(exc))
                entry["restoration"] = {"status": "unmeasurable", "reason": str(exc)}
    return True


def _observe_transition(entry: dict[str, Any], ref_session: str, impl_session: str, qa: Any) -> None:
    selector = entry["selector"]
    config = entry.get("route")
    ref_options = {"route": {**config["configuration"], "url": config["urls"][0]}} if config else {}
    impl_options = {"route": {**config["configuration"], "url": config["urls"][1]}} if config else {}
    phased = config and "phase" in config["configuration"]
    if phased:
        # Each browser takes its own first declared natural edge. Serial replay
        # could miss a whole rotation. Compare both input receipts below.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2) as pool:
            ref_future = pool.submit(_measure_hover_delta, ref_session, selector, qa, **ref_options)
            impl_future = pool.submit(_measure_hover_delta, impl_session, selector, qa, **impl_options)
            ref_measurement, impl_measurement = ref_future.result(), impl_future.result()
    else:
        ref_measurement = _measure_hover_delta(ref_session, selector, qa, **ref_options)
    if ref_measurement is None:
        entry.update(outcome="unmeasurable" if ref_options else "unmatched", reason="selector not found on ref")
        return
    ref_fired, ref_before, ref_after = ref_measurement
    ref_receipt = ref_before.get("_hover")
    entry["reference"] = {"before": ref_before, "after": ref_after}
    if (not config and isinstance(ref_receipt, dict)
            and ref_receipt.get("status") in ("unmeasurable", "not-applicable")
            and _observe_disclosed_transition(entry, ref_session, impl_session, qa)):
        return
    if isinstance(ref_receipt, dict) and ref_receipt.get("status") == "unmeasurable":
        entry.update(outcome="unmeasurable", reason=ref_receipt["reason"])
        return
    if isinstance(ref_receipt, dict) and ref_receipt.get("status") == "not-applicable":
        entry.update(outcome="unmeasurable" if ref_options else "skip", reason=ref_receipt["reason"])
        return
    if _incomplete_endpoints(ref_before, ref_after):
        entry.update(outcome="unmeasurable", reason="missing reference transition endpoint")
        return
    if not ref_fired and not ref_options and not (isinstance(ref_receipt, dict) and ref_receipt.get("passive")):
        entry.update(outcome="skip", reason="no measurable ref-side hover delta")
        return
    if not phased:
        impl_measurement = (_measure_hover_delta(impl_session, selector, qa, reference=ref_receipt, **impl_options)
                            if isinstance(ref_receipt, dict) else _measure_hover_delta(impl_session, selector, qa))
    if impl_measurement is None:
        entry.update(outcome="fail", reason="selector not found on impl")
        return
    impl_fired, impl_before, impl_after = impl_measurement
    entry["implementation"] = {"before": impl_before, "after": impl_after}
    impl_receipt = impl_before.get("_hover", {})
    if impl_receipt.get("status") == "unmeasurable":
        entry.update(outcome="unmeasurable", reason=impl_receipt["reason"])
        return
    if _incomplete_endpoints(impl_before, impl_after):
        entry.update(outcome="unmeasurable", reason="missing implementation transition endpoint")
        return
    if phased:
        keys = ("identity", "inputIdentity", "anchor", "scrollY", "passive")
        if (not isinstance(ref_receipt, dict) or not ref_receipt.get("phase") or not impl_receipt.get("phase")
                or any(ref_receipt.get(k) != impl_receipt.get(k) for k in keys)
                or any(ref_receipt.get("foregroundWindow", {}).get(k) != impl_receipt.get("foregroundWindow", {}).get(k)
                       for k in ("duration", "delay", "windowMs"))):
            entry.update(outcome="unmeasurable", reason="different targets at the requested phase")
            return
    if isinstance(ref_receipt, dict) and ref_receipt.get("passive") and not ref_fired:
        if ref_options and hover_style_changed(ref_before, impl_before):
            entry.update(outcome="unmeasurable", reason="different passive media phases")
        elif impl_receipt.get("passive") and not impl_fired:
            entry.update(outcome="skip", reason="paired passive media is unchanged under native hover of its hit-tested control")
        else:
            entry.update(outcome="fail", reason="passive media behavior differs from reference")
        return
    if ref_options and not ref_fired:
        if config and config["configuration"].get("control"):
            entry.update(outcome="unmeasurable", reason="navigation control did not trigger a reference change")
        elif impl_receipt.get("status") != "measured":
            entry.update(outcome="unmeasurable", reason="missing paired hover receipt")
        elif impl_fired or hover_style_changed(ref_before, impl_before) or hover_style_changed(ref_after, impl_after):
            entry.update(outcome="fail", reason="paired hover baseline or response differs")
        else:
            entry.update(outcome="skip", reason="both targets unchanged under the paired input")
        return
    changed_fields = tuple(f for f in _hover_fields(ref_before, ref_after)
                          if hover_style_changed(ref_before, ref_after, (f,)))
    matching = not (hover_style_changed(ref_before, impl_before, changed_fields)
                    or hover_style_changed(ref_after, impl_after, changed_fields))
    timing = _compare_hover_timing(ref_receipt, impl_receipt)
    entry["timing"] = timing
    entry["coverage"] = {"endpoints": bool(impl_fired and matching),
                         "timing": timing["status"], "trajectory": "not-measured"}
    entry["outcome"] = "pass" if impl_fired and matching and timing["status"] != "fail" else "fail"
    if not impl_fired:
        entry["reason"] = "ref shows a measured hover delta; impl does not"
    elif not matching:
        entry["reason"] = "measured hover values differ from reference"
    elif timing["status"] == "fail":
        entry["reason"] = "observed CSS transition timing differs from reference"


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
    reveal_state_observers: Any = None,
    reveal_state_observer_root: Path | None = None,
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
        rows.append(_run_reveal_trigger(ref_session, impl_session, motion, out_dir, _qa,
                    **({"reveal_state_observers": reveal_state_observers,
                        **({"reveal_state_observer_root": reveal_state_observer_root} if reveal_state_observer_root is not None else {})}
                       if reveal_state_observers is not None else {})))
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
