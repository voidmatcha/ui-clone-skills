"""ui_clone.fast.qa_reveal_traversal — Fast QA motion: state observers and the recorded scroll traversal for reveals."""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ui_clone.fast.qa_reveal_match import _is_hidden_style


def _reveal_observers(config: Any) -> dict[str, dict[str, Any]]:
    """Validate explicit caller-authored observers; hashes bind code, not its purity."""
    if (not isinstance(config, dict) or type(config.get("schemaVersion")) is not int
            or config["schemaVersion"] != 1):
        raise ValueError("reveal state observer configuration is missing or invalid")
    observers = {}
    for side in ("ref", "impl"):
        observer = config.get(side)
        if not isinstance(observer, dict):
            raise ValueError(f"{side} reveal state observer missing")
        expression, provenance = observer.get("expression"), observer.get("provenance")
        if (not isinstance(expression, str) or not expression.strip()
                or len(expression) > 65536 or observer.get("readOnly") is not True
                or not isinstance(provenance, str) or not provenance.strip()):
            raise ValueError(f"{side} observer requires bounded code, provenance and read-only attestation")
        digest = hashlib.sha256(expression.encode("utf-8")).hexdigest()
        if observer.get("sha256") != digest:
            raise ValueError(f"{side} reveal state observer SHA-256 mismatch")
        observers[side] = observer
    return observers


def _state_capture_js(observer: dict[str, Any], candidates_js: str | None = None) -> str:
    # Both reads occur synchronously in the same evaluation/frame as the inventory.
    # The caller attests observer purity; an arbitrary JS getter cannot be sandboxed here.
    collect = f"JSON.parse({candidates_js})" if candidates_js else "null"
    return (
        "(() => { const observe = () => (" + str(observer["expression"]) + ");"
        " const capture = () => ({coordinateSpace:'document-css-px',"
        " viewportWidth:innerWidth,viewportHeight:innerHeight,scrollX,scrollY,"
        " hidden:document.hidden,timeOrigin:performance.timeOrigin,"
        " sampledAt:performance.now(),observedState:observe()});"
        " const before = capture(); const candidates = " + collect + ";"
        " return JSON.stringify({candidates,before,captureState:capture()}); })()"
    )


