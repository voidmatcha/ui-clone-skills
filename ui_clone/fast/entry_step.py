"""Measure an explicitly declared entry button before the normal page sweep."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from PIL import Image

from . import qa

# Match one visible, non-submitting button. A responsive layout can omit
# the gate entirely. Do not dismiss overlays by mutating the document.
_PROBE = r"""(() => {
  const matches = [...document.querySelectorAll(SELECTOR)];
  const nodes = matches.filter(el => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility === 'visible' && s.display !== 'none';
  });
  if (!nodes.length) return {state:'absent', url:location.href};
  const el = nodes[0], r = el.getBoundingClientRect();
  for (let parent = el; parent; parent = parent.parentElement) {
    if (Number(getComputedStyle(parent).opacity) === 0) {
      return {state:'blocked', url:location.href};
    }
  }
  const hit = document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);
  const ok = matches.length === 1 && el instanceof HTMLButtonElement && !el.matches(':disabled') &&
    !el.form && !el.closest('a[href], [inert], [aria-disabled="true"]') && hit && el.contains(hit);
  return {state:ok?'button':'blocked', url:location.href};
})()"""


def _state(session: str, selector: str) -> dict[str, str]:
    script = _PROBE.replace("SELECTOR", json.dumps(selector))
    result = qa._unwrap_eval_json(qa._eval_text(session, script))
    if not isinstance(result, dict) or not isinstance(result.get("url"), str) or not result["url"]:
        raise ValueError("invalid entry observation")
    return result


def _activate(session: str, selector: str, url: str, folder: Path) -> bool:
    clicked = qa._run_agent_browser(["agent-browser", "--session", session, "click", selector])
    if clicked.returncode:
        return False
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = _state(session, selector)
        if state["url"] != url:
            return False
        if state.get("state") == "absent":
            return qa.wait_intro_settle(session, folder, None) and _state(session, selector) == state
        time.sleep(0.1)
    return False


def measure(
    reference: str, implementation: str, selector: str, folder: Path,
    slice_threshold: float, ssim_threshold: float,
) -> dict[str, Any]:
    """Measure both covers, activate via native input, then await both exits."""
    row: dict[str, Any] = {"name": "entry-button", "selector": selector, "pass": False,
                           "activated": False, "status": "unmeasurable"}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        sessions = {"ref": reference, "impl": implementation}
        before = {k: _state(s, selector) for k, s in sessions.items()}
        row["before"] = before
        if all(x.get("state") == "absent" for x in before.values()):
            return {**row, "pass": True, "status": "pass", "detail": "both layouts have no visible entry"}
        if not all(x.get("state") == "button" for x in before.values()):
            return {**row, "detail": "asymmetric, obstructed or unsafe entry control"}
        for key in ("ref", "impl", "repeat"):
            session = sessions.get(key, reference)
            if not qa._screenshot(session, folder / (key + ".png")):
                return {**row, "detail": "entry screenshot missing"}
        with (Image.open(folder / "ref.png") as ref, Image.open(folder / "impl.png") as impl,
              Image.open(folder / "repeat.png") as repeat):
            if not ref.size == impl.size == repeat.size:
                return {**row, "detail": "entry dimensions differ"}
            comparison = qa.compare_slice(
                ref.convert("RGB"), impl.convert("RGB"), calibration_image=repeat.convert("RGB"),
                gpu_rects=[], slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
                ref_out=folder / "reference.png", impl_out=folder / "candidate.png", diff_out=folder / "diff.png",
            )
        row["cover"] = comparison
        for key, session in sessions.items():
            if _state(session, selector) != before[key]:
                return {**row, "detail": "entry changed before activation"}
            if not _activate(session, selector, before[key]["url"], folder / key):
                return {**row, "detail": key + " entry did not close on the same page"}
        row["activated"] = True
        if not comparison["selfCalibration"]["pass"]:
            return {**row, "detail": "entry reference unstable"}
        return {**row, "pass": comparison["pass"], "status": "pass" if comparison["pass"] else "fail",
                "detail": "entry view before native click; motion measured separately"}
    except (OSError, ValueError, RuntimeError) as exc:
        return {**row, "detail": f"entry observation failed: {exc}"}


def resume_after_reload(session: str, entry: dict[str, Any], side: str, folder: Path) -> bool:
    """Keep independent calibration on the measured side of the gate."""
    try:
        before = entry["before"][side]
        state = _state(session, entry["selector"])
        if before["url"] != state.get("url"):
            return False
        if state.get("state") == "absent":
            return entry.get("activated") is True or before.get("state") == "absent"
        return (entry.get("activated") is True and state == before and state.get("state") == "button"
                and _activate(session, entry["selector"], before["url"], folder))
    except (KeyError, ValueError, OSError, TypeError):
        return False
