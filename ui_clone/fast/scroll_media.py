"""Passive video observations at verified fixed screenshot brackets."""

from __future__ import annotations

from typing import Any

from ui_clone.fast import scroll_presence as presence

Record = dict[str, Any]
_SIDES = ("ref", "impl", "repeat")
_ERRORS = (KeyError, TypeError, ValueError, IndexError, OverflowError, AttributeError)
_FIELDS = {
    "paused",
    "seeking",
    "currentTime",
    "readyState",
    "duration",
    "muted",
    "loop",
    "playbackRate",
    "videoWidth",
    "videoHeight",
}


def _media(item: Record) -> Record:
    media = item["media"]
    if not isinstance(media, dict) or set(media) != _FIELDS:
        raise ValueError("missing media fields")
    if (
        any(type(media[key]) is not bool for key in ("paused", "seeking", "muted", "loop"))
        or media["seeking"]
        or type(media["readyState"]) is not int
        or not 2 <= media["readyState"] <= 4
        or any(
            not presence._finite(media[key]) or media[key] < 0
            for key in ("currentTime", "duration")
        )
        or media["duration"] <= 0
        or media["currentTime"] > media["duration"]
        or not presence._finite(media["playbackRate"])
        or media["playbackRate"] <= 0
        or any(
            type(media[key]) is not int or media[key] <= 0 for key in ("videoWidth", "videoHeight")
        )
    ):
        raise ValueError("unready or invalid video sample")
    return media


def _sample(shot: Record, index: int) -> Record:
    before, after = (presence._state(shot[point], index) for point in ("before", "after"))
    if (
        before["tag"] != "video"
        or before["count"] != 1
        or before["ambiguous"]
        or before["replaced"]
        or {k: v for k, v in before.items() if k != "media"}
        != {k: v for k, v in after.items() if k != "media"}
    ):
        raise ValueError("unidentified or unstable video")
    first, last = _media(before), _media(after)
    if any(first[key] != last[key] for key in _FIELDS - {"currentTime"}):
        raise ValueError("video state changed during screenshot")
    if first["paused"]:
        if first["currentTime"] != last["currentTime"]:
            raise ValueError("held video time changed during screenshot")
    elif last["currentTime"] < first["currentTime"]:
        # A loop boundary or seek is not a stable playback bracket.
        raise ValueError("video time moved backwards during screenshot")
    return dict(first, currentTime=[first["currentTime"], last["currentTime"]])


def _observation(values: Record, **extra: Any) -> Record:
    status = (
        "reference-varied"
        if values["ref"] != values["repeat"]
        else ("same" if values["ref"] == values["impl"] else "different")
    )
    return dict(status=status, values=values, **extra)


def compare(shots: dict[str, Record], plan: Record, y: int) -> list[Record]:
    """Observe playback and held offsets; never compare playing media times.

    These rows do not identify the media content, prove rendered frames match,
    or infer what caused a video to pause, play, or seek between samples.
    """
    selectors = [*plan["selectors"], *plan.get("inspect", [])]
    rows: list[Record] = []
    valid: dict[str, Record] = {}
    timing = presence.fixed_timing(shots, plan)
    for side in _SIDES:
        try:
            presence._check(shots[side], plan, y, selectors)
            valid[side] = shots[side]
        except _ERRORS:
            continue
    for index, selector in enumerate(selectors):
        # Ordinary targets do not create media rows. A single video observation
        # is enough to retain a row when another visit lacks that target.
        if not any(
            isinstance(frame, dict)
            and isinstance(frame.get("selectorStates"), list)
            and any(
                isinstance(item, dict)
                and item.get("selector") == selector
                and (item.get("tag") == "video" or "media" in item)
                for item in frame["selectorStates"]
            )
            for shot in shots.values()
            if isinstance(shot, dict)
            for frame in (shot.get("before"), shot.get("after"))
        ):
            continue
        values: Record = dict.fromkeys(_SIDES)
        row: Record = dict(
            selector=selector,
            status="unresolved",
            values=values,
            diagnosticOnly=True,
            acceptanceEligible=False,
            observations={},
        )
        rows.append(row)
        for side, shot in valid.items():
            try:
                values[side] = _sample(shot, index)
            except _ERRORS:
                continue
        if timing["status"] != "within-window" or any(values[s] is None for s in _SIDES):
            row["reason"] = "Missing, unready, seeking, or unstable fixed video bracket."
            continue
        items = {side: shot["before"]["selectorStates"][index] for side, shot in valid.items()}
        if len({(item["tag"], item["textHash"]) for item in items.values()}) != 1:
            row["reason"] = "Tag or text differs across visits."
            continue
        observations = row["observations"]
        observations["playback"] = _observation(
            {side: "paused" if values[side]["paused"] else "playing" for side in _SIDES}
        )
        for field in (
            "loop",
            "muted",
            "playbackRate",
            "readyState",
            "duration",
            "videoWidth",
            "videoHeight",
        ):
            unit = {"duration": "seconds", "videoWidth": "pixels", "videoHeight": "pixels"}.get(
                field
            )
            observations[field] = _observation(
                {side: values[side][field] for side in _SIDES}, **({"unit": unit} if unit else {})
            )
        if all(values[side]["paused"] for side in _SIDES):
            observations["heldTime"] = _observation(
                {side: values[side]["currentTime"][0] for side in _SIDES}, unit="seconds"
            )
        statuses = {observation["status"] for observation in observations.values()}
        row["status"] = (
            "reference-varied"
            if "reference-varied" in statuses
            else "different"
            if "different" in statuses
            else "same"
        )
        row["timeUnit"] = "seconds"
        row["reason"] = (
            "Observed video state only; media content and causal behavior are unverified."
        )
    return rows
