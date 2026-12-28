"""ui_clone.fast.qa_reveal — Fast QA motion: the reveal-trigger check (hidden content becomes visible on scroll)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ui_clone.fast.qa_reveal_match import (
    _NO_COUNTERPART,
    HIDDEN_OPACITY_THRESHOLD,
    MAX_TEXT_CANDIDATES,
    _candidate_identity,
    _reveal_failure_category,
    aggregate_group_samples,
    group_split_fragments,
    match_repeats,
    match_reveal_by_text,
    match_split_text_groups,
    match_split_words,
    normalize_text,
    reveal_verdict,
    scroll_offsets,
)
from ui_clone.fast.qa_reveal_traversal import (
    _candidate_inventory,
    _reveal_observers,
    _reveal_traversal,
    _same_capture_state,
    _sample_reveal_traversal,
    _state_capture_js,
    _traversal_group_verdict,
    _traversal_reveal_verdict,
    _validated_state_capture,
)

# --------------------------------------------------------------------------
# tunables — small enough to keep a "quick" QA pass bounded, large enough to
# catch the failure classes the strict scripts were built for.
# --------------------------------------------------------------------------

MAX_REVEAL_CANDIDATES = 60
# The limit doubles on each attempt, so this stops at 1,920. A long page with split text holds over 480.
REVEAL_INVENTORY_ATTEMPTS = 6

REVEAL_SETTLE_S = 0.35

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


# GSAP SplitText wraps words in inline-block <div> elements unless told otherwise. Such a word is named by its
# paragraph and by its place among equal words there, so it can be compared with that one word in the clone.
_SPLIT_WORD_JS = (
    " const splitWordOf = (el, text) => { const inline = (n) => n.tagName === 'DIV' && getComputedStyle(n).display === 'inline-block';"
    "  if (!inline(el) || el.children.length || /\\s/.test(text)) return {};"
    "  let p = el.parentElement;"
    "  while (p && inline(p) && !/\\s/.test((p.innerText || '').trim())) p = p.parentElement;"
    "  if (!p || SKIP.has(p.tagName)) return {};"
    "  const wordParentText = (p.innerText || '').trim().slice(0, 80).toLowerCase();"
    "  if (!wordParentText || wordParentText === text) return {};"
    "  const same = Array.from(p.querySelectorAll('*')).filter((n) => !n.children.length && (n.innerText || '').trim().toLowerCase() === text);"
    "  const pr = p.getBoundingClientRect();"
    "  return {wordParentText, wordOrdinal: same.indexOf(el), wordCount: same.length,"
    "   wordParentW: Math.round(pr.width), wordParentH: Math.round(pr.height)}; };"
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
        + _SPLIT_WORD_JS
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
        "  out.push({ idx: n, text, textOccurrence, parallaxOnly, ...sectionOf(el), ...articleOf(el), ...splitParentOf(el, text), ...splitWordOf(el, text), signature: pathOf(el),"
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
    samples: dict[str, list[dict[str, Any]]], data: dict[str, Any], prior_count: int
) -> None:
    for idx in set(samples) | set(data):
        # Preserve the load slot even when a node first appears after scrolling.
        if idx not in samples:
            samples[idx] = [{"opacity": None, "transform": None} for _ in range(prior_count)]
        samples[idx].append(data.get(idx, {"opacity": None, "transform": None}))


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
        ref_seq = aggregate_group_samples([ref_samples.get(i, []) for i in ref_ids])
        impl_seq = aggregate_group_samples([impl_samples.get(i, []) for i in impl_ids])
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

    sample_count = 0

    def sample_both() -> None:
        nonlocal ref_sample_failed, sample_count
        ref_data = qa._unwrap_eval_json(qa._eval_text(ref_session, ref_js))
        impl_data = qa._unwrap_eval_json(qa._eval_text(impl_session, impl_js))
        ref_sample_failed |= not isinstance(ref_data, dict)
        _accumulate_sample(ref_samples, ref_data if isinstance(ref_data, dict) else {}, sample_count)
        _accumulate_sample(impl_samples, impl_data if isinstance(impl_data, dict) else {}, sample_count)
        sample_count += 1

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
    matches.update(match_split_words(ref_candidates, impl_candidates, matches))
    # Split-text fragments (one span per character or word) never match one by one: the same letter repeats
    # across the paragraph. Compare each paragraph's text and reveal timing instead.
    groups, loose = group_split_fragments([c for c in ref_candidates if int(c["idx"]) not in matches])
    repeat_matches = match_repeats(loose, impl_candidates, matches)
    matches.update(repeat_matches)
    loose = [c for c in loose if int(c["idx"]) not in matches]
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
            # A repeated layout alone cannot resolve an unobserved reveal.
            if ref_idx in repeat_matches:
                unresolved.append(dict(outcome))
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
            ref_seq = aggregate_group_samples([ref_samples.get(i, []) for i in ref_ids])
            impl_seq = aggregate_group_samples([impl_samples.get(i, []) for i in impl_ids])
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
