"""ui_clone.fast.qa_content — content-fidelity checks for the fast QA pass.

Consolidated from the earlier standalone scripts (detection logic, not shell
plumbing) ahead of retiring them:

- typography-parity: skills/visual-debug/scripts/typography-parity-check.sh
- runtime-image-validity: skills/visual-debug/scripts/runtime-image-validity-check.sh
- runtime-text-sequence: current authored text, scroll and phase capture in qa_text

The checks assume ref/impl sessions are already open, sized, and settled at
scroll top; this module scrolls as needed to settle lazy content and restores
scroll position to 0 before returning.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# --------------------------------------------------------------------------
# typography-parity
# --------------------------------------------------------------------------

_TYPOGRAPHY_JS = """(() => {
  const norm = (ls) => (ls === "normal" ? "0px" : ls);
  const pick = (el) => {
    const s = getComputedStyle(el);
    return {
      fontWeight: s.fontWeight,
      fontSize: s.fontSize,
      lineHeight: s.lineHeight,
      letterSpacing: norm(s.letterSpacing),
      textTransform: s.textTransform,
      fontStyle: s.fontStyle,
    };
  };
  const els = [];
  const sels = "h1, h2, h3, h4, p, a, button, li, span";
  for (const el of document.querySelectorAll(sels)) {
    const r = el.getBoundingClientRect();
    const text = (el.textContent || "").trim();
    if (r.width < 2 || r.height < 2 || text.length < 3) continue;
    const norm_text = text.replace(/\\s+/g, " ").toLowerCase().slice(0, 60);
    els.push({ tag: el.tagName.toLowerCase(), text: norm_text, ...pick(el) });
    if (els.length >= 200) break;
  }
  return JSON.stringify(els);
})()"""

# Tolerances (see AGENTS.md-adjacent skill script this was ported from).
_FONT_SIZE_TOLERANCE_PX = 1.0
_FONT_SIZE_TOLERANCE_FRAC = 0.02
_LINE_HEIGHT_TOLERANCE_PX = 1.0
_LINE_HEIGHT_TOLERANCE_FRAC = 0.02
_LETTER_SPACING_TOLERANCE_PX = 0.3
_MISMATCH_SHARE_THRESHOLD = 0.10


def _px(value: str) -> float:
    try:
        return float(str(value).rstrip("px"))
    except ValueError:
        return 0.0


def _near(ref: str, impl: str, abs_tol: float, frac_tol: float) -> bool:
    ref_px = _px(ref)
    impl_px = _px(impl)
    if ref_px == 0.0 and impl_px == 0.0:
        return True
    tol = max(abs_tol, abs(ref_px) * frac_tol)
    return abs(ref_px - impl_px) <= tol


def _letter_spacing_near(ref: str, impl: str) -> bool:
    return abs(_px(ref) - _px(impl)) <= _LETTER_SPACING_TOLERANCE_PX


def diff_typography_pair(ref_el: dict[str, Any], impl_el: dict[str, Any]) -> list[str]:
    """Return the list of mismatched property names between one matched
    ref/impl element pair, empty when within tolerance."""
    mismatches: list[str] = []
    if str(ref_el.get("fontWeight")) != str(impl_el.get("fontWeight")):
        mismatches.append("font-weight")
    if not _near(str(ref_el.get("fontSize", "0px")), str(impl_el.get("fontSize", "0px")), _FONT_SIZE_TOLERANCE_PX, _FONT_SIZE_TOLERANCE_FRAC):
        mismatches.append("font-size")
    ref_lh = str(ref_el.get("lineHeight", "0px"))
    impl_lh = str(impl_el.get("lineHeight", "0px"))
    if "normal" not in (ref_lh, impl_lh) and not _near(ref_lh, impl_lh, _LINE_HEIGHT_TOLERANCE_PX, _LINE_HEIGHT_TOLERANCE_FRAC):
        mismatches.append("line-height")
    if not _letter_spacing_near(str(ref_el.get("letterSpacing", "0px")), str(impl_el.get("letterSpacing", "0px"))):
        mismatches.append("letter-spacing")
    if str(ref_el.get("textTransform")) != str(impl_el.get("textTransform")):
        mismatches.append("text-transform")
    if str(ref_el.get("fontStyle")) != str(impl_el.get("fontStyle")):
        mismatches.append("font-style")
    return mismatches


def match_typography_elements(
    ref_els: list[dict[str, Any]], impl_els: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Pair ref/impl elements by (tag, normalized text), zipping duplicate
    signatures in document order (mirrors the shell version's per-sig
    counter so repeated identical text pairs up positionally rather than
    collapsing into a single last-wins match)."""
    impl_by_sig: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for el in impl_els:
        sig = (str(el.get("tag")), str(el.get("text")))
        impl_by_sig.setdefault(sig, []).append(el)

    next_idx: dict[tuple[str, str], int] = {}
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for ref_el in ref_els:
        sig = (str(ref_el.get("tag")), str(ref_el.get("text")))
        group = impl_by_sig.get(sig)
        idx = next_idx.get(sig, 0)
        if not group or idx >= len(group):
            continue
        next_idx[sig] = idx + 1
        pairs.append((ref_el, group[idx]))
    return pairs


