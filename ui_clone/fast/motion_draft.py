"""Make a bounded review list from reference leads without declaring coverage."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

Row = dict[str, Any]


def draft(inventory: Row, motion: Any, surfaces: Any, *, limit: int) -> Row:
    """Rotate through source families so a long list of CSS transitions cannot crowd out a slider."""
    groups: dict[tuple[str, str], Row] = {}
    ignored = 0

    def add(source: str, selector: Any, hint: Any, node: Any = None) -> None:
        nonlocal ignored
        if not isinstance(selector, str) or not selector.strip() or len(selector) >= 384:
            ignored += 1
            return
        row = groups.setdefault((source, selector), {"hints": [], "nodes": set(), "signals": 0})
        row["signals"] += 1
        if type(node) is int:
            row["nodes"].add(node)
        if isinstance(hint, str) and hint and hint[:128] not in row["hints"] and len(row["hints"]) < 6:
            row["hints"].append(hint[:128])

    source = motion if isinstance(motion, dict) else {}
    for family, field in (("gpu", "selector"), ("sliders", "target"), ("scrollTrigger", "trigger"),
                          ("scrollTimelines", "target"), ("waapi", "target"), ("transitions", "target")):
        items = surfaces if family == "gpu" else source.get(family)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    add(family, item.get(field), item.get("property") or item.get("kind")
                        or item.get("animationName") or item.get("driver"))
    observers = source.get("intersectionObservers")
    for observer in observers if isinstance(observers, list) else []:
        if not isinstance(observer, dict):
            continue
        records = observer.get("targetRecords")
        if isinstance(records, list) and records:
            for target in records:
                if isinstance(target, dict):
                    add("intersection", target.get("target"), "check reveal or lazy load", target.get("id"))
        elif isinstance(observer.get("targets"), list):
            for selector in observer["targets"]:
                add("intersection", selector, "check reveal or lazy load")
    listeners = source.get("listeners")
    for event in listeners if isinstance(listeners, list) else []:
        if isinstance(event, dict) and event.get("on") not in ("window", "document"):
            add("listener", event.get("on"), event.get("type"))
    for window in inventory["windows"]:
        for signal in window["signals"]:
            add(window["window"], signal["target"], signal["name"] or signal["kind"], signal["id"])

    queues: dict[str, deque[Row]] = defaultdict(deque)
    for (family, selector), info in groups.items():
        nodes = info.pop("nodes")
        queues[family].append({"source": family, "selector": selector,
                               "distinctObservedNodes": len(nodes) or None, **info})
    candidates: list[Row] = []
    listed: dict[str, Row] = {}
    # An element seen by several sources is one lead: the later sources are noted on it, and the
    # freed places go to elements that would otherwise be left out.
    while any(queues.values()):
        for family, queue in queues.items():
            while queue:
                row = queue.popleft()
                if first := listed.get(row["selector"]):
                    first.setdefault("alsoIn", {})[family] = row["hints"]
                    continue
                if len(candidates) < limit:
                    candidates.append({"id": f"lead-{len(candidates) + 1}"} | row)
                    listed[row["selector"]] = candidates[-1]
                    break
    elements = {selector for _, selector in groups}
    return {
        "schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
        "reference": inventory["reference"], "candidates": candidates,
        "omittedGroups": len(elements) - len(candidates), "missingOrLongSelectors": ignored,
        "windows": {w["window"]: w["status"] for w in inventory["windows"]},
        "review": "Verify each selector, trigger and input path on the reference. A sweep includes load events. "
                  "Record reviewed targets in motion-targets.json. Check other interactions separately.",
    }
