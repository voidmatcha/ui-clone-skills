"""ui_clone.comparative_bench.scorer — neutral, tool-agnostic scoring for the
comparative benchmark described in docs/comparative-benchmark-run-procedure.md.

Three scored dimensions (spec.json "scoring" keys (a)-(c)):

  (a) pixel_diff    — pixelmatch-style per-pixel diff fraction on 900px-tall
                       horizontal slices at 1440/768/390px widths.
  (b) motion_ssim   — multiscale SSIM per matched frame across a 60fps
                       scroll/hover recording (reuses ui_clone.metrics, does
                       not reimplement SSIM).
  (c) source_purity — content-level reuse of the reference's CSS/HTML,
                       reported as three sub-measures because a
                       "fidelity fast path" that reuses the reference's
                       markup/stylesheets but re-bundles them (new file
                       hashes, minified/reordered CSS) is invisible to a
                       byte-identical check:

                         - css_rule_overlap: fraction of the impl's CSS rules
                           (including <style> blocks) that also appear,
                           verbatim after whitespace/comment/order-insensitive
                           normalization, in the reference's CSS.
                         - html_structure_overlap: Jaccard similarity of
                           8-token tag+class shingles between the impl's and
                           reference's serialized markup — survives class-name
                           rewriting of individual tags but not a
                           structurally different DOM.
                         - byte_identical: the original SHA-256-identical file
                           fraction, kept for continuity with prior runs.

                       ``source_purity`` itself is defined as
                       max(css_rule_overlap.overlap_fraction,
                       html_structure_overlap.jaccard_overlap) — the higher of
                       the two content-overlap signals — so that reuse shows
                       up even when only one axis (styles vs. markup) was
                       reused. byte_identical is reported alongside but does
                       not feed into it, since it is strictly subsumed by
                       css_rule_overlap/html_structure_overlap (byte-identical
                       implies 100% rule/shingle overlap, but not vice versa).

                       Vite-dev-style impls that inject CSS via JS (no on-disk
                       .css files, no <style> blocks in the captured HTML) are
                       out of scope for css_rule_overlap — CSS-in-JS-bundle
                       extraction is not implemented; that sub-measure reports
                       ``overlap_fraction: None`` and html_structure_overlap
                       still applies.

CLI:
    python -m ui_clone.comparative_bench.scorer \\
        --ref-dir <frozen-ref-capture-dir> --impl-dir <impl-checkout-dir> \\
        [--ref-frames-dir <dir> --impl-frames-dir <dir>] \\
        --out <result.json>

This module is capture-agnostic: it scores whatever screenshots/frames/source
files are already on disk. ``capture_impl_screenshots`` is a thin subprocess
wrapper around agent-browser for producing those inputs from a live impl URL;
it is NOT exercised by unit tests (which use tiny on-disk fixture images
only) — see tests/test_comparative_scorer.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess  # noqa: S404 - fixed-arg agent-browser invocation, no shell
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ui_clone.metrics import multiscale_ssim

DEFAULT_WIDTHS: tuple[int, ...] = (1440, 768, 390)
DEFAULT_SLICE_HEIGHT = 900
# Normalized RGB distance (0-1 scale) above which a pixel counts as "different".
DEFAULT_PIXEL_THRESHOLD = 0.1
SOURCE_PURITY_EXTENSIONS: tuple[str, ...] = (".css", ".html", ".htm")
CSS_EXTENSIONS: tuple[str, ...] = (".css",)
HTML_EXTENSIONS: tuple[str, ...] = (".html", ".htm")
DEFAULT_SHINGLE_SIZE = 8
_STYLE_BLOCK_RE = re.compile(r"<style[^>]*>(.*?)</style>", re.IGNORECASE | re.DOTALL)
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


# --------------------------------------------------------------------------
# (a) pixelmatch-style pixel diff on width-normalized 900px slices
# --------------------------------------------------------------------------


def _load_rgb_array(path: Path) -> np.ndarray:
    """Load an image as a float32 [0, 1] RGB array, dropping alpha if present."""
    with Image.open(path) as img:
        rgb = img.convert("RGB")
        arr: np.ndarray = np.asarray(rgb, dtype=np.float32) / 255.0
    return arr


def _resize_to_width(arr: np.ndarray, width: int) -> np.ndarray:
    """Resize an RGB array to an exact target width, preserving aspect ratio."""
    h, w, _ = arr.shape
    if w == width:
        return arr
    new_h = max(1, round(h * (width / w)))
    img = Image.fromarray((arr * 255.0).astype(np.uint8))
    resample = Image.Resampling.BILINEAR if width < w else Image.Resampling.BICUBIC
    resized = img.resize((width, new_h), resample)
    out: np.ndarray = np.asarray(resized, dtype=np.float32) / 255.0
    return out


def _vertical_slices(arr: np.ndarray, slice_height: int) -> list[np.ndarray]:
    """Cut an RGB array into slice_height-tall horizontal bands.

    The last (possibly shorter) band is edge-padded up to slice_height so
    every slice contributes an equally-weighted pixelmatch fraction instead
    of being compared at a different pixel count.
    """
    h = arr.shape[0]
    slices: list[np.ndarray] = []
    for start in range(0, h, slice_height):
        band = arr[start : start + slice_height]
        if band.shape[0] < slice_height:
            pad = slice_height - band.shape[0]
            band = np.pad(band, ((0, pad), (0, 0), (0, 0)), mode="edge")
        slices.append(band)
    return slices


def pixelmatch_fraction(
    a: np.ndarray, b: np.ndarray, threshold: float = DEFAULT_PIXEL_THRESHOLD
) -> float:
    """Fraction of pixels whose normalized RGB distance exceeds ``threshold``.

    A minimal pixelmatch-style metric: per-pixel Euclidean distance across
    the 3 RGB channels (each in [0, 1]), normalized by sqrt(3) so the
    distance itself is in [0, 1], then thresholded. Shapes must match.
    """
    if a.shape != b.shape:
        raise ValueError(f"shape mismatch: {a.shape} vs {b.shape}")
    diff = a.astype(np.float64) - b.astype(np.float64)
    dist = np.sqrt(np.sum(diff * diff, axis=-1)) / np.sqrt(3.0)
    different = dist > threshold
    return float(np.count_nonzero(different)) / float(different.size)


def pixel_diff_report(
    ref_path: Path,
    impl_path: Path,
    widths: tuple[int, ...] = DEFAULT_WIDTHS,
    slice_height: int = DEFAULT_SLICE_HEIGHT,
    threshold: float = DEFAULT_PIXEL_THRESHOLD,
) -> dict[str, Any]:
    """Score one ref/impl full-page-screenshot pair at each width in ``widths``.

    Returns a dict keyed by width (as a string, for clean JSON) with the
    per-slice pixelmatch fractions, their mean, and the slice count. Missing
    bands on either side count as fully different; unequal heights are flagged.
    """
    ref_arr = _load_rgb_array(ref_path)
    impl_arr = _load_rgb_array(impl_path)
    report: dict[str, Any] = {}
    for width in widths:
        ref_w = _resize_to_width(ref_arr, width)
        impl_w = _resize_to_width(impl_arr, width)
        ref_slices = _vertical_slices(ref_w, slice_height)
        impl_slices = _vertical_slices(impl_w, slice_height)
        n = max(len(ref_slices), len(impl_slices))
        fractions = [
            pixelmatch_fraction(ref_slices[i], impl_slices[i], threshold)
            if i < len(ref_slices) and i < len(impl_slices)
            else 1.0
            for i in range(n)
        ]
        report[str(width)] = {
            "height_mismatch": ref_w.shape[0] != impl_w.shape[0],
            "slice_count": n,
            "ref_slice_count": len(ref_slices),
            "impl_slice_count": len(impl_slices),
            "per_slice_diff_fraction": fractions,
            "mean_diff_fraction": (sum(fractions) / n) if n else None,
            "worst_slice_diff_fraction": max(fractions) if fractions else None,
        }
    return report


# --------------------------------------------------------------------------
# (b) 60fps scroll/hover SSIM trajectory
# --------------------------------------------------------------------------


def ssim_trajectory(ref_frames_dir: Path, impl_frames_dir: Path) -> dict[str, Any]:
    """Per-frame multiscale SSIM between two sorted frame-sequence directories.

    Frames are paired by sorted filename order (not by name equality) so
    ``frame_0001.png`` in one dir pairs with a differently-named first frame
    in the other regardless of tool-specific naming conventions. The operator
    must bind equal capture cadence and input sequences separately. Incomplete
    or invalid pairs retain diagnostic scores but cannot produce a headline
    trajectory score. Reuses
    ``ui_clone.metrics.multiscale_ssim`` — SSIM itself is not reimplemented.
    """
    extensions = {".png", ".jpg", ".jpeg", ".webp"}
    ref_frames = sorted(p for p in ref_frames_dir.iterdir() if p.is_file() and p.suffix.lower() in extensions)
    impl_frames = sorted(p for p in impl_frames_dir.iterdir() if p.is_file() and p.suffix.lower() in extensions)
    n = min(len(ref_frames), len(impl_frames))
    scores: list[float] = []
    errors: list[str] = []
    for ref, impl in zip(ref_frames, impl_frames):
        try:
            if _load_rgb_array(ref).shape != _load_rgb_array(impl).shape:
                raise ValueError("frame dimensions differ")
            scores.append(multiscale_ssim(ref, impl))
        except (OSError, ValueError) as exc:
            errors.append(f"{ref.name} / {impl.name}: {exc}")
    complete = n > 0 and len(ref_frames) == len(impl_frames) and not errors
    return {
        "status": "complete" if complete else "incomplete",
        "comparable": complete,
        "matched_frame_count": len(scores),
        "paired_frame_count": n,
        "ref_frame_count": len(ref_frames),
        "impl_frame_count": len(impl_frames),
        "missing_frame_count": max(0, len(ref_frames) - len(impl_frames)),
        "extra_frame_count": max(0, len(impl_frames) - len(ref_frames)),
        "invalid_pair_count": len(errors),
        "coverage": len(scores) / max(len(ref_frames), len(impl_frames)) if ref_frames or impl_frames else 0.0,
        "errors": errors,
        "per_frame_ssim": scores,
        "matched_mean_ssim": sum(scores) / len(scores) if scores else None,
        "matched_min_ssim": min(scores) if scores else None,
        "mean_ssim": sum(scores) / len(scores) if complete else None,
        "min_ssim": min(scores) if complete else None,
    }


# --------------------------------------------------------------------------
# (c) source purity — content-level CSS/HTML reuse
# --------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def byte_identical_report(
    ref_assets_dir: Path,
    impl_assets_dir: Path,
    extensions: tuple[str, ...] = SOURCE_PURITY_EXTENSIONS,
) -> dict[str, Any]:
    """Fraction of impl CSS/HTML files byte-identical to a same-relative-path
    file under the frozen reference assets directory.

    Only files that exist in the impl tree are counted in the denominator
    (an impl that never produced a given ref file is a fidelity gap, but a
    different metric — asset-utilization coverage — from source purity).

    This is the original (pre-content-overlap) source-purity check: it only
    detects reuse that was not re-bundled/minified/reordered. Kept as a
    separate field for continuity; ``source_purity_report`` below is the one
    that should drive scoring, since it also catches reuse that survives
    re-bundling.
    """
    impl_files = sorted(
        p for p in impl_assets_dir.rglob("*") if p.is_file() and p.suffix.lower() in extensions
    )
    total = len(impl_files)
    identical = 0
    per_file: list[dict[str, Any]] = []
    for impl_file in impl_files:
        rel = impl_file.relative_to(impl_assets_dir)
        ref_file = ref_assets_dir / rel
        is_identical = ref_file.is_file() and _sha256(ref_file) == _sha256(impl_file)
        if is_identical:
            identical += 1
        per_file.append(
            {"path": str(rel), "ref_exists": ref_file.is_file(), "identical": is_identical}
        )
    return {
        "impl_file_count": total,
        "identical_count": identical,
        "identical_fraction": (identical / total) if total else None,
        "per_file": per_file,
    }


# --- CSS: tolerant rule parser (stdlib only — no tinycss2/cssutils dep) ----


def _normalize_selector(selector: str) -> str:
    """Collapse whitespace/newlines in a selector (or at-rule prelude)."""
    return " ".join(selector.split()).strip()


def _normalize_declarations(body: str) -> tuple[tuple[str, str], ...]:
    """Parse a `{...}` block body into a sorted, whitespace-normalized tuple
    of (lowercase-property, value) pairs. Order-insensitive and tolerant of
    a missing trailing semicolon or stray empty declarations."""
    decls: list[tuple[str, str]] = []
    for part in body.split(";"):
        part = part.strip()
        if not part or ":" not in part:
            continue
        prop, _, value = part.partition(":")
        prop = prop.strip().lower()
        value = " ".join(value.split())
        if not prop:
            continue
        decls.append((prop, value))
    decls.sort()
    return tuple(decls)


def _scan_css_blocks(text: str) -> list[tuple[str, str]]:
    """Split ``text`` into top-level ``(prelude, body)`` pairs by brace
    matching (handles nested braces so @media/@supports containers keep
    their nested rules intact for recursion)."""
    blocks: list[tuple[str, str]] = []
    i, n = 0, len(text)
    while i < n:
        brace = text.find("{", i)
        if brace == -1:
            break
        prelude = text[i:brace]
        depth = 1
        j = brace + 1
        while j < n and depth > 0:
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            j += 1
        body = text[brace + 1 : j - 1]
        blocks.append((prelude, body))
        i = j
    return blocks


def parse_css_rules(css_text: str) -> list[tuple[str, tuple[tuple[str, str], ...]]]:
    """Parse CSS text into a list of normalized (selector, declarations)
    rules. A small tolerant brace-matching scanner, not a full CSS grammar:
    good enough for verbatim-after-normalization rule comparison, not for
    validating CSS. Container at-rules (@media, @supports, @keyframes, ...)
    are recursed into so their nested rules are compared individually;
    non-container at-rules (@font-face, @page, ...) are kept as one rule
    keyed by their prelude."""
    text = _CSS_COMMENT_RE.sub("", css_text)
    rules: list[tuple[str, tuple[tuple[str, str], ...]]] = []

    def _walk(chunk: str) -> None:
        for prelude, body in _scan_css_blocks(chunk):
            selector = _normalize_selector(prelude)
            if selector.startswith("@") and "{" in body:
                _walk(body)
                continue
            rules.append((selector, _normalize_declarations(body)))

    _walk(text)
    return rules


def _extract_style_blocks(html_text: str) -> list[str]:
    """Return the contents of every <style>...</style> block in HTML text."""
    return _STYLE_BLOCK_RE.findall(html_text)


def _collect_css_texts(root: Path) -> list[str]:
    """Gather CSS source text under ``root``: standalone .css files plus
    <style> blocks embedded in .html/.htm files. Does not extract CSS
    injected by JS bundles (e.g. Vite dev's style-injection) — out of scope,
    see module docstring."""
    texts: list[str] = []
    if not root.is_dir():
        return texts
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix in CSS_EXTENSIONS:
            texts.append(path.read_text(encoding="utf-8", errors="replace"))
        elif suffix in HTML_EXTENSIONS:
            texts.extend(_extract_style_blocks(path.read_text(encoding="utf-8", errors="replace")))
    return texts


def css_rule_overlap_report(ref_dir: Path, impl_dir: Path) -> dict[str, Any]:
    """Fraction of the impl's normalized CSS rules (from .css files and
    <style> blocks) that also appear, verbatim after normalization, anywhere
    in the reference's CSS. ``overlap_fraction`` is None when the impl has no
    parseable CSS rules at all (e.g. a Vite-dev impl with CSS-in-JS only)."""
    ref_rules: set[tuple[str, tuple[tuple[str, str], ...]]] = set()
    for text in _collect_css_texts(ref_dir):
        ref_rules.update(parse_css_rules(text))

    impl_rules: list[tuple[str, tuple[tuple[str, str], ...]]] = []
    for text in _collect_css_texts(impl_dir):
        impl_rules.extend(parse_css_rules(text))

    total = len(impl_rules)
    matched = sum(1 for rule in impl_rules if rule in ref_rules)
    return {
        "ref_rule_count": len(ref_rules),
        "impl_rule_count": total,
        "matched_rule_count": matched,
        "overlap_fraction": (matched / total) if total else None,
    }


# --- HTML: tag+class shingle overlap (stdlib html.parser, no bs4/lxml dep) -


class _TagTokenParser(HTMLParser):
    """Collects one token per start tag: "tagname" or "tagname.class1.class2"
    (classes sorted so attribute-order changes don't affect the token).
    Content of <script>/<style> tags is not tokenized as markup."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens: list[str] = []
        self._skip_tag: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if self._skip_tag is not None:
            return
        if tag_l in ("script", "style"):
            self._skip_tag = tag_l
            return
        classes_raw = next((v for k, v in attrs if k.lower() == "class"), None) or ""
        class_tokens = sorted(c for c in classes_raw.split() if c)
        token = tag_l + ("." + ".".join(class_tokens) if class_tokens else "")
        self.tokens.append(token)

    def handle_endtag(self, tag: str) -> None:
        if self._skip_tag is not None and tag.lower() == self._skip_tag:
            self._skip_tag = None


def _html_tag_tokens(html_text: str) -> list[str]:
    parser = _TagTokenParser()
    parser.feed(html_text)
    return parser.tokens


def _collect_html_texts(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return [
        p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.suffix.lower() in HTML_EXTENSIONS
    ]


def _shingles(tokens: list[str], k: int) -> set[tuple[str, ...]]:
    if not tokens:
        return set()
    if len(tokens) < k:
        return {tuple(tokens)}
    return {tuple(tokens[i : i + k]) for i in range(len(tokens) - k + 1)}


def html_structure_overlap_report(
    ref_dir: Path, impl_dir: Path, shingle_size: int = DEFAULT_SHINGLE_SIZE
) -> dict[str, Any]:
    """Jaccard similarity of tag+class-token shingles between ref and impl
    markup — survives whitespace/attribute-order differences and per-tag
    class renaming, but drops with a structurally different DOM (e.g. a
    from-scratch JSX re-render)."""
    ref_tokens: list[str] = []
    for text in _collect_html_texts(ref_dir):
        ref_tokens.extend(_html_tag_tokens(text))
    impl_tokens: list[str] = []
    for text in _collect_html_texts(impl_dir):
        impl_tokens.extend(_html_tag_tokens(text))

    ref_shingles = _shingles(ref_tokens, shingle_size)
    impl_shingles = _shingles(impl_tokens, shingle_size)
    union = ref_shingles | impl_shingles
    jaccard = (len(ref_shingles & impl_shingles) / len(union)) if union else None
    return {
        "ref_tag_count": len(ref_tokens),
        "impl_tag_count": len(impl_tokens),
        "ref_shingle_count": len(ref_shingles),
        "impl_shingle_count": len(impl_shingles),
        "shingle_size": shingle_size,
        "jaccard_overlap": jaccard,
    }


def source_purity_report(
    ref_dir: Path, impl_dir: Path, shingle_size: int = DEFAULT_SHINGLE_SIZE
) -> dict[str, Any]:
    """Combined source-purity result: ``source_purity`` is the CSS rule
    overlap (share of the impl's normalized rules found verbatim in the
    reference), None when the impl has no parseable CSS. HTML structure
    overlap is reported alongside as structural similarity, not purity: a
    faithful clone reproduces the reference's tag/class structure, so a high
    value there is expected and is not evidence of copying (a pilot scored
    0.92 for an independently styled clone). The byte-identical fraction is
    kept for continuity."""
    css = css_rule_overlap_report(ref_dir, impl_dir)
    html = html_structure_overlap_report(ref_dir, impl_dir, shingle_size)
    byte_identical = byte_identical_report(ref_dir, impl_dir)
    return {
        "source_purity": css["overlap_fraction"],
        "css_rule_overlap": css,
        "html_structure_overlap": html,
        "byte_identical": byte_identical,
    }


# --------------------------------------------------------------------------
# Capture helper (NOT exercised by unit tests — no browser launched in CI)
# --------------------------------------------------------------------------


def capture_impl_screenshots(
    impl_url: str, session: str, out_dir: Path, widths: tuple[int, ...] = DEFAULT_WIDTHS
) -> list[Path]:
    """Capture full-page screenshots of a live impl URL at each width via
    agent-browser, one call per width (fresh session per repo convention:
    ``--session <name>``, see AGENTS.md "All agent-browser commands must use
    --session <name>").

    This function launches a real browser session and is intentionally never
    called from tests/test_comparative_scorer.py — unit tests exercise only
    the pure scoring functions above, against tiny on-disk fixture images.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for width in widths:
        dest = out_dir / f"full-{width}.png"
        subprocess.run(
            [
                "agent-browser",
                "--session",
                session,
                "screenshot",
                "--url",
                impl_url,
                "--width",
                str(width),
                "--full-page",
                "--out",
                str(dest),
            ],
            check=True,
        )
        paths.append(dest)
    return paths


# --------------------------------------------------------------------------
# Combined scoring + CLI
# --------------------------------------------------------------------------


def score_run(
    ref_dir: Path,
    impl_dir: Path,
    ref_frames_dir: Path | None = None,
    impl_frames_dir: Path | None = None,
    widths: tuple[int, ...] = DEFAULT_WIDTHS,
    slice_height: int = DEFAULT_SLICE_HEIGHT,
) -> dict[str, Any]:
    """Compute the full (a)-(c) scorer result for one ref/impl pair.

    ``ref_dir``/``impl_dir`` must each contain a ``full.png`` full-page
    screenshot (used for pixel_diff) and are also walked for CSS/HTML
    source-purity comparison. Frame directories are optional — when omitted,
    ``motion_ssim`` is reported as ``None`` rather than erroring, since not
    every run captures a 60fps recording.
    """
    result: dict[str, Any] = {}
    ref_full = ref_dir / "full.png"
    impl_full = impl_dir / "full.png"
    if ref_full.is_file() and impl_full.is_file():
        result["pixel_diff"] = pixel_diff_report(ref_full, impl_full, widths, slice_height)
    else:
        result["pixel_diff"] = None

    have_frames = (
        ref_frames_dir is not None
        and impl_frames_dir is not None
        and ref_frames_dir.is_dir()
        and impl_frames_dir.is_dir()
    )
    if ref_frames_dir is not None and impl_frames_dir is not None and have_frames:
        result["motion_ssim"] = ssim_trajectory(ref_frames_dir, impl_frames_dir)
    else:
        result["motion_ssim"] = None

    result["source_purity"] = source_purity_report(ref_dir, impl_dir)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ui_clone.comparative_bench.scorer",
        description="Neutral scorer for the ui-clone-skills comparative benchmark.",
    )
    parser.add_argument("--ref-dir", required=True, type=Path)
    parser.add_argument("--impl-dir", required=True, type=Path)
    parser.add_argument("--ref-frames-dir", type=Path, default=None)
    parser.add_argument("--impl-frames-dir", type=Path, default=None)
    parser.add_argument("--out", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    result = score_run(
        ref_dir=args.ref_dir,
        impl_dir=args.impl_dir,
        ref_frames_dir=args.ref_frames_dir,
        impl_frames_dir=args.impl_frames_dir,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