def evaluate_typography_parity(
    ref_els: list[dict[str, Any]], impl_els: list[dict[str, Any]]
) -> dict[str, Any]:
    """Pure evaluation over already-collected element samples: pair, diff,
    apply the failure rule (>10% of matched pairs mismatched, or any
    h1/h2 mismatch), and return a check row."""
    pairs = match_typography_elements(ref_els, impl_els)
    mismatched: list[dict[str, Any]] = []
    heading_mismatch = False
    for ref_el, impl_el in pairs:
        props = diff_typography_pair(ref_el, impl_el)
        if not props:
            continue
        if str(ref_el.get("tag")) in ("h1", "h2"):
            heading_mismatch = True
        mismatched.append(
            {
                "tag": ref_el.get("tag"),
                "text": ref_el.get("text"),
                "mismatched": props,
                "ref": ref_el,
                "impl": impl_el,
            }
        )

    total = len(pairs)
    share = (len(mismatched) / total) if total else 0.0
    ok = total > 0 and not heading_mismatch and share <= _MISMATCH_SHARE_THRESHOLD

    if total == 0:
        detail = "no matched text elements between ref and impl"
    elif ok:
        detail = f"{len(mismatched)}/{total} matched pairs differ (within tolerance)"
    else:
        reasons = []
        if heading_mismatch:
            reasons.append("h1/h2 mismatch")
        if share > _MISMATCH_SHARE_THRESHOLD:
            reasons.append(f"{len(mismatched)}/{total} pairs ({share:.0%}) exceed {_MISMATCH_SHARE_THRESHOLD:.0%} threshold")
        detail = "; ".join(reasons)

    worst = sorted(mismatched, key=lambda m: len(m["mismatched"]), reverse=True)[:10]
    return {
        "name": "typography-parity",
        "pass": ok,
        "detail": detail,
        "matched_pairs": total,
        "mismatched_pairs": len(mismatched),
        "worst": worst,
    }


def _typography_check(ref_session: str, impl_session: str) -> dict[str, Any]:
    from ui_clone.fast import qa as _qa

    ref_raw = _qa._eval_text(ref_session, _TYPOGRAPHY_JS)
    impl_raw = _qa._eval_text(impl_session, _TYPOGRAPHY_JS)
    ref_data = _qa._unwrap_eval_json(ref_raw)
    impl_data = _qa._unwrap_eval_json(impl_raw)
    if not isinstance(ref_data, list) or not isinstance(impl_data, list):
        return {
            "name": "typography-parity",
            "pass": False,
            "detail": "failed to extract typography samples from ref/impl",
        }
    return evaluate_typography_parity(ref_data, impl_data)


