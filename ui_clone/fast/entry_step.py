"""Measure an explicitly declared entry button before the normal page sweep."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from PIL import Image

from . import entry_survey, qa

# Match one visible, non-submitting button, or an element that acts as one. A responsive layout can omit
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
  let clear = false;
  for (let parent = el; parent; parent = parent.parentElement)
    clear ||= Number(getComputedStyle(parent).opacity) === 0;
  // A page can draw the control on a canvas and lay a clear element over it for the pointer.
  const drawn = [...document.querySelectorAll('canvas')].some(n => {
    const c = n.getBoundingClientRect(), x = r.left+r.width/2, y = r.top+r.height/2;
    return c.left <= x && x <= c.right && c.top <= y && y <= c.bottom && getComputedStyle(n).visibility === 'visible';
  });
  if (clear && !drawn) return {state:'blocked', url:location.href};
  const control = el instanceof HTMLButtonElement ||
    (el instanceof HTMLElement && !el.matches('a,area,input,select,textarea,label,iframe') &&
     (el.getAttribute('role') === 'button' || getComputedStyle(el).cursor === 'pointer'));
  const hit = document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);
  const ok = matches.length === 1 && control && !el.matches(':disabled') &&
    !el.closest('form') && !el.form && !el.closest('a[href], [inert], [aria-disabled="true"]') && hit && el.contains(hit);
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


def _access(session: str, probe: str, url: str) -> tuple[str, float]:
    value = qa._unwrap_eval_json(qa._eval_text(session, probe))
    if (not isinstance(value, dict) or value.get("url") != url
            or type(value.get("origin")) not in (int, float) or type(value.get("count")) is not int
            or value["count"] not in (0, 1) or not isinstance(value.get("state"), str)):
        raise ValueError("missing, ambiguous or redirected entry target observation")
    return ("absent" if value["count"] == 0 else value["state"], value["origin"])


# A pressed gate often fades for a second or two after its button is gone.
GATE_LEAVE_S = 5.0


def _access_after_leaving(session: str, probe: str, url: str, origin: float) -> tuple[str, float]:
    """Wait a bounded time for the target. The last observation is returned either way."""
    deadline = time.monotonic() + GATE_LEAVE_S
    while True:
        state, found = _access(session, probe, url)
        if state == "reachable" or found != origin or time.monotonic() >= deadline:
            return state, found
        time.sleep(0.1)


def measure(
    reference: str, implementation: str, selector: str, folder: Path,
    slice_threshold: float, ssim_threshold: float, *, target: str | None = None,
) -> dict[str, Any]:
    """Measure both covers, activate via native input, then await both exits."""
    row: dict[str, Any] = {"name": "entry-button", "selector": selector, "pass": False,
                           "activated": False, "status": "unmeasurable"}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        sessions = {"ref": reference, "impl": implementation}
        before = {k: _state(s, selector) for k, s in sessions.items()}
        # A loader can still lie over the gate when the page counts as ready.
        deadline = time.monotonic() + GATE_LEAVE_S
        while any(x.get("state") == "blocked" for x in before.values()) and time.monotonic() < deadline:
            time.sleep(0.1)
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
            images = {key: image.convert("RGB") for key, image in
                      (("ref", ref), ("impl", impl), ("repeat", repeat))}
            comparison = qa.compare_slice(
                images["ref"], images["impl"], calibration_image=images["repeat"],
                gpu_rects=[], slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
                ref_out=folder / "reference.png", impl_out=folder / "candidate.png", diff_out=folder / "diff.png",
            )
        # This sample must show a reviewed control. A solid color cannot
        # establish its appearance, even if the pixels match exactly.
        uniform = {key: image.getcolors(maxcolors=1) is not None for key, image in images.items()}
        comparison["uniformRGB"] = uniform
        if uniform["ref"] or uniform["repeat"]:
            comparison.update({"pass": False, "unmeasurable": True, "status": "unmeasurable"})
        elif uniform["impl"]:
            comparison.update({"pass": False, "status": "fail"})
        row["cover"] = comparison
        origins = {}
        if target:
            probe = entry_survey.target_probe(target)
            row.update(target=target, access={})
            for key, session in sessions.items():
                state, origins[key] = _access(session, probe, before[key]["url"])
                row["access"][key] = [state]
                if state not in entry_survey.OBSTRUCTED:
                    return {**row, "detail": f"{key} target was not demonstrably obstructed before entry"}
        for key, session in sessions.items():
            if _state(session, selector) != before[key]:
                return {**row, "detail": "entry changed before activation"}
            if not _activate(session, selector, before[key]["url"], folder / key):
                return {**row, "detail": key + " entry did not close on the same page"}
        if target:
            for attempt in range(2):
                if attempt:
                    time.sleep(.15)
                for key, session in sessions.items():
                    url = before[key]["url"]
                    state, origin = (_access(session, probe, url) if attempt
                                     else _access_after_leaving(session, probe, url, origins[key]))
                    row["access"][key].append(state if origin == origins[key] else "navigation")
                    if origin != origins[key] or state != "reachable":
                        return {**row, "detail": key + " entry did not reveal the intended target"}
        row["activated"] = True
        if uniform["ref"] or uniform["repeat"]:
            return {**row, "detail": "uniform reference cannot verify a visible entry control"}
        if not comparison["selfCalibration"]["pass"]:
            return {**row, "detail": "entry reference unstable"}
        if uniform["impl"]:
            return {**row, "status": "fail", "detail": "uniform implementation omitted the visible entry"}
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
            arrived = entry.get("activated") is True or before.get("state") == "absent"
        else:
            arrived = (entry.get("activated") is True and state == before and state.get("state") == "button"
                       and _activate(session, entry["selector"], before["url"], folder))
        if arrived and "target" in entry:
            if not entry_survey.access_proven(entry):
                return False
            probe = entry_survey.target_probe(entry["target"])
            first = _access_after_leaving(session, probe, before["url"], _access(session, probe, before["url"])[1])
            time.sleep(.15)
            return first[0] == "reachable" and _access(session, probe, before["url"]) == first
        return arrived
    except (KeyError, ValueError, OSError, TypeError):
        return False
