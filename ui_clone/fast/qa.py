"""ui_clone.fast.qa — one final QA pass for the fast (unified) clone flow.

Uses the repository's compact measured-comparison method: compare
section/document HEIGHT first, then diff per-viewport
SLICES with GPU regions masked out (never diffed pixel-for-pixel), and verify
GPU surfaces separately by behavior (renders? animates? matching palette?)
using ``ui_clone.canvas_motion`` rather than re-implementing motion
detection.

Known measurement trap this module guards against: capturing a page's first
slice while an intro overlay is still up produces a large false diff (a prior
benchmark run measured ~92% on exactly this). Both ref and impl are held
until observed loader/document readiness follows ``recon.json``'s minimum
``introSettleMs`` delay. Stable pixels alone cannot prove that a loader exited.

Degrades gracefully with no ``recon.json``: falls back to default widths,
skips section-height parity and GPU verification, and observes intro readiness
without a precomputed delay.

CLI:
    python -m ui_clone.fast qa <ref-url> <impl-url> <component> <session> \\
        [--ref-root tmp/ref] [--scope desktop|responsive|custom] [--widths 1440] \\
        [--slice-threshold 0.03] [--ssim-threshold 0.90]

Exit codes: 0 all checks passed, 1 some check failed, 2 usage/environment
error (bad args, agent-browser missing, image unreadable).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import re
import shutil
import subprocess  # noqa: S404 - fixed-arg agent-browser invocation, no shell
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from html import unescape
from pathlib import Path
from typing import Any, TypeVar
from uuid import uuid4

import numpy as np
from PIL import Image, ImageDraw

from ui_clone import build_stamp, canvas_motion
from ui_clone.fast import (
    autoplay,
    capture_block,
    checker_limits,
    entry_survey,
    fidelity,
    frame_uniformity,
    gpu_track,
    held_recheck,
    intro_readiness,
    machine,
    motion_inventory,
    motion_receipts,
    navigation_recovery,
    scroll_driver,
    stochastic,
)
from ui_clone.fast.checker_limits import (
    failed_reference_calibration as failed_reference_calibration,
)
from ui_clone.fast.recon import validate_component
from ui_clone.impl_inputs import snapshot_impl_inputs
from ui_clone.metrics import multiscale_ssim

DEFAULT_WIDTHS: tuple[int, ...] = (1440,)
RESPONSIVE_WIDTHS: tuple[int, ...] = (1440, 768, 390)
# Desktop-band widths between the three main ones: fluid layouts often break
# between breakpoints. Checked for heights and the DOM layer only.
DEFAULT_BAND_WIDTHS: tuple[int, ...] = (1024, 1280, 1600)
DEFAULT_VIEWPORT_HEIGHT = 900
DEFAULT_SLICE_THRESHOLD = 0.03
DEFAULT_SSIM_THRESHOLD = 0.90
SELF_CAL_DIFF_MARGIN = 0.005
SELF_CAL_SSIM_MARGIN = 0.01
# A wildly unstable reference is unmeasurable, not a license to widen the
# clone threshold without bound.
SELF_CAL_MAX_DIFF = 0.25
SELF_CAL_MIN_SSIM = 0.70
# Same-session self-calibration cannot see per-load randomness (random tilt or
# scatter, time-based animation): both frames come from one page load. A row
# that fails while that calibration left the thresholds untouched is re-judged
# against a frame from an independent reload of the reference. The row becomes
# "noise-bound" (neither pass nor fail) only when the clone differs from the
# reference NO MORE than the reference differs from its own reload, within
# these margins; anything worse stays a FAIL.
# Independent reloads per width; rows are judged against the worst sample.
RELOAD_SAMPLES_DEFAULT = 3
NOISE_BOUND_DIFF_MARGIN = SELF_CAL_DIFF_MARGIN
NOISE_BOUND_SSIM_MARGIN = SELF_CAL_SSIM_MARGIN
NOISE_BOUND_PALETTE_MARGIN = 2.0
# Stochastic widths (reference reload variance comparable to clone-vs-ref on a
# clear majority of reload-measured rows) get a separate aggregate envelope
# verdict. All its constants (active-slice floor, comparable ratio, majority,
# quantiles, relative margin, exceed-share cap) live in ui_clone.fast.stochastic.
# envelope-consistent is range-consistent, NOT frame-equal and NOT a pass.
# Envelope reloads cover every non-candidate slice, capped per width.
ENVELOPE_MAX_EXTRA_SLICES = 40
# The envelope verdict is OFF by default: on four real runs of one clone its
# status flipped between runs for the same width, so it is not stable enough to
# gate or inform decisions. Detection and source evidence are always on.
ENVELOPE_ENV = "UI_CLONE_QA_ENVELOPE"


def envelope_enabled() -> bool:
    return os.environ.get(ENVELOPE_ENV, "").strip().lower() in ("1", "true", "yes", "on")
# Geometry-only image-state differences (same asset names, bounds off by a few
# px) are graded against the reload's own geometry variation. Bounds are
# rounded to integer px per frame, so the margin covers one rounding step on
# each edge; the reload must itself move at least the minimum, otherwise the
# site shows no per-load geometry noise and the difference stays a FAIL.
NOISE_BOUND_GEOMETRY_MARGIN_PX = 2.0
NOISE_BOUND_GEOMETRY_MIN_VARIATION_PX = 2.0
# "Same transform" for geometry-only pairing: matrix a-d within this absolute
# tolerance (about 3 degrees of tilt) and translation e/f within the px bound.
GEOMETRY_TRANSFORM_LINEAR_TOL = 0.05
GEOMETRY_TRANSFORM_TRANSLATE_TOL_PX = 4.0
# pixelmatch-style per-pixel normalized-RGB-distance threshold (0-1 scale);
# matches ui_clone.comparative_bench.scorer's DEFAULT_PIXEL_THRESHOLD (~10%
# fuzz) so anti-aliasing/subpixel-font noise doesn't register as a diff.
PIXEL_FUZZ = 0.10
# Relative tolerance for document/section height parity. Below this, a
# height delta is treated as layout jitter (fonts, lazy images); at/above,
# it is a real structural mismatch worth flagging before pixels are diffed.
HEIGHT_TOLERANCE_FRAC = 0.05
HEIGHT_TOLERANCE_MIN_PX = 24
# Reference bbox/section coordinates in recon.json are captured at this
# width (see recon's own docstring/contract) — section-height parity by
# selector is therefore only meaningful at this width.
REFERENCE_BBOX_WIDTH = 1440

GPU_FRAME_COUNT = 6
GPU_FRAME_WINDOW_S = 2.0
GPU_LIVENESS_CONTEXT_WAIT_S = 12.0
GPU_ORIGIN_TOLERANCE_MIN_PX = 80.0
GPU_ORIGIN_TOLERANCE_FRAC = 0.1
INTRO_SETTLE_POLL_MS = 300

_AGENT_BROWSER_TIMEOUT = 120
MASK_COLOR = (0, 0, 0)

USAGE = """usage: python -m ui_clone.fast qa <ref-url> <impl-url> <component> <session> \\
    [--ref-root tmp/ref] [--scope desktop|responsive|custom] [--widths 1440] \\
    [--slice-threshold 0.03] [--ssim-threshold 0.90]"""


# --------------------------------------------------------------------------
# agent-browser subprocess primitives (same pattern as
# ui_clone.section_capture_browser: bounded timeout, JSON-eval unwrap)
# --------------------------------------------------------------------------


def _timeout_output(data: bytes | str | None) -> str:
    """TimeoutExpired can carry partial bytes even when text mode was requested."""
    return data.decode("utf-8", "replace") if isinstance(data, bytes) else data or ""


def _run_agent_browser(args: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            check=False,
            timeout=_AGENT_BROWSER_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(
            exc.cmd,
            returncode=124,
            stdout=_timeout_output(exc.stdout),
            stderr=_timeout_output(exc.stderr) + f"\n[fast.qa] agent-browser timed out after {exc.timeout}s\n",
        )


# Navigation timeouts and how each was recovered, for the report (never hidden).
NAVIGATION_EVENTS: list[dict[str, Any]] = []

# Sessions whose page carries the QA canvas-hide style, mapped to the selectors
# it was built from. A reload discards the injected <style>, so `_reload`
# reinstalls it; otherwise a later reload (reveal-trigger confirmation, text
# variance probe) leaves one side's DOM layer showing live canvases.
_GPU_TOGGLE_SELECTORS: dict[str, list[str]] = {}
# Reloads after which the hide style could not be reinstalled.
GPU_TOGGLE_LOSSES: list[dict[str, Any]] = []


def _navigate(session: str, command: str, args: list[str], url: str | None) -> None:
    """open/reload that survives agent-browser's fixed ~25s navigation wait.

    A timeout with a document already committed continues; with none it retries
    once. A page that never commits is recorded as unrecovered so the report
    cannot pass on a blank page. Non-timeout failures keep the old behavior.
    """
    def run() -> navigation_recovery.NavResult:
        proc = _run_agent_browser(args)
        if not isinstance(proc, subprocess.CompletedProcess) or proc.returncode == 0:
            return navigation_recovery.NavResult(True)
        text = (proc.stderr or "").strip() or (proc.stdout or "").strip()
        timed_out = proc.returncode == 124 or navigation_recovery.is_timeout_text(text)
        return navigation_recovery.NavResult(False, timed_out, f"rc={proc.returncode}: {text[:300]}")

    def probe() -> dict[str, Any] | None:
        return navigation_recovery.parse_document_state(_eval_text(session, navigation_recovery.DOCUMENT_STATE_SCRIPT))

    try:
        event = navigation_recovery.navigate_with_recovery(run, probe, command=command, url=url)
    except navigation_recovery.NavigationTimeout as exc:
        event = exc.event
    except RuntimeError:
        return
    if event:
        NAVIGATION_EVENTS.append({"session": session, **event})


def _open(session: str, url: str) -> None:
    # A fresh document has no hide style; callers install it again explicitly.
    _GPU_TOGGLE_SELECTORS.pop(session, None)
    _navigate(session, "open", ["agent-browser", "--session", session, "open", url], url)


def _reload(session: str) -> None:
    _navigate(session, "reload", ["agent-browser", "--session", session, "reload"], None)
    selectors = _GPU_TOGGLE_SELECTORS.get(session)
    if selectors is not None and not install_gpu_toggle(session, selectors):
        # Without the style `set_gpu_hidden` is a silent no-op and the DOM layer
        # would show live canvases; surface it as a failing health check.
        _GPU_TOGGLE_SELECTORS.pop(session, None)
        GPU_TOGGLE_LOSSES.append({"session": session, "command": "reload"})


def _open_at_width(session: str, url: str, width: int) -> None:
    """Open, then size, then reload: the session's browser launches on `open`,
    so a viewport set before it is lost and the page would lay out at the
    browser default width."""
    _open(session, url)
    _set_viewport(session, width, DEFAULT_VIEWPORT_HEIGHT)
    _reload(session)


def _inner_width(session: str) -> int:
    try:
        return int(float(_unwrap_eval_json(_eval_text(session, "(() => innerWidth)()"))))
    except (TypeError, ValueError):
        return 0


def _set_viewport(session: str, width: int, height: int = DEFAULT_VIEWPORT_HEIGHT) -> None:
    _run_agent_browser(["agent-browser", "--session", session, "set", "viewport", str(width), str(height)])


def _eval_text(session: str, js: str) -> str:
    result = _run_agent_browser(["agent-browser", "--session", session, "eval", js])
    return (result.stdout or "").strip() if result.returncode == 0 else ""


def _unwrap_eval_json(raw: str) -> Any:
    """Unwrap agent-browser's (possibly double-encoded) eval JSON output."""
    v: Any = raw.strip()
    for _ in range(4):
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except (json.JSONDecodeError, ValueError):
                return None
        elif isinstance(v, dict):
            inner = v.get("data") if v.get("data") is not None else v.get("result")
            if inner is None:
                break
            v = inner
        else:
            break
    return v


def _scroll_to(session: str, y: float) -> None:
    _eval_text(session, scroll_driver.scroll_script(y))


def _doc_height(session: str) -> float:
    raw = _eval_text(session, scroll_driver.height_script())
    try:
        return float(_unwrap_eval_json(raw))
    except (TypeError, ValueError):
        return 0.0


def _scroll_driver(session: str) -> dict[str, Any] | None:
    """Receipt of the scroll driver this session chose, or None if unreadable."""
    try:
        return scroll_driver.parse_driver(_unwrap_eval_json(_eval_text(session, scroll_driver.driver_script())))
    except Exception:  # noqa: BLE001 - a missing receipt must not break QA
        return None


def _scroll_position(session: str) -> float:
    """Return NaN for an unavailable offset. Zero is an actual observation."""
    value = _unwrap_eval_json(_eval_text(session, scroll_driver.position_script()))
    if isinstance(value, bool) or not isinstance(value, int | float):
        return math.nan
    try:
        return float(value) if math.isfinite(value) else math.nan
    except OverflowError:
        return math.nan


def _element_height(session: str, selector: str) -> float | None:
    sel = json.dumps(selector)
    js = (
        f"(() => {{ const el = document.querySelector({sel}); "
        "if (!el) return null; return el.getBoundingClientRect().height; })()"
    )
    raw = _eval_text(session, js)
    data = _unwrap_eval_json(raw)
    if isinstance(data, int | float):
        return float(data)
    try:
        return float(raw.strip().strip('"'))
    except ValueError:
        return None


def _selector_exists(session: str, selector: str) -> bool:
    sel = json.dumps(selector)
    js = f"(() => !!document.querySelector({sel}))()"
    data = _unwrap_eval_json(_eval_text(session, js))
    return data is True or (isinstance(data, str) and data.strip() == "true")


def _screenshot(session: str, path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    result = _run_agent_browser(["agent-browser", "--session", session, "screenshot", str(path)])
    try:
        exists = path.is_file()
        size = path.stat().st_size if exists else 0
    except OSError:
        exists, size = False, 0
    if result.returncode == 0 and size > 0:
        return True
    category = (
        "timeout" if result.returncode == 124 else
        "command-failed" if result.returncode != 0 else
        "missing-file" if not exists else "empty-file"
    )
    diagnostic = {
        "session": session,
        "target": str(path),
        "returncode": result.returncode,
        "timeout": result.returncode == 124,
        "category": category,
        "fileExists": exists,
        "fileSize": size,
        "stdoutExcerpt": (result.stdout or "")[-2048:],
        "stderrExcerpt": (result.stderr or "")[-2048:],
    }
    try:
        _screenshot_failure_path(path).write_text(json.dumps(diagnostic, indent=2), encoding="utf-8")
    except OSError:
        pass
    return False


def _screenshot_failure_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.failure.json")


def _capture_failures(captures: dict[str, tuple[bool, Path]]) -> dict[str, str | None]:
    return {
        side: str(diagnostic) if diagnostic.is_file() else None
        for side, (captured, path) in captures.items()
        if not captured
        for diagnostic in [_screenshot_failure_path(path)]
    }


# --------------------------------------------------------------------------
# intro settle
# --------------------------------------------------------------------------


def wait_intro_settle(session: str, tmp_dir: Path, settle_ms: int | None) -> bool:
    """Observe readiness after recon's minimum delay; never certify by sleep.

    A static loader is still blocking, while a ready animated canvas need not
    stop moving. Two clear observations exclude a single transient gap. Each
    caller retains a bounded, attempt-local receipt, including probe failures.
    """
    tmp_dir.mkdir(parents=True, exist_ok=True)
    budget = intro_readiness.timeout_ms()
    started = time.monotonic()
    if settle_ms is not None and settle_ms > 0:
        time.sleep(min(settle_ms, budget) / 1000.0)
    # The minimum recon delay must not consume the readiness observation budget.
    observation_started = time.monotonic()
    deadline = observation_started + budget / 1000.0
    observations: list[dict[str, Any]] = []
    probe = intro_readiness.probe(tmp_dir)
    clear = 0
    ready = False
    while True:
        try:
            sample = _unwrap_eval_json(_eval_text(session, probe))
            if (not isinstance(sample, dict) or type(sample.get("ready")) is not bool
                    or not isinstance(sample.get("overlays"), list)):
                raise ValueError("readiness probe returned malformed evidence")
        except Exception as exc:  # noqa: BLE001 - unavailable evidence cannot certify readiness
            observations.append({"error": str(exc)[:500]})
            break
        observations.append(sample)
        clear = clear + 1 if (sample["ready"] is True and not sample["overlays"]
                            and not sample.get("scanLimited") and not sample.get("ambiguousMatches")
                            and not sample.get("unmeasurable")) else 0
        if clear >= 2:
            ready = True
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(INTRO_SETTLE_POLL_MS / 1000.0, remaining))
    (tmp_dir / "intro-readiness.json").write_text(json.dumps({
        "schemaVersion": 1, "status": "ready" if ready else "unmeasurable",
        "budgetMs": budget, "reconSettleMs": settle_ms,
        "minimumWaitMs": round((observation_started - started) * 1000),
        "observedMs": round((time.monotonic() - observation_started) * 1000),
        "waitedMs": round((time.monotonic() - started) * 1000),
        "observations": observations,
    }, indent=2), encoding="utf-8")
    return ready


# --------------------------------------------------------------------------
# health phase — the four highest-value runtime checks the strict gated
# pipeline ran separately (runtime-env-check.sh, preview-runtime-health-
# check.sh, blank-viewport-check.sh, regate_unresolved_imports.py,
# hydration-check.sh), ported into fast QA so a fully-green slice compare
# can never mask a wrong/stale build, an unbuildable tree, a blank page, a
# hydration crash, or mobile overflow. Runs once, before any width slice.
# --------------------------------------------------------------------------

HEALTH_HTTP_TIMEOUT_S = 5.0
BLANK_STD_DEV_THRESHOLD = 2.0
OPACITY_ZERO_THRESHOLD = 0.01
MOBILE_OVERFLOW_WIDTH = 390
MOBILE_OVERFLOW_TOLERANCE_PX = 1.0

_HASHED_ASSET_RE = re.compile(
    r"""(?:src|href)=["'](?P<path>/[^"'?#]*?assets/[^"'?#]+-[A-Za-z0-9_-]{6,}\.(?:js|css))(?:[?#][^"']*)?["']""",
    re.IGNORECASE,
)

_REGATE_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "skills" / "visual-debug" / "scripts" / "lib" / "regate_unresolved_imports.py"
)

# Narrow noise filters shared with hydration-check.sh; anything else counts.
_CONSOLE_IGNORE_RE = re.compile(
    r"favicon\.ico|chrome-extension://|\[Fast Refresh\]|__nextjs_|webpack-dev-server|"
    r"Download the React DevTools",
    re.IGNORECASE,
)
# Same hydration signatures hydration-check.sh looks for.
_HYDRATION_RE = re.compile(
    r"Hydration failed|did not match the server-rendered HTML|Text content did not match|"
    r"Expected server HTML to contain|HydrationMismatch|hydrating but some attributes|"
    r"Minified React error #41[89]|Minified React error #42[35]",
    re.IGNORECASE,
)