# --------------------------------------------------------------------------
# runtime-image-validity
# --------------------------------------------------------------------------

_IMAGES_JS = """(() => {
  const images = [...document.images].map((img) => ({
    src: img.getAttribute("src") || img.src || "",
    naturalWidth: img.naturalWidth,
    complete: img.complete,
    bounds: (() => {
      const r = img.getBoundingClientRect();
      const sx = typeof scrollX === "number" ? scrollX : 0;
      const sy = typeof scrollY === "number" ? scrollY : 0;
      return [r.left + sx, r.top + sy, r.width, r.height].map((v) => Math.round(v));
    })(),
    visible: (() => {
      const r = img.getBoundingClientRect();
      if (!(r.width > 1 && r.height > 1)) return false;
      // Visibility is inherited but a child can explicitly restore it.
      const visibility = getComputedStyle(img).visibility;
      if (visibility === "hidden" || visibility === "collapse") return false;
      for (let node = img; node; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (style.display === "none" || style.contentVisibility === "hidden" ||
            Number(style.opacity) === 0) return false;
      }
      return true;
    })(),
  }));
  return JSON.stringify(images);
})()"""


def _basename(src: str) -> str:
    """Asset file name with url(), query, and fragment stripped; same idea as
    qa_page_state._image_pair_signatures so clone-hosted copies pair with the reference."""
    match = re.search(r"url\(\s*[\"']?([^\"')]+)", src)
    url = match.group(1) if match else src
    name = url.split("#", 1)[0].split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    return name or src


def _is_broken(img: dict[str, Any]) -> bool:
    return bool(img.get("visible")) and bool(img.get("complete")) and not img.get("naturalWidth")


_NAME_SEPARATORS = ("_", "-", ".")


def _url_of(src: str) -> str:
    match = re.search(r"url\(\s*[\"']?([^\"')]+)", src)
    return match.group(1) if match else src


def _parent_segment(src: str) -> str:
    """Directory segment directly above the file (an id directory such as
    profile_images/<id>/name.jpg). Empty when the URL has none; a bare host is
    not a parent."""
    path = urlsplit(_url_of(src)).path
    segments = [seg for seg in path.split("/") if seg]
    return segments[-2] if len(segments) >= 2 else ""


