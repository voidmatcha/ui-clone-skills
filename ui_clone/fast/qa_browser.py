"""ui_clone.fast.qa_browser — Fast QA: agent-browser calls and the page state every check starts from.

Opening and reloading pages, reading heights and scroll positions, screenshots,
waiting for the intro to settle, hiding GPU canvases, and choosing the reference's
random variant. The other ``qa_*`` modules import from here; this one imports none of them.
"""

from __future__ import annotations

import json
import math
import subprocess  # noqa: S404 - fixed-arg agent-browser invocation, no shell
import time
from pathlib import Path
from typing import Any

from ui_clone.fast import intro_readiness, navigation_recovery, scroll_driver

DEFAULT_WIDTHS: tuple[int, ...] = (1440,)
DEFAULT_VIEWPORT_HEIGHT = 900
INTRO_SETTLE_POLL_MS = 300

_AGENT_BROWSER_TIMEOUT = 120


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


def _color_scheme(session: str) -> str | None:
    """Colour scheme the page sees. Unless pinned, it follows the host's appearance setting."""
    value = _unwrap_eval_json(_eval_text(
        session, "(() => JSON.stringify({dark: matchMedia('(prefers-color-scheme: dark)').matches}))()"))
    dark = value.get("dark") if isinstance(value, dict) else None
    return None if not isinstance(dark, bool) else "dark" if dark else "light"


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