def _fetch_impl_page(url: str, timeout: float = HEALTH_HTTP_TIMEOUT_S) -> tuple[int | None, str, str | None]:
    """GET ``url``; returns (status, body, error). Never raises."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ui-clone-fast-qa/1"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed http(s) URL from caller
            body = resp.read()
            return resp.status, body.decode("utf-8", "replace"), None
    except urllib.error.HTTPError as exc:
        return exc.code, "", str(exc)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return None, "", str(exc)


def check_impl_reachable(status: int | None, html: str, error: str | None = None) -> dict[str, Any]:
    ok = status == 200 and len(html.strip()) > 0
    if ok:
        detail = f"HTTP {status}, {len(html)} bytes"
    elif status is not None and status != 200:
        detail = f"HTTP {status} (expected 200)"
    elif status == 200:
        detail = "HTTP 200 but empty body"
    else:
        detail = f"unreachable: {error or 'connection failed'}"
    return {"name": "impl-reachable", "pass": ok, "detail": detail}


def find_hashed_assets(html: str) -> list[str]:
    """Hashed build asset paths referenced by served HTML (e.g. Vite's
    ``/assets/index-<hash>.js``). Empty for a dev server, which serves
    unhashed module paths instead."""
    return sorted({m.group("path") for m in _HASHED_ASSET_RE.finditer(html)})


def check_stale_build(html: str, impl_root: Path | None) -> dict[str, Any]:
    """The served build's hashed assets must exist in ``<impl-root>/dist``:
    a wrong/stale build being served (orphan preview server, unrebuilt dist)
    would otherwise pass every downstream slice compare against old output.
    """
    if impl_root is None:
        return {"name": "stale-build", "pass": True, "detail": "skipped: no --impl-root"}
    assets = find_hashed_assets(html)
    if not assets:
        return {"name": "stale-build", "pass": True, "detail": "skipped: no hashed assets referenced (dev server)"}
    dist = impl_root / "dist"
    if not dist.is_dir():
        return {"name": "stale-build", "pass": True, "detail": f"skipped: {dist} not found"}
    missing = [asset for asset in assets if not (dist / asset.lstrip("/")).is_file()]
    ok = not missing
    detail = (
        "served build matches dist"
        if ok
        else f"served HTML references assets missing from dist (stale/wrong build served): {', '.join(missing)}"
    )
    return {"name": "stale-build", "pass": ok, "detail": detail}


def check_unresolved_imports(impl_root: Path | None) -> dict[str, Any]:
    """Reuses regate_unresolved_imports.py --check: a relative/alias import
    that cannot resolve on disk means the generated tree cannot build, which
    makes every downstream visual check meaningless."""
    if impl_root is None:
        return {"name": "unresolved-imports", "pass": True, "detail": "skipped: no --impl-root"}
    if not _REGATE_SCRIPT.is_file():
        return {"name": "unresolved-imports", "pass": True, "detail": "skipped: regate script not found"}
    result = subprocess.run(  # noqa: S603 - fixed-arg invocation of a repo script
        [sys.executable, str(_REGATE_SCRIPT), str(impl_root), "--check"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    ok = result.returncode == 0
    detail = "no unresolved imports" if ok else (result.stderr.strip()[-2000:] or "unresolved imports found")
    return {"name": "unresolved-imports", "pass": ok, "detail": detail}


def compute_std_dev(image_path: Path) -> float:
    """Grayscale pixel stddev — near-zero means a visually blank/flat frame."""
    with Image.open(image_path) as image:
        arr = np.asarray(image.convert("L"), dtype=np.float64)
    return float(arr.std())


def check_blank_viewport(ref_std: float, impl_std: float, ref_opacity: float, impl_opacity: float) -> dict[str, Any]:
    """Catches a copied loader lock (``body{opacity:0}``) without the
    original's runtime unlock: selectors still find elements, but nothing
    ever paints."""
    reasons: list[str] = []
    if impl_std <= BLANK_STD_DEV_THRESHOLD and ref_std > BLANK_STD_DEV_THRESHOLD:
        reasons.append(f"impl first viewport is blank (stddev={impl_std:.2f}) while ref is not (stddev={ref_std:.2f})")
    if impl_opacity <= OPACITY_ZERO_THRESHOLD and ref_opacity > OPACITY_ZERO_THRESHOLD:
        reasons.append(
            f"impl html/body opacity is {impl_opacity:.3f} while ref is {ref_opacity:.3f} — "
            "likely a copied loader lock without the original's unlock JS"
        )
    ok = not reasons
    return {"name": "blank-viewport", "pass": ok, "detail": "; ".join(reasons) if reasons else "viewport renders content"}


def normalize_console_message(text: str) -> str:
    """Strip volatile bits (urls, numbers) so the same error logged twice
    with different timestamps/ports still compares equal."""
    normalized = re.sub(r"https?://\S+", "<url>", text)
    normalized = re.sub(r"\d+", "#", normalized)
    return normalized.strip().lower()


def check_console_errors(ref_lines: list[str], impl_lines: list[str]) -> dict[str, Any]:
    """Fails on impl console/page errors NOT also present on ref (network
    404s for favicon and dev-tooling noise are ignored on both sides).
    Hydration-signature errors are called out explicitly."""
    ref_normalized = {normalize_console_message(line) for line in ref_lines if not _CONSOLE_IGNORE_RE.search(line)}
    impl_filtered = [line for line in impl_lines if not _CONSOLE_IGNORE_RE.search(line)]
    new_errors = [line for line in impl_filtered if normalize_console_message(line) not in ref_normalized]
    hydration_hits = [line for line in new_errors if _HYDRATION_RE.search(line)]
    other_hits = [line for line in new_errors if line not in hydration_hits]

    ok = not new_errors
    parts: list[str] = []
    if hydration_hits:
        parts.append(f"{len(hydration_hits)} hydration error(s), e.g. {hydration_hits[0][:200]!r}")
    if other_hits:
        parts.append(f"{len(other_hits)} other new console error(s), e.g. {other_hits[0][:200]!r}")
    detail = "; ".join(parts) if parts else "no new console errors vs ref"
    return {"name": "console-errors", "pass": ok, "detail": detail, "hydration": bool(hydration_hits)}


def compute_overflow(scroll_width: float, inner_width: float, tolerance: float = MOBILE_OVERFLOW_TOLERANCE_PX) -> bool:
    return scroll_width > inner_width + tolerance


def check_mobile_overflow(
    ref_overflows: bool, impl_overflows: bool, *, width: int = MOBILE_OVERFLOW_WIDTH,
) -> dict[str, Any]:
    ok = not (impl_overflows and not ref_overflows)
    detail = (
        f"impl has horizontal overflow at {width}px while ref does not"
        if not ok
        else "no horizontal overflow regression"
    )
    return {"name": "mobile-overflow", "pass": ok, "detail": detail}


_OPACITY_JS = (
    "(() => { const h = parseFloat(getComputedStyle(document.documentElement).opacity); "
    "const b = document.body ? parseFloat(getComputedStyle(document.body).opacity) : 1; "
    "return JSON.stringify({html: h, body: b}); })()"
)

_OVERFLOW_JS = (
    "(() => JSON.stringify({scrollWidth: document.documentElement.scrollWidth, innerWidth: innerWidth}))()"
)


def _root_opacity(session: str) -> float:
    data = _unwrap_eval_json(_eval_text(session, _OPACITY_JS))
    if isinstance(data, dict):
        try:
            html_opacity = float(data.get("html", 1.0))
            body_opacity = float(data.get("body", 1.0))
            return min(html_opacity, body_opacity)
        except (TypeError, ValueError):
            return 1.0
    return 1.0


def _overflow_metrics(session: str) -> tuple[float, float]:
    data = _unwrap_eval_json(_eval_text(session, _OVERFLOW_JS))
    if isinstance(data, dict):
        try:
            return float(data.get("scrollWidth", 0.0)), float(data.get("innerWidth", 0.0))
        except (TypeError, ValueError):
            return 0.0, 0.0
    return 0.0, 0.0


def _console_and_error_lines(session: str) -> list[str]:
    console_out = _run_agent_browser(["agent-browser", "--session", session, "console", "--clear"])
    error_out = _run_agent_browser(["agent-browser", "--session", session, "errors", "--clear"])
    lines: list[str] = []
    for line in (console_out.stdout or "").splitlines():
        match = re.match(r"^\[(?:error|warn)\]\s*(.*)$", line)
        if match:
            lines.append(match.group(1))
    for line in (error_out.stdout or "").splitlines():
        if line.strip():
            lines.append(line.strip())
    return lines


def run_health(
    ref_session: str,
    impl_session: str,
    ref_url: str,
    impl_url: str,
    out_root: Path,
    *,
    impl_root: Path | None,
    intro_settle_ms: int | None,
    required_widths: list[int] | None = None,
) -> dict[str, Any]:
    """The health phase: reuses the ref/impl sessions ``run_qa`` already
    owns, and leaves them open (closed in ``run_qa``'s existing finally
    block) — callers must run this before any width sweep."""
    health_widths = required_widths or list(DEFAULT_WIDTHS)
    primary_width = health_widths[0]
    health_dir = out_root / "_health"
    checks: list[dict[str, Any]] = []

    status, html, error = _fetch_impl_page(impl_url)
    reachable = check_impl_reachable(status, html, error)
    checks.append(reachable)
    checks.append(check_stale_build(html, impl_root))
    checks.append(check_unresolved_imports(impl_root))

    if reachable["pass"]:
        _open_at_width(ref_session, ref_url, primary_width)
        _open_at_width(impl_session, impl_url, primary_width)
        readiness = {
            "ref": wait_intro_settle(ref_session, health_dir / "settle-ref", intro_settle_ms) is not False,
            "impl": wait_intro_settle(impl_session, health_dir / "settle-impl", intro_settle_ms) is not False,
        }
        if not all(readiness.values()):
            checks.append({"name": "intro-readiness", "pass": False, "unmeasurable": True,
                           "detail": "UNMEASURABLE: intro readiness not established", "sides": readiness,
                           "evidenceDir": str(health_dir)})
            return {"checks": checks, "pass": False}

        ref_shot = health_dir / f"ref-{primary_width}.png"
        impl_shot = health_dir / f"impl-{primary_width}.png"
        ref_captured = _screenshot(ref_session, ref_shot)
        impl_captured = _screenshot(impl_session, impl_shot)
        if ref_captured and impl_captured:
            ref_std = compute_std_dev(ref_shot)
            impl_std = compute_std_dev(impl_shot)
            ref_opacity = _root_opacity(ref_session)
            impl_opacity = _root_opacity(impl_session)
            checks.append(check_blank_viewport(ref_std, impl_std, ref_opacity, impl_opacity))
        else:
            missing = [
                label for label, ok in (("ref", ref_captured), ("impl", impl_captured)) if not ok
            ]
            checks.append(
                {
                    "name": "blank-viewport",
                    "pass": False,
                    "unmeasurable": True,
                    "detail": f"unmeasurable: first-viewport screenshot capture failed ({', '.join(missing)})",
                }
            )

        ref_lines = _console_and_error_lines(ref_session)
        impl_lines = _console_and_error_lines(impl_session)
        checks.append(check_console_errors(ref_lines, impl_lines))

        overflow_checks = []
        for width in health_widths:
            if width != primary_width:
                _open_at_width(ref_session, ref_url, width)
                _open_at_width(impl_session, impl_url, width)
                readiness = {
                    "ref": wait_intro_settle(ref_session, health_dir / f"settle-ref-{width}", intro_settle_ms) is not False,
                    "impl": wait_intro_settle(impl_session, health_dir / f"settle-impl-{width}", intro_settle_ms) is not False,
                }
            if not all(readiness.values()):
                overflow_checks.append({"pass": False, "width": width, "unmeasurable": True,
                                        "detail": "UNMEASURABLE: intro readiness not established",
                                        "sides": readiness, "evidenceDir": str(health_dir)})
                continue
            ref_scroll_w, ref_inner_w = _overflow_metrics(ref_session)
            impl_scroll_w, impl_inner_w = _overflow_metrics(impl_session)
            result = check_mobile_overflow(
                compute_overflow(ref_scroll_w, ref_inner_w),
                compute_overflow(impl_scroll_w, impl_inner_w),
                width=width,
            )
            overflow_checks.append({**result, "width": width})
        checks.append({
            "name": "mobile-overflow",  # Retain the historical receipt key.
            "pass": all(result["pass"] for result in overflow_checks),
            "widths": health_widths,
            "results": overflow_checks,
            "detail": "; ".join(f"{result['width']}px: {result['detail']}" for result in overflow_checks),
        })
    else:
        skip = "skipped: impl unreachable"
        checks.append({"name": "blank-viewport", "pass": True, "detail": skip})
        checks.append({"name": "console-errors", "pass": True, "detail": skip, "hydration": False})
        checks.append({"name": "mobile-overflow", "pass": True, "detail": skip})

    return {"checks": checks, "pass": all(check["pass"] for check in checks)}


# --------------------------------------------------------------------------
# recon.json loading (degrades gracefully when absent)
# --------------------------------------------------------------------------


def load_recon(ref_root: Path) -> dict[str, Any] | None:
    recon_path = ref_root / "recon.json"
    if not recon_path.is_file():
        return None
    try:
        data = json.loads(recon_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def resolve_widths(recon: dict[str, Any] | None, override: list[int] | None) -> list[int]:
    # Recon may be a targeted capture. Only an explicit QA override may narrow
    # the final sweep; recon metadata cannot replace its canonical widths.
    if override:
        return override
    return list(DEFAULT_WIDTHS)


def resolve_intro_settle_ms(recon: dict[str, Any] | None) -> int | None:
    if not recon:
        return None
    value = recon.get("introSettleMs")
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return int(value)
    return None


# --------------------------------------------------------------------------
# GPU-region masking
# --------------------------------------------------------------------------


def gpu_rects_for_slice(
    gpu_surfaces: list[dict[str, Any]],
    *,
    width: int,
    scroll_offset: float,
    viewport_height: int,
    reference_width: int = REFERENCE_BBOX_WIDTH,
) -> list[tuple[int, int, int, int]]:
    """Project recon's 1440px-document-coordinate GPU bboxes into this
    width/scroll-offset slice's pixel space, clipped to the viewport.
    Returns (x0, y0, x1, y1) pixel rects ready for ImageDraw."""
    scale = width / float(reference_width or REFERENCE_BBOX_WIDTH)
    rects: list[tuple[int, int, int, int]] = []
    for surface in gpu_surfaces:
        bbox = surface.get("bbox") if isinstance(surface, dict) else None
        if not isinstance(bbox, dict):
            continue
        try:
            x = float(bbox.get("x", 0.0)) * scale
            y = float(bbox.get("y", 0.0)) * scale
            w = float(bbox.get("width", 0.0)) * scale
            h = float(bbox.get("height", 0.0)) * scale
        except (TypeError, ValueError):
            continue
        if surface.get("fixed"):
            # A fixed/sticky surface stays at its viewport position while its
            # section scrolls: mask it in every slice inside that section.
            span = surface.get("range") if isinstance(surface.get("range"), dict) else None
            if span is None:
                continue
            try:
                top = float(span.get("top", 0.0)) * scale
                bottom = float(span.get("bottom", 0.0)) * scale
            except (TypeError, ValueError):
                continue
            if not (top <= scroll_offset < bottom):
                continue
            y0 = y
        else:
            y0 = y - scroll_offset
        y1 = y0 + h
        cy0 = max(0.0, y0)
        cy1 = min(float(viewport_height), y1)
        if cy1 <= cy0 or w <= 0:
            continue
        cx0 = max(0.0, x)
        cx1 = min(float(width), x + w)
        if cx1 <= cx0:
            continue
        rects.append((int(cx0), int(cy0), int(cx1), int(cy1)))
    return rects


def paint_mask(image: Image.Image, rects: list[tuple[int, int, int, int]], color: tuple[int, int, int] = MASK_COLOR) -> Image.Image:
    """Paint solid rects (GPU regions) onto a COPY of ``image`` so masked
    regions never contribute to the pixel/SSIM diff. Both sides must be
    painted identically or the mask itself becomes a false diff."""
    out = image.convert("RGB").copy()
    if rects:
        draw = ImageDraw.Draw(out)
        for x0, y0, x1, y1 in rects:
            draw.rectangle([x0, y0, max(x0, x1 - 1), max(y0, y1 - 1)], fill=color)
    return out


# --------------------------------------------------------------------------
# slice diff
# --------------------------------------------------------------------------


def pixel_diff_fraction(a: np.ndarray, b: np.ndarray, threshold: float = PIXEL_FUZZ) -> float:
    """pixelmatch-style per-pixel normalized-RGB-distance fraction. Shapes
    must match (both slices are captured at the same viewport size)."""
    if a.shape != b.shape:
        raise ValueError(f"shape mismatch: {a.shape} vs {b.shape}")
    diff = a.astype(np.float64) - b.astype(np.float64)
    dist = np.sqrt(np.sum(diff * diff, axis=-1)) / np.sqrt(3.0)
    different = dist > threshold
    return float(np.count_nonzero(different)) / float(different.size)


def _rgb_comparison(ref: Image.Image, other: Image.Image) -> dict[str, Any]:
    """Compare native RGB values in the supplied pair before masking or resizing."""
    if ref.size != other.size:
        return {"status": "size-mismatch", "identical": False, "changedPixels": None,
                "refSize": list(ref.size), "otherSize": list(other.size)}
    # Subtract in signed space so a one-level change cannot wrap to 255.
    delta = np.asarray(ref.convert("RGB"), dtype=np.int16) - np.asarray(other.convert("RGB"))
    np.abs(delta, out=delta)
    maximum = int(delta.max())
    changed = int(np.count_nonzero(delta.any(axis=2))) if maximum else 0
    return {"status": "compared", "identical": changed == 0, "changedPixels": changed,
            "totalPixels": ref.width * ref.height, "maxChannelDelta": maximum}


def _slice_ssim(ref: Path, other: Path) -> float:
    """Reject invalid evidence before calibration, thresholding or display rounding."""
    score = multiscale_ssim(ref, other)
    if not -1.0 <= score <= 1.0:
        raise ValueError(f"Invalid slice SSIM: {score}")
    return score


def compare_slice(
    ref_image: Image.Image,
    impl_image: Image.Image,
    *,
    calibration_image: Image.Image | None = None,
    gpu_rects: list[tuple[int, int, int, int]],
    slice_threshold: float,
    ssim_threshold: float,
    ref_out: Path,
    impl_out: Path,
    diff_out: Path,
) -> dict[str, Any]:
    """Mask GPU regions identically on both sides, diff the rest, and
    persist the masked ref/impl/diff PNGs (worst-slice evidence)."""
    ref_masked = paint_mask(ref_image, gpu_rects)
    impl_masked = paint_mask(impl_image, gpu_rects)
    if ref_masked.size != impl_masked.size:
        impl_masked = impl_masked.resize(ref_masked.size, Image.Resampling.BICUBIC)
    ref_arr = np.asarray(ref_masked, dtype=np.float32) / 255.0
    impl_arr = np.asarray(impl_masked, dtype=np.float32) / 255.0
    diff_fraction = pixel_diff_fraction(ref_arr, impl_arr)

    ref_out.parent.mkdir(parents=True, exist_ok=True)
    impl_out.parent.mkdir(parents=True, exist_ok=True)
    diff_out.parent.mkdir(parents=True, exist_ok=True)
    ref_masked.save(ref_out)
    impl_masked.save(impl_out)
    diff_img = Image.fromarray((np.abs(ref_arr - impl_arr) * 255.0).astype(np.uint8))
    diff_img.save(diff_out)

    ssim = _slice_ssim(ref_out, impl_out)
    effective_slice_threshold = slice_threshold
    effective_ssim_threshold = ssim_threshold
    calibration: dict[str, Any] | None = None
    if calibration_image is not None:
        calibration_masked = paint_mask(calibration_image, gpu_rects)
        if calibration_masked.size != ref_masked.size:
            calibration_masked = calibration_masked.resize(ref_masked.size, Image.Resampling.BICUBIC)
        calibration_arr = np.asarray(calibration_masked, dtype=np.float32) / 255.0
        calibration_diff = pixel_diff_fraction(ref_arr, calibration_arr)
        calibration_path = ref_out.with_name(ref_out.stem + "-selfcal.png")
        calibration_masked.save(calibration_path)
        calibration_ssim = _slice_ssim(ref_out, calibration_path)
        measurable = calibration_diff <= SELF_CAL_MAX_DIFF and calibration_ssim >= SELF_CAL_MIN_SSIM
        effective_slice_threshold = max(slice_threshold, calibration_diff + SELF_CAL_DIFF_MARGIN)
        effective_ssim_threshold = min(ssim_threshold, calibration_ssim - SELF_CAL_SSIM_MARGIN)
        calibration = {
            "diffFraction": round(calibration_diff, 4),
            "ssim": calibration_ssim,
            "rgbComparison": _rgb_comparison(ref_image, calibration_image),
            "pass": measurable,
            "source": "sameSession",
            "path": str(calibration_path),
        }
    else:
        # Low-level callers may use compare_slice for deterministic fixture
        # math. The production capture path always supplies a second reference
        # image and records the calibration block.
        measurable = True
    passed = (
        measurable
        and diff_fraction <= effective_slice_threshold
        and ssim >= effective_ssim_threshold
    )
    widened = passed and (diff_fraction > slice_threshold or ssim < ssim_threshold)
    return {
        "diffFraction": round(diff_fraction, 4),
        "ssim": ssim,
        "rgbComparison": _rgb_comparison(ref_image, impl_image),
        "pass": passed,
        "widened": widened,
        "selfCalibration": calibration,
        "effectiveSliceThreshold": round(effective_slice_threshold, 4),
        "effectiveSsimThreshold": effective_ssim_threshold,
        "refPath": str(ref_out),
        "implPath": str(impl_out),
        "diffPath": str(diff_out),
    }


# --------------------------------------------------------------------------
# GPU surface verification (reuses ui_clone.canvas_motion)
# --------------------------------------------------------------------------


def capture_motion_frames(session: str, out_dir: Path, *, count: int, window_s: float) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    interval = window_s / max(count - 1, 1)
    frames: list[Path] = []
    for i in range(count):
        path = out_dir / f"frame-{i:02d}.png"
        if _screenshot(session, path):
            frames.append(path)
        if i < count - 1:
            time.sleep(interval)
    return frames



def gpu_sample_context(session: str) -> dict[str, Any]:
    """Observe sample conditions; document age is not experience-ready age."""
    started = time.monotonic()
    result: dict[str, Any] = {
        "hostMonotonicSeconds": started,
        "hostWallTime": datetime.now(UTC).isoformat(),
    }
    script = """(() => {
      const now = performance.now();
      const navigation = performance.getEntriesByType('navigation')[0];
      return {schema: 'gpu-sample-context-v1', hidden: document.hidden,
        visibilityState: document.visibilityState, readyState: document.readyState,
        documentAgeMs: now, timeOriginMs: performance.timeOrigin, wallTimeMs: Date.now(),
        loadEventAgeMs: navigation?.loadEventEnd > 0 ? now - navigation.loadEventEnd : null,
        viewport: {width: innerWidth, height: innerHeight, devicePixelRatio},
        scroll: {x: scrollX, y: scrollY}};
    })()"""
    try:
        data = _unwrap_eval_json(_eval_text(session, script))
        if not isinstance(data, dict):
            raise ValueError("sampling context is not an object")
        # Retain a known hidden observation even when another field is malformed.
        if type(data.get("hidden")) is bool:
            result["hidden"] = data["hidden"]
        if data.get("visibilityState") in {"visible", "hidden", "prerender"}:
            result["visibilityState"] = data["visibilityState"]
        if (type(data.get("hidden")) is not bool
                or data.get("visibilityState") not in {"visible", "hidden", "prerender"}
                or data.get("readyState") not in {"loading", "interactive", "complete"}):
            raise ValueError("sampling visibility or document readiness is unavailable")
        for key in ("documentAgeMs", "timeOriginMs", "wallTimeMs"):
            if type(data.get(key)) not in (int, float) or not math.isfinite(data[key]) or data[key] < 0:
                raise ValueError(f"invalid sampling {key}")
        for key, names in (("viewport", ("width", "height", "devicePixelRatio")), ("scroll", ("x", "y"))):
            values = data.get(key)
            if not isinstance(values, dict) or any(
                type(values.get(name)) not in (int, float) or not math.isfinite(values[name])
                or (key == "viewport" and values[name] <= 0) for name in names
            ):
                raise ValueError(f"invalid sampling {key}")
        age = data.get("loadEventAgeMs")
        if age is not None and (type(age) not in (int, float) or not math.isfinite(age) or age < 0):
            raise ValueError("invalid sampling loadEventAgeMs")
        result.update({key: data[key] for key in (
            "hidden", "visibilityState", "readyState", "documentAgeMs", "timeOriginMs", "wallTimeMs",
        )})
        result.update(viewport={key: data["viewport"][key] for key in ("width", "height", "devicePixelRatio")},
                      scroll={key: data["scroll"][key] for key in ("x", "y")}, loadEventAgeMs=age,
                      status="observed")
    except Exception as exc:  # noqa: BLE001 - unavailable context must remain explicit
        result.update(status="unavailable", error=str(exc)[:500])
    result["probeDurationMs"] = round((time.monotonic() - started) * 1000, 3)
    return result


def capture_gpu_sample(session: str, out_dir: Path) -> tuple[list[Path], dict[str, Any]]:
    """Keep the frame API intact and bracket each side's own sampling window."""
    before = gpu_sample_context(session)
    started = time.monotonic()
    started_wall = datetime.now(UTC).isoformat()
    frames = capture_motion_frames(session, out_dir, count=GPU_FRAME_COUNT, window_s=GPU_FRAME_WINDOW_S)
    ended = time.monotonic()
    ended_wall = datetime.now(UTC).isoformat()
    after = gpu_sample_context(session)
    observations = (before, after)
    if any(row.get("hidden") is True or row.get("visibilityState") in {"hidden", "prerender"}
           for row in observations):
        visibility = "hidden"
    elif all(row.get("status") == "observed" and row.get("hidden") is False
             and row.get("visibilityState") == "visible" for row in observations):
        visibility = "visible-at-boundaries"
    else:
        visibility = "unverified"
    receipt = {
        "schemaVersion": 1, "visibility": visibility, "before": before, "after": after,
        "sampleStartedMonotonicSeconds": started, "sampleEndedMonotonicSeconds": ended,
        "sampleStartedWallTime": started_wall, "sampleEndedWallTime": ended_wall,
        "sampleDurationMs": round((ended - started) * 1000, 3),
        "requestedFrameCount": GPU_FRAME_COUNT, "capturedFrameCount": len(frames),
        "requestedWindowSeconds": GPU_FRAME_WINDOW_S,
        "coverage": "Boundary observations only; intermediate visibility is not verified.",
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "sampling-context.json"
    path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return frames, {**receipt, "path": str(path)}


def crop_frames(frames: list[Path], region: tuple[int, int, int, int]) -> list[Path]:
    """Crop each frame to ``region`` (x0, y0, x1, y1), writing `<name>-crop.png`
    next to it, so motion and palette are judged on the surface alone.

    An invalid crop returns no frames, never the unrelated full viewport.
    """
    cropped: list[Path] = []
    for frame in frames:
        out = frame.with_name(frame.stem + "-crop.png")
        with Image.open(frame) as image:
            box = (
                max(0, min(region[0], image.width)), max(0, min(region[1], image.height)),
                max(0, min(region[2], image.width)), max(0, min(region[3], image.height)),
            )
            if box[2] <= box[0] or box[3] <= box[1]:
                return []
            image.crop(box).save(out)
        cropped.append(out)
    return cropped


def surface_viewport_rect(
    session: str, selector: str, semantic_aliases: list[str] | None = None,
) -> dict[str, Any]:
    """Measure a uniquely identified reference surface after scroll activation."""
    script = (
        "(() => { const nodes = document.querySelectorAll(" + json.dumps(selector) + ");"
        " if (nodes.length !== 1) return {count: nodes.length};"
        " const aliases = " + json.dumps(semantic_aliases or []) + ";"
        " const validatedAliases = aliases.filter(alias => { try {"
        " const matches = document.querySelectorAll(alias);"
        " return matches.length === 1 && matches[0] === nodes[0]; } catch (_) { return false; } });"
        " const r = nodes[0].getBoundingClientRect();"
        " return {count: 1, validatedAliases, rect: {x: r.x, y: r.y, width: r.width, height: r.height}}; })()"
    )
    data = _unwrap_eval_json(_eval_text(session, script))
    if not isinstance(data, dict) or data.get("count") != 1 or not isinstance(data.get("rect"), dict):
        raise ValueError("reference surface selector is missing, ambiguous, or unmeasurable")
    rect = dict(data["rect"])
    if semantic_aliases is not None:
        validated = data.get("validatedAliases")
        if not isinstance(validated, list) or any(not isinstance(alias, str) or alias not in semantic_aliases for alias in validated):
            raise ValueError("reference semantic alias validation is unavailable or malformed")
        rect["validatedAliases"] = validated
    return rect


def scroll_reachability(session: str, requested_offset: float) -> dict[str, Any]:
    """Retain scroll-driver evidence without treating a request as progress."""
    result: dict[str, Any] = {"requestedOffset": requested_offset}
    try:
        data = _unwrap_eval_json(_eval_text(session, scroll_driver.diagnostic_script()))
    except Exception:  # noqa: BLE001 - crop verdict remains authoritative
        return result
    if isinstance(data, dict):
        if data.get("driver") in {"lenis", "locomotive", "element", "native"}:
            result["selectedDriver"] = data["driver"]
        if isinstance(data.get("offset"), int | float) and math.isfinite(float(data["offset"])):
            result["observedOffset"] = float(data["offset"])
    return result


def _surface_shown(session: str, selectors: list[str]) -> bool | None:
    """True when a selector finds one visible node, False when it is hidden, None when no selector finds one."""
    script = (
        "(() => { for (const selector of " + json.dumps(selectors) + ") {"
        " const nodes = document.querySelectorAll(selector); if (nodes.length !== 1) continue;"
        " const r = nodes[0].getBoundingClientRect(); let shown = getComputedStyle(nodes[0]).visibility === 'visible' &&"
        " r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;"
        " for (let n = nodes[0]; n; n = n.parentElement) shown = shown && Number(getComputedStyle(n).opacity) > 0.01;"
        " return {shown}; } return {}; })()"
    )
    data = _unwrap_eval_json(_eval_text(session, script))
    return data.get("shown") is True if isinstance(data, dict) and "shown" in data else None


LATE_SURFACE_MIN_DRAWN = 0.5
# A thin line across the window changes about 0.2 levels on average.
LINE_MIN_DRAWN = 0.1


def _surface_drawn(session: str, selector: str, folder: Path) -> float:
    """Mean change of the picture, in levels of 255, when this node alone is hidden. Other motion is taken off.

    A layer can be mounted and opaque under a section that covers it. Two pictures of the cover prove nothing.
    """
    hide = ("(() => { const node = document.querySelector(" + json.dumps(selector) + "); if (!node) return false;"
            " %s return true; })()")
    shots = [folder / name for name in ("shown.png", "again.png", "hidden.png")]
    taken = _screenshot(session, shots[0]) and _screenshot(session, shots[1])
    _eval_text(session, hide % "node.dataset.uiCloneVisibility = node.style.visibility; node.style.visibility = 'hidden';")
    try:
        taken = _screenshot(session, shots[2]) and taken
    finally:
        _eval_text(session, hide % "node.style.visibility = node.dataset.uiCloneVisibility || ''; delete node.dataset.uiCloneVisibility;")
    if not taken:
        return 0.0
    shown, again, hidden = (np.asarray(Image.open(path).convert("RGB"), dtype=np.int16) for path in shots)
    if not shown.shape == again.shape == hidden.shape:
        return 0.0
    return float(np.abs(hidden - again).mean() - np.abs(again - shown).mean())


def _late_surface_offset(session: str, selectors: list[str], bottom: float, folder: Path,
                         start: float = DEFAULT_VIEWPORT_HEIGHT, least: float = LATE_SURFACE_MIN_DRAWN) -> tuple[float, str] | None:
    """Scroll down to where a fixed surface that mounts late, or a sticky one, draws most, and return that offset and its selector."""
    best: tuple[float, float, str] | None = None
    offset = float(start)
    while offset <= bottom - DEFAULT_VIEWPORT_HEIGHT:
        _scroll_to(session, offset)
        time.sleep(0.3)
        name = next((name for name in selectors if _surface_shown(session, [name])), None)
        if name is not None:
            drawn = _surface_drawn(session, name, folder / f"{offset:06.0f}")
            if drawn >= least and (best is None or drawn > best[0]):
                best = (drawn, offset, name)
        offset += DEFAULT_VIEWPORT_HEIGHT
    return best[1:] if best else None


def _sticky_offset(session: str, selector: str, names: list[str], offset: float, bottom: float) -> float | None:
    """The offset that brings a surface to the top of the window when less than half of it shows at `offset`."""
    try:
        rect = surface_viewport_rect(session, selector, names) if names else surface_viewport_rect(session, selector)
        y, height = float(rect["y"]), float(rect["height"])
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, subprocess.SubprocessError):
        return None  # The measurement below reports the reason.
    if not (math.isfinite(y) and math.isfinite(height)) or height <= 0:
        return None
    shown = min(y + height, DEFAULT_VIEWPORT_HEIGHT) - max(y, 0.0)
    if y <= 0 or shown >= min(height, DEFAULT_VIEWPORT_HEIGHT) / 2 or offset + y >= bottom:
        return None
    return offset + y


