"""Focused composite-stage GPU liveness check.

Runs after DOM/GPU compositing and before the full Fast QA sweep. It reuses
recon's surface map and the final-QA live-context matcher, writes one compact
artifact, and fails when a reference WebGL/WebGPU region is backed only by a
dead canvas, 2D canvas, image, or CSS approximation in the implementation.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from ui_clone.fast.qa import load_recon, resolve_intro_settle_ms
from ui_clone.fast.qa_gpu import gpu_liveness, impl_gpu_surfaces
from ui_clone.fast.recon import validate_component


def run_gpu_check(
    impl_url: str,
    component: str,
    session: str,
    *,
    ref_root: Path,
) -> int:
    validate_component(component)
    out_root = ref_root / component
    recon = load_recon(out_root)
    artifact = out_root / "gpu-composite.json"
    if recon is None:
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text(
            json.dumps({"pass": False, "error": "recon.json is missing or unreadable"}, indent=2) + "\n",
            encoding="utf-8",
        )
        return 2

    wrapper = Path(str((recon.get("artifacts") or {}).get("initWrapper") or ""))
    if not wrapper.is_file():
        wrapper = out_root / "init-wrapper.js"
    if not wrapper.is_file():
        artifact.write_text(
            json.dumps({"pass": False, "error": "recon init-wrapper.js is missing"}, indent=2) + "\n",
            encoding="utf-8",
        )
        return 2

    reference = recon.get("gpuSurfaces")
    reference = reference if isinstance(reference, list) else []
    live_reference = [
        row for row in reference
        if isinstance(row, dict) and row.get("contextType") in {"WEBGL1", "WEBGL2", "WEBGPU"}
    ]
    implementation = impl_gpu_surfaces(
        f"{session}-impl-gpu-composite",
        impl_url,
        wrapper,
        resolve_intro_settle_ms(recon),
    )
    rows: list[dict[str, Any]] = []
    if implementation is None:
        rows.append({"selector": None, "pass": False, "reason": "implementation GPU probe failed"})
    else:
        for surface in live_reference:
            ok, reason = gpu_liveness(surface, implementation)
            rows.append(
                {
                    "selector": surface.get("selector"),
                    "contextType": surface.get("contextType"),
                    "pass": ok,
                    "reason": reason,
                }
            )
    passed = all(row.get("pass") is True for row in rows)
    # Keep the stage gate independent of how much recon could identify.
    status = "FAIL" if not passed else "PASS" if live_reference else "NO_TARGETS"
    other_count = len(reference) - len(live_reference)
    payload = {
        "component": component,
        "implUrl": impl_url,
        "status": status,
        "referenceLiveSurfaceCount": len(live_reference),
        "otherReferenceSurfaceCount": other_count,
        "implementationSurfaces": implementation,
        "checks": rows,
        "pass": passed,
    }
    artifact.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if implementation is None:
        detail = "implementation GPU probe failed"
    elif not live_reference:
        detail = "recon identified no WebGL or WebGPU targets"
    else:
        detail = f"{len(rows)} live surface check(s)"
    print(
        f"gpu composite {status}: {detail}; {other_count} other reference entries outside scope; {artifact}"
    )
    return 0 if passed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ui_clone.fast gpu")
    parser.add_argument("impl_url")
    parser.add_argument("component")
    parser.add_argument("session")
    parser.add_argument("--ref-root", default="tmp/ref")
    return parser


def main(argv: list[str] | None = None) -> int:
    parsed = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        return run_gpu_check(
            parsed.impl_url,
            parsed.component,
            parsed.session,
            ref_root=Path(parsed.ref_root),
        )
    except ValueError as exc:
        print(f"gpu: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
