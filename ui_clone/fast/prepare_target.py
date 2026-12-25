"""Prepare one live target for an exploratory capture. Never replay this adaptively in scored QA."""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from ui_clone.fast.entry_survey import target_probe
from ui_clone.fast.recon import AgentBrowser


def prepare(browser: AgentBrowser, selector: str, out: Path, *, dismiss: str | None = None,
            timeout_ms: int = 5000) -> dict[str, Any]:
    """Use one real pointer leave and at most one reviewed negative action, then recheck."""
    if not 1 <= timeout_ms <= 30000 or any(
        not s.strip() or s.startswith("-") or len(s) > 512 for s in [selector, *([dismiss] if dismiss is not None else [])]
    ):
        raise ValueError("expected CSS selectors and a timeout of 1 to 30000 ms")
    out.mkdir(parents=True, exist_ok=False)
    probe = target_probe(selector, dismiss)
    result: dict[str, Any] = {"selector": selector, "dismiss": dismiss, "observations": [], "actions": [],
                              "status": "unresolved", "diagnosticOnly": True, "acceptanceEligible": False}
    rows, actions = result["observations"], result["actions"]
    deadline = time.monotonic() + timeout_ms / 1000
    document = None
    try:
        while True:
            obs = browser.eval_json(probe)
            identity = obs["origin"], obs.pop("url")
            if document is None:
                document = identity
            rows.append(obs)
            if document != identity:
                result["reason"] = "navigation"
                break
            state = obs["state"]
            if len(rows) == 1:
                browser.screenshot(out / "before.png")
            if time.monotonic() >= deadline:
                result["reason"] = "timeout"
                break
            if state == "reachable" and len(rows) > 1 and rows[-2]["state"] == state:
                result["status"] = "reachable"
                result["moving"] = obs["moving"]
                break
            if state == "tooltip" and "pointer-leave" not in actions:
                if browser._run(["mouse", "move", "-100", "-100"]).returncode:
                    raise RuntimeError("pointer move failed")
                actions.append("pointer-leave")
            elif state == "dismiss" and dismiss and "dismiss" not in actions:
                # A screenshot can span a state change. Re-read before the one native action.
                fresh = browser.eval_json(probe)
                if ((fresh.get("origin"), fresh.get("url")) != document or fresh.get("state") != state
                        or fresh.get("label") != obs["label"]):
                    result["reason"] = "control-changed"
                    break
                if browser._run(["click", dismiss]).returncode:
                    raise RuntimeError("dismissal failed")
                actions.append("dismiss")
            elif state in {"offscreen", "disabled", "modal", "unreviewed"} or obs["count"] > 1:
                result["reason"] = state
                break
            time.sleep(0.15)
        browser.screenshot(out / "after.png")
    except (KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        result.update(status="unresolved", reason=type(exc).__name__)
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", help="already open, disposable browser session")
    parser.add_argument("target", help="unique CSS selector to inspect, never activated")
    parser.add_argument("--dismiss", help="reviewed close or decline button inside the obstructing modal")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--timeout-ms", type=int, default=5000)
    args = parser.parse_args()
    try:
        report = prepare(AgentBrowser(args.session, timeout_ms=args.timeout_ms), args.target, args.out,
                         dismiss=args.dismiss, timeout_ms=args.timeout_ms)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(report["status"], args.out / "result.json")
    return 0 if report["status"] == "reachable" else 1


if __name__ == "__main__":
    raise SystemExit(main())
