"""Human-readable teardown report generator (decode job deliverable).

Usage::

    python -m ui_clone.teardown <ref-dir> [--out PATH]

Deterministic, offline: no browser, no LLM. Reads the JSON/text artifacts a
clone run has already written under ``<ref-dir>`` (``extracted.json``,
``transition-spec.json``, ``animation-runtime-dump.json``,
``recon.json``, ``tokens-1440.json``, ``motion.json``,
``motion-summary.json``, ``preload-probe.json``, and ``fast-qa.json``. Legacy
extraction artifacts are consumed when present but are not required.
and renders ``TEARDOWN.md`` (default path; override with ``--out``): a
narrative explanation of every detected motion effect with its runtime
parameters, so `decode` produces a reviewable deliverable instead of only
raw JSON.

Evidence tags (see ``classify_effect``):

- ``CONFIRMED`` — the effect has BOTH a static/bundle source (transition
  spec entry, bundle construction site) AND a runtime signal (a captured
  frame pair, a live-capture provenance note, or a matching entry in
  ``animation-runtime-dump.json``).
- ``OBSERVED``  — runtime signal only (seen live, no matching static/bundle
  source — e.g. a GSAP timeline dumped at runtime with no corresponding
  ``transition-spec.json`` entry).
- ``INFERRED``  — static/bundle source only, or a heuristic count, with no
  runtime corroboration.

Every row in the report cites the artifact path (and, where applicable, an
id/selector) it was read from, so a reader can go check the claim directly.
Missing artifacts degrade to "unknown" rows rather than raising — this is a
read-only reporting tool over whatever a partial run has produced so far.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ui_clone.fast.checker_limits import TIER_LIMITS, TIER_PASS, acceptance_scope_eligible
from ui_clone.fast.motion_receipts import final_completion

CONFIRMED = "CONFIRMED"
OBSERVED = "OBSERVED"
INFERRED = "INFERRED"

# Runtime-dump top-level keys that indicate a live-observed animation engine
# fired something (see animation-runtime-dump.json produced by
# scripts/extract/*runtime*). Presence of a non-empty value under any of
# these is treated as "runtime signal available" for matching.
_RUNTIME_ENGINE_KEYS = (
    "gsap",
    "gsapTimelines",
    "ix2",
    "lenis",
    "scrollTrigger",
    "scrollLinkedStyles",
    "scrollTimelines",
    "transitions",
    "waapi",
    "webAnimations",
)

_MAX_TABLE_ROWS = 40


def load_json(ref_dir: Path, name: str) -> Any | None:
    """Read `<ref_dir>/<name>` as JSON; return None on any read/parse failure."""
    path = ref_dir / name
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def load_text(ref_dir: Path, name: str) -> str | None:
    path = ref_dir / name
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def classify_effect(*, has_spec: bool, has_runtime: bool) -> str:
    """Core tag decision, kept separate from artifact parsing for testability.

    has_spec    -- a static/bundle source exists (transition-spec entry,
                   bundle-extraction construction site, css rule, etc).
    has_runtime -- a live/runtime signal exists (captured frames,
                   live-capture provenance, or a runtime-dump match).
    """
    if has_spec and has_runtime:
        return CONFIRMED
    if has_runtime:
        return OBSERVED
    return INFERRED


_RUNTIME_TARGET_KEY_HINTS = ("target", "selector", "element", "trigger", "node")

_HTML_TAG_NAMES = frozenset(
    "a article aside body button div footer form h1 h2 h3 h4 h5 h6 header html img input li main nav "
    "p picture section span svg ul ol video canvas label table tr td th".split()
)


def _runtime_target_strings(runtime_dump: Any) -> list[str]:
    """Walk the dump and collect string values stored under target/selector-like keys.

    Matching only these fields (never keys or unrelated values) keeps a generic
    key such as ``sections`` from corroborating an unrelated transition.
    """
    found: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, str):
            found.append(value)
        elif isinstance(value, list | tuple):
            for item in value:
                collect(item)
        elif isinstance(value, dict):
            for item in value.values():
                collect(item)

    def walk(node: Any, depth: int = 0) -> None:
        if depth > 12:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str) and any(hint in key.lower() for hint in _RUNTIME_TARGET_KEY_HINTS):
                    collect(value)
                else:
                    walk(value, depth + 1)
        elif isinstance(node, list | tuple):
            for item in node:
                walk(item, depth + 1)

    walk(runtime_dump)
    return found


def _selector_tokens(selector: str | None) -> list[str]:
    """Class/id tokens (len >= 3) of a CSS selector; bare tag names never count."""
    if not isinstance(selector, str) or not selector:
        return []
    tokens = [m.group(1) for m in re.finditer(r"[.#]([A-Za-z_][\w-]*)", selector)]
    if not tokens:
        # No class or id: fall back to non-tag bare words (custom elements, names).
        cleaned = re.sub(r"[,>~+\[\]()]", " ", selector)
        tokens = [
            tok for tok in cleaned.split()
            if ":" not in tok and tok.lower() not in _HTML_TAG_NAMES
        ]
    return [tok for tok in tokens if len(tok) >= 3]


def _token_in_text(token: str, text: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", text) is not None


def transition_has_runtime_signal(transition: dict[str, Any], runtime_dump: Any) -> bool:
    """Runtime corroboration for one transition-spec.json entry."""
    animation = transition.get("animation") or {}
    if animation.get("pixelCorroborated") is True:
        return True
    bundle_branch = str(transition.get("bundle_branch", ""))
    if "live-capture" in bundle_branch:
        return True
    reference_frames = transition.get("reference_frames") or []
    # A captured before/after (or idle/active) frame pair is itself a
    # runtime observation of the effect firing.
    if isinstance(reference_frames, list) and len(reference_frames) >= 2:
        return True
    if not runtime_dump:
        return False
    runtime_targets = _runtime_target_strings(runtime_dump)
    if not runtime_targets:
        return False
    for field_name in ("target", "affectedTarget"):
        for token in _selector_tokens(transition.get(field_name)):
            if any(_token_in_text(token, text) for text in runtime_targets):
                return True
    return False


@dataclass(frozen=True)
class MotionRow:
    effect: str
    trigger: str
    target: str
    params: str
    tag: str
    source: str


def _fmt_animation_params(animation: dict[str, Any]) -> str:
    parts = []
    duration = animation.get("duration")
    easing = animation.get("easing")
    if duration:
        parts.append(f"duration={duration}")
    if easing:
        parts.append(f"easing={easing}")
    prop = animation.get("property") or animation.get("changedProperties")
    if prop:
        if isinstance(prop, list):
            prop = ", ".join(str(p) for p in prop)
        parts.append(f"property={prop}")
    from_vals = animation.get("from")
    to_vals = animation.get("to")
    if from_vals and to_vals:
        parts.append(f"from={from_vals} to={to_vals}")
    if not parts:
        atype = animation.get("type")
        if atype:
            parts.append(f"type={atype}")
    return "; ".join(parts) if parts else "(no params recorded)"


def build_motion_inventory(
    transition_spec: Any,
    runtime_dump: Any,
    bundle_extraction: Any,
    preload_probe: Any = None,
    runtime_source: str = "animation-runtime-dump.json",
) -> list[MotionRow]:
    rows: list[MotionRow] = []
    spec_ids_seen: set[str] = set()
    transitions: Any = []
    if isinstance(transition_spec, dict):
        transitions = transition_spec.get("transitions") or []
    if isinstance(transitions, list):
        for entry in transitions:
            if not isinstance(entry, dict):
                continue
            tid = str(entry.get("id", "(no id)"))
            spec_ids_seen.add(tid)
            has_runtime = transition_has_runtime_signal(entry, runtime_dump)
            tag = classify_effect(has_spec=True, has_runtime=has_runtime)
            animation = entry.get("animation") or {}
            rows.append(
                MotionRow(
                    effect=str(animation.get("type", tid)),
                    trigger=str(entry.get("trigger", "unknown")),
                    target=str(entry.get("target", "unknown")),
                    params=_fmt_animation_params(animation),
                    tag=tag,
                    source=f"transition-spec.json#{tid} (source_chunk={entry.get('source_chunk', '?')})",
                )
            )

    # Runtime-only rows: keep current motion evidence independent from any
    # compatibility transition spec. Legacy runtime dumps remain summarized
    # only when no spec entries exist.
    if isinstance(runtime_dump, dict) and (
        not spec_ids_seen or runtime_source == "motion.json"
    ):
        for key in _RUNTIME_ENGINE_KEYS:
            value = runtime_dump.get(key)
            if not value:
                continue
            tag = classify_effect(has_spec=False, has_runtime=True)
            rows.append(
                MotionRow(
                    effect=f"{key} (runtime-only, no spec entry)",
                    trigger="runtime-detected",
                    target=f"(see {runtime_source})",
                    params=f"raw entries present under '{key}'",
                    tag=tag,
                    source=f"{runtime_source}#{key}",
                )
            )

    # Bundle-only construction sites: static evidence with no runtime proof
    # and no representation in transition-spec.json (has_spec=True,
    # has_runtime=False -> INFERRED). Summarized per library to stay compact.
    if isinstance(bundle_extraction, dict):
        extractions = bundle_extraction.get("extractions")
        if isinstance(extractions, dict):
            for lib in sorted(extractions.keys()):
                sites = extractions.get(lib)
                if not isinstance(sites, list):
                    continue
                app_sites = [
                    s
                    for s in sites
                    if isinstance(s, dict) and s.get("classification") != "library-internal"
                ]
                if not app_sites:
                    continue
                tag = classify_effect(has_spec=True, has_runtime=False)
                rows.append(
                    MotionRow(
                        effect=f"{lib} construction site(s)",
                        trigger="static",
                        target="(bundle-wide)",
                        params=f"{len(app_sites)} non-library-internal call site(s)",
                        tag=tag,
                        source="bundle-extraction.json#extractions." + lib,
                    )
                )

    # preload-probe.json rows: measured (not inferred) pre-navigation
    # runtime evidence — IntersectionObserver options/targets registered
    # before any page-mount side effect, and root-level scroll/resize/
    # pointer listeners. No static/bundle counterpart is matched here, so
    # every row is OBSERVED per classify_effect(has_spec=False, ...).
    if isinstance(preload_probe, dict) and preload_probe.get("captureStatus") == "ok":
        observers = preload_probe.get("intersectionObservers")
        if isinstance(observers, list):
            for idx, entry in enumerate(observers):
                if not isinstance(entry, dict):
                    continue
                targets = entry.get("targets") or []
                first = entry.get("firstIntersections") or []
                rows.append(
                    MotionRow(
                        effect="IntersectionObserver (pre-navigation probe)",
                        trigger=f"rootMargin={entry.get('rootMargin', '0px')} threshold={entry.get('threshold', 0)}",
                        target=", ".join(str(t) for t in targets[:3]) or "unknown",
                        params=f"{len(targets)} observed target(s); {len(first)} first-intersection(s) recorded",
                        tag=classify_effect(has_spec=False, has_runtime=True),
                        source=f"preload-probe.json#intersectionObservers[{idx}]",
                    )
                )
        listeners = preload_probe.get("listeners")
        if isinstance(listeners, list) and listeners:
            by_type: dict[str, int] = {}
            for row in listeners:
                if isinstance(row, dict):
                    by_type[str(row.get("type", "unknown"))] = by_type.get(str(row.get("type", "unknown")), 0) + 1
            for listener_type in sorted(by_type):
                rows.append(
                    MotionRow(
                        effect=f"{listener_type} listener registration(s) (pre-navigation probe)",
                        trigger="addEventListener",
                        target="(see preload-probe.json)",
                        params=f"{by_type[listener_type]} registration(s)",
                        tag=classify_effect(has_spec=False, has_runtime=True),
                        source="preload-probe.json#listeners",
                    )
                )
        raf_buckets = preload_probe.get("rafCallsPerSecond")
        if isinstance(raf_buckets, list) and raf_buckets:
            total_calls = sum(b.get("count", 0) for b in raf_buckets if isinstance(b, dict))
            rows.append(
                MotionRow(
                    effect="requestAnimationFrame activity (pre-navigation probe)",
                    trigger="rAF loop",
                    target="(see preload-probe.json)",
                    params=f"{total_calls} call(s) across {len(raf_buckets)} sampled second(s)",
                    tag=classify_effect(has_spec=False, has_runtime=True),
                    source="preload-probe.json#rafCallsPerSecond",
                )
            )
    return rows


def _md_escape(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _table(headers: list[str], rows: list[list[str]], *, max_rows: int = _MAX_TABLE_ROWS) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    shown = rows[:max_rows]
    for row in shown:
        lines.append("| " + " | ".join(_md_escape(str(c)) for c in row) + " |")
    if len(rows) > max_rows:
        lines.append(f"\n_({len(rows) - max_rows} more row(s) truncated; see the cited artifact.)_")
    return lines


def _summary_section(
    ref_dir: Path,
    extracted: Any,
    head: Any,
    pipeline_state: Any,
    recon: Any,
    motion_summary: Any,
) -> list[str]:
    lines = ["## Summary", ""]
    url = "unknown"
    title = "unknown"
    if isinstance(extracted, dict):
        head_block = extracted.get("head") or {}
        if isinstance(head_block, dict):
            url = head_block.get("url", url)
            title = head_block.get("title", title)
    if url == "unknown" and isinstance(head, dict):
        url = head.get("url", url)
        title = head.get("title", title)
    if url == "unknown" and isinstance(recon, dict):
        url = recon.get("url", url)
        title = recon.get("title", title)
    lines.append(f"- URL: `{url}`")
    lines.append(f"- Title: {title}")

    sections = extracted.get("sections") if isinstance(extracted, dict) else None
    if not isinstance(sections, list) and isinstance(recon, dict):
        sections = recon.get("sections")
    n_sections = len(sections) if isinstance(sections, list) else "unknown"
    transitions = extracted.get("transitions") if isinstance(extracted, dict) else None
    n_transitions: int | str = len(transitions) if isinstance(transitions, list) else "unknown"
    if isinstance(motion_summary, dict):
        counts = motion_summary.get("counts")
        if isinstance(counts, dict) and isinstance(counts.get("transitions"), int):
            n_transitions = counts["transitions"]
    lines.append(f"- Sections detected: {n_sections}")
    lines.append(f"- Transitions detected: {n_transitions}")

    if isinstance(recon, dict):
        steps = recon.get("steps") or []
        passed = [str(row.get("step")) for row in steps if isinstance(row, dict) and row.get("ok")]
        lines.append(f"- Recon steps passed: {', '.join(passed) if passed else '(none)'}")
        lines.append(f"- Recon status: {recon.get('captureStatus', 'unknown')}")
        blocked = recon.get("blockedCaptures")
        if recon.get("captureStatus") == "blocked" or blocked:
            lines.append(
                "- Reference capture BLOCKED: the run is unmeasurable (INCOMPLETE); "
                "evidence below is from a block/error page, not the reference."
            )
            for row in blocked if isinstance(blocked, list) else []:
                if isinstance(row, dict):
                    lines.append(
                        f"  - {row.get('phase')} load {row.get('loadIndex')} width {row.get('width')}: "
                        f"status {row.get('status')}, title {row.get('title')!r}, "
                        f"evidence {', '.join(str(e) for e in row.get('evidence') or [])}"
                    )
    elif isinstance(pipeline_state, dict):
        completed = pipeline_state.get("completed_steps") or []
        current = pipeline_state.get("current_gate", "unknown")
        lines.append(f"- Pipeline gates passed: {', '.join(completed) if completed else '(none)'}")
        lines.append(f"- Current gate: {current}")
    else:
        lines.append("- Pipeline status: unknown (pipeline-state.json not found/readable)")
    lines.append("")
    return lines


def _clonability_section(clonability: Any, recon: Any) -> list[str]:
    lines = ["## Reconstruction risks", ""]
    if isinstance(recon, dict):
        rows: list[list[str]] = []
        gpu = recon.get("gpuSurfaces")
        clipped = recon.get("clippedContent")
        variants = recon.get("referenceVariants")
        failed = [
            row for row in (recon.get("steps") or [])
            if isinstance(row, dict) and not row.get("ok")
        ]
        if isinstance(gpu, list) and gpu:
            rows.append(["review", f"{len(gpu)} GPU surface(s)", "Rebuild on the GPU track and verify live contexts."])
        if isinstance(clipped, list) and clipped:
            rows.append(["review", f"{len(clipped)} clipped-content finding(s)", "Preserve clip bounds; hide only sections with verified ancestor evidence."])
        if isinstance(variants, dict) and int(variants.get("distinct") or 0) > 1:
            rows.append(["review", "Reference varies by load", "Align a recorded variant before visual comparison."])
        if failed:
            rows.append(["blocker", f"{len(failed)} failed recon step(s)", "Repair or report each failed evidence row."])
        if rows:
            lines.extend(_table(["Severity", "Risk", "Mitigation"], rows))
        else:
            lines.append("- No reconstruction risks recorded by recon.")
        lines.append("")
        lines.append("_Source: recon.json_")
        lines.append("")
        return lines
    if not isinstance(clonability, dict):
        lines.append("_unknown — clonability-report.json not found/readable._")
        lines.append("")
        return lines
    lines.append(f"- Status: {clonability.get('status', 'unknown')}")
    summary = clonability.get("summary")
    if summary:
        lines.append(f"- {str(summary).splitlines()[0]}")
    risks = clonability.get("risks")
    if isinstance(risks, list) and risks:
        rows = []
        for risk in risks:
            if not isinstance(risk, dict):
                continue
            rows.append(
                [
                    risk.get("severity", "?"),
                    risk.get("title", risk.get("id", "?")),
                    risk.get("mitigation", "?"),
                ]
            )
        lines.append("")
        lines.extend(_table(["Severity", "Risk", "Mitigation"], rows))
    else:
        lines.append("- No risks recorded.")
    lines.append("")
    lines.append("_Source: clonability-report.json_")
    lines.append("")
    return lines


def _structure_section(extracted: Any, recon: Any) -> list[str]:
    lines = ["## Page structure", ""]
    sections = recon.get("sections") if isinstance(recon, dict) else None
    source = "recon.json#sections"
    if not isinstance(sections, list):
        sections = extracted.get("sections") if isinstance(extracted, dict) else None
        source = "extracted.json#sections"
    if not isinstance(sections, list) or not sections:
        lines.append("_unknown — neither recon.json nor extracted.json has sections[]._")
        lines.append("")
        return lines
    rows = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        preview = str(section.get("textPreview", ""))[:60]
        rows.append(
            [
                section.get("index", "?"),
                section.get("tag", "?"),
                section.get("selector") or section.get("className") or section.get("id") or "(none)",
                section.get("childCount", "?"),
                preview,
            ]
        )
    lines.extend(_table(["#", "Tag", "Class/ID", "Children", "Text preview"], rows))
    lines.append("")
    lines.append(f"_Source: {source}_")
    lines.append("")
    return lines


def _typography_section(extracted: Any, generation_plan: Any, tokens_1440: Any) -> list[str]:
    lines = ["## Typography & tokens", ""]
    fonts = extracted.get("fonts") if isinstance(extracted, dict) else None
    families: list[str] = []
    if isinstance(fonts, dict):
        faces = fonts.get("faces")
        if isinstance(faces, list):
            seen = set()
            for face in faces:
                if not isinstance(face, dict):
                    continue
                fam = face.get("family")
                if fam and fam not in seen:
                    seen.add(fam)
                    families.append(fam)
    if not families and isinstance(tokens_1440, dict):
        token_fonts = tokens_1440.get("fonts")
        if isinstance(token_fonts, list):
            families = [str(row.get("value")) for row in token_fonts if isinstance(row, dict) and row.get("value")]
    if families:
        shown = families[:20]
        lines.append(f"- Font families ({len(families)}): " + ", ".join(shown))
        if len(families) > 20:
            lines.append(f"  (+{len(families) - 20} more; see extracted.json#fonts.faces)")
    else:
        lines.append("- Font families: unknown (extracted.json#fonts not found/readable)")

    tokens = generation_plan.get("tokens") if isinstance(generation_plan, dict) else None
    token_source = "generation-plan.json#tokens"
    if not isinstance(tokens, dict) and isinstance(tokens_1440, dict):
        tokens = {
            key: tokens_1440.get(key)
            for key in ("colors", "spacing", "radii", "typeScale")
            if tokens_1440.get(key)
        }
        token_source = "tokens-1440.json"
    if isinstance(tokens, dict) and tokens:
        for group in sorted(tokens.keys()):
            values = tokens.get(group)
            if isinstance(values, dict) and values:
                pairs = ", ".join(f"{k}={v}" for k, v in list(values.items())[:8])
                lines.append(f"- {group}: {pairs}")
            elif isinstance(values, list) and values:
                pairs = ", ".join(str(v.get("value", v)) for v in values[:8] if isinstance(v, dict))
                lines.append(f"- {group}: {pairs}")
    else:
        lines.append("- Design tokens: unknown (generation-plan.json#tokens not found/readable)")
    lines.append("")
    lines.append(f"_Source: extracted.json#fonts or tokens-1440.json#fonts, {token_source}_")
    lines.append("")
    return lines


def _motion_section(rows: list[MotionRow]) -> list[str]:
    lines = ["## Motion inventory", ""]
    if not rows:
        lines.append("_unknown — no current motion.json or compatible legacy motion evidence was readable._")
        lines.append("")
        return lines
    n_confirmed = sum(1 for r in rows if r.tag == CONFIRMED)
    n_observed = sum(1 for r in rows if r.tag == OBSERVED)
    n_inferred = sum(1 for r in rows if r.tag == INFERRED)
    lines.append(
        f"{len(rows)} effect row(s): {n_confirmed} CONFIRMED, {n_observed} OBSERVED, "
        f"{n_inferred} INFERRED."
    )
    lines.append("")
    table_rows = [[r.effect, r.trigger, r.target, r.params, r.tag, r.source] for r in rows]
    lines.extend(_table(["Effect", "Trigger", "Target", "Params", "Tag", "Source"], table_rows))
    lines.append("")
    return lines


def _verification_section(ref_dir: Path) -> list[str]:
    lines = ["## Verification status", ""]
    fast_qa = load_json(ref_dir, "fast-qa.json")
    if isinstance(fast_qa, dict):
        acceptance_eligible = acceptance_scope_eligible(fast_qa)
        completion = final_completion(fast_qa, ref_dir)
        scope = fast_qa.get("scope", {})
        if isinstance(scope, dict):
            lines.append(
                f"- Acceptance scope: {scope.get('acceptanceScope', 'legacy-responsive')}; "
                f"required widths: {scope.get('requiredWidths', [1440, 768, 390, 1024, 1280, 1600])}"
            )
        if acceptance_eligible and completion["tier"] == TIER_LIMITS:
            lines.append("- Final Fast QA: PASS_WITH_CHECKER_LIMITS, not a complete pass (fast-qa.json)")
            lines.append(f"- Tier covers: {completion['coverageText']}")
            lines.extend(f"- Not measured: {item}" for item in completion["notMeasured"])
        elif acceptance_eligible and completion["tier"] == TIER_PASS:
            lines.append("- Final Fast QA: PASS (fast-qa.json)")
        else:
            lines.append(f"- Final Fast QA: INCOMPLETE (tier={completion['tier']}; fast-qa.json)")
        widths = fast_qa.get("widths")
        if isinstance(widths, dict):
            passed = sum(1 for row in widths.values() if isinstance(row, dict) and row.get("pass"))
            lines.append(f"- Widths passed: {passed}/{len(widths)}")
        gpu = fast_qa.get("gpu")
        if isinstance(gpu, list):
            passed_gpu = sum(1 for row in gpu if isinstance(row, dict) and row.get("verdict") in ("pass", "skip"))
            lines.append(f"- GPU rows passed/skipped: {passed_gpu}/{len(gpu)}")
        lines.append("")
        return lines
    result_txt = load_text(ref_dir, "sections/result.txt")
    if result_txt:
        tail_line = next(
            (ln for ln in reversed(result_txt.splitlines()) if ln.strip().startswith("**Result")),
            None,
        )
        if tail_line:
            lines.append(f"- Section AE/SSIM: {tail_line.strip('*').strip()}")
        else:
            lines.append("- Section AE/SSIM: result recorded (sections/result.txt), summary line not found")
    else:
        lines.append("- Section AE/SSIM: unknown (sections/result.txt not found/readable)")

    for name, label in (
        ("font-parity.json", "Font parity"),
        ("junk-token.json", "Junk-token scan"),
        ("color-token-grounding.json", "Color token grounding"),
        ("live-parity.json", "Live parity"),
    ):
        data = load_json(ref_dir, name)
        if isinstance(data, dict):
            status = data.get("status") or data.get("parity") or "recorded"
            lines.append(f"- {label}: {status} ({name})")
        else:
            lines.append(f"- {label}: unknown ({name} not found/readable)")
    lines.append("")
    return lines


def _gaps_section(
    ref_dir: Path,
    artifacts: dict[str, Any],
    pipeline_state: Any,
    clonability: Any,
    recon: Any,
) -> list[str]:
    lines = ["## Gaps", ""]
    missing = [name for name, value in artifacts.items() if value is None]
    if missing:
        lines.append("Missing/unreadable artifacts:")
        for name in sorted(missing):
            lines.append(f"- `{name}`")
    else:
        lines.append("- No expected artifacts missing.")

    if isinstance(recon, dict):
        failed = [
            row for row in (recon.get("steps") or [])
            if isinstance(row, dict) and not row.get("ok")
        ]
        for row in failed:
            lines.append(f"- Recon step `{row.get('step', 'unknown')}` failed: {row.get('error', 'no detail')}")
    elif isinstance(pipeline_state, dict):
        current_gate = pipeline_state.get("current_gate")
        if current_gate and current_gate != "done":
            lines.append(f"- Pipeline not complete: current gate is `{current_gate}`.")
    if isinstance(clonability, dict):
        risks = clonability.get("risks")
        if isinstance(risks, list):
            open_blockers = [
                r
                for r in risks
                if isinstance(r, dict)
                and r.get("severity") == "blocker"
                and not r.get("decision")
            ]
            if open_blockers:
                lines.append(f"- {len(open_blockers)} undecided blocker risk(s) in clonability-report.json.")
    lines.append("")
    return lines


def generate_report(ref_dir: Path) -> str:
    recon = load_json(ref_dir, "recon.json")
    tokens_1440 = load_json(ref_dir, "tokens-1440.json")
    motion = load_json(ref_dir, "motion.json")
    motion_summary = load_json(ref_dir, "motion-summary.json")
    load_lifecycle = load_json(ref_dir, "load-lifecycle.json")
    fast_qa = load_json(ref_dir, "fast-qa.json")
    extracted = load_json(ref_dir, "extracted.json")
    head = load_json(ref_dir, "head.json")
    transition_spec = load_json(ref_dir, "transition-spec.json")
    runtime_dump = load_json(ref_dir, "animation-runtime-dump.json")
    bundle_extraction = load_json(ref_dir, "bundle-extraction.json")
    bundle_map = load_json(ref_dir, "bundle-map.json")
    clonability = load_json(ref_dir, "clonability-report.json")
    generation_plan = load_json(ref_dir, "generation-plan.json")
    pipeline_state = load_json(ref_dir, "pipeline-state.json")
    preload_probe = load_json(ref_dir, "preload-probe.json")

    if isinstance(recon, dict):
        artifacts = {
            "recon.json": recon,
            "tokens-1440.json": tokens_1440,
            "motion.json": motion,
            "motion-summary.json": motion_summary,
        }
        if recon.get("intent") == "clone":
            artifacts["fast-qa.json"] = fast_qa
    else:
        artifacts = {
            "extracted.json": extracted,
            "head.json": head,
            "transition-spec.json": transition_spec,
            "animation-runtime-dump.json": runtime_dump,
            "bundle-extraction.json": bundle_extraction,
            "bundle-map.json": bundle_map,
            "clonability-report.json": clonability,
            "generation-plan.json": generation_plan,
            "pipeline-state.json": pipeline_state,
            "preload-probe.json": preload_probe,
        }

    use_current_motion = isinstance(recon, dict) and motion is not None
    active_runtime = motion if use_current_motion else runtime_dump
    runtime_source = "motion.json" if use_current_motion else "animation-runtime-dump.json"
    motion_rows = build_motion_inventory(
        transition_spec,
        active_runtime,
        bundle_extraction,
        preload_probe,
        runtime_source=runtime_source,
    )

    lines: list[str] = [f"# Teardown — {ref_dir.name}", ""]
    lines.append(
        "Deterministic report generated by `python -m ui_clone.teardown` from artifacts "
        "already on disk. No browser or LLM call was made to produce this file."
    )
    lines.append("")
    lines.extend(_summary_section(ref_dir, extracted, head, pipeline_state, recon, motion_summary))
    lines.extend(_clonability_section(clonability, recon))
    lines.extend(_structure_section(extracted, recon))
    if isinstance(load_lifecycle, dict) and isinstance(load_lifecycle.get("overlays"), list):
        transient = [row for row in load_lifecycle["overlays"]
                     if isinstance(row, dict) and row.get("exitMs") is not None]
        lines.extend(["## Initial-load overlays", ""])
        if transient:
            lines.extend(_table(
                ["Target", "First seen (ms)", "Exit (ms)", "Tag", "Source"],
                [[str(row.get("selector", "unknown")), str(row.get("firstSeenMs")), str(row.get("exitMs")),
                  OBSERVED, "load-lifecycle.json"] for row in transient],
            ))
            lines.append("Rebuild these disappearing states separately from settled markup; verify appearance, motion, exit, and page readiness.")
        else:
            lines.append("No disappearing full-viewport overlay was sampled; this bounded probe does not rule out other initial-load motion.")
        lines.append("")
    lines.extend(_typography_section(extracted, generation_plan, tokens_1440))
    lines.extend(_motion_section(motion_rows))
    lines.extend(_verification_section(ref_dir))
    lines.extend(_gaps_section(ref_dir, artifacts, pipeline_state, clonability, recon))
    if bundle_map is not None and isinstance(bundle_map, dict):
        chunks = bundle_map.get("chunks")
        n_chunks = len(chunks) if isinstance(chunks, list) else 0
        lines.append(f"_Bundle chunks scanned: {n_chunks} (bundle-map.json)._")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ui_clone.teardown",
        description=(
            "Render a human-readable TEARDOWN.md from existing tmp/ref/<component> "
            "artifacts (no browser, no LLM)."
        ),
        allow_abbrev=False,
    )
    parser.add_argument("ref_dir", type=Path)
    parser.add_argument("--out", type=Path, default=None, help="output path (default: <ref-dir>/TEARDOWN.md)")
    args = parser.parse_args(argv)

    if not args.ref_dir.is_dir():
        print(f"teardown: ref dir not found: {args.ref_dir}", file=sys.stderr)
        return 2

    out_path = args.out if args.out is not None else args.ref_dir / "TEARDOWN.md"
    report = generate_report(args.ref_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"teardown: wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