def _bounds_distance(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Tie-break only: never decides whether two images are the same asset."""
    ba, bb = a.get("bounds"), b.get("bounds")
    if not (isinstance(ba, list) and isinstance(bb, list) and len(ba) == 4 and len(bb) == 4):
        return float("inf")
    try:
        return sum(abs(float(x) - float(y)) for x, y in zip(ba, bb, strict=True))
    except (TypeError, ValueError):
        return float("inf")


def _same_asset(clone: dict[str, Any], ref: dict[str, Any]) -> bool:
    """Exact normalized file name, or a clone file name that flattened the
    reference's parent directory into the name: it ends with
    <_|-|.><reference file name> and contains the reference's parent segment.
    The boundary and the parent segment are both required (no fuzzy matching).
    Bounds are never evidence here."""
    csrc, rsrc = str(clone.get("src", "")), str(ref.get("src", ""))
    cname, rname = _basename(csrc), _basename(rsrc)
    if cname == rname:
        return True
    parent = _parent_segment(rsrc)
    return bool(parent) and parent in cname and any(cname.endswith(sep + rname) for sep in _NAME_SEPARATORS)


def evaluate_image_validity(
    impl_images: list[dict[str, Any]], ref_images: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Pure evaluation: a visible impl image is broken when it reports
    complete && naturalWidth == 0.

    With ref_images (sampled at the same width), a clone-broken image that
    pairs (see _same_asset) with a visible, broken reference image is a
    faithful reproduction of upstream breakage, not a defect. Pairing is
    one-to-one by occurrence, so N clone breaks need N reference breaks. Only
    clone-only breakage fails. ref_images=None means the reference could not be
    evaluated: absolute judgment applies.
    """
    ref_evaluated = ref_images is not None
    ref_visible = [img for img in ref_images or [] if img.get("visible")]
    ref_pool = [img for img in ref_visible if _is_broken(img)]

    broken: list[dict[str, Any]] = []
    for img in impl_images:
        if not _is_broken(img):
            continue
        entry: dict[str, Any] = {"src": img.get("src"), "reason": "complete-zero-naturalWidth"}
        if any(
            ref.get("complete") and ref.get("naturalWidth") and _same_asset(img, ref) for ref in ref_visible
        ):
            entry["ref_loads"] = True
        if ref_evaluated:
            # Name rule decides eligibility; nearest bounds only picks among
            # eligible candidates (occurrence order when bounds are missing).
            candidates = [i for i, ref in enumerate(ref_pool) if _same_asset(img, ref)]
            idx = min(candidates, key=lambda i: _bounds_distance(img, ref_pool[i])) if candidates else None
            if idx is not None:
                ref_pool.pop(idx)
                entry["classification"] = "also-broken-in-reference"
            else:
                entry["classification"] = "clone-only-broken"
        broken.append(entry)

    if ref_evaluated:
        faithful = [b for b in broken if b["classification"] == "also-broken-in-reference"]
        clone_only = [b for b in broken if b["classification"] == "clone-only-broken"]
    else:
        faithful, clone_only = [], broken
    ref_only: list[dict[str, Any]] = []
    for ref in ref_pool:
        name = _basename(str(ref.get("src", "")))
        existing = next((r for r in ref_only if r["src"] == name), None)
        if existing:
            existing["count"] += 1
        else:
            ref_only.append({"src": name, "count": 1, "classification": "reference-only-broken"})
    ref_only_count = len(ref_pool)

    ok = not clone_only
    total = sum(1 for img in impl_images if img.get("visible"))
    if clone_only:
        detail = f"{len(clone_only)}/{total} visible images broken: " + ", ".join(
            str(b["src"]) for b in clone_only[:10]
        )
    else:
        detail = f"all {total} visible images loaded" if not faithful else f"no clone-only broken images among {total} visible"
    if faithful:
        detail += (
            f"; {len(faithful)} broken image(s) matched reference breakage and judged faithful "
            "because the reference is broken too: " + ", ".join(str(b["src"]) for b in faithful[:5])
        )
    # A page whose pictures were refused, for example to an automated browser, shows nothing about the clone's.
    blind = ok and len(faithful) >= 3 and len(faithful) * 2 > total
    if blind:
        detail = (f"{len(faithful)} of {total} visible images did not load on either page, so the pictures were not compared; "
                  "check whether the reference refuses this browser: " + ", ".join(str(b["src"]) for b in faithful[:5]))
    if ref_only:
        detail += (
            f"; info: {ref_only_count} reference-only broken (not a failure): "
            + ", ".join(str(r["src"]) for r in ref_only[:5])
        )
    if not ref_evaluated and broken:
        detail += "; reference images unavailable, absolute judgment used"
    return {
        "name": "runtime-image-validity",
        "pass": ok and not blind,
        **({"status": "unmeasurable"} if blind else {}),
        "detail": detail,
        "total": total,
        "broken": broken,
        "reference_evaluated": ref_evaluated,
        "also_broken_in_reference": len(faithful),
        "clone_only_broken": len(clone_only),
        "reference_only_broken": ref_only,
    }


_SETTLE_INTERVAL_S = 0.5
_SETTLE_STABLE_S = 1.5
_SETTLE_CAP_S = 8.0


def _image_counts(raw: Any) -> tuple[int, int] | None:
    """(visible broken, visible incomplete) from a parsed sample; None when the
    probe did not return a list."""
    if not isinstance(raw, list):
        return None
    visible = [img for img in raw if isinstance(img, dict) and img.get("visible")]
    return (
        sum(1 for img in visible if _is_broken(img)),
        sum(1 for img in visible if not img.get("complete")),
    )


def settle_image_state(
    sample: Callable[[], Any],
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    interval: float = _SETTLE_INTERVAL_S,
    stable_for: float = _SETTLE_STABLE_S,
    cap: float = _SETTLE_CAP_S,
) -> dict[str, Any]:
    """Poll `sample` (a cheap hashable snapshot, e.g. broken/incomplete counts
    for both sessions) until it is unchanged for `stable_for` seconds. External
    404s take seconds to land while local ones are immediate, so sampling right
    after scrolling undercounts reference breakage. Stops at `cap` seconds and
    reports capped=True. Never waits for every image to complete: lazy or
    offscreen images legitimately stay incomplete."""
    start = clock()
    last = sample()
    stable_since = clock()
    while True:
        now = clock()
        if now - stable_since >= stable_for:
            return {"capped": False, "waited": round(now - start, 2)}
        if now - start >= cap:
            return {"capped": True, "waited": round(now - start, 2)}
        sleep(interval)
        current = sample()
        if current != last:
            last, stable_since = current, clock()


def _image_check(ref_session: str, impl_session: str) -> dict[str, Any]:
    from ui_clone.fast import qa as _qa

    # Settle lazy-loaded images: scroll mid + bottom, then back to top.
    doc_h = _qa._doc_height(impl_session)
    _qa._scroll_to(impl_session, doc_h / 2)
    _qa._scroll_to(ref_session, doc_h / 2)
    _qa._scroll_to(impl_session, doc_h)
    _qa._scroll_to(ref_session, doc_h)

    def counts(session: str) -> tuple[int, int] | None:
        return _image_counts(_qa._unwrap_eval_json(_qa._eval_text(session, _IMAGES_JS)))

    settle = settle_image_state(lambda: (counts(ref_session), counts(impl_session)))

    ref_raw = _qa._eval_text(ref_session, _IMAGES_JS)
    impl_raw = _qa._eval_text(impl_session, _IMAGES_JS)

    _qa._scroll_to(ref_session, 0)
    _qa._scroll_to(impl_session, 0)

    ref_data = _qa._unwrap_eval_json(ref_raw)
    impl_data = _qa._unwrap_eval_json(impl_raw)
    if not isinstance(impl_data, list):
        return {"name": "runtime-image-validity", "pass": False, "detail": "failed to extract impl images"}
    # None (probe failed) keeps the absolute judgment instead of guessing.
    ref_list = ref_data if isinstance(ref_data, list) else None
    row = evaluate_image_validity(impl_data, ref_list)
    row["settle_capped"] = settle["capped"]
    row["settle_waited_s"] = settle["waited"]
    if settle["capped"]:
        row["detail"] += f"; image state did not settle within {settle['waited']}s (settle_capped)"
    return row


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def run_content_checks(
    ref_session: str,
    impl_session: str,
    *,
    width: int,
    out_dir: Path,
    recon: dict[str, Any] | None,
    entry: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Run all content-fidelity checks against the two already-open,
    already-settled sessions. Scrolls internally as needed for lazy content
    and restores scroll to 0 before returning."""
    from ui_clone.fast.qa import resolve_intro_settle_ms
    from ui_clone.fast.qa_text import check_text

    del width
    rows: list[dict[str, Any]] = []
    rows.append(_typography_check(ref_session, impl_session))
    rows.append(_image_check(ref_session, impl_session))
    rows.append(check_text(ref_session, impl_session, out_dir, entry=entry,
                           # A new visit shows the loader again, so wait as long as the slices do.
                           intro_settle_ms=resolve_intro_settle_ms(recon)))
    return rows
