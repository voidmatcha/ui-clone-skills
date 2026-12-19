"""Observe an opt-in, ordered automatic sequence around settled screenshots.

Only read browser state. The reference chooses its first natural advance, never
a frame selected for similarity. The other side must reach that same label in
order, within one cycle. Motion and drift still need independent measurements.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess  # noqa: S404 - fixed agent-browser command
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ENV = "UI_CLONE_AUTOPLAY_PLAN"


class ObservationError(RuntimeError):
    """A declared phase could not be proved on this capture."""


def _plan(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ObservationError("expected an autoplay plan object")
    labels = data.get("sequence")
    period = data.get("periodMs")
    settle = data.get("settleMs")
    if not (
        all(isinstance(data.get(k), str) and 0 < len(data[k].strip()) <= 512 for k in ("region", "label"))
        and isinstance(labels, list) and 2 <= len(labels) <= 100
        and all(isinstance(s, str) and 0 < len(s) <= 128 and s.strip() == s for s in labels)
        and len(set(labels)) == len(labels)
        and type(period) is int and type(settle) is int and 0 < settle < period
        and period * len(labels) <= 120000
    ):
        raise ObservationError("invalid autoplay selectors, ordered labels or timing budget")
    plan = {k: data[k] for k in ("region", "label", "sequence", "periodMs", "settleMs")}
    if "items" in data:
        items = data["items"]
        if (not isinstance(items, str) or not 0 < len(items.strip()) <= 512
                or labels != [str(i + 1) for i in range(len(labels))]):
            raise ObservationError("image autoplay needs one-based DOM order")
        plan["items"] = items
    return plan


# Short bounded evaluations avoid exceeding a single browser RPC timeout.
_SCRIPT = r"""(async () => {
 const {plan, target, state, check} = PARAMS;
 const start = performance.now(), sequence = plan.sequence;
 const sample = () => {
   const roots = document.querySelectorAll(plan.region);
   if (roots.length !== 1) return {error:'ambiguous or missing autoplay region'};
   const root = roots[0], r = root.getBoundingClientRect();
   if (!r.width || !r.height) return {error:'empty autoplay region'};
   if (r.bottom<=0 || r.right<=0 || r.top>=innerHeight || r.left>=innerWidth) return {offscreen:true};
   const names = root.querySelectorAll(plan.label);
   if (names.length !== 1) return {error:'ambiguous or missing autoplay label'};
   const name=names[0];
   let label;
   if (plan.items) {
     const items=Array.from(root.querySelectorAll(plan.items));
     if (items.length!==sequence.length || !items.includes(name) || items.some(n=>n.tagName!=='IMG'))
       return {error:'missing or ambiguous image sequence'};
     label=String(items.indexOf(name)+1);
   } else label=name.textContent.trim();
   if (!sequence.includes(label)) return {error:'unexpected autoplay label'};
   const moving=root.getAnimations({subtree:true}).some(a=>a.pending || a.playState==='running');
   const decoded=!plan.items || (name.complete && name.naturalWidth>0);
   const shown=decoded && [root,name].every(el=>el.checkVisibility({opacityProperty:true,visibilityProperty:true}));
   return {label, moving, shown, now:performance.now(), y:scrollY};
 };
 do {
   const s=sample();
   if (s.error || s.offscreen || check) return s;
   if (!state.events.length) state.events.push({label:s.label, t:s.now});
   const prev=state.events.at(-1);
   if (prev.label!==s.label) {
     if (sequence[(sequence.indexOf(prev.label)+1)%sequence.length]!==s.label)
       return {error:'automatic sequence out of order', state};
     state.events.push({label:s.label,t:s.now});
   }
   const count=state.events.length-1, age=s.now-state.events.at(-1).t;
   if (count>sequence.length || (!target && count>1))
     return {error:'missed first eligible automatic transition', state};
   if (count && (!target || s.label===target) && age>=plan.settleMs && s.shown && !s.moving)
     return {...s,state,age};
   if (count && s.label===target && age>=plan.periodMs)
     return {error:'target not settled',state};
   await new Promise(resolve=>setTimeout(resolve,32));
 } while (performance.now()-start<4000);
 return {pending:true,state};
})()"""


def _read(session: str, params: dict[str, Any]) -> dict[str, Any]:
    js = _SCRIPT.replace("PARAMS", json.dumps(params, allow_nan=False))
    result = subprocess.run(  # noqa: S603, S607
        ["agent-browser", "--session", session, "eval", js],
        timeout=12, text=True, capture_output=True, check=True,
    )
    obj = json.loads(result.stdout)
    if not isinstance(obj, dict):
        raise ObservationError("invalid browser observation")
    return obj


def _observe(session: str, plan: dict[str, Any], target: str | None, *, check: bool) -> dict[str, Any]:
    # Allow one complete rotation to reach the target. Transport and the
    # final in-browser settle observation do not consume another rotation.
    cycle_ms = len(plan["sequence"]) * plan["periodMs"]
    deadline = time.monotonic() + (cycle_ms + plan["settleMs"]) / 1000 + 1
    params: dict[str, Any] = {"plan": plan, "target": target, "state": {"events": []}, "check": check}
    while time.monotonic() < deadline:
        sample = _read(session, params)
        if not sample.get("pending"):
            if time.monotonic() > deadline or sample.get("error"):
                raise ObservationError(sample.get("error") or "automatic sequence timed out")
            return sample
        params["state"] = sample["state"]
    raise ObservationError("automatic sequence timed out")


def _verify(before: dict[str, Any], after: dict[str, Any], plan: dict[str, Any], target: str | None) -> None:
    if before.get("offscreen") is True and after.get("offscreen") is True:
        if target is not None:
            raise ObservationError("automatic region unexpectedly offscreen")
        return
    label = before.get("label")
    if label not in plan["sequence"] or (target is not None and label != target):
        raise ObservationError("missing or mismatched automatic state")
    events = before["state"]["events"]
    sequence = plan["sequence"]
    if (len(events) < 2 or len(events) > len(sequence) + 1 or events[-1]["label"] != label
            or (target is None and len(events) != 2)
            or any(b["t"] <= a["t"] for a, b in zip(events, events[1:], strict=False))
            or any(event["label"] == label for event in events[1:-1])
            or any(sequence[(sequence.index(a["label"]) + 1) % len(sequence)] != b["label"]
                   for a, b in zip(events, events[1:], strict=False))):
        raise ObservationError("automatic sequence is missing or out of order")
    if (any(s.get("label") != label or s.get("moving") is not False or s.get("shown") is not True
            for s in (before, after)) or before["y"] != after.get("y")
            or not plan["settleMs"] <= before["now"] - events[-1]["t"]
            <= after["now"] - events[-1]["t"] < plan["periodMs"]):
        raise ObservationError("automatic state changed or moving during capture")


@contextmanager
def bracket(session: str, side: str, receipt: Path) -> Iterator[None]:
    path = os.getenv(ENV)
    if not path:
        yield
        return
    record: dict[str, Any] = {"status": "unmeasurable", "side": side}
    receipt.parent.mkdir(parents=True, exist_ok=True)
    try:
        plan = record["plan"] = _plan(Path(path))
        target = None
        if side != "ref":
            ref = json.loads(receipt.with_suffix("").with_suffix(".ref.json").read_text(encoding="utf-8"))
            if ref["status"] not in ("offscreen", "settled") or ref["plan"] != plan:
                raise ObservationError("unverified autoplay reference")
            _verify(ref["before"], ref["after"], plan, None)
            target = ref["before"].get("label")
        before = record["before"] = _observe(session, plan, target, check=False)
        if side != "ref" and (target is None) != bool(before.get("offscreen")):
            raise ObservationError("autoplay visibility mismatch")
        yield
        after = record["after"] = _observe(session, plan, target, check=True)
        _verify(before, after, plan, target)
        record["status"] = "offscreen" if before.get("offscreen") else "settled"
    except (KeyError, TypeError, IndexError, ValueError, OSError, subprocess.SubprocessError, ObservationError) as exc:
        record["reason"] = str(exc)[:300]
        raise ObservationError(record["reason"]) from exc
    finally:
        receipt.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session")
    parser.add_argument("side", choices=["ref", "refcal", "impl"])
    parser.add_argument("prefix", type=Path)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    path = Path(f"{args.prefix}.{args.side}.json")
    try:
        with bracket(args.session, args.side, path):
            subprocess.run(  # noqa: S603, S607
                ["agent-browser", "--session", args.session, "screenshot", str(args.image)],
                check=True, timeout=30, capture_output=True,
            )
    except ObservationError as exc:
        print(f"Autoplay observation failed: {exc}", file=sys.stderr)
        return 2
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        data["sha256"] = hashlib.sha256(args.image.read_bytes()).hexdigest()
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
