"""Bounded diagnostics for the phase samples retained by runtime text QA."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Any

from .text_sequence import diagnose_sequence

MAX_SAMPLES = 128
MAX_RECORDS = 4096
MAX_TEXT = 400
MAX_EXAMPLES = 12
_CLOCK = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:\s*[AP]M)?(?!\d)", re.I)


def clock_reading_only(ref: list[str], impl: list[str]) -> bool:
    """Whether two lists hold the same copy apart from the time each one shows. It excuses nothing."""
    plain = [sorted(_CLOCK.sub("<time>", text) for text in side) for side in (ref, impl)]
    return plain[0] == plain[1] and bool(ref) and all(_CLOCK.search(text) for text in ref)


def _window(capture: dict[str, Any]) -> dict[str, Any]:
    start, samples = capture.get("phaseSampleStartIndex"), capture.get("samples")
    if type(start) is not int or start < 0 or not isinstance(samples, list) or start >= len(samples):
        return {"valid": False, "truncated": False, "states": [], "runs": [], "changingSlots": []}
    truncated = len(samples) - start > MAX_SAMPLES
    states: list[tuple[str, ...]] = []
    runs: list[dict[str, int]] = []
    slots: dict[str, set[str]] = {}
    slots_complete = True
    clock_slots: set[str] = set()
    valid = len(samples) - start >= 3
    for index, sample in enumerate(samples[start:start + MAX_SAMPLES], start):
        if not isinstance(sample, list):
            valid = False
            break
        truncated |= len(sample) > MAX_RECORDS
        texts: list[str] = []
        sample_slots: set[str] = set()
        for record in sample[:MAX_RECORDS]:
            if not isinstance(record, dict) or not isinstance(record.get("text"), str):
                valid = False
                continue
            text = record["text"]
            texts.append(text)
            slot = record.get("slot")
            if isinstance(slot, str):
                if slot in sample_slots:
                    slots_complete = False
                sample_slots.add(slot)
                slots.setdefault(slot, set()).add(text)
                if _CLOCK.fullmatch(text.strip()):
                    clock_slots.add(slot)
            else:
                slots_complete = False
        if not texts:
            valid = False
        state = tuple(texts)
        if state not in states:
            states.append(state)
        state_id = states.index(state)
        if runs and runs[-1]["state"] == state_id:
            runs[-1]["endSample"] = index
        else:
            runs.append({"state": state_id, "startSample": index, "endSample": index})
    times = capture.get("sampleTimesMs")
    # Scroll probes can share a clock tick before the phase window. Reject
    # reversals anywhere and require distinct times inside the window.
    timed = (isinstance(times, list) and len(times) == len(samples)
             and all(type(t) in (int, float) and 0 <= t <= 2**53 and math.isfinite(t) for t in times)
             and all(a < b or (i < start and a == b)
                     for i, (a, b) in enumerate(zip(times, times[1:], strict=False))))
    if timed and isinstance(times, list):
        for run in runs:
            run["firstSeenMs"] = times[run["startSample"]]
            run["lastSeenMs"] = times[run["endSample"]]
    changing = [{"slot": slot[:MAX_TEXT], "values": [v[:MAX_TEXT] for v in sorted(values)[:MAX_EXAMPLES]],
                 "valueCount": len(values), "clockShaped": slot in clock_slots}
                for slot, values in slots.items() if len(values) > 1]
    return {"valid": valid, "timed": timed, "truncated": truncated, "states": states, "runs": runs,
            "changingSlots": changing[:MAX_EXAMPLES], "changingSlotCount": len(changing),
            "clockSlots": [{"slot": slot[:MAX_TEXT], "values": [v[:MAX_TEXT] for v in sorted(slots[slot])[:MAX_EXAMPLES]]}
                           for slot in sorted(clock_slots)[:MAX_EXAMPLES]],
            "clockSlotCount": len(clock_slots), "_slots": slots, "_slotsComplete": slots_complete}


def diagnose_phase(ref: dict[str, Any], impl: dict[str, Any]) -> dict[str, Any]:
    """Describe observed state overlap without granting phase or timing parity.

    Each monotonic timestamp is relative to its own document. A shared sequence cannot establish onset, duration or loop coverage.
    """
    a, b = _window(ref), _window(impl)
    shared = [(i, j) for i, x in enumerate(a["states"]) for j, y in enumerate(b["states"]) if x == y]
    complete = a["valid"] and b["valid"] and not a["truncated"] and not b["truncated"]
    a_text = Counter[str]()
    b_text = Counter[str]()
    for state in a["states"]:
        a_text |= Counter(state)
    for state in b["states"]:
        b_text |= Counter(state)
    missing = list((a_text - b_text).elements())
    extra = list((b_text - a_text).elements())
    dynamic = any(len(w["runs"]) > 1 for w in (a, b))
    a_slots, b_slots = a.get("_slots", {}), b.get("_slots", {})
    slots_complete = a.get("_slotsComplete") and b.get("_slotsComplete")
    slots_comparable = bool(slots_complete and a_slots and a_slots.keys() == b_slots.keys())
    same_slot_catalogs = slots_comparable and a_slots == b_slots
    clock_only_difference = (slots_comparable
                             and all(left == b_slots[slot]
                                     or all(_CLOCK.fullmatch(value.strip()) for value in left | b_slots[slot])
                                     for slot, left in a_slots.items()))
    if not complete:
        classification = "insufficient-evidence"
    elif a["states"] == b["states"] and not dynamic:
        classification = "same-observed-state"
    elif (missing or extra) and clock_only_difference and all(_CLOCK.fullmatch(v.strip()) for v in missing + extra):
        classification = "clock-shaped-observation"
    elif shared and dynamic and (missing or extra):
        classification = "phase-overlap-with-unmatched-text"
    elif not missing and not extra and not slots_comparable:
        classification = "slot-identity-unavailable"
    elif shared and dynamic and same_slot_catalogs:
        classification = "phase-dependent-observation"
    elif dynamic and not missing and not extra and same_slot_catalogs:
        classification = "independent-phase-observation"
    else:
        classification = "observed-content-difference"
    slot_rows = []
    for slot in sorted(set(a.get("_slots", {})) & set(b.get("_slots", {}))):
        left, right = a["_slots"][slot], b["_slots"][slot]
        if len(left | right) > 1:
            slot_rows.append({"slot": slot[:MAX_TEXT], "sharedCount": len(left & right),
                              "refOnly": [v[:MAX_TEXT] for v in sorted(left - right)[:MAX_EXAMPLES]],
                              "implOnly": [v[:MAX_TEXT] for v in sorted(right - left)[:MAX_EXAMPLES]]})
    result = {
        "schemaVersion": 1, "diagnosticOnly": True, "classification": classification,
        "ref": {k: v for k, v in a.items() if k not in {"states", "_slots", "_slotsComplete"}},
        "impl": {k: v for k, v in b.items() if k not in {"states", "_slots", "_slotsComplete"}},
        "sharedStates": [{"refState": i, "implState": j} for i, j in shared][:MAX_EXAMPLES],
        "sharedStateCount": len(shared),
        "combinationAssessment": ("matching-slot-catalogs-with-unmatched-combinations"
                                  if classification == "independent-phase-observation"
                                  else "shared-observed-combinations" if shared else "unmatched-observed-combinations"),
        "observedMissingText": [v[:MAX_TEXT] for v in missing[:MAX_EXAMPLES]],
        "observedExtraText": [v[:MAX_TEXT] for v in extra[:MAX_EXAMPLES]],
        "observedMissingTextSha256": [hashlib.sha256(v.encode()).hexdigest() for v in missing[:MAX_EXAMPLES]],
        "observedExtraTextSha256": [hashlib.sha256(v.encode()).hexdigest() for v in extra[:MAX_EXAMPLES]],
        "slotComparisons": slot_rows[:MAX_EXAMPLES], "slotComparisonCount": len(slot_rows),
        "slotIdentity": "comparable" if slots_comparable else "unavailable",
        "missingCount": len(missing), "extraCount": len(extra),
        "timing": "document-local" if a.get("timed") and b.get("timed") else "not-measured",
        "fullCycle": "unknown", "acceptanceEligible": False,
    }
    result["sequence"] = diagnose_sequence(a, b)
    result["nextStep"] = phase_next_step(result)
    return result


def phase_next_step(diagnosis: dict[str, Any]) -> str:
    """Route diagnostic follow-up without changing the canonical text verdict."""
    classification = diagnosis.get("classification")
    sequence = diagnosis.get("sequence", {})
    if sequence.get("review"):
        if sequence["dwell"] == "separate-windows":
            return "Inspect the separated dwell windows. Measure the full transition and return with denser samples."
        return "Inspect the unpaired transition samples. Capture a full cycle to check order and missed intermediate text."
    if classification == "insufficient-evidence":
        return "Recapture complete phase samples and inspect invalid or truncated evidence before attributing a text defect."
    if classification == "same-observed-state":
        return "Inspect the recorded violations and scroll-window text evidence; matching phase samples cover only their observed states."
    if classification == "slot-identity-unavailable":
        return "Establish complete, unique corresponding slot identities and recapture native phase samples; matching global text values cannot establish per-slot content or combination parity."
    if classification == "phase-overlap-with-unmatched-text":
        return "Inspect unmatched text values and visibility, then capture a native loop and return to distinguish missing copy from unsampled phases."
    if classification == "clock-shaped-observation":
        return "Inspect the clock-shaped text and its source, time zone and update cadence; clock-like formatting alone cannot excuse different copy."
    if classification == "independent-phase-observation":
        return "Matching per-slot values do not establish valid combinations; verify title/body pairings and native onset and return with timestamps before attributing unmatched combinations to independent cycles."
    if classification == "phase-dependent-observation":
        return "Capture native onset and return with timestamps for each changing slot and verify observed combinations."
    return "Inspect unmatched rendered text and visibility at the recorded states."

