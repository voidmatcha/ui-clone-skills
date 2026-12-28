"""ui_clone.fast.qa_reveal_match — Fast QA motion: pair reveal candidates between the two pages by text, and judge them.

Nothing here talks to a browser.
"""

from __future__ import annotations

import itertools
import math
import re
from typing import Any

MAX_SCROLL_STEPS = 12
MAX_TEXT_CANDIDATES = 800
HIDDEN_OPACITY_THRESHOLD = 0.15

IDENTITY_TRANSFORMS = {
    "",
    "none",
    "matrix(1,0,0,1,0,0)",
    "matrix(1, 0, 0, 1, 0, 0)",
    "matrix3d(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)",
}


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


def pair_text(text: str | None) -> str:
    """The text by which two elements are paired. A time of day differs between two visits, so it counts as one word."""
    return re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]\.?m\b\.?)?", "<time>", normalize_text(text))


# --------------------------------------------------------------------------
# 2. reveal-trigger — port of reveal-trigger-check.sh + scroll-state-machine-
# check.sh's "hidden becomes visible on scroll" shape.
# --------------------------------------------------------------------------


def scroll_offsets(doc_height: float, viewport_height: int, max_steps: int = MAX_SCROLL_STEPS) -> list[int]:
    """Evenly spaced scroll offsets covering the document, capped to
    ``max_steps`` so a very tall page does not blow the QA time budget. The
    document end is always the last one, past the cap when needed: text near the
    bottom can start its reveal only there."""
    total = max(int(doc_height), 0)
    if total <= viewport_height:
        return [0]
    step = max(viewport_height, -(-total // max_steps))  # ceil division
    offsets = list(range(0, total, step))
    return [*offsets, total]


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
    Without such evidence, only an equal full DOM path together with an equal
    tag, position and size breaks a tie. Anything less stays unresolved.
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

    def same_element(ref: dict[str, Any], pool: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The one candidate with the same full DOM path, tag, position and size, if only this reference has them too."""
        def identity(candidate: dict[str, Any]) -> tuple[Any, ...] | None:
            path, tag, box = candidate.get("signature"), _candidate_tag(candidate), geometry(candidate)
            return (path, tag, box) if isinstance(path, str) and path.startswith("html") and tag and box else None

        wanted = identity(ref)
        if wanted is None or sum(identity(candidate) == wanted for candidate in ref_candidates) != 1:
            return None
        twins = [impl for impl in pool if identity(impl) == wanted]
        return twins[0] if len(twins) == 1 else None

    def same_depth(ref: dict[str, Any], best: list[dict[str, Any]], best_score: tuple[int, float, int, int]) -> dict[str, Any] | None:
        """Pair a wrapper with the wrapper and its child with the child, when both pages nest equally many of them."""
        text = pair_text(ref.get("text"))
        rivals = [candidate for candidate in ref_candidates
                  if pair_text(candidate.get("text")) == text and all(
                      compatible(candidate, impl) and score(candidate, impl) == best_score for impl in best)]

        def chain(candidates: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
            ordered = sorted(candidates, key=lambda candidate: len(str(candidate.get("signature") or "")))
            paths = [str(candidate.get("signature") or "") for candidate in ordered]
            nested = paths[0].startswith("html") and all(
                inner.startswith(f"{outer}>") for outer, inner in itertools.pairwise(paths))
            return ordered if nested else None

        left, right = (chain(rivals) if len(rivals) == len(best) else None), chain(best)
        return right[left.index(ref)] if left and right else None

    choices: dict[int, tuple[int, tuple[int, float, int, int]]] = {}
    for ref in ref_candidates:
        text = pair_text(ref.get("text"))
        pool = [
            impl
            for impl in impl_candidates
            if text and pair_text(impl.get("text")) == text and compatible(ref, impl)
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
                              if pair_text(candidate.get("text")) == text
                              and compatible(candidate, exact[0])
                              and _candidate_tag(candidate) == _candidate_tag(exact[0])
                              and geometry(candidate) == geometry(exact[0])]
                if len(reciprocal) == 1:
                    best = exact
        if len(best) > 1:
            twin = same_element(ref, best)
            if twin is None:
                twin = same_depth(ref, best, best_score)
            best = [twin] if twin is not None else best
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
        # A large parent also holds text that never hides. Look at the fragments' own words when the clone has them all.
        words = {normalize_text(m.get("text")) for m in members}
        named = [c for c in fragments if normalize_text(c.get("text")) in words]
        if words <= {normalize_text(c.get("text")) for c in named}:
            fragments = named
        if not fragments and not inventory_complete and len(impl_candidates) >= MAX_TEXT_CANDIDATES:
            unresolved.append(_group_unresolved(parent, members, "clone candidate list was cut off before the matched paragraph's fragments"))
            continue
        resolved.append({"parent": parent, "ref": members, "impl_parent": impl_parent, "impl": fragments or [impl_parent]})
    return resolved, unresolved


def match_repeats(
    ref_candidates: list[dict[str, Any]], impl_candidates: list[dict[str, Any]], matches: dict[int, int],
) -> dict[int, int]:
    """Pair the copies of one text, as in a marquee, when they are laid out alike on both pages.

    Compare copies within one semantic context. Both pages must have the same number
    of copies with the same tag, sizes and steps. The whole row may have moved.
    """
    def copies(candidates: list[dict[str, Any]], taken: set[int]) -> dict[tuple[str, ...], list[dict[str, Any]]]:
        groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
        for candidate in sorted(candidates, key=lambda c: int(c["idx"])):
            if int(candidate["idx"]) in taken:
                continue
            key = (pair_text(candidate.get("text")), _candidate_tag(candidate),
                   normalize_text(candidate.get("sectionKey")), normalize_text(candidate.get("sectionHeading")),
                   normalize_text(candidate.get("articleHeading")))
            groups.setdefault(key, []).append(candidate)
        return groups

    def distinct_boxes(row: list[dict[str, Any]]) -> bool:
        # Dropping an unreadable copy before counting could make unequal inventories match.
        for c in row:
            if not all(type(c.get(k)) in (int, float) and math.isfinite(c[k]) for k in ("x", "y", "w", "h")):
                return False
            if c["w"] <= 0 or c["h"] <= 0:
                return False
        return len({(c["x"], c["y"]) for c in row}) == len(row)

    def layout(row: list[dict[str, Any]]) -> list[float]:
        return [float(c[size]) for c in row for size in ("w", "h")] + [
            float(b[axis]) - float(a[axis]) for a, b in zip(row, row[1:], strict=False) for axis in ("x", "y")]

    theirs = copies(impl_candidates, set(matches.values()))
    found: dict[int, int] = {}
    for key, row in copies(ref_candidates, set(matches)).items():
        twin = theirs.get(key, [])
        if (key[0] and key[1] and len(row) == len(twin) > 1 and distinct_boxes(row) and distinct_boxes(twin)
                and all(abs(a - b) <= 2 for a, b in zip(layout(row), layout(twin), strict=True))):
            found.update({int(a["idx"]): int(b["idx"]) for a, b in zip(row, twin, strict=True)})
    return found


def match_split_words(
    ref_candidates: list[dict[str, Any]], impl_candidates: list[dict[str, Any]], matches: dict[int, int],
) -> dict[int, int]:
    """Pair a repeated split word with the same occurrence of it in the clone's identical paragraph.

    The paragraph must match unambiguously and hold the word equally often on both pages. Each word keeps
    its own reveal verdict. Anything else stays unmatched.
    """
    taken = set(matches.values())
    found: dict[int, int] = {}
    for ref in ref_candidates:
        ordinal, count = ref.get("wordOrdinal"), ref.get("wordCount")
        if int(ref["idx"]) in matches or not ref.get("wordParentText"):
            continue
        if type(ordinal) is not int or type(count) is not int or not 0 <= ordinal < count:
            continue
        paragraph = {"idx": -1, "text": ref["wordParentText"], "articleHeading": ref.get("articleHeading"),
                     "sectionKey": ref.get("sectionKey"), "sectionHeading": ref.get("sectionHeading"),
                     "w": ref.get("wordParentW"), "h": ref.get("wordParentH")}
        parent_idx = match_reveal_by_text([paragraph], impl_candidates).get(-1)
        parent = next((c for c in impl_candidates if int(c["idx"]) == parent_idx), None)
        if parent is None or not parent.get("signature"):
            continue
        inside = [c for c in impl_candidates if str(c.get("signature") or "").startswith(f"{parent['signature']}>")]
        same = [c for c in inside if normalize_text(c.get("text")) == normalize_text(ref.get("text"))
                and not any(str(o.get("signature")).startswith(f"{c['signature']}>") for o in inside)]
        if len(same) != count:
            continue
        target = int(sorted(same, key=lambda c: int(c["idx"]))[ordinal]["idx"])
        if target not in taken:
            found[int(ref["idx"])] = target
            taken.add(target)
    return found


def _complete_sample(sample: dict[str, Any]) -> bool:
    if not isinstance(sample, dict):
        return False
    opacity, transform = sample.get("opacity"), sample.get("transform")
    return (isinstance(opacity, int | float) and not isinstance(opacity, bool) and 0 <= opacity <= 1
            and isinstance(transform, str) and bool(transform.strip()))


def aggregate_group_samples(sequences: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One sample sequence for a group: visible at an offset when any member is visible there.

    A group is hidden at load only while every member is, and has revealed once any member has.
    """
    if not sequences or any(len(seq) != len(sequences[0]) for seq in sequences):
        return []
    merged: list[dict[str, Any]] = []
    for states in zip(*sequences, strict=True):
        if not all(_complete_sample(state) for state in states):
            return []
        visible = any(not _is_hidden_style(s.get("opacity"), s.get("transform")) for s in states)
        merged.append({"opacity": 1.0 if visible else 0.0, "transform": "none"})
    return merged


def reveal_verdict(
    ref_samples: list[dict[str, Any]], impl_samples: list[dict[str, Any]]
) -> tuple[str, str]:
    """Decide one matched element pair's reveal parity from a sequence of
    {"opacity","transform"} samples taken at increasing scroll offsets
    (index 0 = at-load state).

    Returns ("pass"|"fail"|"skip"|"missing", reason). "skip" means the ref sample
    itself never showed a hidden->visible transition inside our sampling
    budget — not a provable reveal pattern either way, so it is not counted
    against the clone (mirrors reveal-trigger-check.sh only judging
    candidates it can prove initiate hidden).
    """
    if (not ref_samples or len(ref_samples) != len(impl_samples)
            or not all(_complete_sample(s) for s in itertools.chain(ref_samples, impl_samples))):
        return "missing", "incomplete or misaligned reveal state samples"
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
