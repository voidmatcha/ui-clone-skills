"""Map declared controls to optional native diagnostics and local source locations."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

Row = dict[str, Any]


def _sources(root: Path | None, snapshot: Any) -> dict[str, list[str]]:
    """Only cite a line if the local file still has the QA fingerprint."""
    files: dict[str, list[str]] = {}
    if (
        root is None
        or not isinstance(snapshot, dict)
        or not isinstance(snapshot.get("files"), dict)
    ):
        return files
    budget = 2_000_000
    root = root.resolve()
    for name, digest in list(snapshot["files"].items())[:1000]:
        rel = Path(name)
        if (
            rel.suffix not in {".ts", ".tsx", ".jsx", ".js", ".css", ".vue", ".svelte"}
            or any(part.startswith(".") for part in rel.parts)
            or rel.is_absolute()
            or any(part in {"dist", "node_modules", "public", "build"} for part in rel.parts)
        ):
            continue
        file = (root / rel).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            continue
        size = file.stat().st_size
        if not 0 < size <= min(budget, 300_000):
            continue
        data = file.read_bytes()
        budget -= size
        if digest == hashlib.sha256(data).hexdigest():
            files[name] = data.decode(errors="replace").splitlines()
    return files


def _locations(files: dict[str, list[str]], selector: str, wheel: bool) -> list[Row]:
    names = re.findall(r"[.#]([a-zA-Z_][\w-]{2,80})", selector)[:3]
    patterns = {"selector": re.compile("|".join(map(re.escape, names)))} if names else {}
    patterns["input"] = re.compile(
        r"\b(?:wheel|scrollTo|scrollTop|scrollY)\b"
        if wheel
        else r":hover|on(?:Mouse|Pointer)(?:Enter|Move)|pointermove|mouseenter"
    )
    patterns["render"] = re.compile(r"requestAnimationFrame|translate3d|uniform[1-4][fi]|fillText")
    locations = []
    for kind, pattern in patterns.items():
        matches = 0
        for name, lines in files.items():
            for i, line in enumerate(lines, 1):
                if pattern.search(line):
                    locations.append({"path": name, "line": i, "match": kind})
                    matches += 1
                    break
            if matches >= 3:
                break
    return locations


def _wheel_options(target: Row, width: int, height: int) -> list[str]:
    inputs = target.get("inputs")
    if (
        not isinstance(inputs, list)
        or not 1 <= len(inputs) <= 9
        or not all(isinstance(i, dict) for i in inputs)
    ):
        return []
    if any(
        set(item)
        - ({"type", "x", "y"} if item.get("type") == "move" else {"type", "deltaX", "deltaY"})
        for item in inputs
    ):
        return []
    pointer = []
    if inputs[0].get("type") == "move":
        x, y = inputs[0].get("x"), inputs[0].get("y")
        if type(x) is not int or type(y) is not int or not (0 <= x < width and 0 <= y < height):
            return []
        pointer = ["--pointer", f"{x},{y}"]
        inputs = inputs[1:]
    if not 1 <= len(inputs) <= 8 or any(
        i.get("type") != "wheel"
        or i.get("deltaX", 0) != 0
        or type(i.get("deltaY")) is not int
        or not 1 <= abs(i["deltaY"]) <= 50000
        for i in inputs
    ):
        return []
    return ["--wheel=" + ",".join(str(i["deltaY"]) for i in inputs), *pointer]


def native_guidance(
    qa: Row, ref_url: str, impl_url: str, ref_dir: Path, impl_root: Path | None
) -> list[Row]:
    """No clicks, no setup script execution, no inferred wheel distance or invented controls."""
    checks: list[Row] = []
    try:
        if (
            qa.get("refUrl") != ref_url
            or qa.get("implUrl") != impl_url
            or qa.get("pass") is not False
        ):
            return []
        for url in (ref_url, impl_url):
            parsed = urlsplit(url)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
                or parsed.username is not None
                or not url.isprintable()
            ):
                return []
            _ = parsed.port
        path = ref_dir / "transition-spec.json"
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
            return []
        raw = path.read_bytes()
        spec = json.loads(raw)
        if spec.get("placeholder") or spec.get("source") == "ui_clone.extraction_artifacts":
            return []
        experience = spec.get("experience", {})
        if experience.get("refUrl") != ref_url:
            return []
        files = _sources(impl_root, qa.get("implementationInputs"))
        for viewport in experience.get("viewports", [])[:8]:
            if not isinstance(viewport, str) or not re.fullmatch(r"\d{1,4}x\d{1,4}", viewport):
                continue
            w, h = map(int, viewport.split("x"))
            width = qa["widths"].get(str(w))
            if (
                not width
                or width.get("pass") is not False
                or not (7 <= w <= 4096 and 7 <= h <= 4096 and w * h <= 4_000_000)
            ):
                continue
            selectors = (width.get("scrollCoverage") or {}).get("uncoveredSelectors") or []
            for target in spec.get("transitions", [])[:64]:
                if not isinstance(target, dict):
                    continue
                wheel = target.get("trigger") == "scroll-input"
                if wheel and (
                    target.get("observed") is not True
                    or any(
                        key in target
                        for key in (
                            "timing",
                            "delayMs",
                            "intervalMs",
                            "inputTimesMs",
                            "inputIntervalMs",
                        )
                    )
                ):
                    continue
                if not wheel and target.get("trigger") != "hover":
                    continue
                selector = target.get("selector") or (selectors[0] if wheel and selectors else None)
                if (
                    not isinstance(selector, str)
                    or not selector.strip()
                    or len(selector) > 4096
                    or not selector.isprintable()
                    or target.get("setupScript")
                ):
                    continue
                options = _wheel_options(target, w, h) if wheel else ["--hover=" + selector]
                if not options:
                    continue
                output = ref_dir / "native-traces" / f"{viewport}-{len(checks)}"
                args = [
                    "python",
                    "-m",
                    "ui_clone.fast",
                    "native-trace",
                    ref_url,
                    impl_url,
                    "--selector=" + selector,
                    "--width",
                    str(w),
                    "--height",
                    str(h),
                    *options,
                    "--out",
                    str(output),
                ]
                checks.append(
                    {
                        "diagnosticOnly": True,
                        "acceptanceEligible": False,
                        "reviewInputs": True,
                        "source": str(path),
                        "specSha256": hashlib.sha256(raw).hexdigest(),
                        "limits": "Review readiness, selector and timing. Inputs are isolated by a full observation window. Script timing and bursts are not replayed. No scripts are executed.",
                        "selector": selector,
                        "trigger": target["trigger"],
                        "command": shlex.join(args),
                        "outputExists": output.exists(),
                        "sourceHints": _locations(files, selector, wheel),
                        "nextStep": (
                            "Verify the wheel schedule and readiness. Compare scrollY with box motion. If endpoints agree, inspect onset, easing and damping at the worst intermediate error."
                            if wheel
                            else "Verify the source hover point and return. For below-fold owners review --align-hover. If the center is covered, review a visible --hover-at x,y on both pages. For transparent DOM over a canvas, inspect the unmasked frame and pointer handler. Check overlay coverage before editing CSS."
                        ),
                    }
                )
                if len(checks) >= 8:
                    return checks
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        return []
    return checks
