"""Bounded diagnostic observations after an unreachable official scroll position."""

from __future__ import annotations

import math
import subprocess
import time
from collections.abc import Callable, Sequence
from typing import Any

MAX_DIAGNOSTIC_POSITIONS = 24
# These positions are read first, so a run that spends its time still spans the page.
SPREAD_POSITIONS = 4
MAX_DIAGNOSTIC_SECONDS = 150.0


def _sampling_order(planned: Sequence[int]) -> list[int]:
    if len(planned) <= SPREAD_POSITIONS:
        return list(planned)
    spread = [planned[i * (len(planned) - 1) // (SPREAD_POSITIONS - 1)] for i in range(SPREAD_POSITIONS)]
    return [*spread, *(offset for offset in planned if offset not in spread)]


def reachable_samples(
    offsets: Sequence[int], *, move: Callable[[int], None],
    positions: Callable[[], tuple[float, float]],
    capture: Callable[[int], dict[str, Any]], already_sampled: Sequence[float] = (),
    initial_landing: tuple[int, float, float] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Compare aligned reached states without adding them to acceptance slices.

    Both drivers must settle at the same coordinate before capture and retain
    that coordinate afterwards. Requested offsets remain explicit even when
    snapping reaches another position. A repeated snap point is captured once.
    Positions left over when the time or the count runs out are listed.
    """
    planned = list(dict.fromkeys(offsets))
    started = clock()
    skipped: list[int] = []
    rows: list[dict[str, Any]] = []
    captured: list[float] = list(already_sampled)
    for offset in _sampling_order(planned):
        if len(rows) >= MAX_DIAGNOSTIC_POSITIONS or (
            len(rows) >= SPREAD_POSITIONS and clock() - started > MAX_DIAGNOSTIC_SECONDS
        ):
            skipped.append(offset)
            continue
        row: dict[str, Any] = {"requestedOffset": offset, "status": "unmeasurable"}
        rows.append(row)
        try:
            move(offset)
            ref, impl = positions()
            row["actualOffsets"] = {"ref": ref if math.isfinite(ref) else None,
                                    "impl": impl if math.isfinite(impl) else None}
            if not all(math.isfinite(x) and x >= 0 for x in (ref, impl)) or abs(ref - impl) > 2:
                row["reason"] = "drivers did not reach comparable coordinates"
                continue
            if initial_landing is not None and offset == initial_landing[0]:
                _, ref_stop, impl_stop = initial_landing
                row["originalOffsets"] = {"ref": ref_stop, "impl": impl_stop}
                if abs(ref - ref_stop) > 2 or abs(impl - impl_stop) > 2:
                    row["reason"] = "scroll position changed since the original landing"
                    continue
            if any(abs(ref - previous) <= 2 for previous in captured):
                row.update(status="duplicate", reason="reached coordinate already sampled")
                continue
            row["captureOffset"] = round(ref)
            comparison = capture(round(ref))
            after = positions()
            row["afterOffsets"] = {"ref": after[0] if math.isfinite(after[0]) else None,
                                   "impl": after[1] if math.isfinite(after[1]) else None}
            if (not all(math.isfinite(x) and x >= 0 and abs(x - initial) <= 2
                        for x, initial in zip(after, (ref, impl), strict=True))
                    or abs(after[0] - after[1]) > 2):
                row.update(reason="scroll position moved during comparison", comparison=comparison)
                continue
            captured.append(ref)
            row.update(status="sampled", comparison=comparison)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            row["reason"] = f"diagnostic observation failed: {exc}"
    rows.sort(key=lambda item: item["requestedOffset"])
    return {"diagnosticOnly": True, "acceptanceEligible": False, "maxSamples": MAX_DIAGNOSTIC_POSITIONS,
            "requestedCount": len(planned), "notSampled": sorted(skipped), "rows": rows}
