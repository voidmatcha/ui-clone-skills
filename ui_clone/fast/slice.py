"""Bounded slice diagnostics using the canonical QA capture path."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from ui_clone import build_stamp
from ui_clone.fast import qa, qa_compare
from ui_clone.impl_inputs import snapshot_impl_inputs


def nonnegative_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a nonnegative integer") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative integer")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ref_url", "impl_url", "component", "session"):
        parser.add_argument(name)
    parser.add_argument("--width", type=nonnegative_integer, required=True)
    parser.add_argument(
        "--offset", type=nonnegative_integer, action="append", required=True,
        help="requested scroll offset; repeat to visit multiple offsets in the supplied order",
    )
    parser.add_argument("--impl-root", type=Path, required=True)
    parser.add_argument("--ref-root", type=Path, default=Path("tmp/ref"))
    return parser


def run_slice(
    ref_url: str, impl_url: str, component: str, session: str, *, width: int,
    offsets: list[int], impl_root: Path, ref_root: Path,
) -> int:
    qa.validate_component(component)
    if type(width) is not int or width <= 0:
        raise ValueError("width must be a positive integer")
    if not offsets or any(type(offset) is not int or offset < 0 for offset in offsets):
        raise ValueError("offsets must be nonnegative integers in visit order")
    if len(set(offsets)) != len(offsets):
        raise ValueError("duplicate offsets require separate attempts to preserve visit artifacts")
    out_root = ref_root / component
    attempt_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
    artifact_root = out_root / "slice-attempts" / attempt_id
    artifact_root.mkdir(parents=True)
    # Keep the ownership prefix, but omit the artifact timestamp from Unix socket names.
    browser_id = uuid4().hex[:12]
    ref_session, impl_session = f"{session}-{browser_id}-ref", f"{session}-{browser_id}-impl"
    checker = build_stamp.checker_stamp()
    inputs = snapshot_impl_inputs(impl_root, (out_root,))
    report: dict[str, Any] = {
        "schemaVersion": 1, "operation": "slice", "component": component,
        "refUrl": ref_url, "implUrl": impl_url, "pass": False,
        "implementationInputs": inputs,
        "scope": {
            "mode": "diagnostic", "acceptanceEligible": False, "wholeCloneCertified": False,
            "requestedWidth": width, "requestedOffsets": list(offsets),
            "artifactRoot": str(artifact_root),
            "omittedChecks": ["page-checks", "full-page-repeated-slices", "full-motion", "routes"],
        },
        "captureProfile": {
            "viewportHeight": qa.DEFAULT_VIEWPORT_HEIGHT,
            "sliceThreshold": qa.DEFAULT_SLICE_THRESHOLD, "ssimThreshold": qa.DEFAULT_SSIM_THRESHOLD,
            "pixelFuzz": qa_compare.PIXEL_FUZZ, "lifecycle": "canonical-run-width",
        },
    }
    qa.NAVIGATION_EVENTS.clear()
    qa.GPU_TOGGLE_LOSSES.clear()
    browser_started = False
    try:
        if inputs.get("error"):
            raise ValueError(f"implementation inputs are unreadable: {inputs['error']}")
        recon = qa.load_recon(out_root)
        blocked_reference = qa.capture_block.blocked_recon_problem(recon)
        if blocked_reference:
            raise ValueError(f"reference capture is blocked: {blocked_reference}")
        settle = qa.resolve_intro_settle_ms(recon)
        report["captureProfile"]["introSettleMs"] = settle
        browser_started = True
        health = qa.run_health(
            ref_session, impl_session, ref_url, impl_url, artifact_root,
            impl_root=impl_root, intro_settle_ms=settle,
        )
        report["health"] = health
        if health.get("pass"):
            measured = qa.run_width(
                ref_session, impl_session, width, ref_url=ref_url, impl_url=impl_url,
                ref_root=artifact_root, recon=recon, intro_settle_ms=settle,
                slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
                source_root=out_root, offsets_override=offsets,
            )
            report["measurement"] = measured
            report["pass"] = measured.get("pass") is True
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        cleanup_errors = []
        owned_sessions = (ref_session, impl_session) if browser_started else ()
        for owned in owned_sessions:
            try:
                closed = qa._run_agent_browser(["agent-browser", "--session", owned, "close"])
                if closed.returncode != 0:
                    detail = (closed.stderr or closed.stdout or "").strip()[:1000]
                    cleanup_errors.append(f"{owned}: close exited {closed.returncode}: {detail}")
            except (OSError, subprocess.SubprocessError) as exc:
                cleanup_errors.append(f"{owned}: {exc}")
        if cleanup_errors:
            report["cleanupErrors"] = cleanup_errors
            report["pass"] = False
        after = snapshot_impl_inputs(impl_root, (out_root,))
        report["implementationInputsUnchanged"] = not inputs.get("error") and inputs == after
        if not report["implementationInputsUnchanged"]:
            report["pass"] = False
            report["implementationInputsAfter"] = after
        report["navigationTimeouts"] = list(qa.NAVIGATION_EVENTS)
        report["gpuToggleLosses"] = list(qa.GPU_TOGGLE_LOSSES)
        if any(event.get("recovery") == "failed" for event in qa.NAVIGATION_EVENTS) or qa.GPU_TOGGLE_LOSSES:
            report["pass"] = False
        report["checker"], report["gradedBy"] = build_stamp.run_stamps(checker)
        receipt = artifact_root / "slice.json"
        receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"slice: {'MATCH' if report['pass'] else 'NOT_MATCHED'} (diagnostic only); {receipt}")
    return 0 if report["pass"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run_slice(
            args.ref_url, args.impl_url, args.component, args.session, width=args.width,
            offsets=args.offset, impl_root=args.impl_root, ref_root=args.ref_root,
        )
    except (OSError, ValueError) as exc:
        print(f"slice: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
