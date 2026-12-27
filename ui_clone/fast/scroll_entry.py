"""Replay an operator-reviewed entry button before a settled scroll sweep."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from . import entry_step


def plan(report: Path | None, selector: str, ref: str, impl: str, width: str) -> dict[str, Any]:
    """A saved QA row checks the caller's intent. It cannot authorize a click."""
    if selector and (
        not selector.strip() or selector.lstrip().startswith("-") or len(selector) > 512
    ):
        raise ValueError("invalid entry selector")
    if report is None:
        if not selector:
            return {}
        return {"state": "button", "ref": ref, "impl": impl}
    data = json.loads(report.read_bytes())
    scope = data.get("scope", {})
    if not selector and "entrySelector" not in scope:
        return {}
    if not selector or selector != scope.get("entrySelector"):
        raise ValueError("confirm the reviewed QA entry button with UI_CLONE_ENTRY_SELECTOR")
    if (ref, impl) != (data.get("refUrl"), data.get("implUrl")):
        raise ValueError("scroll URLs differ from entry QA")
    measured = data["widths"][width]
    if str(measured.get("width")) != width:
        raise ValueError("entry QA width does not match the requested viewport")
    attempt = scope.get("artifactRoot")
    if not isinstance(attempt, str) or not attempt.strip():
        raise ValueError("missing QA attempt for entry")
    entries = [row for row in measured["checks"] if row.get("name") == "entry-button"]
    if len(entries) != 1 or entries[0].get("selector") != selector:
        raise ValueError("missing or ambiguous QA entry for this width")
    row = entries[0]
    if row.get("activated") is True and row.get("status") in ("pass", "fail"):
        state = "button"
    elif row.get("activated") is False and row.get("pass") is True and row.get("status") == "pass":
        state = "absent"
    else:
        raise ValueError("QA did not establish an entry state")
    before = row["before"]
    if any(
        before[k]["state"] != state or before[k]["url"] != url
        for k, url in (("ref", ref), ("impl", impl))
    ):
        raise ValueError("entry state or destination differs from QA")
    return {"state": state, "ref": ref, "impl": impl, "attempt": attempt}


def replay(session: str, side: str, folder: Path, selector: str, contract: dict[str, Any]) -> None:
    expected = {"url": contract["ref" if side == "refcal" else side], "state": contract["state"]}
    before = entry_step._state(session, selector)
    # A gate can still be fading in when the page counts as ready.
    deadline = time.monotonic() + entry_step.GATE_LEAVE_S
    while (before != expected and expected["state"] == "button" and before["url"] == expected["url"]
           and time.monotonic() < deadline):
        time.sleep(0.1)
        before = entry_step._state(session, selector)
    if before != expected:
        raise ValueError(f"{side} entry is missing, unsafe, obstructed or on a different URL")
    click = before["state"] == "button"
    if click and not entry_step._activate(session, selector, before["url"], folder):
        raise ValueError(f"{side} entry did not settle on the same page")
    folder.mkdir(exist_ok=True, parents=True)
    receipt = {
        "side": side,
        "selector": selector,
        "before": before,
        "activated": click,
        "state": "absent",
        "attempt": contract.get("attempt"),
    }
    (folder / "entry.json").write_text(json.dumps(receipt, indent=2) + "\n")


def main(args: list[str]) -> int:
    try:
        source, ref, impl, width, *capture = args
        selector = os.environ.get("UI_CLONE_ENTRY_SELECTOR", "")
        contract = plan(Path(source) if source else None, selector, ref, impl, width)
        key = (
            hashlib.sha256(json.dumps([selector, contract], sort_keys=True).encode()).hexdigest()
            if contract
            else ""
        )
        if not capture:
            print(key)
        else:
            stamp, session, side, folder = capture
            if not key or stamp != key or side not in {"ref", "impl", "refcal"}:
                raise ValueError("scroll entry changed during capture")
            replay(session, side, Path(folder), selector, contract)
            print(f"  {side} scroll entry verified ({contract['state']})")
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, AttributeError, TypeError) as exc:
        print(f"UNMEASURABLE: scroll entry verification failed ({exc})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