def _validated_state_capture(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("state capture envelope unavailable")
    before, after = value.get("before"), value.get("captureState")
    for capture in (before, after):
        if not isinstance(capture, dict) or capture.get("hidden") is not False:
            raise ValueError("state capture hidden or unavailable")
        for field in ("viewportWidth", "viewportHeight", "scrollX", "scrollY", "timeOrigin", "sampledAt"):
            number: Any = capture.get(field)
            if type(number) not in (int, float) or not math.isfinite(number):
                raise ValueError(f"state capture has invalid {field}")
        if (capture["viewportWidth"] <= 0 or capture["viewportHeight"] <= 0
                or capture["sampledAt"] < 0 or capture.get("coordinateSpace") != "document-css-px"):
            raise ValueError("state capture coordinate system invalid")
        state = capture.get("observedState")
        if not isinstance(state, dict) or not state or not all(
            isinstance(key, str) and key and type(number) in (int, float) and math.isfinite(number)
            for key, number in state.items()
        ):
            raise ValueError("observer must return a nonempty map of finite measured numbers")
    assert isinstance(before, dict) and isinstance(after, dict)
    if not _same_capture_state(before, after) or after["sampledAt"] < before["sampledAt"]:
        raise ValueError("state changed during candidate extraction")
    return after


def _same_capture_state(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return all(left.get(field) == right.get(field) for field in (
        "coordinateSpace", "viewportWidth", "viewportHeight", "scrollX", "scrollY",
        "hidden", "timeOrigin", "observedState",
    ))


def _candidate_inventory(
    session: str, qa: Any, script: Callable[[int], str], cleanup: str, initial_limit: int,
    *, observer: dict[str, Any] | None = None, receipt: dict[str, Any] | None = None, attempts: int = 4,
) -> tuple[list[dict[str, Any]] | None, int, bool]:
    """Retry a saturated inventory, never treating a bounded prefix as complete."""
    limit = initial_limit
    candidates = None
    for attempt in range(attempts):
        if attempt:
            qa._eval_text(session, cleanup)
        code = script(limit)
        value = qa._unwrap_eval_json(qa._eval_text(session, _state_capture_js(observer, code) if observer else code))
        if observer is not None:
            if receipt is not None:
                receipt.clear()
                receipt.update(rawCapture=value, observerSha256=observer["sha256"],
                               observerProvenance=observer["provenance"], inventoryComplete=False)
            capture = _validated_state_capture(value)
            value = value.get("candidates")
            if receipt is not None:
                receipt.clear()
                receipt.update(capture, observerSha256=observer["sha256"],
                               observerProvenance=observer["provenance"], inventoryComplete=False)
        if not isinstance(value, list):
            if observer is not None:
                raise ValueError("state-bound candidate inventory unavailable")
            return None, limit, False
        candidates = value
        if len(candidates) < limit:
            if observer is not None and receipt is not None:
                receipt.update(candidateCount=len(candidates), inventoryComplete=True)
            return candidates, limit, True
        if attempt < attempts - 1:
            limit *= 2
    return candidates, limit, False


def _reveal_traversal(config: dict[str, Any], root: Path | None) -> dict[str, Any] | None:
    """Resolve only from the caller's sidecar location; never infer a cwd plan."""
    from ui_clone.fast import scroll_input

    if "traversal" not in config:
        return None
    declaration = config["traversal"]
    if not isinstance(declaration, dict):
        raise ValueError("declared reveal traversal must be an object")
    path = declaration.get("planPath")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("reveal traversal plan path missing")
    plan_path = Path(path)
    if not plan_path.is_absolute():
        if root is None:
            raise ValueError("relative traversal plan requires observer configuration directory")
        plan_path = root / plan_path
    plan_path = plan_path.resolve(strict=True)
    if plan_path.stat().st_size > 1024 * 1024:
        raise ValueError("reveal traversal plan exceeds byte budget")
    plan_hash = scroll_input.digest(plan_path)
    if declaration.get("planSha256") != plan_hash:
        raise ValueError("reveal traversal plan SHA-256 mismatch")
    plan = scroll_input.read(plan_path)
    files = plan.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= 128:
        raise ValueError("reveal traversal dependencies exceed file budget")
    if sum(Path(item["path"]).stat().st_size for item in files) > 64 * 1024 * 1024:
        raise ValueError("reveal traversal dependencies exceed byte budget")
    scroll_input.verify_plan(plan)
    period = scroll_input.number(declaration.get("samplePeriodMs"))
    gap = scroll_input.number(declaration.get("maxSampleGapMs"))
    samples, size = declaration.get("maxSamples"), declaration.get("maxBytes")
    if (not 16 <= period <= 1000 or not period <= gap <= 5000
            or type(samples) is not int or not 2 <= samples <= 10000
            or type(size) is not int or not 1024 <= size <= 64 * 1024 * 1024):
        raise ValueError("reveal traversal sampling/resource bounds invalid")
    if "checkpointObservers" in declaration:
        phase_observers = declaration["checkpointObservers"]
        if not isinstance(phase_observers, dict) or set(phase_observers) != {"ref", "impl"}:
            raise ValueError("checkpoint observers require explicit ref and impl declarations")
        _reveal_observers({"schemaVersion": 1, **phase_observers})
    encoded = json.dumps(config, sort_keys=True, allow_nan=False).encode("utf-8")
    if len(encoded) > 256 * 1024:
        raise ValueError("reveal traversal configuration exceeds byte budget")
    return {**declaration, "planPath": str(plan_path), "plan": plan,
            "configurationSha256": hashlib.sha256(encoded).hexdigest()}


_TRAVERSAL_KEY = "__uiCloneRevealTraversal"


def _traversal_start_js(
    observer: dict[str, Any], attribute: str, ids: list[str], traversal: dict[str, Any], token: str,
    *, checkpoint_observer: dict[str, Any] | None = None,
) -> str:
    """Retain original node references, bounded frames and independently measured state."""
    options = json.dumps({"key": _TRAVERSAL_KEY, "token": token, "attribute": attribute, "ids": ids,
                          "period": traversal["samplePeriodMs"], "maxSamples": traversal["maxSamples"],
                          "maxBytes": traversal["maxBytes"],
                          "duration": traversal["plan"]["contract"]["durationSeconds"] * 1000})
    return """(() => {
const o = OPTIONS;
if (window[o.key]) throw new Error('reveal sampler already installed');
const observe = () => (OBSERVER);
PHASE_DECLARATION
const capture = () => ({coordinateSpace:'document-css-px',viewportWidth:innerWidth,
  viewportHeight:innerHeight,scrollX,scrollY,hidden:document.hidden,
  timeOrigin:performance.timeOrigin,sampledAt:performance.now(),observedState:observe() PHASE_CAPTURE});
const nodes = new Map();
const matches = () => {
  const found = new Map();
  for (const el of document.querySelectorAll('['+o.attribute+']')) {
    const id=el.getAttribute(o.attribute);
    if (!o.ids.includes(id)) continue;
    if (found.has(id)) throw new Error('duplicate reveal sample identity');
    found.set(id,el);
  }
  if(found.size !== o.ids.length) throw new Error('missing reveal sample identity');
  return found;
};
for (const [id,el] of matches()) nodes.set(id,el);
const result={token:o.token,frames:[],bytes:2,error:null,complete:false};
let timer,deadline;
const stopTimers=()=>{clearInterval(timer);clearTimeout(deadline);};
const sample=()=>{
  if(result.error) return;
  try {
    if(result.frames.length >= o.maxSamples) throw new Error('reveal sample count budget exceeded');
    const before=capture(), found=matches(), values={};
    for(const [id,el] of nodes) {
      if(found.get(id)!==el || !el.isConnected) throw new Error('reveal sample node replaced');
      const own=getComputedStyle(el), rect=el.getBoundingClientRect();
      let opacity=1,displayed=true,exposureKnown=true,left=0,top=0,right=innerWidth,bottom=innerHeight;
      for(let node=el;node;node=node.parentElement) {
        const cs=getComputedStyle(node);
        opacity*=parseFloat(cs.opacity);
        if ((cs.clipPath && cs.clipPath!=='none') || (cs.maskImage && cs.maskImage!=='none') ||
            (cs.webkitMaskImage && cs.webkitMaskImage!=='none') || (cs.clip && cs.clip!=='auto')) exposureKnown=false;
        displayed=displayed && cs.display!=='none' && cs.visibility!=='hidden' && cs.visibility!=='collapse';
        if(node!==el && (/(hidden|clip|scroll|auto)/.test(cs.overflowX)||/(hidden|clip|scroll|auto)/.test(cs.overflowY))) {
          const r=node.getBoundingClientRect();
          if(/(hidden|clip|scroll|auto)/.test(cs.overflowX)){left=Math.max(left,r.left);right=Math.min(right,r.right);}
          if(/(hidden|clip|scroll|auto)/.test(cs.overflowY)){top=Math.max(top,r.top);bottom=Math.min(bottom,r.bottom);}
        }
      }
      values[id]={opacity,transform:own.transform,filter:own.filter,displayed,exposureKnown,
        rect:{x:rect.x,y:rect.y,w:rect.width,h:rect.height},
        inViewport:rect.width>0 && rect.height>0 && Math.min(rect.right,right)>Math.max(rect.left,left) && Math.min(rect.bottom,bottom)>Math.max(rect.top,top)};
    }
    const frame={before,captureState:capture(),nodes:values};
    const bytes=new TextEncoder().encode(JSON.stringify(frame)).length+1;
    if(result.bytes+bytes>o.maxBytes) throw new Error('reveal sample byte budget exceeded');
    result.bytes+=bytes; result.frames.push(frame);
  } catch(error) {result.error=String(error);stopTimers();}
};
window[o.key]={token:o.token,stop:()=>{stopTimers();sample();result.complete=!result.error;return result;},
  cancel:stopTimers};
sample();
if(!result.error){timer=setInterval(sample,o.period);deadline=setTimeout(()=>{
  result.error='reveal sampler deadline exceeded';stopTimers();},o.duration);}
return JSON.stringify({token:o.token,error:result.error,frame:result.frames[0] || null});
})()""".replace("OPTIONS", options).replace("OBSERVER", str(observer["expression"])).replace(
        "PHASE_DECLARATION", "const phase=()=> (" + str(checkpoint_observer["expression"]) + ");" if checkpoint_observer else ""
    ).replace("PHASE_CAPTURE", ",observedPhase:phase()" if checkpoint_observer else "")


def _traversal_stop_js(token: str, *, cancel: bool = False) -> str:
    operation = "entry.cancel(); const result=true;" if cancel else "const result=entry.stop();"
    return ("(() => { const key=" + json.dumps(_TRAVERSAL_KEY) + ";const entry=window[key];"
            "if(!entry || entry.token!==" + json.dumps(token) + ") throw new Error('reveal sampler identity lost');"
            + operation + "delete window[key];return JSON.stringify(result); })()")


def _validated_checkpoint_phase(value: Any) -> dict[str, bool]:
    if not isinstance(value, dict) or not value or not all(
        isinstance(key, str) and key and type(flag) is bool for key, flag in value.items()
    ):
        raise ValueError("checkpoint phase must be a nonempty map of measured boolean lifecycle states")
    return value


def _validate_traversal_samples(
    raw: Any, ids: list[str], traversal: dict[str, Any], baseline: dict[str, Any],
    action: dict[str, Any], input_state: dict[str, Any],
    start_bracket: tuple[float, float], stop_bracket: tuple[float, float], token: str,
) -> dict[str, Any]:
    """Bind browser frames to actual input intervals using conservative clock brackets."""
    from ui_clone.fast import scroll_input

    if (not isinstance(raw, dict) or raw.get("token") != token or raw.get("error")
            or raw.get("complete") is not True or not isinstance(raw.get("frames"), list)):
        raise ValueError(f"reveal traversal sampler incomplete: {raw.get('error') if isinstance(raw, dict) else raw}")
    frames = raw["frames"]
    if not 2 <= len(frames) <= traversal["maxSamples"]:
        raise ValueError("reveal traversal sample count invalid")
    if len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()) > traversal["maxBytes"]:
        raise ValueError("reveal traversal sample bytes exceed budget")
    states = [_validated_state_capture(frame) for frame in frames]
    first, last = states[0], states[-1]
    use_phase = "checkpointObservers" in traversal
    if use_phase:
        phases: list[dict[str, bool]] = []
        for frame in frames:
            before_phase = _validated_checkpoint_phase(frame["before"].get("observedPhase"))
            phase = _validated_checkpoint_phase(frame["captureState"].get("observedPhase"))
            if before_phase != phase or (phases and set(phase) != set(phases[0])):
                raise ValueError("checkpoint phase changed within capture or its schema changed")
            phases.append(phase)
        if all(phase == phases[0] for phase in phases[1:]):
            raise ValueError("checkpoint observer measured no lifecycle phase change")
    if not _same_capture_state(first, baseline):
        raise ValueError("reveal traversal no longer starts at the inventoried state")
    viewport = traversal["plan"]["viewport"]
    previous = first["sampledAt"]
    samples: dict[str, list[dict[str, Any]]] = {idx: [] for idx in ids}
    for frame, state in zip(frames, states, strict=True):
        if (state["timeOrigin"] != first["timeOrigin"] or state["viewportWidth"] != viewport["width"]
                or state["viewportHeight"] != viewport["height"]
                or not 0 <= state["sampledAt"] - previous <= traversal["maxSampleGapMs"]
                or set(state["observedState"]) != set(first["observedState"])):
            raise ValueError("reveal traversal frame cadence/document/viewport/state schema changed")
        previous = state["sampledAt"]
        values = frame.get("nodes")
        if not isinstance(values, dict) or set(values) != set(ids):
            raise ValueError("reveal traversal candidate inventory changed")
        for idx, value in values.items():
            if (not isinstance(value, dict) or type(value.get("displayed")) is not bool
                    or type(value.get("inViewport")) is not bool or type(value.get("exposureKnown")) is not bool
                    or not isinstance(value.get("transform"), str) or not isinstance(value.get("filter"), str)
                    or not isinstance(value.get("rect"), dict)):
                raise ValueError("reveal traversal style/geometry missing")
            opacity = scroll_input.number(value.get("opacity"))
            if not 0 <= opacity <= 1 or any(scroll_input.number(value["rect"].get(k)) < 0 for k in ("w", "h")):
                raise ValueError("reveal traversal style/geometry invalid")
            for key in ("x", "y"):
                scroll_input.number(value["rect"].get(key))
            samples[idx].append({**value, "sampledAt": state["sampledAt"],
                                 "observedState": state["observedState"],
                                 **({"observedPhase": state["observedPhase"]} if use_phase else {})})
    elapsed = (last["sampledAt"] - first["sampledAt"]) / 1000
    if (elapsed <= 0 or elapsed > traversal["plan"]["contract"]["durationSeconds"]
            or start_bracket[1] > action["startedMonotonicSeconds"]
            or stop_bracket[0] < action["finishedMonotonicSeconds"]
            or max(start_bracket[0] + elapsed, stop_bracket[0]) > min(start_bracket[1] + elapsed, stop_bracket[1])):
        raise ValueError("reveal traversal browser/action clock window cannot be established")
    # Both clock anchors constrain each frame. Never select the nearest state.
    lower = max(start_bracket[0], stop_bracket[0] - elapsed)
    upper = min(start_bracket[1], stop_bracket[1] - elapsed)
    for index, state in enumerate(states):
        delta = (state["sampledAt"] - first["sampledAt"]) / 1000
        input_phase = [sum(event["finishedMonotonicSeconds"] <= lower + delta for event in input_state["inputs"]),
                 sum(event["startedMonotonicSeconds"] <= upper + delta for event in input_state["inputs"])]
        for sequence in samples.values():
            sequence[index].update(inputPhaseRange=input_phase, checkpointIds=[])
    checkpoints = []
    for declared in traversal["plan"]["contract"]["requiredCheckpoints"]:
        check = next(c for c in input_state["checkpoints"] if c["id"] == declared["id"])
        observed = check["state"]
        if set(observed) != set(first["observedState"]) or not all(
            type(value) in (int, float) and math.isfinite(value) for value in observed.values()
        ):
            raise ValueError("input checkpoint must report the exact numeric observer schema")
        index = declared["afterInput"]
        begin = input_state["inputs"][index - 1]["finishedMonotonicSeconds"]
        end = (input_state["inputs"][index]["startedMonotonicSeconds"]
               if index < len(input_state["inputs"]) else action["finishedMonotonicSeconds"])
        observed_phase = _validated_checkpoint_phase(check.get("phase")) if use_phase else None
        if use_phase and observed_phase is not None and set(observed_phase) != set(first["observedPhase"]):
            raise ValueError("input checkpoint phase schema differs from canonical observer")
        field, expected = ("observedPhase", observed_phase) if use_phase else ("observedState", observed)
        indices = [i for i, state in enumerate(states) if state[field] == expected
                   and begin <= lower + (state["sampledAt"] - first["sampledAt"]) / 1000
                   and upper + (state["sampledAt"] - first["sampledAt"]) / 1000 <= end]
        if not indices:
            raise ValueError(f"no canonical same-state frame inside input checkpoint {declared['id']}")
        for sequence in samples.values():
            for index in indices:
                sequence[index]["checkpointIds"].append(declared["id"])
        checkpoints.append({**declared, "observedState": observed, "sampleIndices": indices,
                            **({"observedPhase": observed_phase} if use_phase else {})})
    if use_phase and any(
        left["direction"] != right["direction"] and left["observedPhase"] == right["observedPhase"]
        for left in checkpoints for right in checkpoints
    ):
        raise ValueError("checkpoint phases do not distinguish declared forward and reverse states")
    return {"samples": samples, "frames": frames, "checkpoints": checkpoints,
            "hostStartBracket": start_bracket, "hostStopBracket": stop_bracket,
            "clockAnchorBounds": [lower, upper]}


def _sample_reveal_traversal(
    sessions: dict[str, str], ids: dict[str, list[str]], observers: dict[str, dict[str, Any]],
    baselines: dict[str, Any], traversal: dict[str, Any], directory: Path, qa: Any,
    receipts: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    from ui_clone.fast import scroll_input

    for side in ("ref", "impl"):
        if not ids[side] or len(ids[side]) > 512 or len(set(ids[side])) != len(ids[side]):
            raise ValueError("reveal traversal candidate count/identity outside bounded contract")
        session = sessions[side]
        token = hashlib.sha256(f"{session}:{time.monotonic_ns()}".encode()).hexdigest()
        receipt: dict[str, Any] = {"session": session, "token": token, "status": "incomplete"}
        receipts[side] = receipt
        action: dict[str, Any] = {"status": "incomplete", "session": session,
                                  "contractHash": traversal["plan"]["contractHash"]}
        receipt["action"] = action
        attribute = "data-ui-clone-reveal-probe" if side == "ref" else "data-ui-clone-reveal-impl"
        try:
            before = time.monotonic()
            started = qa._unwrap_eval_json(qa._eval_text(session, _traversal_start_js(
                observers[side], attribute, ids[side], traversal, token,
                checkpoint_observer=traversal.get("checkpointObservers", {}).get(side))))
            start_bracket = (before, time.monotonic())
            receipt["start"] = started
            if not isinstance(started, dict) or started.get("error") or started.get("token") != token:
                raise ValueError("reveal traversal sampler installation failed")
            _validated_state_capture(started.get("frame"))
            if "checkpointObservers" in traversal:
                frame = started["frame"]
                before_phase = _validated_checkpoint_phase(frame["before"].get("observedPhase"))
                if before_phase != _validated_checkpoint_phase(frame["captureState"].get("observedPhase")):
                    raise ValueError("checkpoint phase changed during sampler installation")
            if scroll_input.digest(Path(traversal["planPath"])) != traversal["planSha256"]:
                raise ValueError("reveal traversal plan changed before action")
            raw = scroll_input.execute_action(traversal["plan"], session, directory / side,
                                             receipt=action, max_state_bytes=traversal["maxBytes"])
            receipt["inputState"] = raw
            before = time.monotonic()
            captured = qa._unwrap_eval_json(qa._eval_text(session, _traversal_stop_js(token)))
            stop_bracket = (before, time.monotonic())
            receipt["rawCapture"] = captured
            if scroll_input.digest(Path(traversal["planPath"])) != traversal["planSha256"]:
                raise ValueError("reveal traversal plan changed during action")
            validated = _validate_traversal_samples(captured, ids[side], traversal, baselines[side],
                                                   action, raw, start_bracket, stop_bracket, token)
            receipt.update(validated, status="complete")
            del receipt["rawCapture"]
        finally:
            try:
                qa._eval_text(session, _traversal_stop_js(token, cancel=True))
            except Exception:  # noqa: BLE001 - already stopped or unavailable; preserve original failure
                pass
    for ref, impl in zip(receipts["ref"]["checkpoints"], receipts["impl"]["checkpoints"], strict=True):
        field = "observedPhase" if "checkpointObservers" in traversal else "observedState"
        if ref[field] != impl[field]:
            raise ValueError(f"reference/implementation measured checkpoint states differ: {ref['id']}")
    return receipts["ref"]["samples"], receipts["impl"]["samples"]


def _traversal_reveal_observation(samples: list[dict[str, Any]]) -> dict[str, Any]:
    def released(sample: dict[str, Any]) -> bool:
        return bool(sample["displayed"] and not _is_hidden_style(sample["opacity"], sample["transform"]))

    def exposed(sample: dict[str, Any]) -> bool:
        return bool(released(sample) and sample["inViewport"] and sample["exposureKnown"])

    def phase_interval(index: int | None, predicate: Callable[[dict[str, Any]], bool]) -> list[int] | None:
        if index is None:
            return None
        previous = next((i for i in range(index - 1, -1, -1) if not predicate(samples[i])), None)
        if previous is None:
            return None
        before, after = samples[previous].get("inputPhaseRange"), samples[index].get("inputPhaseRange")
        if not isinstance(before, list) or not isinstance(after, list):
            return None
        return [before[0], after[1]]

    initially_hidden = not released(samples[0])
    release = next((i for i, sample in enumerate(samples[1:], 1) if released(sample)), None)
    exposure = (next((i for i in range(release, len(samples)) if exposed(samples[i])), None)
                if release is not None else None)
    checkpoint_states: dict[str, list[tuple[bool, bool | None]]] = {}
    for sample in samples:
        for checkpoint in sample.get("checkpointIds", []):
            checkpoint_states.setdefault(checkpoint, []).append(
                (released(sample), exposed(sample) if sample["exposureKnown"] else None))
    checkpoints = {key: list(states[0]) if all(state == states[0] for state in states) else None
                   for key, states in checkpoint_states.items()}
    return {"initiallyHidden": initially_hidden, "styleReleaseIndex": release,
            "viewportExposureIndex": exposure,
            "releasedOffscreen": release is not None and not samples[release]["inViewport"],
            "exposureUnknown": any(not sample["exposureKnown"] and sample["inViewport"] for sample in samples),
            "releaseInputInterval": phase_interval(release, released),
            "exposureInputInterval": phase_interval(exposure, exposed), "checkpoints": checkpoints}


def _traversal_observation_verdict(ref: dict[str, Any], impl: dict[str, Any]) -> tuple[str, str]:
    if not ref["initiallyHidden"] or ref["styleReleaseIndex"] is None:
        return "missing", "reference hidden-to-released style transition not measured during real input"
    if ref["exposureUnknown"] or impl["exposureUnknown"]:
        return "missing", "viewport exposure contains unsupported CSS clipping or masking"
    if ref["viewportExposureIndex"] is None:
        return "missing", "reference style released but later viewport exposure was not measured"
    if not impl["initiallyHidden"]:
        return "fail", "impl shows the element statically at load; ref starts hidden and reveals on scroll"
    if impl["styleReleaseIndex"] is None:
        return "fail", "impl never releases hidden style during the verified real-input traversal"
    if impl["viewportExposureIndex"] is None:
        return "fail", "impl releases style but never reaches the viewport during the verified traversal"
    for field in ("releaseInputInterval", "exposureInputInterval"):
        left, right = ref[field], impl[field]
        if left is None or right is None or max(left[1]-left[0], right[1]-right[0]) > 1:
            return "missing", "reveal event cannot be bounded to one real-input phase"
        if left != right:
            if left[1] < right[0] or right[1] < left[0]:
                return "fail", "reveal event occurs in a different verified real-input phase"
            return "missing", "reveal event phase intervals overlap without exact correspondence"
    left, right = ref["checkpoints"], impl["checkpoints"]
    if not left or set(left) != set(right) or any(
        value is None or None in value for value in [*left.values(), *right.values()]
    ):
        return "missing", "reveal checkpoint style/exposure state is not stable and comparable"
    if left != right:
        return "fail", "reveal style or viewport exposure differs at the same measured checkpoint state"
    return "pass", "style release and viewport exposure observed at corresponding verified input phases"


def _traversal_reveal_verdict(
    ref_samples: list[dict[str, Any]], impl_samples: list[dict[str, Any]],
) -> tuple[str, str, dict[str, Any]]:
    measured = {"ref": _traversal_reveal_observation(ref_samples),
                "impl": _traversal_reveal_observation(impl_samples)}
    status, reason = _traversal_observation_verdict(measured["ref"], measured["impl"])
    return status, reason, measured


def _traversal_group_verdict(
    ref_sequences: list[list[dict[str, Any]]], impl_sequences: list[list[dict[str, Any]]],
) -> tuple[str, str]:
    # Every fragment must satisfy the obligation. Cross-pairing fragments with
    # differing phases is not evidence of correspondence; leave that unresolved.
    ref = [_traversal_reveal_observation(sequence) for sequence in ref_sequences]
    impl = [_traversal_reveal_observation(sequence) for sequence in impl_sequences]
    fields = ("initiallyHidden", "styleReleaseIndex", "viewportExposureIndex", "exposureUnknown",
              "releaseInputInterval", "exposureInputInterval", "checkpoints")
    for observations in (ref, impl):
        if not observations:
            return "missing", "text fragment traversal observations missing"
        # Indices can differ by stagger while actual input phase remains the same.
        signatures = [{key: value for key, value in observation.items()
                       if key in fields and key not in ("styleReleaseIndex", "viewportExposureIndex")}
                      for observation in observations]
        if any(signature != signatures[0] for signature in signatures[1:]):
            return "missing", "text fragments have different phases without individual correspondence"
        if any(o["styleReleaseIndex"] is None or o["viewportExposureIndex"] is None for o in observations):
            return "missing", "not every text fragment has measured release and viewport exposure"
    return _traversal_observation_verdict(ref[0], impl[0])