def check_gpu_surface(
    ref_session: str,
    impl_session: str,
    surface: dict[str, Any],
    out_root: Path,
    *,
    ref_url: str,
    impl_url: str,
    intro_settle_ms: int | None = None,
    align_variants: bool = False,
    reference_width: int = REFERENCE_BBOX_WIDTH,
    surface_index: int = 0,
) -> dict[str, Any]:
    selector = surface.get("selector") if isinstance(surface.get("selector"), str) else None
    bbox_raw = surface.get("bbox")
    bbox: dict[str, Any] = bbox_raw if isinstance(bbox_raw, dict) else {}
    # Selectors can repeat (especially "canvas"); index survives slug truncation.
    slug = f"{_slug(selector or 'gpu-surface')}-{surface_index}"
    result: dict[str, Any] = {"selector": selector, "surfaceIndex": surface_index,
                              "artifactDir": str(out_root / "gpu" / slug)}

    if not selector:
        result["verdict"] = "incomplete"
        result["reason"] = "recon gpuSurfaces entry missing a selector"
        return result

    # Compare the same screen region on both sides: a clone rarely keeps the
    # original's selector path, so selector matching would fail good clones.
    span: dict[str, Any] = surface["range"] if isinstance(surface.get("range"), dict) else {}
    try:
        bbox_x, bbox_y, bbox_w, bbox_h = (float(bbox.get(key, 0.0)) for key in ("x", "y", "width", "height"))
        scroll_y = max(0.0, float(span.get("top", 0.0))) if surface.get("fixed") else max(0.0, bbox_y - 150.0)
        if not all(math.isfinite(value) for value in (bbox_x, bbox_y, bbox_w, bbox_h, scroll_y)) or bbox_w <= 0 or bbox_h <= 0:
            raise ValueError("surface geometry must be finite with positive dimensions")
    except (TypeError, ValueError, OverflowError) as exc:
        result.update(verdict="incomplete", reason=f"invalid surface capture geometry: {exc}")
        return result
    result["captureScrollY"] = scroll_y
    _open_at_width(ref_session, ref_url, reference_width)
    _open_at_width(impl_session, impl_url, reference_width)
    readiness = {
        "ref": wait_intro_settle(ref_session, out_root / "gpu" / slug / "settle-ref", intro_settle_ms) is not False,
        "impl": wait_intro_settle(impl_session, out_root / "gpu" / slug / "settle-impl", intro_settle_ms) is not False,
    }
    result["introReadiness"] = readiness
    if not all(readiness.values()):
        result.update(verdict="incomplete", reason="UNMEASURABLE: intro readiness not established")
        return result
    if align_variants:
        result["referenceVariant"] = align_reference_variant(
            ref_session, impl_session, out_root / "gpu" / slug / "variant", intro_settle_ms
        )
        if result["referenceVariant"].get("unmeasurable"):
            result.update(verdict="incomplete", reason="UNMEASURABLE: variant reload intro not ready")
            return result
    aliases = surface.get("semanticAliases")
    names = [alias for alias in aliases if isinstance(alias, str)] if isinstance(aliases, list) else []
    bottom = span.get("bottom")
    if surface.get("fixed") and names and isinstance(bottom, int | float) and math.isfinite(bottom):
        # Recon scrolls the whole page first, so it can record a layer that a new visit has not mounted yet.
        _scroll_to(ref_session, scroll_y)
        time.sleep(0.3)
        if _surface_shown(ref_session, names) is None:
            late = _late_surface_offset(ref_session, names, float(bottom), out_root / "gpu" / slug / "late")
            if late is not None:
                scroll_y, selector = late
                result.update(captureScrollY=scroll_y, mountsOnScroll=True)
                for offset in range(DEFAULT_VIEWPORT_HEIGHT, int(scroll_y), DEFAULT_VIEWPORT_HEIGHT):
                    _scroll_to(impl_session, offset)
                    time.sleep(0.3)
    if surface.get("fixed") and isinstance(bottom, int | float) and math.isfinite(bottom):
        # A sticky surface can start far below the top of its section, so the section's top does not show it.
        _scroll_to(ref_session, scroll_y)
        time.sleep(0.3)
        lower = _sticky_offset(ref_session, selector, names, scroll_y, float(bottom))
        if lower is not None:
            # It can arrive empty and draw only further down.
            drawing = _late_surface_offset(ref_session, names or [selector], float(bottom), out_root / "gpu" / slug / "sticky", lower, LINE_MIN_DRAWN)
            result.update(captureScrollY=drawing[0] if drawing else lower, belowSectionTop=True)
            if drawing is None:
                result.update(verdict="incomplete", reason="UNMEASURABLE: the surface was not seen to draw at any offset of its section")
                return result
            scroll_y, selector = drawing
            for offset in range(DEFAULT_VIEWPORT_HEIGHT, int(scroll_y), DEFAULT_VIEWPORT_HEIGHT):
                _scroll_to(impl_session, offset)
                time.sleep(0.3)
    # Both pages arrive and are photographed together: an entrance that has ended on one side is not a difference.
    _both(partial(_scroll_to, ref_session, scroll_y), partial(_scroll_to, impl_session, scroll_y))
    time.sleep(0.3)
    result["scrollReachability"] = scroll_reachability(ref_session, scroll_y)

    try:
        if isinstance(aliases, list):
            live_rect = surface_viewport_rect(ref_session, selector, names)
            if not isinstance(live_rect.get("validatedAliases"), list):
                raise ValueError("reference semantic alias validation is unavailable")
            result["validatedReferenceAliases"] = live_rect.pop("validatedAliases")
        else:
            live_rect = surface_viewport_rect(ref_session, selector)
        x, y, width, height = (float(live_rect[key]) for key in ("x", "y", "width", "height"))
        if not all(math.isfinite(value) for value in (x, y, width, height)) or width <= 0 or height <= 0:
            raise ValueError("live surface geometry must be finite with positive dimensions")
        region = (
            int(max(0.0, x)), int(max(0.0, y)),
            int(min(float(reference_width), x + width)),
            int(min(float(DEFAULT_VIEWPORT_HEIGHT), y + height)),
        )
        result.update(liveReferenceRect=live_rect, captureRegion=list(region))
        result["scrollReachability"]["liveReferenceRect"] = live_rect
        if region[2] <= region[0] or region[3] <= region[1]:
            raise ValueError("reference target not reached: intended surface region is outside the capture viewport or has an invalid crop")
    except (KeyError, TypeError, ValueError, OverflowError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        result.update(verdict="incomplete", reason=f"surface crop is unmeasurable: {exc}")
        return result

    (ref_frames, ref_context), (impl_frames, impl_context) = _both(
        partial(capture_gpu_sample, ref_session, out_root / "gpu" / slug / "ref"),
        partial(capture_gpu_sample, impl_session, out_root / "gpu" / slug / "impl"),
    )
    result["samplingContext"] = {"ref": ref_context, "impl": impl_context}
    context_problems = [f"{side} sampling visibility {context['visibility']}"
                        for side, context in result["samplingContext"].items()
                        if context["visibility"] != "visible-at-boundaries"]
    context_reason = "UNMEASURABLE: " + "; ".join(context_problems) if context_problems else None
    if not ref_frames or not impl_frames:
        result["verdict"] = "incomplete" if context_reason else "fail"
        result["reason"] = context_reason or "failed to capture motion frames for one or both sides"
        return result

    try:
        ref_frames = crop_frames(ref_frames, region)
        impl_frames = crop_frames(impl_frames, region)
    except (OSError, ValueError) as exc:
        result.update(verdict="incomplete", reason=f"surface frame crop failed: {exc}")
        return result
    if not ref_frames or not impl_frames:
        result.update(verdict="incomplete", reason="intended surface crop is invalid for one or more captured frames")
        return result

    ref_summary = canvas_motion.motion_summary_from_paths(ref_frames)
    impl_summary = canvas_motion.motion_summary_from_paths(impl_frames)
    result["motionSummaries"] = {
        side: {key: summary.get(key) for key in ("frameCount", "meanFrameDelta", "animates", "changes")}
        for side, summary in (("ref", ref_summary), ("impl", impl_summary))
    }
    result["refAnimates"] = ref_summary.get("animates")
    result["implAnimates"] = impl_summary.get("animates")
    if context_reason:
        result.update(verdict="incomplete", reason=context_reason)
    else:
        status, reason = canvas_motion.motion_verdict(ref_summary, impl_summary)
        result.update(verdict=status, reason=reason)
    return result


def _slug(text: str) -> str:
    out = "".join(c if c.isalnum() else "-" for c in text).strip("-")
    return out[:60] or "surface"


# --------------------------------------------------------------------------
# height parity
# --------------------------------------------------------------------------


def heights_match(ref_h: float, impl_h: float) -> bool:
    # A 0 or non-finite height is a failed measurement, never a match.
    if not (math.isfinite(ref_h) and math.isfinite(impl_h)) or ref_h <= 0 or impl_h <= 0:
        return False
    tol = max(HEIGHT_TOLERANCE_MIN_PX, ref_h * HEIGHT_TOLERANCE_FRAC)
    return abs(ref_h - impl_h) <= tol


def section_height_report(
    ref_session: str, impl_session: str, sections: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        selector = section.get("selector")
        slug = section.get("slug") or section.get("index")
        row: dict[str, Any] = {"slug": slug, "selector": selector}
        if not isinstance(selector, str) or not selector:
            row["status"] = "skip"
            row["reason"] = "no selector recorded"
            rows.append(row)
            continue
        if not _selector_exists(impl_session, selector):
            row["status"] = "missing"
            row["reason"] = f"selector {selector!r} not found in impl"
            rows.append(row)
            continue
        ref_height = _element_height(ref_session, selector)
        impl_height = _element_height(impl_session, selector)
        row["refHeight"] = ref_height
        row["implHeight"] = impl_height
        if ref_height is None or impl_height is None:
            row["status"] = "error"
            row["reason"] = "could not measure height on one or both sides"
        else:
            ok = heights_match(ref_height, impl_height)
            row["status"] = "pass" if ok else "fail"
            if not ok:
                row["reason"] = f"height delta {abs(ref_height - impl_height):.0f}px exceeds tolerance"
        rows.append(row)
    return rows


def observed_section_extent(
    session: str, sections: list[dict[str, Any]], driver_height: float,
) -> dict[str, Any] | None:
    """Find recorded content sections beyond a driver's reachable viewport.

    This is a coverage check, not a replacement scroll driver. A large fixed
    decoration alone cannot establish that a virtual page is scrollable.
    """
    selectors = [
        section.get("selector") for section in sections
        if isinstance(section, dict) and isinstance(section.get("selector"), str)
    ]
    if not selectors:
        return None
    script = (
        "(() => { const selectors = " + json.dumps(selectors) + "; const rows = [];"
        " for (const selector of selectors) { let el; try { el = document.querySelector(selector); } catch (_) { continue; }"
        " if (!el) continue; const style = getComputedStyle(el), rect = el.getBoundingClientRect();"
        " let hidden = false; for (let node = el; node; node = node.parentElement) {"
        "  const state = getComputedStyle(node);"
        "  if (state.display === 'none' || state.visibility === 'hidden' || Number(state.opacity) === 0"
        "   || node.hidden) { hidden = true; break; }"
        " }"
        " if (hidden"
        " || style.position === 'fixed' || style.position === 'sticky' || rect.width <= 0 || rect.height <= 0"
        " || rect.right <= 0 || rect.left >= innerWidth) continue;"
        " const tag = el.tagName.toLowerCase();"
        " if (['canvas','img','video','svg','picture'].includes(tag)) continue;"
        " const meaningful = ['section','main','article','form'].includes(tag)"
        " || !!el.querySelector('h1,h2,h3,p,button,a,form');"
        " if (!meaningful) continue;"
        " rows.push({selector, top: rect.top, bottom: rect.bottom}); }"
        " return JSON.stringify(rows); })()"
    )
    try:
        rows = _unwrap_eval_json(_eval_text(session, script))
    except Exception:  # noqa: BLE001 - absence of geometry does not invent coverage
        return None
    if not isinstance(rows, list):
        return None
    lower = [
        row for row in rows
        if isinstance(row, dict)
        and isinstance(row.get("top"), int | float)
        and isinstance(row.get("bottom"), int | float)
        and float(row["top"]) > driver_height + 16
        and float(row["bottom"]) > float(row["top"])
    ]
    lower.sort(key=lambda row: float(row["top"]))
    if len(lower) < 2 or float(lower[-1]["top"]) - float(lower[0]["top"]) < 100:
        return None
    return {
        "driverHeight": driver_height,
        "observedContentExtent": max(float(row["bottom"]) for row in lower),
        "uncoveredSelectors": [str(row["selector"]) for row in lower],
    }


# --------------------------------------------------------------------------
# per-width run
# --------------------------------------------------------------------------


VARIANT_MAX_RELOADS = 10
# Same-theme loads measure 4-6 Lab units apart on 2026.feconf.kr; its orange
# and pink themes measure ~46. The rendered-slice palette check keeps the
# looser section_palette join distance.
VARIANT_ALIGN_DISTANCE = 20.0
VARIANT_MATCH_DISTANCE = 50.0


def has_reference_variants(recon: dict[str, Any] | None) -> bool:
    variants = recon.get("referenceVariants") if recon else None
    return isinstance(variants, dict) and int(variants.get("distinct") or 1) > 1


def align_reference_variant(
    ref_session: str,
    impl_session: str,
    tmp_dir: Path,
    settle_ms: int | None,
    known_palettes: list[Any] | None = None,
) -> dict[str, Any]:
    """Reload the reference until its first viewport shows the same random
    theme as the implementation (recon found per-load variants). Comparing a
    blue clone against an orange load would fail a faithful clone."""
    from ui_clone.section_palette import dominant_colors_from_path, palette_distance

    impl_shot = tmp_dir / "impl.png"
    if not _screenshot(impl_session, impl_shot):
        return {"aligned": False, "reloads": 0, "reason": "impl screenshot failed"}
    impl_palette = dominant_colors_from_path(impl_shot)
    best = float("inf")
    for attempt in range(VARIANT_MAX_RELOADS + 1):
        if attempt:
            _reload(ref_session)
            if wait_intro_settle(ref_session, tmp_dir / f"settle-{attempt}", settle_ms) is False:
                return {"aligned": False, "reloads": attempt, "unmeasurable": True,
                        "reason": "intro readiness not established", "evidenceDir": str(tmp_dir)}
        ref_shot = tmp_dir / f"ref-{attempt}.png"
        if not _screenshot(ref_session, ref_shot):
            continue
        distance = palette_distance(dominant_colors_from_path(ref_shot), impl_palette)
        best = min(best, distance)
        if distance <= VARIANT_ALIGN_DISTANCE:
            return {"aligned": True, "reloads": attempt, "distance": round(distance, 1)}
    # The reference never showed the clone's theme in these reloads. When the
    # clone matches a variant recon observed, it is a legitimate variant the
    # dice did not roll here; the caller then skips palette parity.
    from ui_clone.canvas_motion import palette_from_json

    known = any(
        palette_distance(palette_from_json(palette), impl_palette) <= VARIANT_ALIGN_DISTANCE
        for palette in (known_palettes or [])
    )
    return {"aligned": False, "reloads": VARIANT_MAX_RELOADS, "distance": round(best, 1), "knownVariant": known}


LIVE_CANVAS_MIN_AREA_FRAC = 0.05


def live_canvas_rects(session: str, selectors: list[str]) -> list[tuple[int, int, int, int]] | None:
    """Viewport rects of GPU surfaces as rendered right now.

    Measured at capture time on each side, so fixed stages, pinned sections,
    transform-driven scrolling, and per-width layouts need no geometry model:
    the recon selectors (reference side) plus every canvas covering at least
    LIVE_CANVAS_MIN_AREA_FRAC of the viewport. None when the eval fails.
    """
    script = (
        "(() => { const vw = innerWidth, vh = innerHeight; const sels = " + json.dumps(selectors) + ";"
        " const els = new Set([...document.querySelectorAll('canvas')]);"
        " for (const sel of sels) { try { document.querySelectorAll(sel).forEach((el) => els.add(el)); } catch (_) {} }"
        " const out = []; for (const el of els) { const r = el.getBoundingClientRect();"
        "  const x0 = Math.max(0, r.left), y0 = Math.max(0, r.top), x1 = Math.min(vw, r.right), y1 = Math.min(vh, r.bottom);"
        "  if (x1 <= x0 || y1 <= y0) continue;"
        "  if ((x1 - x0) * (y1 - y0) < " + str(LIVE_CANVAS_MIN_AREA_FRAC) + " * vw * vh) continue;"
        "  if (getComputedStyle(el).visibility === 'hidden') continue;"
        "  out.push([Math.floor(x0), Math.floor(y0), Math.ceil(x1), Math.ceil(y1)]); }"
        " return JSON.stringify(out); })()"
    )
    try:
        data = _unwrap_eval_json(_eval_text(session, script))
    except Exception:  # noqa: BLE001 - fall back to recon geometry
        return None
    if not isinstance(data, list):
        return None
    rects: list[tuple[int, int, int, int]] = []
    for item in data:
        if isinstance(item, list) and len(item) == 4:
            try:
                x0, y0, x1, y1 = (int(v) for v in item)
            except (TypeError, ValueError):
                continue
            rects.append((x0, y0, x1, y1))
    return rects


GPU_SLICE_SSIM_THRESHOLD = 0.70


def install_gpu_toggle(session: str, selectors: list[str]) -> bool:
    """Inject a disabled style that hides every canvas (plus the recon GPU
    selectors); `set_gpu_hidden` flips it per capture.

    Painting a mask over a full-bleed background canvas also erases the text
    drawn on top of it, so the DOM layer is captured with canvases hidden
    instead. Returns False when injection fails (caller falls back to masks).
    """
    script = (
        "(() => { let s = document.getElementById('ui-clone-qa-hide-gpu');"
        " if (!s) { s = document.createElement('style'); s.id = 'ui-clone-qa-hide-gpu'; document.head.appendChild(s); }"
        " s.disabled = false; s.textContent = '';"
        " const selectors = " + json.dumps(["canvas", *selectors]) + ";"
        " let installed = 0; for (const selector of selectors) {"
        "  try { s.sheet.insertRule(selector + ' { visibility: hidden !important; }', s.sheet.cssRules.length); installed++; }"
        "  catch (_) {}"
        " }"
        " let hidden = false; try {"
        "  hidden = installed > 0 && [...document.querySelectorAll('canvas')].every("
        "   (canvas) => getComputedStyle(canvas).visibility === 'hidden');"
        " } catch (_) {}"
        " s.disabled = true; return hidden; })()"
    )
    try:
        installed = bool(_unwrap_eval_json(_eval_text(session, script)))
    except Exception:  # noqa: BLE001 - fall back to painted masks
        installed = False
    if installed:
        _GPU_TOGGLE_SELECTORS[session] = list(selectors)
    else:
        _GPU_TOGGLE_SELECTORS.pop(session, None)
    return installed


def set_gpu_hidden(session: str, hidden: bool) -> None:
    flag = "false" if hidden else "true"
    _eval_text(
        session,
        "(() => { const s = document.getElementById('ui-clone-qa-hide-gpu'); if (s) s.disabled = " + flag + "; return !!s; })()",
    )


SLICE_SETTLE_CAP_S = 3.0
SLICE_SETTLE_POLL_S = 0.3
SLICE_STABLE_DIFF = 0.002


def normalize_perpetual_dom_animations(session: str) -> dict[str, Any]:
    """Pause infinite CSS/WAAPI animations at a deterministic phase.

    Finite animations are deliberately left alone so scroll-triggered reveals
    can finish through :func:`wait_slice_settled`. Canvas/WebGL motion is not a
    DOM Animation and remains covered by the separate motion gates.
    """
    script = (
        "(() => { const animations = document.getAnimations();"
        " let found = 0; let normalized = 0;"
        " for (const animation of animations) {"
        "  let timing; try { timing = animation.effect && animation.effect.getTiming(); } catch (_) { continue; }"
        "  if (!timing || timing.iterations !== Infinity) continue;"
        "  found++; try { animation.pause(); animation.currentTime = 0; normalized++; } catch (_) {}"
        " }"
        " return JSON.stringify({found, normalized, ok: found === normalized}); })()"
    )
    try:
        result = _unwrap_eval_json(_eval_text(session, script))
    except Exception as exc:  # noqa: BLE001 - report unavailable normalization; screenshot remains authoritative
        return {"found": None, "normalized": 0, "ok": None, "reason": str(exc)}
    if not isinstance(result, dict):
        return {"found": None, "normalized": 0, "ok": None, "reason": "invalid eval response"}
    found = result.get("found")
    normalized = result.get("normalized")
    if not isinstance(found, int) or not isinstance(normalized, int):
        return {"found": None, "normalized": 0, "ok": None, "reason": "invalid eval response"}
    return {"found": found, "normalized": normalized, "ok": found == normalized}


def _normalized_screenshot(session: str, path: Path) -> tuple[bool, dict[str, Any]]:
    """Normalize perpetual DOM motion immediately before one screenshot."""
    normalization = normalize_perpetual_dom_animations(session)
    return _screenshot(session, path), normalization


# Every video in page order, also inside the open shadow root of a player element such as <mux-video>.
_ALL_VIDEOS_JS = """((root, out) => {
      const walk = node => { for (const el of node.querySelectorAll('*')) {
        if (el.tagName === 'VIDEO') out.push(el);
        if (el.shadowRoot) walk(el.shadowRoot);
      } };
      walk(root); return out;
    })(document, [])"""


def _visible_video_state(session: str) -> dict[str, Any]:
    """Record visible video playback state; this is evidence, not a mask."""
    script = """(() => { const all = ALL_VIDEOS; return JSON.stringify(all.filter(video => {
      const rect = video.getBoundingClientRect(); const style = getComputedStyle(video);
      return rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.bottom > 0 &&
        rect.left < innerWidth && rect.top < innerHeight && style.display !== 'none' &&
        style.visibility !== 'hidden' && Number(style.opacity) > 0;
    }).slice(0, 8).map(video => {
      const rect = video.getBoundingClientRect();
      return {index: all.indexOf(video),
        src: (video.currentSrc || video.src || '').slice(0, 1024) || null, currentTime: video.currentTime,
        paused: video.paused, seeking: video.seeking, playbackRate: video.playbackRate,
        autoplay: video.autoplay, loop: video.loop,
        noSource: !video.srcObject && !video.hasAttribute('src') && !video.querySelector('source'),
        duration: Number.isFinite(video.duration) ? video.duration : null,
        readyState: video.readyState, bounds: {x: rect.x, y: rect.y,
          width: rect.width, height: rect.height}};
    })); })()""".replace("ALL_VIDEOS", _ALL_VIDEOS_JS)
    try:
        value = _unwrap_eval_json(_eval_text(session, script))
    except Exception as exc:  # noqa: BLE001 - diagnostic only; never change the pixel verdict
        return {"status": "unavailable", "reason": str(exc)}
    if not isinstance(value, list):
        return {"status": "unavailable", "reason": "invalid video-state response"}
    return {"status": "captured", "videos": value}


def _looping_video_candidates(observed: dict[str, Any]) -> dict[str, Any]:
    """Find visible autoplay reels in DOM order without changing playback.

    A page may take the source off a reel that it no longer needs. Such an element
    has no phase to match. When only one side did so, the counts still differ.
    """
    if observed.get("status") != "captured":
        return observed
    return {"status": "captured", "videos": [
        {"index": video.get("index", index), **video} for index, video in enumerate(observed["videos"])
        if video.get("autoplay") and video.get("loop") and video.get("noSource") is not True
    ]}


def _scripted_reels(observed: dict[str, Any]) -> list[dict[str, Any]]:
    """Find visible reels that a script, not the autoplay attribute, keeps playing."""
    return [{"index": video.get("index", index), **video} for index, video in enumerate(observed["videos"])
            if video.get("loop") and not video.get("autoplay") and video.get("paused") is False]


def _scripted_reels_mismatch(refs: list[dict[str, Any]], impls: list[dict[str, Any]]) -> str | None:
    """Say why the reels cannot be shown at one time, or None when they can."""
    def seconds(video: dict[str, Any]) -> float:
        value = video.get("duration")
        return float(value) if isinstance(value, int | float) and math.isfinite(value) else 0.0

    if len(refs) != len(impls):
        return f"the reference plays {len(refs)} looping video(s) here and the implementation {len(impls)}"
    for a, b in zip(refs, impls):
        if seconds(a) <= 0 or seconds(b) <= 0:
            return "the duration of a looping video is unknown"
        if abs(seconds(a) - seconds(b)) > 1 / 30:
            return (f"looping video durations differ: reference {seconds(a):.3f} s, "
                    f"implementation {seconds(b):.3f} s, limit {1 / 30:.3f} s")
    return None


# Sessions whose script-driven reels are held for the current slice.
_FILM_HOLDS: set[str] = set()


def _hold_scripted_reels(session: str, indexes: list[int]) -> None:
    """Keep the page from restarting these reels until they are released."""
    _FILM_HOLDS.add(session)
    _eval_text(session, """(() => {
      const proto = HTMLMediaElement.prototype;
      if (!window.__uiCloneFilmHold) {
        const play = proto.play; const held = new Set();
        window.__uiCloneFilmHold = {play, held};
        proto.play = function () { return held.has(this) ? Promise.resolve() : play.call(this); };
      }
      const videos = ALL_VIDEOS;
      for (const index of INDEXES) if (videos[index]) window.__uiCloneFilmHold.held.add(videos[index]);
      return true;
    })()""".replace("ALL_VIDEOS", _ALL_VIDEOS_JS).replace("INDEXES", json.dumps(indexes)))


def _release_scripted_reels(session: str) -> None:
    if session not in _FILM_HOLDS:
        return
    _FILM_HOLDS.discard(session)
    _eval_text(session, """(() => {
      const hold = window.__uiCloneFilmHold; if (!hold) return false;
      HTMLMediaElement.prototype.play = hold.play; delete window.__uiCloneFilmHold;
      for (const video of hold.held) if (video.isConnected) video.play().catch(() => {});
      return true;
    })()""")


def _seek_looping_video(session: str, index: int, phase: float) -> dict[str, Any]:
    """Pause, seek, and wait for the frame presented by the browser."""
    script = """(async () => {
      const video = (ALL_VIDEOS)[INDEX];
      if (!video) return JSON.stringify({ok: false, reason: 'video disappeared'});
      let active = true; let timer = null; let frameCallback = null; let onSeeked = null;
      let rejectPending = null; let needsSeek = null; let playbackResumed = false;
      let seekedEventObserved = false; let decodedFrameObserved = false;
      let lastPresentedTime = null;
      // Diagnostics cannot shorten the seek or establish a decoded-frame pass.
      const seekableSnapshot = () => {
        const snapshot = {status: 'unavailable', ranges: [], truncated: false, targetCovered: null};
        try {
          const seekable = video.seekable;
          const length = seekable.length;
          if (!Number.isSafeInteger(length) || length < 0) return snapshot;
          snapshot.truncated = length > 16;
          for (let i = 0; i < Math.min(length, 16); i++) {
            const start = seekable.start(i); const end = seekable.end(i);
            if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end < start
                || (i > 0 && start < snapshot.ranges[i - 1][1])) return snapshot;
            snapshot.ranges.push([start, end]);
          }
          if (snapshot.truncated) return snapshot;
          snapshot.status = 'captured';
          snapshot.targetCovered = snapshot.ranges.some(([start, end]) => start <= PHASE && PHASE <= end);
        } catch (_) {}
        return snapshot;
      };
      const seekableBefore = seekableSnapshot();
      const evidence = () => ({currentTime: video.currentTime, targetTime: PHASE,
        seekableBefore, seekableAfter: seekableSnapshot(),
        readyState: video.readyState, seeked: !video.seeking, paused: video.paused,
        needsSeek, seekedEventObserved, decodedFrameObserved, lastPresentedTime, playbackResumed});
      const onResume = () => {
        if (!active || video.paused) return;
        playbackResumed = true;
        if (rejectPending) rejectPending(new Error('playback resumed after pause'));
      };
      try {
        if (typeof video.requestVideoFrameCallback !== 'function') throw new Error('decoded frame callback unavailable');
        video.addEventListener('play', onResume);
        video.addEventListener('playing', onResume);
        video.pause();
        if (!video.paused) {
          playbackResumed = true;
          throw new Error('playback resumed after pause');
        }
        // A video already paused at PHASE presents no new frame, so a frame
        // callback would never fire; its current frame is the phase frame.
        needsSeek = Math.abs(video.currentTime - PHASE) > 0.001 || video.seeking;
        if (needsSeek) {
          await new Promise((resolve, reject) => {
            let settled = false;
            const finish = error => {
              if (!active || settled) return;
              settled = true;
              if (error) reject(error); else resolve(true);
            };
            rejectPending = finish;
            const ready = () => {
              if (!video.paused || playbackResumed) {
                playbackResumed = true;
                finish(new Error('playback resumed after pause'));
              } else if (seekedEventObserved && video.readyState < 2) {
                finish(new Error('decoded frame unavailable'));
              } else if (seekedEventObserved && decodedFrameObserved && !video.seeking) {
                finish();
              }
            };
            const observe = (_, metadata) => {
              frameCallback = null;
              // Cancellation may race a callback already queued by the browser.
              if (!active || settled) return;
              lastPresentedTime = Number.isFinite(metadata.mediaTime) ? metadata.mediaTime : null;
              if (lastPresentedTime !== null && Math.abs(lastPresentedTime - PHASE) <= 1 / 30) {
                decodedFrameObserved = true;
              }
              ready();
              if (!settled && !decodedFrameObserved) {
                try { frameCallback = video.requestVideoFrameCallback(observe); }
                catch (error) { finish(error); }
              }
            };
            onSeeked = () => {
              if (!active || settled || video.seeking) return;
              seekedEventObserved = true;
              ready();
            };
            // One deadline avoids an unobserved rejection from a second promise.
            timer = setTimeout(() => {
              if (!video.paused || playbackResumed) {
                playbackResumed = true;
                finish(new Error('playback resumed after pause'));
              } else finish(new Error(seekedEventObserved ? 'decoded frame timeout' : 'seeked timeout'));
            }, 4000);
            video.addEventListener('seeked', onSeeked);
            frameCallback = video.requestVideoFrameCallback(observe);
            video.currentTime = PHASE;
          });
        }
        if (!video.paused || playbackResumed) throw new Error('playback resumed after pause');
        if (video.readyState < 2) throw new Error('decoded frame unavailable');
        return JSON.stringify({ok: true, ...evidence()});
      } catch (error) {
        return JSON.stringify({ok: false, reason: String(error), ...evidence()});
      } finally {
        active = false;
        rejectPending = null;
        if (timer !== null) clearTimeout(timer);
        if (frameCallback !== null && typeof video.cancelVideoFrameCallback === 'function') {
          try { video.cancelVideoFrameCallback(frameCallback); } catch (_) {}
        }
        if (typeof video.removeEventListener === 'function') {
          for (const [name, listener] of [['seeked', onSeeked], ['play', onResume], ['playing', onResume]]) {
            if (listener) { try { video.removeEventListener(name, listener); } catch (_) {} }
          }
        }
      }
    })()""".replace("ALL_VIDEOS", _ALL_VIDEOS_JS).replace("INDEX", str(index)).replace("PHASE", repr(phase))
    try:
        value = _unwrap_eval_json(_eval_text(session, script))
    except Exception as exc:  # noqa: BLE001 - receipt carries browser failure
        return {"ok": False, "reason": str(exc)}
    return value if isinstance(value, dict) else {"ok": False, "reason": "invalid seek response"}


def sync_looping_video_phase(
    ref_session: str, impl_session: str, ref_state: dict[str, Any], impl_state: dict[str, Any],
) -> dict[str, Any]:
    """Synchronize visible looping reels or explain why pixels cannot be graded.

    Reels that a script plays join only when both pages play the same number with
    equal durations. Otherwise, or when one cannot be held, they run on and the
    slice is compared as it is.
    """
    if ref_state.get("status") == impl_state.get("status") == "captured":
        scripted = (_scripted_reels(ref_state), _scripted_reels(impl_state))
        mismatch = _scripted_reels_mismatch(*scripted)
        if mismatch:
            plain = _sync_reels(ref_session, impl_session, ref_state, impl_state, ([], []))
            return {**plain, "scriptedReelsNotPaired": mismatch}
        if scripted[0]:
            for session, reels in zip((ref_session, impl_session), scripted):
                _hold_scripted_reels(session, [int(reel["index"]) for reel in reels])
            receipt = _sync_reels(ref_session, impl_session, ref_state, impl_state, scripted)
            if receipt["status"] == "synced":
                return {**receipt, "scriptedReels": len(scripted[0])}
            for session in (ref_session, impl_session):
                _release_scripted_reels(session)
            plain = _sync_reels(ref_session, impl_session, ref_state, impl_state, ([], []))
            return {**plain, "scriptedReelsNotHeld": receipt["reason"]}
    return _sync_reels(ref_session, impl_session, ref_state, impl_state, ([], []))


def _sync_reels(
    ref_session: str, impl_session: str, ref_state: dict[str, Any], impl_state: dict[str, Any],
    scripted: tuple[list[dict[str, Any]], list[dict[str, Any]]],
) -> dict[str, Any]:
    ref = _looping_video_candidates(ref_state)
    impl = _looping_video_candidates(impl_state)
    receipt: dict[str, Any] = {"refCandidates": ref, "implCandidates": impl}
    if ref["status"] != "captured" or impl["status"] != "captured":
        return {**receipt, "status": "unmeasurable", "reason": "looping-video detection unavailable"}
    if bool(ref["videos"]) != bool(impl["videos"]):
        return {**receipt, "status": "unmeasurable", "reason": "looping-video missing on one side"}
    if len(ref["videos"]) != len(impl["videos"]):
        return {**receipt, "status": "unmeasurable", "reason": "looping-video count mismatch"}
    for side, reels in zip((ref, impl), scripted):
        side["videos"] = [*side["videos"], *reels]
    refs, impls = ref["videos"], impl["videos"]
    if not refs:
        return {**receipt, "status": "no-paired-looping-video"}
    pairs = []

    def seek_failure_reason(default: str, pair: dict[str, Any]) -> str:
        unsupported = []
        for side in ("ref", "impl"):
            seek = pair[side]
            snapshot = seek.get("seekableAfter")
            if seek.get("ok") or not isinstance(snapshot, dict) \
                    or snapshot.get("status") != "captured" or snapshot.get("truncated") is not False \
                    or snapshot.get("targetCovered") is not False:
                continue
            ranges = snapshot.get("ranges")
            target = pair["targetTime"]
            if not isinstance(ranges, list) or len(ranges) > 16:
                continue
            if all(isinstance(item, list) and len(item) == 2
                   and all(isinstance(value, int | float) and not isinstance(value, bool)
                           and math.isfinite(value) for value in item)
                   and 0 <= item[0] <= item[1] and not item[0] <= target <= item[1]
                   for item in ranges):
                unsupported.append(side)
        if unsupported:
            return (f"{default}; {', '.join(unsupported)} requested video time outside reported seekable ranges: "
                    "check media readiness and HTTP byte-range support in the local/static server before remeasuring "
                    "(range evidence does not establish a unique cause)")
        failed = [side for side in ("ref", "impl") if not pair[side].get("ok")]
        shown, wanted = pair[failed[0]].get("lastPresentedTime") if len(failed) == 1 else None, pair["targetTime"]
        if isinstance(shown, int | float) and math.isfinite(shown):
            return (f"{default}; only {failed[0]} failed: asked for the frame at {wanted:.6f} s it showed the one at {shown:.6f} s"
                    + (". Compare the frame times of both files; a repaired film can be measured" if failed[0] == "impl" else ""))
        return default

    for ref_video, impl_video in zip(refs, impls):
        ref_duration, impl_duration = ref_video.get("duration"), impl_video.get("duration")
        if not isinstance(ref_duration, int | float) or not isinstance(impl_duration, int | float) \
                or ref_duration <= 0 or impl_duration <= 0:
            return {**receipt, "status": "unmeasurable", "reason": "looping-video duration unavailable"}
        frame = 1 / 30
        if abs(ref_duration - impl_duration) > frame:
            return {**receipt, "status": "unmeasurable", "reason": "looping-video duration mismatch"}
        phase = min(2.0, ref_duration / 2)
        ref_seek = _seek_looping_video(ref_session, int(ref_video["index"]), phase)
        impl_seek = _seek_looping_video(impl_session, int(impl_video["index"]), phase)
        pair = {"targetTime": phase, "ref": ref_seek, "impl": impl_seek}
        # A requested time can fall between encoded presentation timestamps,
        # especially below 30fps. Re-seek the identical frame observed on both
        # sides, then require the ordinary decoded-frame proof at that time.
        def quantized_frame(seek: dict[str, Any]) -> float | None:
            presented = seek.get("lastPresentedTime")
            requested = seek.get("currentTime")
            # Only retry within one 23.976 fps frame of the requested instant.
            # Matching callbacks for stale frames cannot select a new phase.
            if seek.get("ok") or seek.get("reason") != "Error: decoded frame timeout" \
                    or not seek.get("paused") or not seek.get("seeked") \
                    or not seek.get("seekedEventObserved") or seek.get("readyState", 0) < 2 \
                    or seek.get("playbackResumed") \
                    or not isinstance(presented, int | float) or not math.isfinite(presented) \
                    or not 0 < presented < phase or not frame < phase - presented <= 1001 / 24000 \
                    or not isinstance(requested, int | float) or not math.isfinite(requested) \
                    or abs(requested - phase) > 0.001:
                return None
            return float(presented)

        ref_frame, impl_frame = quantized_frame(ref_seek), quantized_frame(impl_seek)
        if ref_frame is not None and impl_frame is not None and abs(ref_frame - impl_frame) <= 0.000001:
            pair["requestedTime"] = phase
            pair["quantizedSeek"] = {"ref": ref_seek, "impl": impl_seek}
            phase = ref_frame
            pair["targetTime"] = phase
            ref_seek = _seek_looping_video(ref_session, int(ref_video["index"]), phase)
            impl_seek = _seek_looping_video(impl_session, int(impl_video["index"]), phase)
            pair.update(ref=ref_seek, impl=impl_seek)
            if not all(seek.get("decodedFrameObserved") and seek.get("seekedEventObserved")
                       and not seek.get("playbackResumed")
                       and isinstance(seek.get("currentTime"), int | float)
                       and abs(seek["currentTime"] - phase) <= 0.001
                       and isinstance(seek.get("lastPresentedTime"), int | float)
                       and abs(seek["lastPresentedTime"] - phase) <= 0.000001
                       for seek in (ref_seek, impl_seek)):
                pairs.append(pair)
                return {**receipt, "status": "unmeasurable", "reason": seek_failure_reason("quantized video frame not confirmed", pair), "pairs": pairs}
        pairs.append(pair)
        if not ref_seek.get("ok") or not impl_seek.get("ok"):
            return {**receipt, "status": "unmeasurable", "reason": seek_failure_reason("looping-video seek or decoded frame failed", pair), "pairs": pairs}
        if not all(seek.get("seeked") and seek.get("paused") and seek.get("readyState", 0) >= 2
                   for seek in (ref_seek, impl_seek)):
            return {**receipt, "status": "unmeasurable", "reason": "looping-video frame is not ready and paused", "pairs": pairs}
        ref_time, impl_time = ref_seek.get("currentTime"), impl_seek.get("currentTime")
        if not isinstance(ref_time, int | float) or not isinstance(impl_time, int | float) \
                or not math.isfinite(ref_time) or not math.isfinite(impl_time) \
                or abs(ref_time - impl_time) > frame:
            return {**receipt, "status": "unmeasurable", "reason": "looping-video phase differs by more than a frame", "pairs": pairs}
    return {**receipt, "status": "synced", "pairs": pairs}


def _synced_phase_stable(sync: dict[str, Any], ref: dict[str, Any], impl: dict[str, Any]) -> bool:
    if sync["status"] != "synced":
        return True
    if ref.get("status") != "captured" or impl.get("status") != "captured":
        return False
    for pair, ref_candidate, impl_candidate in zip(
        sync["pairs"], sync["refCandidates"]["videos"], sync["implCandidates"]["videos"],
    ):
        for state, candidate in ((ref, ref_candidate), (impl, impl_candidate)):
            video = next((v for v in state["videos"] if v.get("index") == candidate["index"]), None)
            if video is None or not video.get("paused") or video.get("readyState", 0) < 2:
                return False
            observed_time = video.get("currentTime")
            if not isinstance(observed_time, int | float) or not math.isfinite(observed_time) \
                    or abs(observed_time - pair["targetTime"]) > 1 / 30:
                return False
    return True


def _media_phase_receipt(
    ref_before: dict[str, Any], ref_after: dict[str, Any],
    impl_before: dict[str, Any], impl_after: dict[str, Any],
) -> dict[str, Any]:
    """Flag possible temporal attribution errors without changing pixel scores."""
    receipt = {"refBefore": ref_before, "refAfter": ref_after,
               "implBefore": impl_before, "implAfter": impl_after}
    if any(state.get("status") != "captured" for state in receipt.values()):
        status = "unavailable"
    else:
        refs = ref_before.get("videos") or []
        refs_after = ref_after.get("videos") or []
        impls = impl_before.get("videos") or []
        impls_after = impl_after.get("videos") or []
        if bool(refs) != bool(refs_after) or bool(impls) != bool(impls_after):
            status = "video-visibility-changed-during-capture"
        elif refs and not impls:
            status = "reference-video-missing-in-implementation"
        elif not refs and not impls:
            status = "no-visible-video"
        elif not refs:
            status = "implementation-only-video"
        else:
            # currentTime alone cannot certify matching frame content. Keep
            # the full before/after bounds for later media-specific analysis.
            status = "visible-video-phase-unverified"
    return {"status": status, "pixelVerdictUnchanged": True, **receipt}


def _visible_image_state(session: str) -> dict[str, Any]:
    """Bounded image evidence, including CSS carousel slides; never align or mask."""
    script = """(() => {
      const images = []; let scanned = 0; let visibleScanned = 0; let truncated = false;
      for (const node of document.querySelectorAll('body *')) {
        if (++scanned > 20000) { truncated = true; break; }
        const rect = node.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0 || rect.right <= 0 || rect.bottom <= 0 ||
            rect.left >= innerWidth || rect.top >= innerHeight) continue;
        if (++visibleScanned > 3000) { truncated = true; break; }
        const style = getComputedStyle(node);
        const source = node.tagName === 'IMG' ? (node.currentSrc || node.src || '') : style.backgroundImage;
        if (!source || source === 'none' || (node.tagName !== 'IMG' && !source.includes('url('))) continue;
        let opacity = 1; let visible = style.visibility === 'visible';
        for (let ancestor = node; ancestor; ancestor = ancestor.parentElement) {
          const css = getComputedStyle(ancestor);
          opacity *= Number(css.opacity);
          if (css.display === 'none') { visible = false; break; }
        }
        if (!visible || opacity <= 0) continue;
        if (images.length >= 24) { truncated = true; break; }
        images.push({kind: node.tagName === 'IMG' ? 'img' : 'background', source: source.slice(0, 1024),
          sourceTruncated: source.length > 1024, opacity: Math.round(opacity * 1000) / 1000,
          transform: style.transform.slice(0, 256),
          bounds: {x: Math.round(rect.x), y: Math.round(rect.y),
            width: Math.round(rect.width), height: Math.round(rect.height)}});
      }
      return JSON.stringify({status: 'captured', images, truncated, scanned, visibleScanned});
    })()"""
    try:
        value = _unwrap_eval_json(_eval_text(session, script))
    except Exception as exc:  # noqa: BLE001 - diagnostics must never affect pixel verdicts
        return {"status": "unavailable", "reason": str(exc)[:512]}
    if not isinstance(value, dict) or not isinstance(value.get("images"), list):
        return {"status": "unavailable", "reason": "invalid image-state response"}
    return value


def _image_observed_screenshot(session: str, path: Path) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    normalization = normalize_perpetual_dom_animations(session)
    before = _visible_image_state(session)
    captured = _screenshot(session, path)
    after = _visible_image_state(session)
    return captured, normalization, {"before": before, "after": after}


def _image_pair_signatures(images: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Image state keyed by asset file name instead of the full source URL.

    A clone serves its own copy of each asset, so the origin and path prefix of
    the reference and implementation URLs differ by design. Pairing compares the
    file name (query and fragment stripped) plus kind, opacity, transform and
    bounds; a different file name stays unverified.
    """
    signatures = []
    for image in images:
        source = str(image.get("source") or "")
        match = re.search(r"url\(\s*[\"']?([^\"')]+)", source)
        url = match.group(1) if match else source
        name = url.split("#", 1)[0].split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
        signatures.append({**{key: value for key, value in image.items() if key not in ("source", "sourceTruncated")},
                           "asset": name or source})
    return signatures


_MATRIX_RE = re.compile(r"^matrix\(([^)]*)\)$")


def _transform_close(a: Any, b: Any) -> bool:
    if a == b:
        return True
    ma, mb = _MATRIX_RE.match(str(a).strip()), _MATRIX_RE.match(str(b).strip())
    if not (ma and mb):
        return False
    try:
        va = [float(v) for v in ma.group(1).split(",")]
        vb = [float(v) for v in mb.group(1).split(",")]
    except ValueError:
        return False
    if len(va) != 6 or len(vb) != 6:
        return False
    return all(
        abs(x - y) <= (GEOMETRY_TRANSFORM_LINEAR_TOL if i < 4 else GEOMETRY_TRANSFORM_TRANSLATE_TOL_PX)
        for i, (x, y) in enumerate(zip(va, vb, strict=True))
    )


def _geometry_only_pairs(
    left: list[dict[str, Any]], right: list[dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]] | None:
    """Pair images by asset name + occurrence order when only geometry differs.

    None when pairing is ambiguous (different counts or asset order) or when
    anything other than bounds and a near-equal transform differs (kind,
    opacity, asset).
    """
    a, b = _image_pair_signatures(left), _image_pair_signatures(right)
    if not a or [x["asset"] for x in a] != [x["asset"] for x in b]:
        return None
    for x, y in zip(a, b, strict=True):
        if x.get("kind") != y.get("kind") or x.get("opacity") != y.get("opacity"):
            return None
        if not _transform_close(x.get("transform"), y.get("transform")):
            return None
        if not all(isinstance((x.get("bounds") or {}).get(k), int | float)
                   and isinstance((y.get("bounds") or {}).get(k), int | float)
                   for k in ("x", "y", "width", "height")):
            return None
    return list(zip(a, b, strict=True))


def _geometry_delta(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> float:
    return float(max(
        abs(x["bounds"][k] - y["bounds"][k]) for x, y in pairs for k in ("x", "y", "width", "height")
    ))


def geometry_only_delta(row: dict[str, Any]) -> float | None:
    """Ref-vs-impl geometry delta for a row whose ONLY unverified cause is geometry.

    None for any other image-phase state, so every other unverified reason
    stays ineligible for independent calibration.
    """
    phase = row.get("imagePhase") or {}
    if phase.get("status") != "attribution-unverified" or phase.get("reason") != "paired visible image state differs":
        return None
    try:
        pairs = _geometry_only_pairs(phase["ref"]["before"]["images"], phase["impl"]["before"]["images"])
    except (KeyError, TypeError):
        return None
    return _geometry_delta(pairs) if pairs else None


def is_geometry_noise_candidate(row: dict[str, Any]) -> bool:
    """A failing geometry-only row that no independent reload has judged worse."""
    if geometry_only_delta(row) is None:
        return False
    calibration = row.get("independentCalibration")
    return not (isinstance(calibration, dict) and calibration.get("measurable") is True
                and row.get("status") != "noise-bound")


def _image_phase_receipt(
    ref: dict[str, Any], refcal: dict[str, Any], impl: dict[str, Any],
) -> dict[str, Any]:
    """Report attribution uncertainty, not whether an image carousel is correct."""
    states = [shot[side] for shot in (ref, refcal, impl) for side in ("before", "after")]
    if any(state.get("status") != "captured" for state in states):
        status, reason = "unavailable", "image-state probe unavailable"
    elif any(state.get("truncated") or any(image.get("sourceTruncated") for image in state["images"])
             for state in states):
        status, reason = "attribution-unverified", "bounded image-state receipt truncated"
    elif any(shot["before"]["images"] != shot["after"]["images"] for shot in (ref, refcal, impl)):
        status, reason = "attribution-unverified", "visible image state changed during capture"
    elif ref["after"]["images"] != refcal["before"]["images"]:
        status, reason = "attribution-unverified", "reference image state changed before self-calibration"
    elif _image_pair_signatures(ref["before"]["images"]) != _image_pair_signatures(impl["before"]["images"]):
        status, reason = "attribution-unverified", "paired visible image state differs"
    elif not ref["before"]["images"]:
        status, reason = "no-observed-image", "no image observed within probe scope"
    else:
        status, reason = "observed-state-equal", "equal receipts do not certify matching active slides or pixels"
    return {"status": status, "reason": reason, "pixelVerdictUnchanged": True,
            "ref": ref, "refSelfcal": refcal, "impl": impl}


def _align_pointer(*sessions: str) -> bool:
    """Give both pages the same last pointer position before their pictures.

    Hover checks can visit different targets on each page, and layers that follow
    the pointer stay where its last move left them.
    """
    done = True
    for session in sessions:
        for point in (("1", "1"), ("-1", "-1")):
            result = _run_agent_browser(["agent-browser", "--session", session, "mouse", "move", *point])
            done = done and getattr(result, "returncode", None) == 0
    return done


_A = TypeVar("_A")
_B = TypeVar("_B")


def _both(ref_work: Callable[[], _A], impl_work: Callable[[], _B]) -> tuple[_A, _B]:
    """Run one step on both pages at once. Declared autoplay waits for the reference first."""
    if os.getenv(autoplay.ENV):
        return ref_work(), impl_work()
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        impl = pool.submit(impl_work)
        return ref_work(), impl.result()


def _photograph(
    session: str, side: str, receipt: Path, paths: list[Path], media_before: dict[str, Any] | None = None,
) -> tuple[list[tuple[bool, dict[str, Any], dict[str, Any]]], dict[str, Any], dict[str, Any]]:
    """Take one side's screenshots in order, with its films' state before and after."""
    before = media_before if media_before is not None else _visible_video_state(session)
    with autoplay.bracket(session, side, receipt):
        shots = [_image_observed_screenshot(session, path) for path in paths]
    return shots, before, _visible_video_state(session)


def wait_slice_settled(session: str, tmp_dir: Path, *, hide_gpu: bool) -> float:
    """Wait until the viewport stops changing after a scroll.

    Scroll reveals run for hundreds of milliseconds after an element enters
    the viewport; capturing 0.15s after the scroll caught them mid-animation,
    and a reference-vs-reference run failed a 2024.feconf.kr slice on SSIM
    0.894. Two consecutive screenshots (canvases hidden, so shader motion
    cannot keep it busy) must differ by at most SLICE_STABLE_DIFF of pixels,
    capped at SLICE_SETTLE_CAP_S. Returns the seconds waited.
    """
    tmp_dir.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    if hide_gpu:
        set_gpu_hidden(session, True)
    try:
        previous: np.ndarray | None = None
        index = 0
        while True:
            shot = tmp_dir / f"settle-{index % 2}.png"
            index += 1
            if not _screenshot(session, shot):
                break
            with Image.open(shot) as image:
                current = np.asarray(image.convert("RGB"), dtype=np.int16)
            if previous is not None and previous.shape == current.shape:
                if pixel_diff_fraction(previous, current) <= SLICE_STABLE_DIFF:
                    break
            previous = current
            if time.monotonic() - start >= SLICE_SETTLE_CAP_S:
                break
            time.sleep(SLICE_SETTLE_POLL_S)
    finally:
        if hide_gpu:
            set_gpu_hidden(session, False)
    return time.monotonic() - start


def _guard_reference_frame(
    ref_session: str,
    ref_path: Path,
    refcal_path: Path,
    impl_path: Path,
    *,
    layer: str,
    width: int,
    offset: int,
    intro_settled: bool,
    settle_ms: int | None,
    settle_dir: Path,
    initial_out: Path,
) -> tuple[dict[str, Any] | None, dict[Path, tuple[bool, dict[str, Any], dict[str, Any]]]]:
    """Detect a uniform slice frame and give a uniform reference one bounded recapture.

    Returns the ``frameUniformity`` receipt (None when neither side is flat)
    and the recaptured reference screenshots by path. A flat reference over a
    clone with content waits for the intro/lifecycle to settle and recaptures
    the reference (and its self-calibration frame) once; both attempts stay in
    the receipt. If the frame is still flat, the receipt's reason is
    ``reference-frame-uniform`` and the caller must not compare the pair.
    """
    ref_stats = frame_uniformity.frame_stats(ref_path)
    impl_stats = frame_uniformity.frame_stats(impl_path)
    reason = frame_uniformity.classify(ref_stats, impl_stats, intro_settled=intro_settled)
    if reason != frame_uniformity.REASON_REFERENCE_UNIFORM:
        if reason is None and not (ref_stats["uniform"] and impl_stats["uniform"]):
            return None, {}
        return frame_uniformity.receipt(
            layer=layer, width=width, offset=offset, ref=ref_stats, impl=impl_stats,
            reason=reason, intro_settled=intro_settled,
        ), {}
    initial_out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ref_path, initial_out)
    attempts: list[dict[str, Any]] = [
        {"stage": "initial", "introSettled": intro_settled, "ref": {**ref_stats, "path": str(initial_out)}}
    ]
    started = time.monotonic()
    settled = wait_intro_settle(ref_session, settle_dir / "recapture", settle_ms) is not False
    wait_slice_settled(ref_session, settle_dir / "recapture-slice", hide_gpu=False)
    redo = {path: _image_observed_screenshot(ref_session, path) for path in (ref_path, refcal_path)}
    captured = all(item[0] and item[1].get("ok") is not False for item in redo.values())
    if captured:
        new_stats = frame_uniformity.frame_stats(ref_path)
    else:
        shutil.copyfile(initial_out, ref_path)
        new_stats = {**ref_stats, "path": str(ref_path)}
    attempts.append({
        "stage": "after-settle", "waitedMs": round((time.monotonic() - started) * 1000.0),
        "settleMs": settle_ms, "introSettled": settled, "captured": captured, "ref": new_stats,
    })
    reason = (
        frame_uniformity.classify(new_stats, impl_stats, intro_settled=settled)
        if captured and settled else frame_uniformity.REASON_REFERENCE_UNIFORM
    )
    return frame_uniformity.receipt(
        layer=layer, width=width, offset=offset, ref=new_stats, impl=impl_stats, reason=reason,
        intro_settled=settled, attempts=attempts,
    ), redo


def _persist_uniform_frames(
    receipt: dict[str, Any], ref_src: Path, impl_src: Path, ref_out: Path, impl_out: Path,
) -> None:
    """Copy the compared frames to their kept evidence paths and point the receipt at them."""
    for src, out in ((ref_src, ref_out), (impl_src, impl_out)):
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
    receipt["ref"]["path"] = str(ref_out)
    receipt["impl"]["path"] = str(impl_out)
    if receipt["attempts"]:
        receipt["attempts"][-1]["ref"]["path"] = str(ref_out)


def _uniform_reference_row(receipt: dict[str, Any], ref_out: Path, impl_out: Path) -> dict[str, Any]:
    """UNMEASURABLE row for a flat reference frame: no pixel metric is computed or kept."""
    return {
        "diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
        "reason": frame_uniformity.REASON_REFERENCE_UNIFORM, "layer": receipt["layer"],
        "frameUniformity": receipt, "refPath": str(ref_out), "implPath": str(impl_out), "maskRects": [],
    }


def capture_and_compare_slice(ref_session: str, impl_session: str, offset: int, **options: Any) -> dict[str, Any]:
    """Compare one viewport slice, then let any held reels play on."""
    try:
        return _capture_and_compare_slice(ref_session, impl_session, offset, **options)
    finally:
        for session in (ref_session, impl_session):
            _release_scripted_reels(session)


def _capture_and_compare_slice(
    ref_session: str,
    impl_session: str,
    offset: int,
    *,
    width: int,
    slice_dir: Path,
    toggle: bool,
    gpu_selectors: list[str],
    gpu_surfaces: list[dict[str, Any]],
    slice_threshold: float,
    ssim_threshold: float,
    palette_check: bool = True,
    rendered_check: bool = True,
    intro_settled: bool = True,
    recapture_settle_ms: int | None = None,
) -> dict[str, Any]:
    """Compare one viewport slice.

    With the GPU toggle: the DOM layer (canvases hidden) against the strict
    thresholds, and, when a canvas is on screen, the full rendered slice
    against GPU_SLICE_SSIM_THRESHOLD — canvas-drawn content (FEConf's hero
    letters are WebGL) would otherwise go unchecked, and animation keeps two
    captures from matching exactly. Without it: painted masks, as before.

    A flat reference frame over a clone with content is recaptured once after
    the intro settles; if still flat the row is UNMEASURABLE
    (``frame_uniformity``), never compared.
    """
    ref_vis = slice_dir / f"raw-{offset:06d}-ref.png"
    refcal_vis = slice_dir / f"raw-{offset:06d}-refcal.png"
    impl_vis = slice_dir / f"raw-{offset:06d}-impl.png"
    ref_media_before = _visible_video_state(ref_session)
    impl_media_before = _visible_video_state(impl_session)
    sync_receipt = sync_looping_video_phase(ref_session, impl_session, ref_media_before, impl_media_before)
    if sync_receipt["status"] == "unmeasurable":
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": sync_receipt["reason"], "videoPhaseSync": sync_receipt}
    if sync_receipt["status"] == "synced":
        ref_media_before = _visible_video_state(ref_session)
        impl_media_before = _visible_video_state(impl_session)
    normalization: dict[str, dict[str, Any]] = {}
    try:
        (ref_shots, _, ref_media_after), (impl_shots, _, impl_media_after) = _both(
            lambda: _photograph(ref_session, "ref", slice_dir / f"raw-{offset:06d}.ref.json", [ref_vis, refcal_vis], ref_media_before),
            lambda: _photograph(impl_session, "impl", slice_dir / f"raw-{offset:06d}.impl.json", [impl_vis], impl_media_before))
        ref_captured, normalization["ref"], ref_images = ref_shots[0]
        refcal_captured, normalization["refSelfcal"], refcal_images = ref_shots[1]
        impl_captured, normalization["impl"], impl_images = impl_shots[0]
    except autoplay.ObservationError as exc:
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": f"autoplay observation: {exc}"}
    if not _synced_phase_stable(sync_receipt, ref_media_after, impl_media_after):
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": "looping-video phase changed during capture", "videoPhaseSync": sync_receipt}
    raw_media_phase = _media_phase_receipt(ref_media_before, ref_media_after, impl_media_before, impl_media_after)
    if sync_receipt["status"] == "synced":
        raw_media_phase = {**raw_media_phase, "status": "synced", "videoPhaseSync": sync_receipt}
    raw_image_phase = _image_phase_receipt(ref_images, refcal_images, impl_images)
    normalization_ok = all(result.get("ok") is not False for result in normalization.values())
    if not (ref_captured and refcal_captured and impl_captured):
        return {
            "diffFraction": None,
            "ssim": None,
            "pass": False,
            "reason": "screenshot capture failed",
            "captureFailures": _capture_failures({
                "ref": (ref_captured, ref_vis),
                "refSelfcal": (refcal_captured, refcal_vis),
                "impl": (impl_captured, impl_vis),
            }),
            "animationNormalization": normalization,
            "mediaPhase": raw_media_phase,
            "imagePhase": raw_image_phase,
        }
    if not normalization_ok:
        return {
            "diffFraction": None,
            "ssim": None,
            "pass": False,
            "reason": "failed to normalize all perpetual DOM animations",
            "animationNormalization": normalization,
            "mediaPhase": raw_media_phase,
            "imagePhase": raw_image_phase,
        }
    uniform_receipt: dict[str, Any] | None = None
    if not toggle:
        masked_ref_out = slice_dir / f"masked-{offset:06d}-ref.png"
        masked_impl_out = slice_dir / f"masked-{offset:06d}-impl.png"
        uniform_receipt, redo = _guard_reference_frame(
            ref_session, ref_vis, refcal_vis, impl_vis, layer="slice", width=width, offset=offset,
            intro_settled=intro_settled, settle_ms=recapture_settle_ms,
            settle_dir=slice_dir / "_settle", initial_out=slice_dir / f"masked-{offset:06d}-ref-initial.png",
        )
        if redo:
            normalization["ref"], ref_images = redo[ref_vis][1], redo[ref_vis][2]
            normalization["refSelfcal"], refcal_images = redo[refcal_vis][1], redo[refcal_vis][2]
            raw_image_phase = _image_phase_receipt(ref_images, refcal_images, impl_images)
            ref_media_after = _visible_video_state(ref_session)
            raw_media_phase = _media_phase_receipt(ref_media_after, ref_media_after, impl_media_before, impl_media_after)
        if uniform_receipt is not None:
            _persist_uniform_frames(uniform_receipt, ref_vis, impl_vis, masked_ref_out, masked_impl_out)
            if uniform_receipt["reason"] == frame_uniformity.REASON_REFERENCE_UNIFORM:
                row = _uniform_reference_row(uniform_receipt, masked_ref_out, masked_impl_out)
                for path in (ref_vis, refcal_vis, impl_vis):
                    path.unlink(missing_ok=True)
                return row
        live_ref = live_canvas_rects(ref_session, gpu_selectors)
        live_impl = live_canvas_rects(impl_session, [])
        if live_ref is None and live_impl is None:
            rects = gpu_rects_for_slice(
                gpu_surfaces, width=width, scroll_offset=offset, viewport_height=DEFAULT_VIEWPORT_HEIGHT
            )
        else:
            rects = (live_ref or []) + (live_impl or [])
        with (
            Image.open(ref_vis) as ref_image,
            Image.open(refcal_vis) as refcal_image,
            Image.open(impl_vis) as impl_image,
        ):
            row = compare_slice(
                ref_image, impl_image, calibration_image=refcal_image, gpu_rects=rects,
                slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
                ref_out=slice_dir / f"masked-{offset:06d}-ref.png",
                impl_out=slice_dir / f"masked-{offset:06d}-impl.png",
                diff_out=slice_dir / f"diff-{offset:06d}.png",
            )
        ref_vis.unlink(missing_ok=True)
        refcal_vis.unlink(missing_ok=True)
        impl_vis.unlink(missing_ok=True)
        row["animationNormalization"] = normalization
        row["mediaPhase"] = raw_media_phase
        row["videoPhaseSync"] = sync_receipt
        row["imagePhase"] = raw_image_phase
        row["maskRects"] = [list(rect) for rect in rects]
        if uniform_receipt is not None:
            row["frameUniformity"] = uniform_receipt
            if uniform_receipt["reason"] == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM:
                row.update({"pass": False, "status": "fail"})
        return row

    canvases_on_screen = rendered_check and bool(
        live_canvas_rects(ref_session, gpu_selectors) or live_canvas_rects(impl_session, [])
    )
    set_gpu_hidden(ref_session, True)
    set_gpu_hidden(impl_session, True)
    ref_dom = slice_dir / f"raw-{offset:06d}-ref-dom.png"
    refcal_dom = slice_dir / f"raw-{offset:06d}-refcal-dom.png"
    impl_dom = slice_dir / f"raw-{offset:06d}-impl-dom.png"
    try:
        (ref_shots, ref_dom_media_before, ref_dom_media_after), (impl_shots, impl_dom_media_before, impl_dom_media_after) = _both(
            lambda: _photograph(ref_session, "ref", slice_dir / f"dom-{offset:06d}.ref.json", [ref_dom, refcal_dom]),
            lambda: _photograph(impl_session, "impl", slice_dir / f"dom-{offset:06d}.impl.json", [impl_dom]))
        ref_dom_captured, normalization["refDom"], ref_dom_images = ref_shots[0]
        refcal_dom_captured, normalization["refSelfcalDom"], refcal_dom_images = ref_shots[1]
        impl_dom_captured, normalization["implDom"], impl_dom_images = impl_shots[0]
    except autoplay.ObservationError as exc:
        set_gpu_hidden(ref_session, False)
        set_gpu_hidden(impl_session, False)
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": f"autoplay observation: {exc}"}
    dom_uniform: dict[str, Any] | None = None
    dom_redo: dict[Path, tuple[bool, dict[str, Any], dict[str, Any]]] = {}
    if (
        ref_dom_captured and refcal_dom_captured and impl_dom_captured
        and all(result.get("ok") is not False for result in normalization.values())
    ):
        dom_uniform, dom_redo = _guard_reference_frame(
            ref_session, ref_dom, refcal_dom, impl_dom, layer="dom", width=width, offset=offset,
            intro_settled=intro_settled, settle_ms=recapture_settle_ms, settle_dir=slice_dir / "_settle",
            initial_out=slice_dir / f"dom-{offset:06d}-ref-initial.png",
        )
    if dom_redo:
        normalization["refDom"], ref_dom_images = dom_redo[ref_dom][1], dom_redo[ref_dom][2]
        normalization["refSelfcalDom"], refcal_dom_images = dom_redo[refcal_dom][1], dom_redo[refcal_dom][2]
        ref_dom_media_before = ref_dom_media_after = _visible_video_state(ref_session)
    if not _synced_phase_stable(sync_receipt, ref_dom_media_after, impl_dom_media_after):
        set_gpu_hidden(ref_session, False)
        set_gpu_hidden(impl_session, False)
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": "looping-video phase changed during DOM capture", "videoPhaseSync": sync_receipt}
    dom_media_phase = _media_phase_receipt(
        ref_dom_media_before, ref_dom_media_after, impl_dom_media_before, impl_dom_media_after,
    )
    if sync_receipt["status"] == "synced":
        dom_media_phase = {**dom_media_phase, "status": "synced", "videoPhaseSync": sync_receipt}
    dom_image_phase = _image_phase_receipt(ref_dom_images, refcal_dom_images, impl_dom_images)
    captured = ref_dom_captured and refcal_dom_captured and impl_dom_captured
    set_gpu_hidden(ref_session, False)
    set_gpu_hidden(impl_session, False)
    if not captured:
        return {
            "diffFraction": None,
            "ssim": None,
            "pass": False,
            "reason": "screenshot capture failed",
            "captureFailures": _capture_failures({
                "refDom": (ref_dom_captured, ref_dom),
                "refSelfcalDom": (refcal_dom_captured, refcal_dom),
                "implDom": (impl_dom_captured, impl_dom),
            }),
            "animationNormalization": normalization,
            "mediaPhase": dom_media_phase,
            "imagePhase": dom_image_phase,
        }
    if any(result.get("ok") is False for result in normalization.values()):
        return {
            "diffFraction": None,
            "ssim": None,
            "pass": False,
            "reason": "failed to normalize all perpetual DOM animations",
            "animationNormalization": normalization,
            "mediaPhase": dom_media_phase,
            "imagePhase": dom_image_phase,
        }
    dom_ref_out = slice_dir / f"dom-{offset:06d}-ref.png"
    dom_impl_out = slice_dir / f"dom-{offset:06d}-impl.png"
    if dom_uniform is not None:
        _persist_uniform_frames(dom_uniform, ref_dom, impl_dom, dom_ref_out, dom_impl_out)
        if dom_uniform["reason"] == frame_uniformity.REASON_REFERENCE_UNIFORM:
            row = _uniform_reference_row(dom_uniform, dom_ref_out, dom_impl_out)
            row.update(animationNormalization=normalization, mediaPhase=dom_media_phase,
                       videoPhaseSync=sync_receipt, imagePhase=dom_image_phase)
            for path in (ref_vis, refcal_vis, impl_vis, ref_dom, refcal_dom, impl_dom):
                path.unlink(missing_ok=True)
            return row
    if dom_redo and canvases_on_screen:
        vis_redo = {path: _image_observed_screenshot(ref_session, path) for path in (ref_vis, refcal_vis)}
        if not all(item[0] and item[1].get("ok") is not False for item in vis_redo.values()):
            return {
                "diffFraction": None, "ssim": None, "pass": False, "reason": "screenshot capture failed",
                "captureFailures": _capture_failures({
                    "ref": (vis_redo[ref_vis][0], ref_vis), "refSelfcal": (vis_redo[refcal_vis][0], refcal_vis),
                }),
                "animationNormalization": normalization, "mediaPhase": dom_media_phase,
                "imagePhase": dom_image_phase,
            }
        normalization["ref"], ref_images = vis_redo[ref_vis][1], vis_redo[ref_vis][2]
        normalization["refSelfcal"], refcal_images = vis_redo[refcal_vis][1], vis_redo[refcal_vis][2]
        raw_image_phase = _image_phase_receipt(ref_images, refcal_images, impl_images)
        ref_media_after = _visible_video_state(ref_session)
        raw_media_phase = _media_phase_receipt(ref_media_after, ref_media_after, impl_media_before, impl_media_after)
    with (
        Image.open(ref_dom) as ref_image,
        Image.open(refcal_dom) as refcal_image,
        Image.open(impl_dom) as impl_image,
    ):
        row = compare_slice(
            ref_image, impl_image, calibration_image=refcal_image, gpu_rects=[],
            slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
            ref_out=slice_dir / f"dom-{offset:06d}-ref.png",
            impl_out=slice_dir / f"dom-{offset:06d}-impl.png",
            diff_out=slice_dir / f"diff-{offset:06d}.png",
        )
    row["layer"] = "dom"
    row["maskRects"] = []
    row["animationNormalization"] = normalization
    row["mediaPhase"] = dom_media_phase
    row["videoPhaseSync"] = sync_receipt
    row["imagePhase"] = dom_image_phase
    row["domPass"] = row["pass"]
    if dom_uniform is not None:
        row["frameUniformity"] = dom_uniform
        if dom_uniform["reason"] == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM:
            row.update({"pass": False, "domPass": False, "status": "fail"})
    if canvases_on_screen:
        with (
            Image.open(ref_vis) as ref_image,
            Image.open(refcal_vis) as refcal_image,
            Image.open(impl_vis) as impl_image,
        ):
            rendered = compare_slice(
                ref_image, impl_image, calibration_image=refcal_image, gpu_rects=[],
                slice_threshold=1.0, ssim_threshold=GPU_SLICE_SSIM_THRESHOLD,
                ref_out=slice_dir / f"rendered-{offset:06d}-ref.png",
                impl_out=slice_dir / f"rendered-{offset:06d}-impl.png",
                diff_out=slice_dir / f"rendered-diff-{offset:06d}.png",
            )
        from ui_clone.section_palette import dominant_colors_from_path, palette_distance

        # SSIM sees structure, not hue: an orange canvas and a black one with
        # the same shapes score alike, so the rendered check also needs the
        # palette to match (the reference variant was aligned beforehand).
        distance = palette_distance(
            dominant_colors_from_path(Path(rendered["refPath"])),
            dominant_colors_from_path(Path(rendered["implPath"])),
        )
        rendered_pass = bool(rendered["pass"]) and (not palette_check or distance <= VARIANT_MATCH_DISTANCE)
        row["rendered"] = {"ssim": rendered["ssim"], "paletteDistance": round(distance, 1),
                           "diffFraction": rendered["diffFraction"],
                           "effectiveSliceThreshold": rendered["effectiveSliceThreshold"],
                           "rgbComparison": rendered.get("rgbComparison"),
                           "paletteChecked": palette_check, "pass": rendered_pass,
                           "mediaPhase": raw_media_phase,
                           "imagePhase": raw_image_phase,
                           "selfCalibration": rendered["selfCalibration"],
                           "effectiveSsimThreshold": rendered["effectiveSsimThreshold"],
                           "refPath": rendered["refPath"], "implPath": rendered["implPath"]}
        row["pass"] = bool(row["pass"] and rendered_pass)
    for path in (ref_vis, refcal_vis, impl_vis, ref_dom, refcal_dom, impl_dom):
        path.unlink(missing_ok=True)
    return row


def run_page_checks(
    ref_session: str, impl_session: str, *, width: int, ref_root: Path, recon: dict[str, Any] | None,
    source_root: Path | None = None,
    primary_width: int = REFERENCE_BBOX_WIDTH,
    entry: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Motion checks (keyframes, scroll reveals, transitions that fire) at the
    reference width, then content checks (typography, images, text) at every main
    width. Motion runs first on the freshly loaded pages: the image check
    scrolls the whole page, which fires every scroll reveal, and a later
    reveal check then saw the reference itself "visible at load" (a 2024
    reference-vs-reference run failed 24/44 reveals). A crash in one module is
    recorded as a failed row, not a QA abort."""
    from ui_clone.fast.qa_content import run_content_checks
    from ui_clone.fast.qa_motion import run_motion_checks

    out_dir = ref_root / "checks" / str(width)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    if width == primary_width:
        motion_path = (source_root or ref_root) / "motion.json"
        try:
            motion_present = motion_path.is_file()
            motion = json.loads(motion_path.read_text(encoding="utf-8")) if motion_present else None
            if motion_present and not isinstance(motion, dict):
                raise ValueError("motion.json must contain an object")
        except (OSError, ValueError):
            rows.append({"name": "transition-fires", "pass": False, "status": "unmeasurable",
                         "detail": "motion.json is unreadable; reference transitions are unmeasurable"})
            motion = None
        try:
            # Caller-authored observers are separate from captured site metadata.
            observer_path = (source_root or ref_root) / "reveal-state-observers.json"
            observer_options: dict[str, Any] = {}
            if observer_path.exists():
                try:
                    observers = json.loads(observer_path.read_text(encoding="utf-8"))
                    if not isinstance(observers, dict):
                        raise ValueError("observer configuration must contain an object")
                except (OSError, ValueError) as exc:
                    observers = {"_loadError": str(exc)}
                observer_options["reveal_state_observers"] = observers
                observer_options["reveal_state_observer_root"] = observer_path.parent
            motion_rows = run_motion_checks(
                ref_session, impl_session, width=width, out_dir=out_dir, recon=recon, motion=motion,
                **observer_options,
            )
            rows += [row for row in motion_rows if not (
                row.get("name") == "transition-fires"
                and any(item.get("name") == "transition-fires" for item in rows)
            )]
        except Exception as exc:  # noqa: BLE001 - reported as a failing row
            rows.append({"name": "motion-checks", "pass": False, "detail": f"crashed: {exc}"})
    try:
        rows += run_content_checks(ref_session, impl_session, width=width, out_dir=out_dir,
                                   recon=recon, entry=entry)
    except Exception as exc:  # noqa: BLE001 - reported as a failing row
        rows.append({"name": "content-checks", "pass": False, "detail": f"crashed: {exc}"})
    return rows


def needs_independent_calibration(row: dict[str, Any], slice_threshold: float, ssim_threshold: float) -> bool:
    """True for a failing pixel-layer row whose same-session calibration was blind.

    Blind means the calibration frame did not widen either threshold, so it saw
    no per-load variance. Rows that fail for other reasons (capture failure,
    unstable reference, rendered/GPU layer, unverified media or image phase)
    are never eligible: noise-bound must not hide them.
    """
    if row.get("pass") is not False or row.get("diffFraction") is None or row.get("reason"):
        return False
    if (row.get("frameUniformity") or {}).get("reason") == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM:
        return False  # a flat clone slice over a reference with content is a clone failure candidate
    calibration = row.get("selfCalibration")
    if not isinstance(calibration, dict) or calibration.get("pass") is not True:
        return False
    if (row.get("rendered") or {}).get("pass") is False:
        return False
    if (row.get("mediaPhase") or {}).get("status") in ("visible-video-phase-unverified", "synced"):
        return False
    if (row.get("imagePhase") or {}).get("status") == "attribution-unverified" \
            and geometry_only_delta(row) is None:
        return False
    if not (Path(str(row.get("refPath"))).is_file() and Path(str(row.get("implPath"))).is_file()):
        return False
    widened = (
        float(row.get("effectiveSliceThreshold", slice_threshold)) > slice_threshold
        or float(row.get("effectiveSsimThreshold", ssim_threshold)) < ssim_threshold
    )
    return not widened


def reload_sample_count() -> int:
    """Independent reloads per width (UI_CLONE_QA_RELOAD_SAMPLES, default 3, minimum 1)."""
    try:
        return max(1, int(os.environ.get("UI_CLONE_QA_RELOAD_SAMPLES", str(RELOAD_SAMPLES_DEFAULT))))
    except ValueError:
        return RELOAD_SAMPLES_DEFAULT


def apply_independent_calibration(
    row: dict[str, Any],
    reload_image: Image.Image,
    *,
    slice_threshold: float,
    ssim_threshold: float,
    reload_images: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Single-sample form of apply_independent_calibration_samples."""
    return apply_independent_calibration_samples(
        row, [(reload_image, reload_images)], slice_threshold=slice_threshold,
        ssim_threshold=ssim_threshold,
    )


def apply_independent_calibration_samples(
    row: dict[str, Any],
    samples: list[tuple[Image.Image, dict[str, Any] | None]],
    *,
    slice_threshold: float,
    ssim_threshold: float,
    requested: int | None = None,
) -> dict[str, Any]:
    """Grade a failing row against the WORST of several independently reloaded ref frames.

    The row stays a fail unless every sample is measurable, the worst sample
    measurably varies from the first reference frame, AND the clone is within
    the margins of the worst variation on both diff and SSIM, in which case
    ``status`` becomes ``noise-bound``. A geometry-only unverified row
    additionally needs every sample's image pairing to be unambiguous, the
    largest sample geometry delta to reach the minimum variation, and the
    clone's delta to stay within it plus NOISE_BOUND_GEOMETRY_MARGIN_PX.
    ``pass`` is never set True here. ``requested`` records the intended sample
    count so a shortfall is auditable; grading needs at least one sample.
    """
    ref_path = Path(str(row["refPath"]))
    rects = [tuple(int(v) for v in rect) for rect in row.get("maskRects") or []]
    impl_diff = float(row["diffFraction"])
    impl_ssim = float(row["ssim"])
    impl_delta = geometry_only_delta(row)
    items: list[dict[str, Any]] = []
    paths: list[Path] = []
    for index, (reload_image, reload_images) in enumerate(samples):
        with Image.open(ref_path) as ref_masked:
            reload_masked = paint_mask(reload_image, rects)  # type: ignore[arg-type]
            if reload_masked.size != ref_masked.size:
                reload_masked = reload_masked.resize(ref_masked.size, Image.Resampling.BICUBIC)
            ref_arr = np.asarray(ref_masked.convert("RGB"), dtype=np.float32) / 255.0
            reload_arr = np.asarray(reload_masked.convert("RGB"), dtype=np.float32) / 255.0
            cal_diff = pixel_diff_fraction(ref_arr, reload_arr)
        cal_path = ref_path.with_name(ref_path.stem + ("-reloadcal.png" if index == 0 else f"-reloadcal{index + 1}.png"))
        reload_masked.save(cal_path)
        paths.append(cal_path)
        item: dict[str, Any] = {"diffFraction": round(cal_diff, 4), "ssim": round(_slice_ssim(ref_path, cal_path), 4)}
        impl_path = Path(str(row.get("implPath")))
        if impl_path.is_file():
            with Image.open(impl_path) as impl_masked:
                impl_arr = np.asarray(impl_masked.convert("RGB"), dtype=np.float32) / 255.0
            if impl_arr.shape == reload_arr.shape:
                item["cloneDiff"] = round(pixel_diff_fraction(impl_arr, reload_arr), 4)
                item["cloneSsim"] = round(_slice_ssim(impl_path, cal_path), 4)
        if impl_delta is not None:
            reload_delta = None
            try:
                before = (reload_images or {})["before"]
                after = (reload_images or {})["after"]
                usable = (before.get("status") == "captured" and after.get("status") == "captured"
                          and not before.get("truncated") and before["images"] == after["images"])
                pairs = _geometry_only_pairs(row["imagePhase"]["ref"]["before"]["images"],
                                             before["images"]) if usable else None
            except (KeyError, TypeError, AttributeError):
                pairs = None
            if pairs:
                reload_delta = _geometry_delta(pairs)
            item["reloadDelta"] = reload_delta
        items.append(item)
    count = len(items)
    asked = max(requested or count, count)
    worst_diff = max((i["diffFraction"] for i in items), default=1.0)
    worst_ssim = min((i["ssim"] for i in items), default=0.0)
    worst = max(range(count), key=lambda i: items[i]["diffFraction"]) if count else 0
    measurable = count >= 1 and all(
        i["diffFraction"] <= SELF_CAL_MAX_DIFF and i["ssim"] >= SELF_CAL_MIN_SSIM for i in items)
    informative = worst_diff > slice_threshold or worst_ssim < ssim_threshold
    within_diff = impl_diff <= worst_diff + NOISE_BOUND_DIFF_MARGIN
    within_ssim = impl_ssim >= worst_ssim - NOISE_BOUND_SSIM_MARGIN
    geometry: dict[str, Any] | None = None
    geometry_ok = True
    if impl_delta is not None:
        deltas = [i.get("reloadDelta") for i in items]
        geometry = {"implDelta": impl_delta, "reloadDelta": None, "margin": NOISE_BOUND_GEOMETRY_MARGIN_PX,
                    "minVariation": NOISE_BOUND_GEOMETRY_MIN_VARIATION_PX,
                    "measurable": bool(deltas) and all(d is not None for d in deltas)}
        if geometry["measurable"]:
            geometry["reloadDelta"] = max(d for d in deltas if d is not None)
        geometry_ok = bool(
            geometry["measurable"]
            and geometry["reloadDelta"] >= NOISE_BOUND_GEOMETRY_MIN_VARIATION_PX
            and impl_delta <= geometry["reloadDelta"] + NOISE_BOUND_GEOMETRY_MARGIN_PX
        )
    noise_bound = measurable and informative and within_diff and within_ssim and geometry_ok
    outlier = checker_limits.baseline_outlier_receipt(
        [{"cloneDiff": i.get("cloneDiff"), "cloneSsim": i.get("cloneSsim"),
          "baselineDiff": i["diffFraction"], "baselineSsim": i["ssim"]} for i in items],
        requested=asked, slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
    ) if impl_delta is None else None
    row["independentCalibration"] = {
        "source": "independentReload",
        "diffFraction": worst_diff,
        "ssim": worst_ssim,
        "measurable": measurable,
        "informative": informative,
        "diffMargin": NOISE_BOUND_DIFF_MARGIN,
        "ssimMargin": NOISE_BOUND_SSIM_MARGIN,
        "path": str(paths[worst]) if paths else None,
        "samples": {"count": count, "requested": asked, "shortfall": asked - count, "items": items},
        **({"geometry": geometry} if geometry is not None else {}),
    }
    if outlier is not None:
        # The clone matches every independent reload; only the first capture disagrees.
        row["status"] = "noise-bound"
        row["checkerLimit"] = {"reason": checker_limits.REASON_BASELINE_OUTLIER, "receipt": outlier}
        row["noiseBoundReason"] = (
            f"first reference capture (diff={impl_diff:.4f} ssim={impl_ssim:.4f} against the clone) differs from all "
            f"{count} independent reload(s) of the reference, while the clone matches every reload within "
            f"{slice_threshold}/{ssim_threshold}; the reference baseline is the outlier, the checker is the limit"
        )
    elif noise_bound:
        row["status"] = "noise-bound"
        row["noiseBoundReason"] = (
            f"clone differs from reference (diff={impl_diff:.4f} ssim={impl_ssim:.4f}) no more than "
            f"the reference differs from the worst of {count} independent reload(s) of itself "
            f"(diff={worst_diff:.4f} ssim={worst_ssim:.4f}); the checker, not the implementation, is the limit"
        )
    return row


def run_independent_calibration(
    ref_session: str,
    slices: list[dict[str, Any]],
    *,
    width: int,
    slice_dir: Path,
    ref_root: Path,
    gpu_selectors: list[str],
    hidden: bool,
    intro_settle_ms: int | None,
    slice_threshold: float,
    ssim_threshold: float,
    stats: dict[str, Any] | None = None,
    entry: dict[str, Any] | None = None,
) -> int:
    """Reload the reference K times for this width and grade eligible failing rows.

    Cost is bounded: no reload when no row needs it; otherwise K reloads
    (reload_sample_count()), each cached for every failing offset at this
    width. Rows are judged against the worst sample. Returns the number of rows
    graded noise-bound; ``stats`` receives the reload count.
    """
    candidates = [row for row in slices if needs_independent_calibration(row, slice_threshold, ssim_threshold)]
    if stats is not None:
        stats.update({"reloads": 0, "requested": 0, "rows": len(candidates)})
    if not candidates:
        return 0
    requested = reload_sample_count()
    captured = capture_reload_frames(
        ref_session, candidates, requested=requested, width=width, slice_dir=slice_dir, ref_root=ref_root,
        gpu_selectors=gpu_selectors, hidden=hidden, intro_settle_ms=intro_settle_ms, stats=stats, entry=entry,
    )
    graded = 0
    for row, shots in zip(candidates, captured):
        if not shots:
            row["independentCalibration"] = {"source": "independentReload", "measurable": False,
                                             "reason": "reload capture failed",
                                             "samples": {"count": 0, "requested": requested,
                                                         "shortfall": requested, "items": []}}
            continue
        apply_independent_calibration_samples(
            row, shots, slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
            requested=requested,
        )
        graded += row.get("status") == "noise-bound"
    return graded


def apply_rendered_reload_calibration(
    row: dict[str, Any], samples: list[tuple[Image.Image, dict[str, Any] | None]],
    *, slice_dir: Path, requested: int,
) -> None:
    """Mark a rendered failure unmeasurable when independent reference loads bound it.

    The rendered comparison uses SSIM and, when variant matching was possible,
    palette distance. Both signals must be within reference reload variation.
    This only changes attribution; neither the rendered nor width pass bit flips.
    """
    rendered = row.get("rendered") or {}
    if rendered.get("pass") is not False or not samples:
        return
    from ui_clone.section_palette import dominant_colors_from_path, palette_distance

    ref_path = Path(str(rendered["refPath"]))
    ref_palette = dominant_colors_from_path(ref_path) if rendered.get("paletteChecked") else None
    items: list[dict[str, Any]] = []
    for index, (frame, _images) in enumerate(samples):
        path = slice_dir / f"rendered-{int(row['offset']):06d}-reloadcal{index + 1}.png"
        frame.save(path)
        item: dict[str, Any] = {"path": str(path), "ssim": round(_slice_ssim(ref_path, path), 4)}
        if ref_palette is not None:
            item["paletteDistance"] = round(palette_distance(ref_palette, dominant_colors_from_path(path)), 1)
        items.append(item)
    worst_ssim = min(item["ssim"] for item in items)
    worst_palette = max((item.get("paletteDistance", 0.0) for item in items), default=0.0)
    informative = worst_ssim < GPU_SLICE_SSIM_THRESHOLD or (
        ref_palette is not None and worst_palette > VARIANT_MATCH_DISTANCE
    )
    bounded = (
        informative
        and float(rendered["ssim"]) >= worst_ssim - NOISE_BOUND_SSIM_MARGIN
        and (ref_palette is None or float(rendered["paletteDistance"]) <= worst_palette + NOISE_BOUND_PALETTE_MARGIN)
    )
    rendered["independentCalibration"] = {
        "source": "independentReload", "samples": {"count": len(items), "requested": requested,
                                                     "shortfall": max(0, requested - len(items)), "items": items},
        "worstSsim": worst_ssim, "worstPaletteDistance": worst_palette,
        "informative": informative, "bounded": bounded,
    }
    if bounded:
        rendered["status"] = "noise-bound"
        rendered["noiseBoundReason"] = "rendered difference is within independent reference reload variation"
        if row.get("domPass") is True:
            row["status"] = "noise-bound"
            row["noiseBoundReason"] = rendered["noiseBoundReason"]


def run_rendered_reload_calibration(
    ref_session: str, slices: list[dict[str, Any]], *, width: int, slice_dir: Path,
    ref_root: Path, gpu_selectors: list[str], hidden: bool, intro_settle_ms: int | None,
    stats: dict[str, Any],
    entry: dict[str, Any] | None = None,
) -> None:
    """Capture independent loads with the canvas visible for failed rendered rows."""
    candidates = [row for row in slices if (row.get("rendered") or {}).get("pass") is False
                  and (row.get("rendered") or {}).get("refPath")
                  and (row["rendered"].get("mediaPhase") or {}).get("status")
                  not in ("visible-video-phase-unverified", "synced")
                  and (row["rendered"].get("imagePhase") or {}).get("status") != "attribution-unverified"
                  and Path(str(row["rendered"]["refPath"])).is_file()]
    stats.update({"renderedRows": len(candidates), "renderedReloads": 0})
    if not candidates:
        return
    requested = reload_sample_count()
    capture_stats: dict[str, Any] = {"reloads": 0}
    captured = capture_reload_frames(
        ref_session, candidates, requested=requested, width=width, slice_dir=slice_dir,
        ref_root=ref_root, gpu_selectors=gpu_selectors, hidden=False,
        intro_settle_ms=intro_settle_ms, stats=capture_stats, tag_prefix="rendered-reload", entry=entry,
    )
    stats["renderedReloads"] = capture_stats["reloads"]
    for row, frames in zip(candidates, captured, strict=True):
        if frames:
            apply_rendered_reload_calibration(row, frames, slice_dir=slice_dir, requested=requested)
        else:
            row["rendered"]["independentCalibration"] = {
                "source": "independentReload", "measurable": False, "reason": "reload capture failed",
                "samples": {"count": 0, "requested": requested, "shortfall": requested, "items": []},
            }


def capture_reload_frames(
    ref_session: str,
    rows: list[dict[str, Any]],
    *,
    requested: int,
    width: int,
    slice_dir: Path,
    ref_root: Path,
    gpu_selectors: list[str],
    hidden: bool,
    intro_settle_ms: int | None,
    stats: dict[str, Any] | None,
    tag_prefix: str = "ref-reload",
    entry: dict[str, Any] | None = None,
) -> list[list[tuple[Image.Image, dict[str, Any] | None]]]:
    """Reload the reference ``requested`` times; capture each row's offset per reload."""
    captured: list[list[tuple[Path, dict[str, Any] | None]]] = [[] for _ in rows]
    for k in range(requested):
        _reload(ref_session)
        if stats is not None:
            stats["reloads"] += 1
            stats["requested"] = requested
        tag = f"{tag_prefix}{k + 1}"
        if wait_intro_settle(ref_session, ref_root / "_settle" / str(width) / tag, intro_settle_ms) is False:
            if stats is not None:
                stats.setdefault("unreadyReloads", []).append(tag)
            continue
        if entry is not None:
            from .entry_step import resume_after_reload

            side = "impl" if tag_prefix == "impl-envelope" else "ref"
            if not resume_after_reload(ref_session, entry, side, ref_root / "_entry" / str(width) / tag):
                if stats is not None:
                    stats.setdefault("unreadyEntries", []).append(tag)
                continue
        reload_hidden = install_gpu_toggle(ref_session, gpu_selectors)
        for index, row in enumerate(rows):
            offset = int(row["offset"])
            _scroll_to(ref_session, offset)
            time.sleep(0.15)
            wait_slice_settled(ref_session, slice_dir / "_settle" / tag, hide_gpu=reload_hidden)
            shot = slice_dir / f"raw-{offset:06d}-reload{k + 1}.png"
            if hidden:
                set_gpu_hidden(ref_session, True)
            ok, normalization, reload_images = _image_observed_screenshot(ref_session, shot)
            if hidden:
                set_gpu_hidden(ref_session, False)
            if ok and normalization.get("ok") is not False:
                captured[index].append((shot, reload_images))
            else:
                shot.unlink(missing_ok=True)
    frames_by_row: list[list[tuple[Image.Image, dict[str, Any] | None]]] = []
    for shots in captured:
        frames: list[tuple[Image.Image, dict[str, Any] | None]] = []
        for shot, shot_images in shots:
            with Image.open(shot) as opened:
                frames.append((opened.copy(), shot_images))
            shot.unlink(missing_ok=True)
        frames_by_row.append(frames)
    return frames_by_row


def record_envelope_reloads(row: dict[str, Any], frames: list[tuple[Image.Image, dict[str, Any] | None]]) -> None:
    """Store ref-vs-reload diffs for a row that is not otherwise graded (evidence only)."""
    rects = [tuple(int(v) for v in rect) for rect in row.get("maskRects") or []]
    items: list[dict[str, float]] = []
    with Image.open(Path(str(row["refPath"]))) as ref_masked:
        ref_arr = np.asarray(ref_masked.convert("RGB"), dtype=np.float32) / 255.0
        for frame, _images in frames:
            masked = paint_mask(frame, rects)  # type: ignore[arg-type]
            if masked.size != ref_masked.size:
                masked = masked.resize(ref_masked.size, Image.Resampling.BICUBIC)
            arr = np.asarray(masked.convert("RGB"), dtype=np.float32) / 255.0
            items.append({"diffFraction": round(pixel_diff_fraction(ref_arr, arr), 4)})
    row["reloadEnvelope"] = {"samples": {"count": len(items), "items": items}}


def record_clone_reloads(row: dict[str, Any], frames: list[tuple[Image.Image, dict[str, Any] | None]]) -> None:
    """Store clone-vs-clone diffs (original masked clone frame vs each clone reload)."""
    rects = [tuple(int(v) for v in rect) for rect in row.get("maskRects") or []]
    items: list[dict[str, float]] = []
    with Image.open(Path(str(row["implPath"]))) as impl_masked:
        impl_arr = np.asarray(impl_masked.convert("RGB"), dtype=np.float32) / 255.0
        for frame, _images in frames:
            masked = paint_mask(frame, rects)  # type: ignore[arg-type]
            if masked.size != impl_masked.size:
                masked = masked.resize(impl_masked.size, Image.Resampling.BICUBIC)
            arr = np.asarray(masked.convert("RGB"), dtype=np.float32) / 255.0
            items.append({"diffFraction": round(pixel_diff_fraction(impl_arr, arr), 4)})
    row["cloneReload"] = {"samples": {"count": len(items), "items": items}}


def repeated_slice_issue(slices: list[dict[str, Any]], ref_height: float) -> tuple[str | None, str | None]:
    """Flag a whole-page sweep that only photographed the same fixed surface."""
    if (len(slices) < 3 or len({row.get("offset") for row in slices}) < 3
            or ref_height <= 2 * DEFAULT_VIEWPORT_HEIGHT):
        return None, None
    hashes: dict[str, set[str]] = {"refPath": set(), "implPath": set()}
    baselines: dict[str, np.ndarray] = {}
    near_identical = {"refPath": True, "implPath": True}
    for row in slices:
        for key in hashes:
            path = row.get(key)
            if not isinstance(path, str):
                return "slice-evidence-unreadable", f"no picture of scroll slice {row.get('offset')}: {row.get('reason') or f'missing {key}'}"
            try:
                with Image.open(path) as source:
                    image = source.convert("RGB")
                    digest = hashlib.sha256(image.size[0].to_bytes(4, "big")
                                            + image.size[1].to_bytes(4, "big") + image.tobytes()).hexdigest()
                    if digest not in hashes[key] and near_identical[key]:
                        pixels = np.asarray(image)
                    else:
                        pixels = None
            except (OSError, ValueError):
                return "slice-evidence-unreadable", f"unreadable {key} for scroll slice {row.get('offset')}"
            hashes[key].add(digest)
            if pixels is None:
                continue
            baseline = baselines.get(key)
            if baseline is None:
                baselines[key] = pixels
            elif near_identical[key]:
                if pixels.shape != baseline.shape:
                    near_identical[key] = False
                    continue
                changed = np.any(pixels != baseline, axis=2)
                count = int(np.count_nonzero(changed))
                # Permit only sparse, low-amplitude pixel noise. Distinct content
                # and even a full-frame one-level colour change remain measurable.
                if count > max(1, pixels.shape[0] * pixels.shape[1] // 1000):
                    near_identical[key] = False
                elif count:
                    delta = np.abs(pixels[changed].astype(np.int16) - baseline[changed].astype(np.int16))
                    near_identical[key] = bool(np.max(delta) <= 2)
    if all(len(values) == 1 for values in hashes.values()):
        return "repeated-slices", (
            f"all {len(slices)} slices are pixel-identical (fixed overlay or non-scrolling document)"
        )
    if all(near_identical.values()):
        return "repeated-slices", (
            f"all {len(slices)} slices are perceptually identical (fixed overlay or non-scrolling document)"
        )
    return None, None


def envelope_candidates(slices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Slices with no reload data yet whose reference frame is usable."""
    return [
        row for row in slices
        if not row.get("independentCalibration") and row.get("diffFraction") is not None
        and not row.get("reason") and failed_reference_calibration(row) is None
        and Path(str(row.get("refPath"))).is_file()
    ][:ENVELOPE_MAX_EXTRA_SLICES]


def scroll_takeover(landed: dict[str, float], again: dict[str, float], expected: float, last: float) -> bool:
    """True when both pages moved the same scroll on to the same resting place.

    A page can take over the scroll and carry the visitor to its next stop. A driver
    that does not move the page never gets further down, so it is not one.
    """
    ref, impl = landed["reference"], landed["implementation"]
    return (all(math.isfinite(value) for value in (ref, impl, *again.values()))
            and abs(ref - impl) <= 2 and all(abs(again[side] - landed[side]) <= 2 for side in landed)
            and ref > last + 2 and abs(ref - expected) < DEFAULT_VIEWPORT_HEIGHT)


def _keep_progress(slice_dir: Path, width: int, offsets: list[int], rows: list[dict[str, Any]]) -> None:
    """Keep measured rows on disk, so a stopped run does not lose them. This is never a verdict."""
    last = rows[-1]
    ssim = last.get("ssim")
    print(f"qa {width}px: screen {len(rows)}/{len(offsets)} at {last['offset']} "
          f"{'pass' if last.get('pass') else last.get('status') or 'fail'}"
          f"{f' ssim {ssim:.3f}' if isinstance(ssim, float) else ''}", file=sys.stderr, flush=True)
    slice_dir.mkdir(parents=True, exist_ok=True)
    (slice_dir / "progress.json").write_text(json.dumps({
        "status": "incomplete", "note": "Rows measured so far, before reload calibration. Not a verdict.",
        "notMeasured": offsets[len(rows):], "slices": rows}, indent=1, default=str) + "\n", encoding="utf-8")


def run_width(
    ref_session: str,
    impl_session: str,
    width: int,
    *,
    ref_url: str,
    impl_url: str,
    ref_root: Path,
    recon: dict[str, Any] | None,
    intro_settle_ms: int | None,
    slice_threshold: float,
    ssim_threshold: float,
    band: bool = False,
    source_root: Path | None = None,
    stochastic_source: dict[str, Any] | None = None,
    offsets_override: list[int] | None = None,
    primary_width: int = REFERENCE_BBOX_WIDTH,
    entry_selector: str | None = None,
    entry_target: str | None = None,
) -> dict[str, Any]:
    if offsets_override is not None and (
        not offsets_override or any(type(offset) is not int or offset < 0 for offset in offsets_override)
    ):
        raise ValueError("slice offsets must be a nonempty list of nonnegative integers")
    if offsets_override is not None and len(set(offsets_override)) != len(offsets_override):
        raise ValueError("duplicate slice offsets require separate attempts to preserve visit artifacts")
    _open_at_width(ref_session, ref_url, width)
    _open_at_width(impl_session, impl_url, width)
    viewport_widths = {"ref": _inner_width(ref_session), "impl": _inner_width(impl_session)}
    if any(w and w != width for w in viewport_widths.values()):
        raise RuntimeError(f"viewport did not apply at width {width}: {viewport_widths}")
    intro_settled = (
        wait_intro_settle(ref_session, ref_root / "_settle" / str(width) / "ref", intro_settle_ms) is not False
    )
    impl_intro_settled = wait_intro_settle(impl_session, ref_root / "_settle" / str(width) / "impl", intro_settle_ms) is not False
    recapture_settle_ms = frame_uniformity.recapture_wait_ms(source_root or ref_root, intro_settle_ms)
    variant: dict[str, Any] | None = None
    if intro_settled and impl_intro_settled and has_reference_variants(recon):
        variant = align_reference_variant(
            ref_session,
            impl_session,
            ref_root / "_variant" / str(width),
            intro_settle_ms,
            known_palettes=(recon or {}).get("referenceVariants", {}).get("palettes"),
        )
    # Recon proved the reference randomizes its theme. If no reload showed
    # the clone's theme, palette parity is unprovable either way: record it as
    # inconclusive and keep the structural (SSIM) check instead of failing.
    palette_check = not (variant and not variant.get("aligned"))
    if variant is not None and not palette_check:
        variant["paletteInconclusive"] = True

    required_entry = entry_survey.required(recon, width)
    entry = None

    def unresolved(code: str, message: str) -> dict[str, Any]:
        reason = f"UNMEASURABLE: {message}"
        return {"width": width, "pass": False, "heightPass": False,
                "docHeightRef": 0, "docHeightImpl": 0, "sections": [], "checks": [entry] if entry else [],
                "entryRequired": required_entry,
                "scrollStatus": "unmeasurable", "scrollIssue": reason, "scrollIssueCode": code,
                "referenceVariant": variant, "introReadiness": {"ref": intro_settled, "impl": impl_intro_settled},
                "evidenceDir": str(ref_root / "_settle" / str(width)),
                "slices": [{"offset": 0, "pass": False, "status": "unmeasurable", "reason": reason,
                            "diffFraction": None, "ssim": None}]}

    if not intro_settled or not impl_intro_settled or (variant and variant.get("unmeasurable")):
        return unresolved("intro-not-ready", "intro readiness not established")
    if required_entry and not (entry_selector and entry_target):
        return unresolved("entry-unverified", "survey found a cover; verify --entry-selector and --entry-target")
    if entry_selector is not None:
        from .entry_step import measure

        entry = measure(ref_session, impl_session, entry_selector, ref_root / "_entry" / str(width),
                        slice_threshold, ssim_threshold, target=entry_target)
        if entry_survey.entry_state({"checks": [entry]}, {}, blocking=required_entry) == "unresolved":
            return unresolved("entry-unverified", "entry did not establish comparable content on both pages")

    ref_h = _doc_height(ref_session)
    impl_h = _doc_height(impl_session)
    height_ok = heights_match(ref_h, impl_h)
    measurement_issues: list[str] = []
    for label, value in (("reference", ref_h), ("implementation", impl_h)):
        if not (math.isfinite(value) and value > 0):
            measurement_issues.append(f"{label} document height is unmeasurable ({value!r})")
    for label, value in viewport_widths.items():
        if not value:
            measurement_issues.append(f"{label} inner width is unmeasurable ({value!r})")
    scroll_drivers = {"ref": _scroll_driver(ref_session), "impl": _scroll_driver(impl_session)}
    driver_issue = scroll_driver.driver_mismatch(scroll_drivers["ref"], scroll_drivers["impl"])
    if driver_issue:
        measurement_issues.append(driver_issue)

    scroll_coverage = (
        observed_section_extent(ref_session, recon["sections"], ref_h)
        if recon and isinstance(recon.get("sections"), list) else None
    )

    sections: list[dict[str, Any]] = []
    if recon and width == REFERENCE_BBOX_WIDTH and isinstance(recon.get("sections"), list):
        sections = section_height_report(ref_session, impl_session, recon["sections"])

    gpu_surfaces = recon.get("gpuSurfaces") if recon else None
    gpu_surfaces = gpu_surfaces if isinstance(gpu_surfaces, list) else []
    gpu_selectors = [
        str(surface["selector"]) for surface in gpu_surfaces
        if isinstance(surface, dict) and isinstance(surface.get("selector"), str)
    ]

    hidden = install_gpu_toggle(ref_session, gpu_selectors) and install_gpu_toggle(impl_session, [])
    checks = [] if band or offsets_override is not None else run_page_checks(
        ref_session, impl_session, width=width, ref_root=ref_root, recon=recon,
        source_root=source_root,
        primary_width=primary_width, entry=entry,
    )
    if entry is not None:
        checks.append(entry)
    total_h = max(ref_h, impl_h)
    if offsets_override is not None:
        offsets = list(offsets_override)
    elif measurement_issues or not math.isfinite(total_h):
        offsets = [0]
    else:
        offsets = list(range(0, max(int(total_h), 1), DEFAULT_VIEWPORT_HEIGHT)) or [0]
    slices: list[dict[str, Any]] = []
    scroll_issue: str | None = "; ".join(measurement_issues) or None
    scroll_issue_code: str | None = None
    slice_dir = ref_root / "slices" / str(width)
    scroll_observations: list[dict[str, Any]] = []
    whole_page = offsets_override is None and not os.getenv(autoplay.ENV) and not measurement_issues and math.isfinite(total_h)
    grown_heights: dict[str, float] = {}
    planned_end = offsets[-1] if offsets else None
    pointer_aligned = _align_pointer(ref_session, impl_session)
    last_landed = 0.0
    for offset in offsets:  # a page that grew while scrolling adds its new end below
        _scroll_to(ref_session, offset)
        _scroll_to(impl_session, offset)
        time.sleep(0.15)
        settle_dir = slice_dir / "_settle"
        waited = max(_both(
            partial(wait_slice_settled, ref_session, settle_dir / "ref", hide_gpu=hidden),
            partial(wait_slice_settled, impl_session, settle_dir / "impl", hide_gpu=hidden),
        ))
        actual_offsets: dict[str, float] = {}
        settled_heights: dict[str, float] = {}
        anchored_offsets: dict[str, float] = {}
        if offsets_override is not None or os.getenv(autoplay.ENV):
            for label, session_name, height in (
                ("ref", ref_session, ref_h), ("impl", impl_session, impl_h),
            ):
                actual = _scroll_position(session_name)
                # Scroll anchoring can move an already-settled page when a
                # lazy region grows. Revisit once only for measured reflow.
                live_height = _doc_height(session_name)
                expected = min(offset, max(0.0, live_height - DEFAULT_VIEWPORT_HEIGHT))
                if (math.isfinite(live_height) and live_height > 0 and math.isfinite(actual)
                        and abs(live_height - height) > 2 and abs(actual - expected) > 2):
                    anchored_offsets[label] = actual
                    _scroll_to(session_name, offset)
                    waited += wait_slice_settled(session_name, settle_dir / label, hide_gpu=hidden)
                    actual = _scroll_position(session_name)
                    live_height = _doc_height(session_name)
                    expected = min(offset, max(0.0, live_height - DEFAULT_VIEWPORT_HEIGHT))
                actual_offsets[label] = actual
                settled_heights[label] = live_height
                if not math.isfinite(actual) or abs(actual - expected) > 2:
                    scroll_issue = f"{label} requested offset {offset}, expected {expected}, observed {actual}"
            if not all(math.isfinite(h) and h > 0 for h in settled_heights.values()):
                scroll_issue = f"unavailable settled document height at {offset}"
            elif not heights_match(settled_heights["ref"], settled_heights["impl"]):
                scroll_issue = f"settled document heights differ at {offset}: {settled_heights}"
            if scroll_issue:
                break
        taken_over: dict[str, float] | None = None
        if offsets_override is None and not os.getenv(autoplay.ENV):
            landed: dict[str, float] = {}
            for label, session_name, height in (("reference", ref_session, ref_h), ("implementation", impl_session, impl_h)):
                expected = min(offset, max(0.0, height - DEFAULT_VIEWPORT_HEIGHT))
                observed = landed[label] = _scroll_position(session_name)
                readable = math.isfinite(observed)
                if readable and abs(observed - expected) > 2:
                    # Pinned and lazy sections can lengthen the page after its height was read.
                    live_height = _doc_height(session_name)
                    if math.isfinite(live_height) and live_height > height + 2:
                        expected = min(offset, max(0.0, live_height - DEFAULT_VIEWPORT_HEIGHT))
                scroll_observations.append({
                    "side": label, "requestedOffset": offset, "expectedOffset": expected,
                    "observedOffset": observed if readable else None,
                })
                if scroll_issue is not None:
                    continue
                if not readable:
                    scroll_issue = f"{label} scroll offset unavailable for request {offset}, expected {expected}"
                elif abs(observed - expected) > 2:
                    scroll_issue = (
                        f"{label} did not reach requested scroll offset {offset}, "
                        f"expected {expected}, observed {observed}; "
                        "whole-page slices are unmeasurable with this scroll driver"
                    )
            if scroll_issue and scroll_takeover(landed, {
                "reference": _scroll_position(ref_session), "implementation": _scroll_position(impl_session),
            }, min(offset, max(0.0, ref_h - DEFAULT_VIEWPORT_HEIGHT)), last_landed):
                scroll_issue, taken_over = None, landed
            if scroll_issue and len(landed) == 2 and all(map(math.isfinite, landed.values())) \
                    and abs(landed["reference"] - offset) > 2 >= abs(landed["implementation"] - offset):
                scroll_issue += (f". Only the reference moved on from {offset} to {landed['reference']:.0f}: "
                                 "it snaps or takes over the scroll there and the clone does not")
            if scroll_issue:
                break
            last_landed = landed["reference"]
        row = capture_and_compare_slice(
            ref_session,
            impl_session,
            offset,
            width=width,
            slice_dir=slice_dir,
            toggle=hidden,
            gpu_selectors=gpu_selectors,
            gpu_surfaces=gpu_surfaces,
            slice_threshold=slice_threshold,
            ssim_threshold=ssim_threshold,
            palette_check=palette_check,
            rendered_check=not band,
            intro_settled=intro_settled,
            recapture_settle_ms=recapture_settle_ms,
        )
        row["offset"] = offset
        if taken_over:
            row["scrollTakenOver"] = taken_over
        if os.getenv(autoplay.ENV):
            row["autoplay"] = {
                path.name: json.loads(path.read_text(encoding="utf-8"))
                for layer in ("raw", "dom")
                for path in sorted(slice_dir.glob(f"{layer}-{offset:06d}.*.json"))
                if path.name.endswith((".ref.json", ".impl.json"))
            }
        if actual_offsets:
            row["actualOffsets"] = actual_offsets
            row["settledDocHeights"] = settled_heights
            if anchored_offsets:
                row["beforeReflowCorrection"] = anchored_offsets
        row["settleSeconds"] = round(waited, 2)
        slices.append(row)
        _keep_progress(slice_dir, width, offsets, slices)
        if whole_page and offset == planned_end:
            live = {"ref": _doc_height(ref_session), "impl": _doc_height(impl_session)}
            if live["ref"] > ref_h + 2 or live["impl"] > impl_h + 2:
                grown_heights = live
                if not heights_match(live["ref"], live["impl"]):
                    scroll_issue = f"document heights differ after scrolling: {live}"
                    break
                # Once only: a feed without an end would never finish.
                offsets.extend(range(offset + DEFAULT_VIEWPORT_HEIGHT, int(max(live.values())), DEFAULT_VIEWPORT_HEIGHT))

    if scroll_issue is None and offsets_override is None:
        scroll_issue_code, scroll_issue = repeated_slice_issue(slices, ref_h)

    # One slice without a picture, such as a film that cannot be sought, does not make the others less random.
    gradable = scroll_issue is None or scroll_issue_code == "slice-evidence-unreadable"
    held_receipt = held_recheck.recheck(
        slices, ref_url=ref_url, impl_url=impl_url, width=width, slice_dir=slice_dir,
        slice_threshold=slice_threshold, ssim_threshold=ssim_threshold, compare_slice=compare_slice,
    ) if gradable and variant is None and entry is None and not required_entry and not band else None

    # Per-load randomness and time-based animation are invisible to the
    # same-session calibration. Reference variants already re-roll on reload
    # and are aligned separately, so they never take this path.
    reload_stats: dict[str, Any] = {}
    if gradable and variant is None:
        run_independent_calibration(
            ref_session, slices, stats=reload_stats, entry=entry, width=width, slice_dir=slice_dir, ref_root=ref_root,
            gpu_selectors=gpu_selectors, hidden=hidden, intro_settle_ms=intro_settle_ms,
            slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
        )
    if gradable:
        run_rendered_reload_calibration(
            ref_session, slices, width=width, slice_dir=slice_dir, ref_root=ref_root,
            gpu_selectors=gpu_selectors, hidden=hidden, intro_settle_ms=intro_settle_ms,
            stats=reload_stats, entry=entry,
        )

    # Stochastic widths: reload ALL remaining slices once more and judge the
    # clone against the reference's own reload variation in aggregate.
    detection = stochastic.detect_stochastic(slices)
    envelope: dict[str, Any] | None = None
    if gradable and variant is None and detection["stochastic"] and envelope_enabled():
        started = time.monotonic()
        extra_stats: dict[str, Any] = {"reloads": 0, "requested": 0}
        extra = envelope_candidates(slices)
        if extra:
            for row, frames in zip(extra, capture_reload_frames(
                ref_session, extra, requested=reload_sample_count(), width=width, slice_dir=slice_dir,
                ref_root=ref_root, gpu_selectors=gpu_selectors, hidden=hidden, intro_settle_ms=intro_settle_ms,
                stats=extra_stats, tag_prefix="ref-envelope", entry=entry,
            ), strict=True):
                if frames:
                    record_envelope_reloads(row, frames)
        # The clone randomizes too: reload it at the same slices so its own
        # per-load spread enters the judgement (clone-vs-clone).
        clone_rows = [
            r for r in slices
            if (r.get("independentCalibration") or r.get("reloadEnvelope"))
            and Path(str(r.get("implPath"))).is_file()
        ]
        clone_stats: dict[str, Any] = {"reloads": 0, "requested": 0}
        if clone_rows:
            for row, frames in zip(clone_rows, capture_reload_frames(
                impl_session, clone_rows, requested=reload_sample_count(), width=width, slice_dir=slice_dir,
                ref_root=ref_root, gpu_selectors=[], hidden=hidden, intro_settle_ms=intro_settle_ms,
                stats=clone_stats, tag_prefix="impl-envelope", entry=entry,
            ), strict=True):
                if frames:
                    record_clone_reloads(row, frames)
        envelope = stochastic.envelope_verdict(slices, requested=reload_sample_count())
        envelope.update({
            "source": stochastic_source, "extraSlices": len(extra),
            "reloads": reload_stats.get("reloads", 0) + extra_stats["reloads"],
            "cloneReloads": clone_stats["reloads"], "cloneSlices": len(clone_rows),
            "envelopeWallSeconds": round(time.monotonic() - started, 1),
        })

    if scroll_coverage is not None:
        scroll_coverage["measuredOffsets"] = [row["offset"] for row in slices]

    if scroll_issue is None and scroll_coverage is not None:
        scroll_issue = (
            "recorded content sections extend beyond the reachable reference scroll driver; "
            "whole-page coverage is unmeasurable"
        )

    slices_pass = scroll_issue is None and all(row.get("pass") for row in slices)
    section_quick = (
        section_quick_results(recon.get("sections", []), slices)
        if recon and width == REFERENCE_BBOX_WIDTH
        else []
    )
    # A reference selector absent from the clone is reported, not failed: a
    # clone rarely keeps the original's class paths, and a missing section
    # still shows up in document height and in the slices.
    sections_pass = all(row.get("status") in ("pass", "skip", "missing") for row in sections)
    checks_pass = all(row.get("pass") for row in checks)
    width_pass = height_ok and not measurement_issues and slices_pass and sections_pass and checks_pass
    noise_offsets = [row["offset"] for row in slices if row.get("status") == "noise-bound"]
    only_noise_bound = bool(
        noise_offsets and not width_pass and height_ok and not measurement_issues and scroll_issue is None
        and sections_pass and checks_pass
        and all(row.get("pass") or row.get("status") == "noise-bound" for row in slices)
    )
    return {
        "noiseBound": {"offsets": noise_offsets, "count": len(noise_offsets), "only": only_noise_bound},
        "independentReloads": reload_stats,
        "heldRecheck": held_receipt,
        "stochastic": {
            **detection,
            "source": {k: v for k, v in stochastic_source.items() if k != "sourceCompare"} if stochastic_source else None,
            "sourceCompare": (stochastic_source or {}).get("sourceCompare"),
        },
        "envelope": envelope,
        "width": width,
        "docHeightRef": ref_h,
        "docHeightImpl": impl_h,
        "heightPass": height_ok,
        "referenceVariant": variant,
        "referenceImageSets": int(((recon or {}).get("referenceVariants") or {}).get("imageSets") or 0),
        "gpuLayersHidden": hidden,
        "sections": sections,
        "checks": checks,
        "slices": slices,
        "scrollStatus": "unmeasurable" if scroll_issue else "measured",
        "entryRequired": required_entry,
        "scrollIssue": scroll_issue,
        "scrollIssueCode": scroll_issue_code,
        "scrollDriver": scroll_drivers,
        "scrollObservations": scroll_observations,
        "grownDocHeights": grown_heights or None,
        "pointerAligned": pointer_aligned,
        "scrollCoverage": scroll_coverage,
        "sectionQuick": section_quick,
        "pass": width_pass,
    }


# --------------------------------------------------------------------------
# report assembly
# --------------------------------------------------------------------------


def slice_measurement_status(row: dict[str, Any]) -> str:
    """Keep reference instability and noise-bound rows distinct from an
    implementation mismatch; neither is a pass."""
    if row.get("status") == "unmeasurable" or failed_reference_calibration(row) is not None:
        return "unmeasurable"
    return "noise-bound" if row.get("status") == "noise-bound" else "measured"


def check_label(check: dict[str, Any]) -> str:
    """UNMEASURABLE for a check that could not be measured; FAIL only for a measured failure."""
    return "UNMEASURABLE" if check.get("status") == "unmeasurable" else "FAIL"


def uniform_frame_text(row: dict[str, Any]) -> str:
    """Receipt summary for a row whose reference or clone frame was one flat colour."""
    receipt = row.get("frameUniformity")
    if not isinstance(receipt, dict):
        return ""
    flat = receipt.get("impl") if receipt.get("reason") == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM \
        else receipt.get("ref")
    flat = flat if isinstance(flat, dict) else {}
    attempts = receipt.get("attempts") or []
    return (
        f" (width={receipt.get('width')} offset={receipt.get('offset')} stddev={flat.get('stddev')} "
        f"dominant={flat.get('dominantValue')} attempts={len(attempts)} path={flat.get('path')}; not a pass)"
    )


def noise_bound_calibration_text(row: dict[str, Any]) -> str:
    """Describe the independent-reload calibration that bounded a noise-bound row.

    The receipt lives on the layer that was graded (rendered rows carry it under
    ``rendered``; DOM-layer rows carry it on the row) and stores the sample
    summary as ``samples.{count,requested,items}``; the worst-sample path is the
    row-level ``path`` for the DOM layer and the lowest-SSIM item for rendered.
    """
    rendered = row.get("rendered") or {}
    candidates = ([rendered, row] if rendered.get("status") == "noise-bound" else [row, rendered])
    receipt: dict[str, Any] = next(
        (item["independentCalibration"] for item in candidates
         if isinstance(item.get("independentCalibration"), dict)), {})
    samples = receipt.get("samples") or {}
    items = samples.get("items") or []
    path = receipt.get("path")
    ssim = receipt.get("worstSsim", receipt.get("ssim"))
    if path is None and items:
        path = min(items, key=lambda item: item.get("ssim", 1.0)).get("path")
    parts = [f"source={receipt.get('source')}", f"samples={samples.get('count')}/{samples.get('requested')}"]
    if ssim is not None:
        parts.append(f"worst ssim={ssim}")
    if receipt.get("worstPaletteDistance") is not None:
        parts.append(f"worst palette distance={receipt['worstPaletteDistance']}")
    parts.append(f"path={path}")
    return "calibration " + " ".join(parts)


def section_quick_results(
    sections: list[dict[str, Any]], slices: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Attribute viewport-slice metrics to the 1440px recon sections they overlap.

    This is intentionally a cheap first diagnostic, not a new crop pipeline:
    one captured slice can contribute to adjacent sections, and the report
    points to the existing ref/impl/diff evidence for the worst overlap.
    """
    results: list[dict[str, Any]] = []
    for index, section in enumerate(sections):
        top = section.get("top")
        height = section.get("height")
        if not isinstance(top, int | float) or not isinstance(height, int | float) or height <= 0:
            continue
        bottom = float(top) + float(height)
        overlapping = [
            row
            for row in slices
            if isinstance(row.get("offset"), int | float)
            and float(row["offset"]) < bottom
            and float(row["offset"]) + DEFAULT_VIEWPORT_HEIGHT > float(top)
        ]
        if not overlapping:
            results.append({
                "index": section.get("index", index),
                "slug": section.get("slug") or f"section-{index}",
                "selector": section.get("selector"),
                "top": top,
                "height": height,
                "sliceCount": 0,
                "coverage": "none",
                "pass": False,
                "status": "unmeasurable",
                "unmeasurableOffsets": [],
                "worstDiffFraction": None,
                "worstSsim": None,
                "worstOffset": None,
                "diffPath": None,
            })
            continue
        covered = sum(
            max(0.0, min(bottom, float(row["offset"]) + DEFAULT_VIEWPORT_HEIGHT) - max(float(top), float(row["offset"])))
            for row in overlapping
        )
        coverage = "full" if covered >= float(height) - 1 else "partial"
        unmeasurable = [row for row in overlapping if slice_measurement_status(row) == "unmeasurable"]
        measured = [
            row for row in overlapping
            if slice_measurement_status(row) == "measured"
            and isinstance(row.get("diffFraction"), int | float)
        ]
        worst = max(measured, key=lambda row: float(row.get("diffFraction") or 0.0)) if measured else overlapping[0]
        noise_bound = [row for row in overlapping if slice_measurement_status(row) == "noise-bound"]
        measurable_failure = any(row.get("pass") is False for row in measured)
        status = (
            "fail" if measurable_failure
            else "unmeasurable" if unmeasurable or coverage == "partial"
            else "noise-bound" if noise_bound
            else "pass"
        )
        results.append(
            {
                "index": section.get("index", index),
                "slug": section.get("slug") or f"section-{index}",
                "selector": section.get("selector"),
                "top": top,
                "height": height,
                "sliceCount": len(overlapping),
                "coverage": coverage,
                "pass": coverage == "full" and all(bool(row.get("pass")) for row in overlapping),
                "status": status,
                "unmeasurableOffsets": [row.get("offset") for row in unmeasurable],
                "noiseBoundOffsets": [row.get("offset") for row in noise_bound],
                "worstDiffFraction": worst.get("diffFraction"),
                "worstSsim": min(
                    (float(row["ssim"]) for row in measured if isinstance(row.get("ssim"), int | float)),
                    default=None,
                ),
                "worstOffset": worst.get("offset"),
                "diffPath": worst.get("diffPath"),
            }
        )
    return results


def worst_slices(width_reports: dict[str, dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for width_key, report in width_reports.items():
        for row in report.get("slices", []):
            if row.get("diffFraction") is None or slice_measurement_status(row) != "measured":
                continue
            rows.append({**row, "width": report.get("width", width_key)})
    rows.sort(key=lambda r: r.get("diffFraction", 0.0), reverse=True)
    return rows[:limit]


def opaque_frame_summary(recon: dict[str, Any] | None) -> dict[str, Any]:
    """Gate recorded frame obligations, not the presence of an iframe or GPU.

    Discovery provenance is not classification or verification evidence. Those
    receipts are explicit nonempty strings (or lists of strings) on each row.
    Older/no-recon runs retain their existing scope, labeled not-recorded.
    """
    if not recon or not any(key in recon for key in ("opaqueFrameInspections", "opaqueFrameInspectionStatus")):
        return {"pass": True, "status": "not-recorded", "frames": [],
                "reason": "no opaque-frame inspection inventory recorded; frame coverage is not certified"}

    def has_evidence(value: Any) -> bool:
        if isinstance(value, str):
            return bool(value.strip())
        return isinstance(value, list) and bool(value) and all(isinstance(item, str) and item.strip() for item in value)

    frames = recon.get("opaqueFrameInspections")
    status = recon.get("opaqueFrameInspectionStatus")
    if not isinstance(frames, list) or status not in ("unresolved", "not-required", "verified"):
        return {"pass": False, "status": "incomplete", "frames": [],
                "reason": "opaque-frame inventory is unknown or malformed; repeat inspection"}
    if not frames and status != "not-required":
        return {"pass": False, "status": "incomplete", "frames": [],
                "reason": "opaque-frame obligations have no inspection rows"}
    results: list[dict[str, Any]] = []
    for frame in frames:
        row = frame if isinstance(frame, dict) else {}
        verdict = "incomplete"
        reason = "content versus auxiliary classification is unresolved"
        classification = row.get("classification")
        if not isinstance(row.get("selector"), str) or not row["selector"].strip():
            reason = "frame inspection row has no selector"
        elif classification in ("content", "auxiliary"):
            if not has_evidence(row.get("classificationEvidence")):
                reason = "frame classification has no supporting evidence"
            elif classification == "auxiliary":
                verdict, reason = "skip", "evidence-backed auxiliary frame; no automatic GPU obligation"
            elif row.get("evidenceStatus") != "verified" or not has_evidence(row.get("verificationEvidence")):
                reason = "content frame has no verified rendering/behavior receipt"
            else:
                verdict, reason = "pass", "content frame verification evidence recorded"
        results.append({**row, "verdict": verdict, "reason": reason})
    passed = all(row["verdict"] in ("pass", "skip") for row in results)
    return {"pass": passed, "status": "resolved" if passed else "incomplete", "frames": results}


def apply_completion_scope(report: dict[str, Any]) -> None:
    """Record the tier in ``scope`` and veto acceptance for unexplained noise-bound or stochastic rows.

    Only a receipted PASS_WITH_CHECKER_LIMITS keeps a final sweep eligible past
    such rows; the tier is a label for eligibility, never a pass.
    """
    scope = report["scope"]
    scope["completionTier"] = report["completion"]["tier"]
    # Eligibility is a Fast QA property; motion coverage gates the combined tier (default_done re-derives both).
    limited = report["completion"].get("fastQaTier", report["completion"]["tier"]) == checker_limits.TIER_LIMITS
    if report["noiseBound"]["rows"]:
        scope["acceptanceEligible"] = scope["acceptanceEligible"] and limited
        scope["noiseBoundRows"] = report["noiseBound"]["rows"]
    if report["stochastic"]["widths"]:
        # Envelope verdicts are aggregate range evidence: never acceptance.
        scope["acceptanceEligible"] = scope["acceptanceEligible"] and limited
        scope["stochasticWidths"] = report["stochastic"]["widths"]


def refresh_completion(
    report: dict[str, Any], ref_dir: Path, impl_root: Path | None = None, graded_by: dict[str, Any] | None = None,
) -> None:
    """Set the report's completion block, verdict and scope tier from its rows and the motion results now on disk.

    Fast QA usually finishes before the motion checks, so the block written with the report can describe
    older motion files; this is the one place that block (and ``python -m ui_clone.fast completion``) is derived.
    ``graded_by`` is the stamp of the code doing the grading (a QA run passes its own); default is the code on disk now.
    """
    completion = motion_receipts.final_completion(report, ref_dir, impl_root)
    if (report.get("scope") or {}).get("diagnosticOnly") is True:
        completion = {
            **completion, "tier": checker_limits.TIER_INCOMPLETE,
            "incompleteReasons": [*(completion.get("incompleteReasons") or []),
                                  "URL-only diagnostic lacks implementation source binding"],
        }
    # gradedBy: the code that derived this tier now; report["checker"] (the capture stamp) is left alone.
    report["completion"] = {**completion, "gradedBy": graded_by or build_stamp.checker_stamp()}
    noise = report.get("noiseBound")
    base = "PASS" if report.get("pass") else "NOISE-BOUND" if isinstance(noise, dict) and noise.get("onlyNoiseBound") else "FAIL"
    # pass stays False under the limit tier: nothing here is a complete pass
    report["verdict"] = (
        checker_limits.TIER_LIMITS if completion["tier"] == checker_limits.TIER_LIMITS
        else checker_limits.TIER_INCOMPLETE if completion["tier"] == checker_limits.TIER_INCOMPLETE and base == "PASS"
        else base
    )
    if isinstance(report.get("scope"), dict):
        report["scope"]["completionTier"] = completion["tier"]


def completion_lines(completion: Any) -> list[str]:
    """Markdown for the completion tier; a limited tier always lists what it did not measure."""
    if not isinstance(completion, dict) or not completion.get("tier"):
        return []
    tier = completion["tier"]
    lines = [f"completion: {tier}" + (" (not a complete pass)" if tier == checker_limits.TIER_LIMITS else "")]
    if completion.get("coverageText"):
        lines.append(f"  - covers: {completion['coverageText']}")
    for limit in completion.get("checkerLimits") or []:
        lines.append(f"  - checker limit {limit.get('row')}: {limit.get('reason')}")
    if tier == checker_limits.TIER_LIMITS:
        lines.extend(f"  - not measured: {item}" for item in completion.get("notMeasured") or [])
    elif tier == checker_limits.TIER_INCOMPLETE:
        lines.extend(f"  - incomplete: {item}" for item in (completion.get("incompleteReasons") or [])[:8])
    return lines


def build_markdown(report: dict[str, Any]) -> str:
    lines = [f"# fast QA — {report.get('component')}", ""]
    lines.append(f"ref: {report.get('refUrl')}")
    lines.append(f"impl: {report.get('implUrl')}")
    lines.append(f"overall: {report.get('verdict') or ('PASS' if report.get('pass') else 'FAIL')}")
    lines.extend(build_stamp.checker_lines(report))
    lines.extend(completion_lines(report.get("completion")))
    lines.append(motion_inventory.disclosure(report))
    if isinstance(report.get("experience"), dict):
        from ui_clone.fast import experience

        lines.extend(experience.lines(report["experience"]))
    machine_line = machine.markdown_line(report.get("machine"))
    if machine_line:
        lines.append(machine_line)
    noise = report.get("noiseBound") or {}
    if report.get("widenedSlices"):
        lines.append(f"{report['widenedSlices']} slices passed under widened thresholds")
    if noise.get("rows"):
        lines.append(
            f"noise-bound: {noise['rows']} slice row(s) at widths {noise.get('widths')} are not distinguishable "
            "from independent-reload reference noise. They are NOT a pass and NOT proof of a defect: "
            "the checker, not the implementation, is the limit. They do not support acceptance."
        )
    stoch = report.get("stochastic") or {}
    if stoch.get("widths"):
        statuses = {k: v for k, v in stoch.items() if k.startswith("envelope-") or k == "unmeasurable"}
        lines.append(
            f"stochastic widths {stoch['widths']} (per-load randomness; row failures stay failures, "
            "never a pass, no acceptance). "
            + (f"Envelope {statuses}: consistent is range-consistent, not frame-equal, not a pass; exceeded is "
               "measurably outside reference reload variation." if statuses
               else f"Envelope verdict is off (set {ENVELOPE_ENV}=1; unstable across runs).")
        )
    if stoch.get("widths") and isinstance(stoch.get("sourceCompare"), dict):
        lines.append(source_compare_line(stoch["sourceCompare"]))
    frames = report.get("opaqueFrames")
    if isinstance(frames, dict):
        lines.append(f"opaque frames: {frames.get('status')} — {frames.get('reason', '')}")
        for frame in frames.get("frames", []):
            lines.append(f"  - {frame.get('selector')}: {frame.get('verdict')} — {frame.get('reason', '')}")
    scope = report.get("scope")
    if isinstance(scope, dict):
        eligible = scope.get("acceptanceEligible") is True
        lines.append(
            f"scope: {scope.get('mode', 'unknown')}; acceptanceEligible: {str(eligible).lower()}; "
            f"acceptanceScope: {scope.get('acceptanceScope', 'legacy-responsive')}; "
            f"required widths: {scope.get('requiredWidths', 'legacy six-width')}"
        )
        lines.append(
            "Fast QA covers sampled rendered widths and short GPU liveness; "
            "it does not certify full motion, interaction, or route fidelity."
        )
        if not eligible:
            lines.append("Not accepted: rows below fail or could not be measured." if scope.get("mode") == "final"
                         else "Targeted iteration only — not final acceptance; run the full final QA and applicable motion checks.")
    health = report.get("health")
    if health is not None:
        lines.append(f"health: {'PASS' if health.get('pass') else 'FAIL'}")
        for check in health.get("checks", []):
            if not check.get("pass"):
                lines.append(f"  - {check.get('name')}: {check_label(check)} — {check.get('detail', '')}")
        lines.append("")
    strategy = report.get("domStrategy") or {}
    if strategy.get("strategy") == "captured-markup":
        sources = ", ".join(strategy.get("markup", []))
        injectors = ", ".join(strategy.get("injectedBy", []))
        detail = f" in {sources}" if sources else ""
        if injectors:
            detail += f" with injection in {injectors}"
        lines.append(f"DOM strategy: captured markup{detail}")
    elif strategy.get("strategy") == "unknown" and strategy.get("builtMarkup"):
        lines.append("DOM strategy: unknown — rendered HTML in the build alone cannot establish its source.")
    elif strategy.get("strategy") == "unknown" and strategy.get("injectedBy"):
        lines.append(f"DOM strategy: unknown — {', '.join(strategy['injectedBy'])} sets HTML from a string. "
                     "Create those nodes as elements, or declare captured markup in the file's first comment.")
    elif strategy.get("strategy") == "components":
        lines.append("DOM strategy: components — no page markup is stored or injected. "
                     "Components converted from captured markup are found only when a source comment says so.")
    elif strategy.get("strategy"):
        lines.append(f"DOM strategy: {strategy['strategy']}")
    lines.append("")
    lines.extend(fidelity.markdown(fidelity.summarize(report)))
    if isinstance(report.get("gpuTrack"), dict):
        lines.extend(gpu_track.markdown(report["gpuTrack"]))
        lines.append("")
    for width_key, width_report in report.get("widths", {}).items():
        status = (
            "PASS" if width_report.get("pass")
            else "NOISE-BOUND (not a pass)" if (width_report.get("noiseBound") or {}).get("only")
            else "FAIL"
        )
        lines.append(
            f"## width {width_key} — {status} "
            f"(docHeight ref={width_report.get('docHeightRef'):.0f} "
            f"impl={width_report.get('docHeightImpl'):.0f})"
        )
        slices = width_report.get("slices", [])
        pairs = [(row.get("rendered") or row).get("rgbComparison") for row in slices]
        if any(pairs):
            exact = sum(1 for pair in pairs if pair and pair.get("identical") is True)
            measured = sum(1 for pair in pairs if pair and pair.get("status") == "compared")
            lines.append(f"RGB-identical capture pairs: {exact}/{len(slices)} "
                         f"({measured} same-size comparisons, before masking or resizing)")
        envelope = width_report.get("envelope")
        if isinstance(envelope, dict):
            quant = envelope.get("quantiles") or {}
            lines.append(
                f"stochastic envelope: {envelope.get('status')} (range-consistent, not frame-equal, not a pass); "
                f"active slices={envelope.get('activeSlices')} reloads={envelope.get('reloads')} "
                f"cloneReloads={envelope.get('cloneReloads')} wall={envelope.get('envelopeWallSeconds')}s "
                + " ".join(f"{k} clone={v['clone']} expected={v['expected']} limit={v['limit']}" for k, v in quant.items())
                + f" exceedWorstReload={envelope.get('exceedWorstReload')}"
            )
        reloads = width_report.get("independentReloads") or {}
        if reloads.get("reloads"):
            lines.append(
                f"independent reloads: {reloads['reloads']} of {reloads.get('requested')} requested "
                f"for {reloads.get('rows')} eligible row(s)"
            )
        if width_report.get("scrollIssue"):
            lines.append(f"  - scroll: UNMEASURABLE — {width_report['scrollIssue']}")
            coverage = width_report.get("scrollCoverage")
            if isinstance(coverage, dict):
                lines.append(
                    f"  - scroll coverage: driver={coverage.get('driverHeight')} "
                    f"content extent={coverage.get('observedContentExtent')} "
                    f"offsets={coverage.get('measuredOffsets')} "
                    f"uncovered={coverage.get('uncoveredSelectors')}"
                )
        for check in width_report.get("checks", []):
            if not check.get("pass"):
                lines.append(f"  - check {check.get('name')}: {check_label(check)} — {check.get('detail', '')}")
        for section in width_report.get("sections", []):
            if section.get("status") not in ("pass", "skip"):
                lines.append(f"  - section {section.get('slug')}: {section.get('status')} — {section.get('reason', '')}")
        for section in width_report.get("sectionQuick", []):
            if not section.get("pass"):
                unstable_offsets = section.get("unmeasurableOffsets") or []
                label = (
                    "UNMEASURABLE — no overlapping slice" if section.get("coverage") == "none"
                    else "UNMEASURABLE — partial section coverage" if section.get("coverage") == "partial"
                    else "UNMEASURABLE — reference unstable" if section.get("status") == "unmeasurable"
                    else "NOISE-BOUND (not a pass)" if section.get("status") == "noise-bound"
                    else "FAIL"
                )
                lines.append(
                    f"  - section-quick {section.get('slug')}: {label} — "
                    f"coverage={section.get('coverage')} "
                    f"worst offset={section.get('worstOffset')} "
                    f"diff={section.get('worstDiffFraction')} ssim={section.get('worstSsim')}"
                    + (f"; unstable offsets={unstable_offsets}" if unstable_offsets else "")
                )
        for row in width_report.get("slices", []):
            if row.get("scrollTakenOver"):
                lines.append(f"  - slice offset={row.get('offset')}: compared at {row['scrollTakenOver']['reference']:g}, where both pages moved the scroll on their own")
            if slice_measurement_status(row) == "unmeasurable":
                calibration = failed_reference_calibration(row) or {}
                if row.get("status") == "unmeasurable":
                    lines.append(
                        f"  - slice offset={row.get('offset')}: UNMEASURABLE — {row.get('reason')}"
                        f"{uniform_frame_text(row)}"
                    )
                else:
                    lines.append(
                        f"  - slice offset={row.get('offset')}: UNMEASURABLE — reference unstable "
                        f"(self-calibration diff={calibration.get('diffFraction')} "
                        f"ssim={calibration.get('ssim')} path={calibration.get('path')}); when the page picks content at random, "
                        "`held --same-random` compares both pages with the same choice"
                    )
            elif slice_measurement_status(row) == "noise-bound":
                lines.append(
                    f"  - slice offset={row.get('offset')}: NOISE-BOUND — {row.get('noiseBoundReason')} "
                    f"({noise_bound_calibration_text(row)})"
                )
            elif (row.get("frameUniformity") or {}).get("reason") == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM:
                lines.append(
                    f"  - slice offset={row.get('offset')}: FAIL — {frame_uniformity.REASON_IMPLEMENTATION_UNIFORM}"
                    f"{uniform_frame_text(row)}"
                )
            elif not row.get("pass") and (row.get("mediaPhase") or {}).get("status") == "visible-video-phase-unverified":
                sync = row.get("videoPhaseSync") or {}
                cause = sync.get("scriptedReelsNotPaired") or sync.get("scriptedReelsNotHeld")
                lines.append(
                    f"  - slice offset={row.get('offset')}: FAIL — visible video phase unverified"
                    f"{f' ({cause})' if cause else ''}; "
                    "raw pixel metrics remain failures, and a synchronized static-media comparison "
                    "is separate from playback/visibility verification"
                )
            if row.get("gradedBy") == "held-clock":
                live = row.get("liveVisit") or {}
                lines.append(f"  - slice offset={row.get('offset')}: pass on a held clock{' with the same random numbers' if row['heldRecheck'].get('sameRandom') else ''} (ssim {row.get('ssim'):.3f}). The live visits showed "
                             f"different states of an image or a film (ssim {live.get('ssim'):.3f}), so the timing itself is not verified")
            elif row.get("heldRecheck"):
                lines.append(f"  - slice offset={row.get('offset')}: on a held clock too, {row['heldRecheck'].get('cause')}: {row['heldRecheck'].get('explanation')}")
            image_phase = row.get("imagePhase") or {}
            rendered_image_phase = (row.get("rendered") or {}).get("imagePhase") or {}
            if not row.get("pass") and slice_measurement_status(row) != "unmeasurable":
                for layer, phase in (("slice", image_phase), ("rendered", rendered_image_phase)):
                    if phase.get("status") == "attribution-unverified":
                        lines.append(
                            f"  - {layer} offset={row.get('offset')}: FAIL — image attribution unverified; "
                            f"{phase.get('reason')}; raw pixel metrics remain failures"
                        )
        lines.append("")
    if report.get("gpu"):
        lines.append("## GPU surfaces")
        for gpu in report["gpu"]:
            lines.append(f"  - {gpu.get('selector')}: {gpu.get('verdict')} — {gpu.get('reason', '')}")
        lines.append("")
    worst = report.get("worstSlices") or []
    if any(not row.get("pass") for width_report in (report.get("widths") or {}).values() for row in width_report.get("slices", [])):
        lines += ["To tell a clone defect from a film, strip or frame rate that was not equal, run", "",
                  f"    python -m ui_clone.fast held {report.get('refUrl')} {report.get('implUrl')} --from fast-qa.json --out <new-dir>", "",
                  "It changes no score or verdict.", ""]
        if any(int(width_report.get("referenceImageSets") or 0) > 1 for width_report in (report.get("widths") or {}).values()):
            lines += ["The reference showed other images on another load, so a slice can fail on a random choice. Add `--same-random`.", ""]
    if worst:
        lines.append("## worst slices")
        for row in worst[:5]:
            lines.append(
                f"  - width={row.get('width')} offset={row.get('offset')} "
                f"diff={row.get('diffFraction')} ssim={row.get('ssim')} "
                f"ref={row.get('refPath')} impl={row.get('implPath')} diff={row.get('diffPath')}"
            )
    return "\n".join(lines) + "\n"


def source_compare_line(compare: dict[str, Any]) -> str:
    """One-line source-range evidence summary (never a pass, never an exit-code input)."""
    counts = compare.get("counts") or {}
    ref_only = [f"{r.get('file')}:{r.get('line')} {r.get('interval')}" for r in compare.get("refOnly", [])[:5]]
    return (
        f"stochastic source ranges: {compare.get('status')} (deterministic source evidence, not a pass); "
        f"ref primitives {counts.get('refTotal')} ({counts.get('refParseable')} parseable), clone "
        f"{counts.get('implTotal')} ({counts.get('implParseable')} parseable), coverage {compare.get('coverage')}"
        + (f"; reference-only: {'; '.join(ref_only)}" if ref_only else "")
        + (f" [{compare['reason']}]" if compare.get("reason") else "")
    )


def stochastic_summary(width_reports: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Widths classified stochastic and their envelope status (when enabled); never a pass."""
    by_status: dict[str, list[int]] = {}
    classified: set[int] = set()
    source_compare: dict[str, Any] | None = None
    for key, report in width_reports.items():
        envelope = report.get("envelope")
        detection = report.get("stochastic")
        if source_compare is None and isinstance(detection, dict) and isinstance(detection.get("sourceCompare"), dict):
            source_compare = detection["sourceCompare"]
        number = int(report.get("width", key))
        if isinstance(envelope, dict) and envelope.get("status"):
            by_status.setdefault(str(envelope["status"]), []).append(number)
            classified.add(number)
        if isinstance(detection, dict) and detection.get("stochastic"):
            classified.add(number)
    summary: dict[str, Any] = {"widths": sorted(classified), **{status: sorted(ws) for status, ws in by_status.items()},
                               "note": "range-consistent, not frame-equal, not a pass"}
    if source_compare is not None:
        summary["sourceCompare"] = source_compare  # same for every width: one source tree per run
    return summary


def build_report(
    component: str,
    ref_url: str,
    impl_url: str,
    width_reports: dict[str, dict[str, Any]],
    gpu_results: list[dict[str, Any]],
    health: dict[str, Any] | None = None,
    recon: dict[str, Any] | None = None,
    ref_dir: Path | None = None,
) -> dict[str, Any]:
    opaque_frames = opaque_frame_summary(recon)
    overall_pass = (
        all(r.get("pass") for r in width_reports.values())
        and all(g.get("verdict") in ("pass", "skip") for g in gpu_results)
        and (health is None or bool(health.get("pass")))
        and opaque_frames["pass"]
    )
    noise_widths = [
        int(r.get("width", key)) for key, r in width_reports.items()
        if isinstance(r.get("noiseBound"), dict) and r["noiseBound"].get("count")
    ]
    noise_rows = sum(int(r["noiseBound"]["count"]) for r in width_reports.values()
                     if isinstance(r.get("noiseBound"), dict))
    widened_rows = sum(1 for width in width_reports.values() for row in width.get("slices", [])
                       if row.get("pass") is True and row.get("widened") is True)
    only_noise = bool(noise_rows) and not overall_pass and all(
        r.get("pass") or (isinstance(r.get("noiseBound"), dict) and r["noiseBound"].get("only"))
        for r in width_reports.values()
    ) and all(g.get("verdict") in ("pass", "skip") for g in gpu_results) \
        and (health is None or bool(health.get("pass"))) and opaque_frames["pass"]
    report: dict[str, Any] = {
        "verdict": "PASS" if overall_pass else "NOISE-BOUND" if only_noise else "FAIL",
        "completion": {},
        "noiseBound": {"rows": noise_rows, "widths": sorted(noise_widths), "onlyNoiseBound": only_noise},
        "widenedSlices": widened_rows,
        "stochastic": stochastic_summary(width_reports),
        "component": component,
        "refUrl": ref_url,
        "implUrl": impl_url,
        "widths": width_reports,
        "gpu": gpu_results,
        "health": health,
        "opaqueFrames": opaque_frames,
        "pass": overall_pass,
    }
    report["worstSlices"] = worst_slices(width_reports)
    report["gpuTrack"] = gpu_track.build_track(recon, report)
    report["completion"] = checker_limits.with_motion(
        checker_limits.completion_tier(report),
        motion_receipts.motion_coverage(ref_dir) if ref_dir is not None else None,
    )
    if report["completion"]["tier"] == checker_limits.TIER_LIMITS:
        report["verdict"] = checker_limits.TIER_LIMITS
    elif report["completion"]["tier"] == checker_limits.TIER_INCOMPLETE and report["verdict"] == "PASS":
        report["verdict"] = checker_limits.TIER_INCOMPLETE
    if ref_dir is not None:
        report["motionReview"] = motion_inventory.review(ref_dir, report)
    report["fidelity"] = fidelity.summarize(report)
    return report


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _parse_widths(raw: str | None) -> list[int] | None:
    if not raw:
        return None
    return [int(part.strip()) for part in raw.split(",") if part.strip()]


def acceptance_widths(scope: str, required_widths: list[int] | None = None) -> tuple[list[int], list[int]]:
    """Resolve the declared completion contract independently of iteration widths."""
    if scope == "desktop":
        if required_widths is not None:
            raise ValueError("--required-widths requires --scope custom")
        return list(DEFAULT_WIDTHS), []
    if scope == "responsive":
        if required_widths is not None:
            raise ValueError("--required-widths requires --scope custom")
        return list(RESPONSIVE_WIDTHS), list(DEFAULT_BAND_WIDTHS)
    if scope == "custom" and required_widths and all(w > 0 for w in required_widths):
        return list(dict.fromkeys(required_widths)), []
    raise ValueError("--scope custom requires positive --required-widths")


def _resolve_band_widths(
    raw: str | None, widths_raw: str | None, scope: str = "desktop",
) -> list[int] | None:
    """Only responsive acceptance adds implicit DOM-only desktop bands."""
    if raw is None:
        if scope != "responsive":
            return None
        if widths_raw and set(_parse_widths(widths_raw) or []) != set(RESPONSIVE_WIDTHS):
            return None
        return list(DEFAULT_BAND_WIDTHS)
    if raw in ("", "none"):
        return None
    return _parse_widths(raw)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ui_clone.fast qa", usage=USAGE, add_help=True)
    parser.add_argument("ref_url")
    parser.add_argument("impl_url")
    parser.add_argument("component")
    parser.add_argument("session")
    parser.add_argument("--ref-root", default="tmp/ref")
    parser.add_argument("--entry-selector", help="CSS selector of a safe, non-submitting entry button on both pages")
    parser.add_argument("--entry-target", help="unique CSS landmark revealed by the entry action on both pages")
    parser.add_argument("--scope", choices=("desktop", "responsive", "custom"), default="desktop",
                        help="completion scope (default: desktop at 1440px); responsive requires all six widths")
    parser.add_argument("--required-widths", default=None,
                        help="comma-separated fully rendered acceptance widths for --scope custom")
    parser.add_argument("--widths", default=None, help="iteration widths; cannot narrow the declared completion scope")
    parser.add_argument(
        "--band-widths",
        default=None,
        help=(
            "extra desktop-band widths checked for heights and the DOM layer only; "
            "defaults to 1024,1280,1600 for --scope responsive and none for desktop or targeted iterations"
        ),
    )
    parser.add_argument("--slice-threshold", type=float, default=DEFAULT_SLICE_THRESHOLD)
    parser.add_argument("--ssim-threshold", type=float, default=DEFAULT_SSIM_THRESHOLD)
    parser.add_argument(
        "--jobs",
        type=int,
        default=2,
        help="parallel width workers (default: 2; use 1 for constrained machines)",
    )
    parser.add_argument(
        "--impl-root", default=None, help="implementation source root; labels the DOM strategy in the report"
    )
    return parser


CAPTURED_MARKUP_MIN_BYTES = 10_000
CAPTURED_MARKUP_MAX_JSON_BYTES = 16_000_000
_SOURCE_SUFFIXES = (".tsx", ".jsx", ".ts", ".js", ".vue", ".svelte")
_INJECTION_RE = re.compile(r"dangerouslySetInnerHTML|v-html|\{@html|\.innerHTML\s*=")
_HTML_TAG_RE = re.compile(r"<[a-z][^>]*>", re.IGNORECASE)
_LITERAL_INNER_HTML_RE = re.compile(
    r"\.innerHTML\s*=\s*(?P<quote>['\"`])(?P<body>(?:\\.|(?!(?P=quote)).)*)(?P=quote)",
    re.DOTALL,
)


def _unclassified_injection(text: str) -> bool:
    """Ignore only small, static SVG literals assigned directly to innerHTML."""
    def replace(match: re.Match[str]) -> str:
        body = match.group("body").strip()
        if (len(body) < CAPTURED_MARKUP_MIN_BYTES and "${" not in body
                and re.fullmatch(r"<svg\b[^>]*>.*</svg\s*>", body, re.IGNORECASE | re.DOTALL)):
            return ""
        return match.group(0)

    return _INJECTION_RE.search(_LITERAL_INNER_HTML_RE.sub(replace, text)) is not None


def _contains_large_html_string(value: Any, *, html_key: bool = False) -> bool:
    if isinstance(value, str):
        return (
            len(value.encode("utf-8")) >= CAPTURED_MARKUP_MIN_BYTES
            and _HTML_TAG_RE.search(value) is not None
            and "</" in value
            and (html_key or value.count("<") >= 20)
        )
    if isinstance(value, dict):
        return any(
            _contains_large_html_string(child, html_key=str(key).lower() in {"html", "markup", "outerhtml", "body"})
            for key, child in value.items()
        )
    if isinstance(value, list):
        return any(_contains_large_html_string(child) for child in value)
    return False


def _substantial_html_body(path: Path) -> bool:
    """Ignore scripts, styles and comments in otherwise empty application shells."""
    if not path.is_file() or path.stat().st_size < CAPTURED_MARKUP_MIN_BYTES:
        return False
    html = path.read_text(encoding="utf-8", errors="replace")
    cleaned = re.sub(
        r"<!--.*?-->|<(script|style)\b[^>]*>.*?</\1\s*>",
        "", html, flags=re.IGNORECASE | re.DOTALL,
    )
    body = re.search(r"<body\b[^>]*>(.*?)</body\s*>", cleaned, re.IGNORECASE | re.DOTALL)
    return bool(body and len(_HTML_TAG_RE.findall(body.group(1))) >= 20)


def _prerendered_from_source(src: Path, page: Path) -> bool:
    """True when authored JSX accounts for the prerendered page.

    Nine of ten words of the built page stand in the source, the source has JSX of
    its own, and no other source file stores markup that a parser could render.
    """
    html = re.sub(r"<!--.*?-->|<(script|style|svg)\b[^>]*>.*?</\1\s*>", " ",
                  page.read_text(encoding="utf-8", errors="replace"), flags=re.IGNORECASE | re.DOTALL)
    body = html[html.lower().find("<body"):]
    words = set(re.findall(r"[^\W\d_]{4,}", unescape(re.sub(r"<[^>]*>", " ", body))))
    source: set[str] = set()
    jsx = 0
    for path in src.rglob("*"):
        if path.suffix not in (*_SOURCE_SUFFIXES, ".json", ".html") or "node_modules" in path.parts or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        tags = len(_HTML_TAG_RE.findall(text))
        if path.suffix in (".tsx", ".jsx"):
            jsx += tags
        elif tags >= 20:
            return False
        source.update(re.findall(r"[^\W\d_]{4,}", unescape(text)))
    return jsx >= 20 and len(words) >= 20 and len(words & source) >= 0.9 * len(words)


_DECLARED_CAPTURE = re.compile(r"\s*(?://|/\*+)\s*captured markup\b", re.IGNORECASE)


def detect_dom_strategy(impl_root: Path | None) -> dict[str, Any]:
    """Label how the clone renders its DOM.

    `captured-markup`: substantial entry markup or HTML injected by source
    code, or a source file whose opening comment declares captured markup.
    `components`: no such evidence found. `unknown`: missing source,
    an ambiguous injection, or substantial markup only in build output.
    """
    if impl_root is None or not impl_root.is_dir():
        return {"strategy": "unknown"}
    src = impl_root / "src" if (impl_root / "src").is_dir() else impl_root
    markup_roots = [src]
    public = impl_root / "public"
    if public.is_dir() and public != src:
        markup_roots.append(public)
    # Vite serves root index.html verbatim. A captured SSR body can live there
    # without any source-level innerHTML call, while CSS/scripts may account for
    # most of the file's bytes. Count actual body tags after removing those
    # blocks so a large but otherwise empty app shell stays "components".
    root_index = impl_root / "index.html"
    root_markup = [root_index] if _substantial_html_body(root_index) else []
    injectors: list[str] = []
    declared: list[str] = []
    for path in src.rglob("*"):
        if path.suffix not in _SOURCE_SUFFIXES or "node_modules" in path.parts or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if _unclassified_injection(text):
            injectors.append(str(path.relative_to(impl_root)))
        if _DECLARED_CAPTURE.match(text):
            declared.append(str(path.relative_to(impl_root)))
    if declared:
        # Markup converted to JSX leaves no stored HTML, so its author's label is the evidence.
        found: dict[str, Any] = {"strategy": "captured-markup", "markup": sorted(declared)}
        if injectors:
            found["injectedBy"] = injectors
        return found
    if not injectors and not root_markup:
        # A bundler can prerender components or attach behavior to a capture.
        # The output alone cannot distinguish those cases, so its words must stand in the source.
        built = impl_root / "dist" / "index.html"
        if _substantial_html_body(built):
            if _prerendered_from_source(src, built):
                return {"strategy": "components", "prerendered": ["dist/index.html"]}
            return {"strategy": "unknown", "builtMarkup": ["dist/index.html"]}
        return {"strategy": "components"}
    large_html = [
        path for root in markup_roots for path in root.rglob("*.html")
        if "node_modules" not in path.parts and path not in root_markup and path.stat().st_size >= CAPTURED_MARKUP_MIN_BYTES
    ]
    large_json: list[Path] = []
    for root in markup_roots:
        for path in root.rglob("*.json"):
            if "node_modules" in path.parts or not path.is_file():
                continue
            size = path.stat().st_size
            if not CAPTURED_MARKUP_MIN_BYTES <= size <= CAPTURED_MARKUP_MAX_JSON_BYTES:
                continue
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if _contains_large_html_string(value):
                large_json.append(path)
    if root_markup or large_html or large_json:
        result: dict[str, Any] = {
            "strategy": "captured-markup",
            "markup": [str(path.relative_to(impl_root)) for path in root_markup + large_html + large_json],
        }
        if injectors:
            result["injectedBy"] = injectors
        return result
    return {"strategy": "unknown", "injectedBy": injectors}


LIVE_GPU_TYPES = gpu_track.LIVE_CONTEXTS
GPU_OVERLAP_MIN = 0.3


def _add_live_aliases(session: str, rows: list[dict[str, Any]], aliases: list[str]) -> None:
    """Ask the page which canvas a reference alias finds. The surface map names a canvas with a class by that class only."""
    locators = [row.get("selector") for row in rows]
    script = (
        "(() => { const one = selector => { try { const nodes = document.querySelectorAll(selector);"
        " return {count: nodes.length, node: nodes.length === 1 ? nodes[0] : null}; } catch (_) { return {count: 0, node: null}; } };"
        " const own = " + json.dumps(locators) + ".map(selector => selector ? one(selector).node : null);"
        " return " + json.dumps(aliases) + ".map(alias => { const found = one(alias);"
        " return {alias, count: found.count, row: found.node ? own.indexOf(found.node) : -1}; }); })()"
    )
    found = _unwrap_eval_json(_eval_text(session, script))
    for item in found if isinstance(found, list) else []:
        at = item.get("row") if isinstance(item, dict) else None
        if type(at) is not int or not 0 <= at < len(rows) or item.get("count") != 1 or item.get("alias") not in aliases:
            continue
        known = rows[at].get("semanticAliases")
        rows[at]["semanticAliases"] = sorted({*(known if isinstance(known, list) else []), item["alias"]})


def impl_gpu_surfaces(
    session: str, impl_url: str, init_wrapper: Path, settle_ms: int | None,
    *, scroll_y: float = 0.0, target_rect: dict[str, Any] | None = None,
    viewport_width: int = REFERENCE_BBOX_WIDTH, aliases: list[str] | None = None,
) -> list[dict[str, Any]] | None:
    """Surface map of the clone at the reference capture offset.

    The init script records which context each canvas actually requested, so
    a captured `<canvas>` with nothing drawing into it (CANVAS_UNKNOWN) is told
    apart from a live WebGL/WebGPU renderer. None when the probe cannot run.
    """
    try:
        _run_agent_browser(
            ["agent-browser", "--session", session, "--init-script", str(init_wrapper), "open", impl_url]
        )
        _set_viewport(session, viewport_width, DEFAULT_VIEWPORT_HEIGHT)
        _reload(session)
        with tempfile.TemporaryDirectory(prefix="ui-clone-gpu-ready-") as settle_dir:
            if wait_intro_settle(session, Path(settle_dir), settle_ms) is False:
                return None
        _scroll_to(session, scroll_y)
        time.sleep(0.3)
        deadline = time.monotonic() + GPU_LIVENESS_CONTEXT_WAIT_S
        while True:
            data = _unwrap_eval_json(_eval_text(session, "(() => JSON.stringify(surfaceMap()))()"))
            surfaces = data.get("surfaces") if isinstance(data, dict) else None
            rows = [row for row in surfaces if isinstance(row, dict)] if isinstance(surfaces, list) else []
            if isinstance(data, dict) and isinstance(data.get("captureState"), dict):
                for row in rows:
                    row["captureState"] = data["captureState"]
            if aliases:
                _add_live_aliases(session, rows, aliases)
            if target_rect is None or gpu_liveness(
                {"contextType": "WEBGL2"}, rows, live_reference_rect=target_rect,
            )[0] or time.monotonic() >= deadline:
                return rows
            time.sleep(0.5)
    except Exception:  # noqa: BLE001 - liveness is skipped, not failed, when the probe cannot run
        return None
    finally:
        _run_agent_browser(["agent-browser", "--session", session, "close"])


def _overlap_fraction(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """Intersection area over the smaller rect's area; rects are (x, y, w, h)."""
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    smaller = min(a[2] * a[3], b[2] * b[3])
    return (ix * iy) / smaller if smaller > 0 else 0.0


def _gpu_liveness_match(
    ref_surface: dict[str, Any], impl_surfaces: list[dict[str, Any]],
    *, live_reference_rect: dict[str, Any] | None = None,
    validated_reference_aliases: list[str] | None = None,
) -> tuple[bool, str, dict[str, Any] | None]:
    """Does the clone run a live WebGL/WebGPU context where the reference does?

    A static image, CSS gradient, or dead captured canvas can pass frame
    comparisons when the original shader moves slowly (2024.feconf.kr's sun
    sphere), so a live-context surface needs a live context in the clone.
    """
    if ref_surface.get("contextType") not in LIVE_GPU_TYPES:
        return True, "reference surface is not a WebGL/WebGPU context", None
    bbox = live_reference_rect if live_reference_rect is not None else (
        ref_surface["bbox"] if isinstance(ref_surface.get("bbox"), dict) else {}
    )
    ref_rect = (
        float(bbox.get("x", 0)), float(bbox.get("y", 0)), float(bbox.get("width", 0)), float(bbox.get("height", 0))
    )
    selector = ref_surface.get("selector")
    identified = [row for row in impl_surfaces if selector and row.get("selector") == selector]
    if len(identified) > 1:
        return False, "ambiguous implementation surface identity: multiple canvases have the reference selector", None
    # Structural paths locate within one document, not across independently
    # authored DOM trees. Stored recon aliases are never considered validated.
    structural = isinstance(selector, str) and (selector == "canvas" or ">" in selector or ":nth-" in selector)
    if structural or validated_reference_aliases is not None:
        identified = []
    if validated_reference_aliases:
        aliases = set(validated_reference_aliases)
        for row in impl_surfaces:
            observations = row.get("semanticAliasMatches")
            observations = observations if isinstance(observations, list) else []
            matching = [entry for entry in observations if isinstance(entry, dict) and entry.get("selector") in aliases]
            if any(entry.get("count") != 1 for entry in matching):
                return False, "ambiguous implementation semantic alias: selector has multiple matches", None
            row_aliases = row.get("semanticAliases")
            row_aliases = row_aliases if isinstance(row_aliases, list) else []
            if matching or any(isinstance(alias, str) and alias in aliases for alias in row_aliases):
                identified.append(row)
        if len(identified) > 1:
            return False, "ambiguous implementation semantic aliases: conflicting aliases identify different canvases", None
        if not identified:
            return False, "validated reference semantic aliases do not identify an implementation canvas", None
    candidates = identified or impl_surfaces
    seen: list[str] = []
    overlapping: list[dict[str, Any]] = []
    live_elsewhere: list[tuple[float, float, str]] = []
    for surface in candidates:
        rect = surface["rect"] if isinstance(surface.get("rect"), dict) else {}
        impl_rect = (float(rect.get("x", 0)), float(rect.get("y", 0)), float(rect.get("w", 0)), float(rect.get("h", 0)))
        kind = str(surface.get("surface"))
        origin_close = (
            abs(ref_rect[0] - impl_rect[0]) <= max(
                GPU_ORIGIN_TOLERANCE_MIN_PX, GPU_ORIGIN_TOLERANCE_FRAC * min(ref_rect[2], impl_rect[2])
            )
            and abs(ref_rect[1] - impl_rect[1]) <= max(
                GPU_ORIGIN_TOLERANCE_MIN_PX, GPU_ORIGIN_TOLERANCE_FRAC * min(ref_rect[3], impl_rect[3])
            )
        )
        if not origin_close or _overlap_fraction(ref_rect, impl_rect) < GPU_OVERLAP_MIN:
            if kind in LIVE_GPU_TYPES and impl_rect[2] > 0 and impl_rect[3] > 0:
                live_elsewhere.append((impl_rect[0] - ref_rect[0], impl_rect[1] - ref_rect[1], kind))
            continue
        seen.append(kind)
        overlapping.append(surface)
    # A region shared by several canvases cannot identify which renderer owns
    # the reference effect. Do not choose whichever candidate happens to be live.
    if len(seen) > 1:
        return False, "ambiguous implementation surface geometry: multiple canvases overlap the reference region", None
    if len(seen) == 1 and seen[0] in LIVE_GPU_TYPES:
        return True, f"clone renders {seen[0]} over this region", overlapping[0]
    if live_elsewhere and not seen:
        dx, dy, kind = min(live_elsewhere, key=lambda row: abs(row[0]) + abs(row[1]))
        return False, (
            f"clone has a live {kind} canvas, but none overlaps the reference region at the matched scroll "
            f"position (nearest viewport origin offset x={dx:+.0f}px, y={dy:+.0f}px); check layout and pin state"
        ), None
    found = ", ".join(sorted(set(seen))) or "no canvas"
    return False, (
        f"clone has {found} over this region but no live WebGL/WebGPU context: a static image, CSS "
        "gradient, or dead captured canvas stands in for the reference shader; rebuild it on the GPU "
        "track or report it as an approximation"
    ), None


def gpu_liveness(
    ref_surface: dict[str, Any], impl_surfaces: list[dict[str, Any]],
    *, live_reference_rect: dict[str, Any] | None = None,
    validated_reference_aliases: list[str] | None = None,
) -> tuple[bool, str]:
    live, reason, _ = _gpu_liveness_match(
        ref_surface, impl_surfaces, live_reference_rect=live_reference_rect,
        validated_reference_aliases=validated_reference_aliases,
    )
    return live, reason


def _record_gpu_assignment(
    result: dict[str, Any], candidate: dict[str, Any], *, viewport_width: int,
    capture_scroll_y: float, assignments: dict[tuple[Any, ...], dict[str, Any]],
) -> None:
    """Reject many-to-one correspondence at the same physical capture state."""
    locator = candidate.get("selector")
    result["matchedImplementation"] = {
        "id": candidate.get("id"), "selector": locator, "contextType": candidate.get("surface"),
        "rect": candidate.get("rect"), "viewportWidth": viewport_width, "captureScrollY": capture_scroll_y,
    }
    if not isinstance(locator, str) or not locator:
        result.update(verdict="incomplete", implLive=None, reason="matched implementation canvas lacks a unique locator")
        return
    state = candidate.get("captureState")
    state = state if isinstance(state, dict) else {}
    physical = [state.get(name) for name in ("width", "height", "scrollX", "scrollY")]
    if not all(isinstance(value, int | float) and math.isfinite(float(value)) for value in physical):
        result.update(verdict="incomplete", implLive=None, reason="implementation capture state unavailable for GPU correspondence")
        return
    result["matchedImplementation"]["captureState"] = state
    key = (viewport_width, capture_scroll_y, *physical, locator)
    prior = assignments.get(key)
    if prior is not None and prior is not result:
        for row in (prior, result):
            row.update(verdict="incomplete", implLive=None,
                       reason="ambiguous GPU correspondence: distinct reference surfaces map to one implementation canvas at the same capture state")
    else:
        assignments[key] = result


def run_qa(
    ref_url: str,
    impl_url: str,
    component: str,
    session: str,
    *,
    ref_root: Path,
    widths_override: list[int] | None,
    slice_threshold: float,
    ssim_threshold: float,
    impl_root: Path | None = None,
    band_widths: list[int] | None = None,
    jobs: int = 2,
    scope: str = "desktop",
    required_widths: list[int] | None = None,
    diagnostic_only: bool = False,
    entry_selector: str | None = None,
    entry_target: str | None = None,
) -> int:
    validate_component(component)
    if entry_selector is not None and (not entry_selector.strip() or entry_selector.startswith("-")
                                       or len(entry_selector) > 512):
        raise ValueError("expected an explicit entry button CSS selector")
    if entry_target is not None and (not entry_selector or not entry_target.strip()
                                     or entry_target.lstrip().startswith("-") or len(entry_target) > 512):
        raise ValueError("--entry-target requires --entry-selector and a nonempty CSS target")
    required_rendered, required_bands = acceptance_widths(scope, required_widths)
    NAVIGATION_EVENTS.clear()
    GPU_TOGGLE_LOSSES.clear()
    _GPU_TOGGLE_SELECTORS.clear()
    out_root = ref_root / component
    out_root.mkdir(parents=True, exist_ok=True)
    # Canonical report filenames are the latest-run entrypoints, but their
    # screenshots must not be overwritten by a later targeted or failed run.
    attempt_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
    artifact_root = out_root / "qa-attempts" / attempt_id
    artifact_root.mkdir(parents=True)
    recon = load_recon(out_root)
    widths = resolve_widths(recon, widths_override or required_rendered)
    if any(width <= 0 for width in widths + list(band_widths or [])):
        raise ValueError("QA widths must be positive")
    sweep_widths = set(widths) | set(band_widths or [])
    acceptance_eligible = (
        not diagnostic_only and set(required_rendered).issubset(widths) and set(required_bands).issubset(sweep_widths)
    )
    stem = "fast-qa" if acceptance_eligible else "fast-qa-iteration"
    # Invalidate the previous report for this stem so a crashed run can never
    # leave a stale PASS behind.
    for suffix in ("json", "md"):
        try:
            (out_root / f"{stem}.{suffix}").unlink(missing_ok=True)
        except OSError:
            pass
    crash_error: list[str] = []
    machine_start = machine.snapshot()
    checker_stamp = build_stamp.checker_stamp()  # the code this run loaded, taken before any capture
    intro_settle_ms = resolve_intro_settle_ms(recon)
    implementation_inputs = snapshot_impl_inputs(impl_root, (out_root,)) if impl_root is not None else None

    ref_session = f"{session}-ref"
    impl_session = f"{session}-impl"

    width_reports: dict[str, dict[str, Any]] = {}
    gpu_results: list[dict[str, Any]] = []
    health: dict[str, Any] = {"checks": [], "pass": True}

    def record_crash(exc: BaseException) -> None:
        nonlocal health
        message = f"{type(exc).__name__}: {exc}"
        crash_error.append(message)
        checks = list(health.get("checks") or [])
        checks.append({"name": "qa-run", "pass": False, "detail": f"QA sweep crashed: {message}"})
        health = {**health, "checks": checks, "pass": False}

    def save_report() -> dict[str, Any]:
        if implementation_inputs is not None:
            current_inputs = snapshot_impl_inputs(impl_root, (out_root,)) if impl_root is not None else None
            unchanged = not implementation_inputs.get("error") and current_inputs == implementation_inputs
            checks = [check for check in health["checks"] if check.get("name") != "implementation-inputs"]
            checks.append({
                "name": "implementation-inputs", "pass": unchanged,
                "detail": "implementation inputs unchanged" if unchanged else
                "implementation inputs changed during QA or could not be read; re-run fast qa",
            })
            health["checks"] = checks
            health["pass"] = health["pass"] and unchanged
        unrecovered = [e for e in NAVIGATION_EVENTS if e.get("recovery") == "failed"]
        if unrecovered and isinstance(health, dict):
            health["checks"] = [*health.get("checks", []), {
                "name": "page-navigation", "pass": False, "unmeasurable": True,
                "detail": "; ".join(f"{e['session']} {e['command']} {e.get('url') or ''}: timed out, no document"
                                    for e in unrecovered) + " (the page never committed; re-run QA)",
            }]
            health["pass"] = False
        if GPU_TOGGLE_LOSSES and isinstance(health, dict):
            health["checks"] = [*health.get("checks", []), {
                "name": "gpu-layer-hide", "pass": False, "unmeasurable": True,
                "detail": "; ".join(f"{e['session']} {e['command']}" for e in GPU_TOGGLE_LOSSES)
                + ": canvas-hide style could not be reinstalled after reload; DOM-layer frames are not comparable (re-run QA)",
            }]
            health["pass"] = False
        report = build_report(component, ref_url, impl_url, width_reports, gpu_results, health, recon, out_root)
        if NAVIGATION_EVENTS:
            report["navigationTimeouts"] = list(NAVIGATION_EVENTS)
        report["machine"] = machine.summary(machine_start, machine.snapshot())
        report["checker"], graded_by = build_stamp.run_stamps(checker_stamp)
        if implementation_inputs is not None:
            report["implementationInputs"] = implementation_inputs
        report["domStrategy"] = detect_dom_strategy(impl_root)
        report["scope"] = {
            "mode": "final" if acceptance_eligible else "iteration",
            "acceptanceScope": scope,
            "requiredWidths": required_rendered + required_bands,
            "requiredRenderedWidths": required_rendered,
            "requiredBandWidths": required_bands,
            "primaryWidth": required_rendered[0],
            "acceptanceEligible": acceptance_eligible,
            **({"diagnosticOnly": True} if diagnostic_only else {}),
            "wholeCloneCertified": False,
            "requiresSeparateChecks": ["full-motion", "interaction", "routes"],
            "requestedWidths": widths,
            "executedWidths": [int(width) for width in width_reports],
            "bandWidths": list(band_widths or []),
            "artifactRoot": str(artifact_root),
            **({"entrySelector": entry_selector} if entry_selector is not None else {}),
            **({"entryTarget": entry_target} if entry_target is not None else {}),
        }
        refresh_completion(report, out_root, impl_root, graded_by)
        apply_completion_scope(report)
        if crash_error:
            report["scope"]["error"] = crash_error[0]
        report["fidelity"] = fidelity.summarize(report)
        report_json = json.dumps(report, indent=2) + "\n"
        report_md = build_markdown(report)
        for report_root in (artifact_root, out_root):
            (report_root / f"{stem}.json").write_text(report_json, encoding="utf-8")
            (report_root / f"{stem}.md").write_text(report_md, encoding="utf-8")
        return report

    try:
        blocked_reference = capture_block.blocked_recon_problem(recon)
        if blocked_reference:
            # Comparing a clone against a block/error page measures nothing.
            health = {"checks": [{
                "name": "reference-capture", "pass": False, "unmeasurable": True, "detail": blocked_reference,
            }], "pass": False}
            print(f"health FAIL: reference-capture=FAIL ({blocked_reference})")
            save_report()
            return 1
        health = run_health(
            ref_session,
            impl_session,
            ref_url,
            impl_url,
            artifact_root,
            impl_root=impl_root,
            intro_settle_ms=intro_settle_ms,
            required_widths=required_rendered,
        )
        status = "PASS" if health["pass"] else "FAIL"
        print(f"health {status}: " + ", ".join(f"{c['name']}={'ok' if c['pass'] else 'FAIL'}" for c in health["checks"]))

        # Health owns the base sessions. Width workers use isolated session
        # names so independent viewports can run concurrently.
        for owned in (ref_session, impl_session):
            _run_agent_browser(["agent-browser", "--session", owned, "close"])

        if not health["pass"]:
            save_report()
            return 1

        source_evidence = stochastic.stochastic_source(out_root, impl_root)
        sweep = [(w, False) for w in widths] + [(w, True) for w in (band_widths or []) if w not in widths]
        def run_one(item: tuple[int, bool]) -> tuple[int, dict[str, Any]]:
            width, band = item
            worker_ref = f"{session}-w{width}-ref"
            worker_impl = f"{session}-w{width}-impl"
            try:
                width_report = run_width(
                    worker_ref,
                    worker_impl,
                    width,
                    ref_url=ref_url,
                    impl_url=impl_url,
                    ref_root=artifact_root,
                    recon=recon,
                    intro_settle_ms=intro_settle_ms,
                    slice_threshold=slice_threshold,
                    ssim_threshold=ssim_threshold,
                    band=band,
                    source_root=out_root,
                    stochastic_source=source_evidence,
                    primary_width=required_rendered[0],
                    entry_selector=entry_selector,
                    entry_target=entry_target,
                )
                width_report["band"] = band
                return width, width_report
            finally:
                for owned in (worker_ref, worker_impl):
                    _run_agent_browser(["agent-browser", "--session", owned, "close"])

        worker_count = max(1, min(int(jobs), len(sweep) or 1))
        if worker_count == 1:
            completed = [run_one(item) for item in sweep]
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
                completed = list(executor.map(run_one, sweep))
        width_reports.update({str(width): report for width, report in completed})
        if entry_selector is not None and not any(
            check.get("name") == "entry-button" and check.get("activated") is True
            for report in width_reports.values() for check in report.get("checks", [])
        ):
            health["checks"].append({"name": "entry-button", "pass": False, "unmeasurable": True,
                                     "detail": "declared entry button was never activated on both pages"})
            health["pass"] = False
        for width, _band in sweep:
            width_report = width_reports[str(width)]
            status = (
                "PASS" if width_report["pass"]
                else "NOISE-BOUND(not a pass)" if width_report.get("noiseBound", {}).get("only")
                else "FAIL"
            )
            measured = [
                value for row in width_report["slices"]
                if isinstance(value := row.get("diffFraction"), int | float)
            ]
            worst = f"{max(measured):.4f}" if measured else "unmeasured"
            print(
                f"width={width} {status} docHeight ref={width_report['docHeightRef']:.0f} "
                f"impl={width_report['docHeightImpl']:.0f} worstSliceDiff={worst}"
            )

        liveness_problem: str | None = None
        # recon records artifact paths relative to the run's working directory;
        # fall back to the copy inside the ref dir when QA runs elsewhere.
        wrapper = Path(str((recon or {}).get("artifacts", {}).get("initWrapper") or ""))
        if not wrapper.is_file():
            wrapper = out_root / "init-wrapper.js"
        if recon and recon.get("gpuSurfaces") and not wrapper.is_file():
            liveness_problem = f"clone GPU liveness probe is unavailable: init wrapper missing at {wrapper}"
        if recon and isinstance(recon.get("gpuSurfaces"), list):
            for surface_index, surface in enumerate(recon["gpuSurfaces"]):
                if not isinstance(surface, dict):
                    continue
                gpu_results.append(
                    check_gpu_surface(
                        ref_session,
                        impl_session,
                        surface,
                        artifact_root,
                        ref_url=ref_url,
                        impl_url=impl_url,
                        intro_settle_ms=intro_settle_ms,
                        align_variants=has_reference_variants(recon),
                        surface_index=surface_index,
                        reference_width=required_rendered[0],
                    )
                )
            ref_surfaces = [row for row in recon["gpuSurfaces"] if isinstance(row, dict)]
            assignments: dict[tuple[Any, ...], dict[str, Any]] = {}
            for surface_index, (surface, result) in enumerate(zip(ref_surfaces, gpu_results, strict=True)):
                context = surface.get("contextType")
                required = isinstance(context, str) and context in LIVE_GPU_TYPES
                raster = isinstance(context, str) and context in gpu_track.RASTER_CONTEXTS
                result["implLiveRequired"] = True if required else False if raster else None
                result["implLive"] = None
                if result.get("verdict") == "incomplete":
                    continue
                live_rect = result.get("liveReferenceRect")
                capture_scroll_y = result.get("captureScrollY")
                if not isinstance(live_rect, dict) or not isinstance(capture_scroll_y, int | float):
                    if result.get("verdict") != "fail":
                        result["verdict"] = "incomplete"
                        result["reason"] = "reference GPU capture position was not measured"
                    continue
                # A 2D/video frame comparison cannot establish a live GL context.
                # Keep its measured verdict without opening a redundant browser.
                if not required:
                    if not raster and result.get("verdict") == "pass":
                        result.update(verdict="incomplete", reason="reference GPU context type unknown")
                    continue
                if wrapper.is_file():
                    impl_surfaces = impl_gpu_surfaces(
                        f"{session}-impl-gpu-{surface_index}", impl_url, wrapper, intro_settle_ms,
                        scroll_y=float(capture_scroll_y), target_rect=live_rect,
                        viewport_width=required_rendered[0], aliases=result.get("validatedReferenceAliases"),
                    )
                    if impl_surfaces is None:
                        liveness_problem = "clone GPU liveness probe failed or returned unusable data"
                else:
                    impl_surfaces = None
                if impl_surfaces is not None:
                    live, why, candidate = _gpu_liveness_match(
                        surface, impl_surfaces, live_reference_rect=live_rect,
                        validated_reference_aliases=result.get("validatedReferenceAliases"),
                    )
                    result["implLive"] = live
                    if not live:
                        result["verdict"] = "fail"
                        result["reason"] = why
                    elif candidate is not None:
                        _record_gpu_assignment(
                            result, candidate, viewport_width=required_rendered[0],
                            capture_scroll_y=float(capture_scroll_y), assignments=assignments,
                        )
                else:
                    result["implLive"] = False
                    result["verdict"] = "fail"
                    result["reason"] = liveness_problem or "clone GPU liveness was not measured"
    except BaseException as exc:  # noqa: BLE001 - always persist a failing report
        record_crash(exc)
        if not isinstance(exc, Exception):
            save_report()
            raise
    finally:
        # Every open leaves a Chrome behind; leaked QA sessions slowed a later
        # CI run into timeouts.
        for owned in (ref_session, impl_session):
            _run_agent_browser(["agent-browser", "--session", owned, "close"])

    report = save_report()
    if crash_error:
        print(f"qa: sweep crashed: {crash_error[0]}", file=sys.stderr)
        return 1
    if report["noiseBound"]["rows"]:
        print(
            f"qa: {report['verdict']}: {report['noiseBound']['rows']} slice row(s) are noise-bound "
            f"(widths {report['noiseBound']['widths']}); checker-limited, not frame-verified, "
            "not a pass" + ("" if report["scope"]["acceptanceEligible"] else ", not acceptance-eligible"),
            file=sys.stderr,
        )
    if diagnostic_only:
        print("qa: URL-only diagnostic. Completion requires --impl-root and separate checks.", file=sys.stderr)
    else:
        print(f"qa: completion {report['completion']['tier']}", file=sys.stderr)
        print(motion_inventory.disclosure(report), file=sys.stderr)

    if report["stochastic"]["widths"]:
        print(
            f"qa: stochastic widths {report['stochastic']['widths']}: "
            f"{ {k: v for k, v in report['stochastic'].items() if k.startswith('envelope') or k == 'unmeasurable'} }; "
            "range-consistent, not frame-equal, not a pass, not acceptance-eligible",
            file=sys.stderr,
        )
        if isinstance(report["stochastic"].get("sourceCompare"), dict):
            print(f"qa: {source_compare_line(report['stochastic']['sourceCompare'])}", file=sys.stderr)

    try:  # evidence from a prior `routes` run; printed only, never affects the report or exit code
        routes_summary = json.loads((out_root / "routes.json").read_text(encoding="utf-8")).get("summary")
        if isinstance(routes_summary, str):
            print(f"qa: {routes_summary}", file=sys.stderr)
    except (OSError, ValueError, AttributeError):
        pass

    return 0 if report["pass"] else 1


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    try:
        parsed = parser.parse_args(args)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        return run_qa(
            parsed.ref_url,
            parsed.impl_url,
            parsed.component,
            parsed.session,
            ref_root=Path(parsed.ref_root),
            widths_override=_parse_widths(parsed.widths),
            slice_threshold=parsed.slice_threshold,
            ssim_threshold=parsed.ssim_threshold,
            impl_root=Path(parsed.impl_root) if parsed.impl_root else None,
            band_widths=_resolve_band_widths(parsed.band_widths, parsed.widths, parsed.scope),
            scope=parsed.scope,
            required_widths=_parse_widths(parsed.required_widths),
            jobs=parsed.jobs,
            entry_selector=parsed.entry_selector,
            entry_target=parsed.entry_target,
        )
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"qa: environment error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
