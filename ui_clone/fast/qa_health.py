"""ui_clone.fast.qa_health — Fast QA: the health phase, which runs once before any slice is compared.

Reachability, stale builds, unresolved imports, blank pages, console errors and
mobile overflow.
"""

from __future__ import annotations

import re
import subprocess  # noqa: S404 - fixed-arg agent-browser invocation, no shell
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ui_clone.fast.qa_browser import (
    DEFAULT_WIDTHS,
    _eval_text,
    _open_at_width,
    _run_agent_browser,
    _screenshot,
    _unwrap_eval_json,
    wait_intro_settle,
)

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
