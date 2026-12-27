"""Motion-check results, checker-limit receipts, and motion coverage for the completion tier.

The motion wrappers (``video-motion-compare.sh``, ``click-state-compare.sh``)
write ``transitions/*-result.txt``. A failing splash or click row may carry a
receipt next to its recording (``checker-limit.json``) that this module writes
from the recording's own artifacts and later re-validates; ``motion_coverage``
reads the result files and receipts and says, per applicable motion family,
whether it passed, failed with or without a validated receipt, or did not run.

Stdlib only: the completion hook imports this module on every Stop.

CLI (called by the wrappers):
    python -m ui_clone.fast.motion_receipts splash <ref-dir> <splash-dir> <wrapper-log> [<impl-lifecycle-summary>]
    python -m ui_clone.fast.motion_receipts click <target-dir> <probe.json> <click-state-result.txt> <target-id> <viewport-label>
    python -m ui_clone.fast.motion_receipts merge-click <prior-result.txt> <click-state-result.txt>
"""
from __future__ import annotations

import calendar
import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from ui_clone.fast import checker_limits as cl
from ui_clone.fast import scroll_input
from ui_clone.impl_inputs import implementation_files

RECEIPT_NAME = "checker-limit.json"
VERDICT_NAME = "network-probe-verdict.json"

CLICK_RESULT_RE = re.compile(
    r"^(?P<icon>❌|⚠️)\s+(?P<target>.+?)\s+(?P<status>divergence|UNMEASURABLE)"
    r"\s+\[(?P<viewport>single|[0-9]+x[0-9]+)\]",
    re.MULTILINE,
)
CLICK_SETUP_RE = re.compile(
    r"^⚠️\s+(?:UNMEASURABLE:|requested click target ids were not found:).*$",
    re.MULTILINE,
)
TRAJECTORY_FAIL_RE = re.compile(
    r"^\|\s*([0-9]+(?:\.[0-9]+)?)%\s*\|[^\n]*(?:❌|⚠️|ERROR)", re.MULTILINE)
TRAJECTORY_UNSTABLE_RE = re.compile(r"^⚪ (\d+) sample point\(s\) unmeasurable", re.MULTILINE)
TRAJECTORY_SUMMARY_FAIL_RE = re.compile(r"^❌ \d+/\d+ sample point\(s\) exceeded ceiling", re.MULTILINE)
VIDEO_RESULT_RE = re.compile(
    r"^❌\s+(?P<target>Splash / intro|Scroll-driven motion)\s+"
    r"(?P<status>divergence|UNMEASURABLE|produced no measurement rows|did not converge)\b",
    re.MULTILINE,
)
HOVER_RESULT_RE = re.compile(
    r"^(?:❌|⚠️)\s+(?P<target>.+?)\s+"
    r"(?P<status>divergence(?:-after-retry|-after-clean-reference-self)?|"
    r"unmeasurable(?:-after-retry)?)\s+\[(?P<viewport>single|[0-9]+x[0-9]+)\]",
    re.MULTILINE,
)
HOVER_DECLARED_GAP_RE = re.compile(
    r"^INCOMPLETE: declared hover selector has no measured run, known-skip, or fallback verdict: (?P<selector>.+)$",
    re.MULTILINE,
)
MOTION_SETUP_RE = re.compile(
    r"^(?:❌|⚠️)\s+(?:UNMEASURABLE:|motion evidence is|hover expected|"
    r"fallback probe returned status|fallback session cleanup failed|presence-probe session cleanup failed)"
    r".*$|^INCOMPLETE: (?:declared hover coverage snapshot is unavailable|"
    r"no selected hover target was measured and fallback verified none;.*)$",
    re.MULTILINE,
)
_VIDEO_SENTINEL = "# video-motion-compare: COMPLETE"
_FPS_RE = re.compile(r"FPS:\s*(\d+)")
_ARC_FAIL_RE = re.compile(
    r"arc\(cal\): ref (?P<ref>\d+) impl (?P<impl>\d+) refcal (?P<refcal>\d+) frames.*?"
    r"impl-vs-nearer-ref delta (?P<delta>\d+).*?tol (?P<tol>\d+)\s*\n"
    r"\s*❌ arc\(cal\)",
    re.DOTALL,
)


def safe_name(target_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", target_id)


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def default_impl_lifecycle(ref_dir: Path) -> Path:
    """Where fast recon of the clone writes its lifecycle summary (``<ref-root>/../impl-recon/<component>-impl``)."""
    return ref_dir.parent.parent / "impl-recon" / f"{ref_dir.name}-impl" / "load-lifecycle-summary.json"


def mode_section(text: str, heading: str) -> str:
    """The wrapper text of one ``## <heading>`` block, up to the next ``## ``/``### `` heading."""
    match = re.search(rf"^## {re.escape(heading)}.*?$", text, re.MULTILINE)
    if not match:
        return ""
    rest = text[match.end():]
    end = re.search(r"^#{2,3} ", rest, re.MULTILINE)
    return rest[: end.start()] if end else rest


def click_section(text: str, target_id: str, viewport: str = "single") -> str:
    """The wrapper text of one click target-run (matched by its ``id:`` header and viewport label)."""
    for match in re.finditer(r"^## .*\[(?P<vp>[^\]]+)\] — id: (?P<id>.+)$", text, re.MULTILINE):
        if match.group("id").strip() == target_id and match.group("vp") == viewport:
            rest = text[match.end():]
            end = re.search(r"^#{2,3} ", rest, re.MULTILINE)
            return rest[: end.start()] if end else rest
    return ""


_ROW_HEADER_RE = re.compile(r"^## .*\[(?P<vp>[^\]]+)\] — id: (?P<id>.+)$", re.MULTILINE)
_ROW_VERDICT_RE = re.compile(
    r"^(?:✅|⚠️|❌)\s+(?P<id>.+?)\s+(?P<word>clean|divergence|UNMEASURABLE)\s+\[(?P<vp>[^\]]+)\]", re.MULTILINE)
_CLICK_SUMMARY_RE = re.compile(r"^(?:✅ all \d+ click target-run|❌ \d+/\d+ click target-run)", re.MULTILINE)
_ROW_STAMP_RE = re.compile(r"^# row generated: (?P<ts>\S+)$", re.MULTILINE)
_FILE_STAMP_RE = re.compile(r"^# generated: (?P<ts>\S+)$", re.MULTILINE)


def _epoch(stamp: str | None) -> float | None:
    """Seconds since the epoch of a wrapper stamp (``YYYY-MM-DDTHH:MM:SSZ``, UTC); None when unreadable."""
    try:
        return float(calendar.timegm(time.strptime(stamp or "", "%Y-%m-%dT%H:%M:%SZ")))
    except ValueError:
        return None


def click_rows(text: str) -> list[dict[str, Any]]:
    """Each click target-run in a ``click-state-result.txt``: its key, verdict word, text and stamp.

    A row runs from its ``## ... — id:`` header to the next ``##``/``###`` heading or the closing summary;
    only a row with its own verdict line (``clean``, ``divergence`` or ``UNMEASURABLE``) is complete.
    """
    summary = _CLICK_SUMMARY_RE.search(text)
    limit = summary.start() if summary else len(text)
    headers = list(_ROW_HEADER_RE.finditer(text, 0, limit))
    rows: list[dict[str, Any]] = []
    for header in headers:
        rest = text[header.end():limit]
        end = re.search(r"^#{2,3} ", rest, re.MULTILINE)
        body = text[header.start(): header.end() + (end.start() if end else len(rest))]
        target, viewport = header.group("id").strip(), header.group("vp")
        verdict = next((m for m in _ROW_VERDICT_RE.finditer(body)
                        if m.group("id").strip() == target and m.group("vp") == viewport), None)
        stamp = _ROW_STAMP_RE.search(body)
        rows.append({"id": target, "viewport": viewport, "text": body, "start": header.start(),
                     "word": verdict.group("word") if verdict else None,
                     "stamp": stamp.group("ts") if stamp else None})
    return rows


def merge_click_result(prior: str, current: str) -> tuple[str, dict[str, int]] | None:
    """The finished ``current`` result plus the complete rows of ``prior`` that it did not rerun.

    A scoped rerun (``CLICK_TARGET_IDS`` or ``VIEWPORTS``) rewrites the result file, so the targets it
    skipped would otherwise vanish from the completion tier. A retained row keeps its own generation
    time (``# row generated:``, else the prior file's ``# generated:``), so the stale-row rule in
    ``_click_status`` still sees how old it is. Returns None for a ``current`` without its closing
    summary: an unfinished run stays unfinished. The summary and counts cover every row.
    """
    summary = _CLICK_SUMMARY_RE.search(current)
    if summary is None:
        return None
    now = click_rows(current)
    ran = {(row["id"], row["viewport"]) for row in now}
    file_stamp = _FILE_STAMP_RE.search(prior)
    retained: list[str] = []
    verdicts = [row["word"] for row in now]
    for row in click_rows(prior):
        if row["word"] is None or (row["id"], row["viewport"]) in ran:
            continue
        text = row["text"].rstrip("\n")
        if row["stamp"] is None and file_stamp:
            first, _, rest = text.partition("\n")
            text = f"{first}\n# row generated: {file_stamp.group('ts')}" + (f"\n{rest}" if rest else "")
        retained.append(text)
        verdicts.append(row["word"])
    counts = {"retained": len(retained), "total": len(verdicts), "fail": verdicts.count("divergence"),
              "unmeasurable": verdicts.count("UNMEASURABLE")}
    if not retained:
        return current, counts
    incomplete = re.search(r"discovery incomplete=(\d+)", current[summary.start():])
    discovery = int(incomplete.group(1)) if incomplete else 0
    if counts["fail"] == 0 and counts["unmeasurable"] == 0 and discovery == 0:
        closing = f"✅ all {counts['total']} click target-run(s) within SSIM threshold"
    else:
        closing = (f"❌ {counts['fail']}/{counts['total']} click target-run(s) diverged, "
                   f"{counts['unmeasurable']}/{counts['total']} UNMEASURABLE; discovery incomplete={discovery}")
    body = current[:summary.start()].rstrip("\n")
    note = f"# merged: {len(retained)} row(s) retained from earlier invocation(s); each keeps its own generation time"
    lines = body.split("\n")
    at = next((i + 1 for i, line in enumerate(lines) if line.startswith("# target ids:")), min(1, len(lines)))
    lines.insert(at, note)
    merged = "\n".join(lines) + "\n\n### retained rows from earlier invocations (not rerun here)\n\n" \
        + "\n\n".join(retained) + f"\n\n\n{closing}\n"
    return merged, counts


# --- receipt writers -----------------------------------------------------------


def _write_receipt(directory: Path, limit: dict[str, Any] | None, bound: Path, extra: dict[str, Any]) -> Path | None:
    path = directory / RECEIPT_NAME
    path.unlink(missing_ok=True)  # a rerun must never inherit the previous run's receipt
    sha = _sha256(bound)
    if limit is None or sha is None:
        return None
    path.write_text(json.dumps({**limit, **extra, "boundFile": bound.name, "boundSha256": sha}, indent=2) + "\n",
                    encoding="utf-8")
    return path


def write_splash_receipt(
    ref_dir: Path, splash_dir: Path, wrapper_text: str, impl_lifecycle: Path | None = None,
) -> Path | None:
    """Write ``checker-limit.json`` next to the splash recording when load latency explains its failure."""
    impl_lifecycle = impl_lifecycle or default_impl_lifecycle(ref_dir)
    limit = cl.splash_load_latency_limit(ref_dir, impl_lifecycle, splash_dir, wrapper_text)
    wrapper_evidence = splash_dir / "checker-limit-wrapper.txt"
    if limit is not None:
        wrapper_evidence.write_text(wrapper_text, encoding="utf-8")
    evidence = {
        "wrapper": wrapper_evidence, "refLifecycle": ref_dir / "load-lifecycle-summary.json", "implLifecycle": impl_lifecycle,
        "refNavigation": splash_dir / "splash-navigation-ref.txt",
        "implNavigation": splash_dir / "splash-navigation-impl.txt",
    }
    return _write_receipt(splash_dir, limit, splash_dir / "result.txt",
                          {"row": "splash", "evidence": _evidence_bindings(evidence)})


def click_failing_frames(result_text: str, wrapper_text: str) -> dict[str, Any] | None:
    fails = [int(m.group(1)) for m in cl._FAIL_ROW_RE.finditer(result_text)]
    fps = _FPS_RE.search(wrapper_text) or _FPS_RE.search(result_text)
    if not fails or not fps or int(fps.group(1)) <= 0:
        return None
    span = (max(fails) - min(fails) + 1) * 1000.0 / int(fps.group(1))
    return {"count": len(fails), "spanMs": round(span, 1)}


def click_arc_failure(wrapper_text: str) -> dict[str, Any] | None:
    """The calibrated arc verdict a click row failed on, in frames and milliseconds; None when the arc did not fail."""
    match = _ARC_FAIL_RE.search(wrapper_text)
    fps = _FPS_RE.search(wrapper_text)
    if not match or not fps or int(fps.group(1)) <= 0:
        return None
    rate = int(fps.group(1))
    delta = int(match.group("delta"))
    return {"refFrames": int(match.group("ref")), "implFrames": int(match.group("impl")),
            "refcalFrames": int(match.group("refcal")), "deltaFrames": delta, "tolFrames": int(match.group("tol")),
            "deltaMs": round(delta * 1000.0 / rate, 1)}


def write_click_receipt(target_dir: Path, probe: Any, wrapper_text: str) -> Path | None:
    """Write ``checker-limit.json`` next to a failing click recording when the first-fetch probe explains it.

    Either way it records ``network-probe-verdict.json`` (which condition held or failed), so a row left
    without a receipt says why.
    """
    result_text = _read_text(target_dir / "result.txt") or ""
    limit = None
    frames = click_failing_frames(result_text, wrapper_text)
    receipt = cl.network_latency_receipt(probe, frames)
    if receipt is not None:
        limit = {"reason": cl.REASON_NETWORK_LATENCY, "receipt": receipt}
    verdict = cl.network_probe_verdict(probe, frames, click_arc_failure(wrapper_text))
    (target_dir / VERDICT_NAME).unlink(missing_ok=True)
    sha = _sha256(target_dir / "result.txt")
    if sha is not None:
        (target_dir / VERDICT_NAME).write_text(
            json.dumps({**verdict, "boundFile": "result.txt", "boundSha256": sha}, indent=2) + "\n", encoding="utf-8")
    wrapper_evidence = target_dir / "checker-limit-wrapper.txt"
    if limit is not None:
        wrapper_evidence.write_text(wrapper_text, encoding="utf-8")
    return _write_receipt(target_dir, limit, target_dir / "result.txt",
                          {"row": "click",
                           "evidence": _evidence_bindings({"networkProbe": target_dir / "network-probe.json",
                                                           "wrapper": wrapper_evidence})})


def read_probe_verdict(directory: Path) -> dict[str, Any] | None:
    """The stored network-probe verdict next to a recording, or None when absent, edited, or stale."""
    stored = _json(directory / VERDICT_NAME)
    if not isinstance(stored, dict) or stored.get("boundFile") != "result.txt":
        return None
    if _sha256(directory / "result.txt") != stored.get("boundSha256"):
        return None
    return stored


def probe_verdict_text(verdict: dict[str, Any] | None) -> str:
    """One clause saying why the network probe did not explain a click row ('' when it did or there is none)."""
    if not verdict or verdict.get("explained"):
        return ""
    text = f"network-probe: {verdict.get('failedCondition')} — {verdict.get('detail')}"
    arc, versus = verdict.get("arcFailure"), verdict.get("arcVsFetch")
    if isinstance(arc, dict) and isinstance(versus, dict):
        text += (f"; row failed on its arc verdict (clone {arc.get('implFrames')} vs reference {arc.get('refFrames')} frames, "
                 f"delta {versus.get('arcDeltaMs')} ms; slowest reference fetch {versus.get('slowestRefFetchMs')} ms "
                 f"plus slack {versus.get('fetchPlusSlackMs')} ms)")
    return text


def _evidence_bindings(paths: dict[str, Path]) -> dict[str, Any]:
    return {name: {"path": str(path.resolve()), "sha256": _sha256(path)} for name, path in paths.items()}


def read_receipt(directory: Path, reason: str) -> dict[str, Any] | None:
    """Validated limit stored next to a recording, or None when absent, edited, stale, or of another reason."""
    try:
        stored = json.loads((directory / RECEIPT_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(stored, dict) or stored.get("reason") != reason or not cl.validate_limit(stored):
        return None
    bound = stored.get("boundFile")
    if bound != "result.txt" or _sha256(directory / bound) != stored.get("boundSha256"):
        return None
    evidence = stored.get("evidence")
    paths: dict[str, Path] = {}
    if evidence is not None:
        if not isinstance(evidence, dict):
            return None
        for name, entry in evidence.items():
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not entry.get("sha256"):
                return None
            path = Path(entry["path"])
            if _sha256(path) != entry["sha256"]:
                return None
            paths[name] = path
    if reason == cl.REASON_LOAD_LATENCY:
        if directory.name != "splash" or len(directory.parents) < 3:
            return None
        ref_dir = directory.parents[2]
        impl = paths.get("implLifecycle", default_impl_lifecycle(ref_dir))
        wrapper = mode_section(_read_text(ref_dir / "transitions/video-motion-result.txt") or "", "Splash / intro")
        # New receipts keep the measured section for callers that write before the wrapper finishes.
        wrapper = wrapper or (_read_text(paths["wrapper"]) if "wrapper" in paths else "") or ""
        recomputed = cl.splash_load_latency_limit(ref_dir, impl, directory, wrapper)
    elif reason == cl.REASON_NETWORK_LATENCY:
        click_wrapper = _read_text(paths["wrapper"]) if "wrapper" in paths else None
        if click_wrapper is None:
            transitions = next((p for p in directory.parents if p.name == "transitions"), None)
            if transitions is not None:
                text = _read_text(transitions / "click-state-result.txt") or ""
                viewport = "single" if directory.parent.name == "click-state" else directory.parent.name
                click_wrapper = next((row["text"] for row in click_rows(text)
                                      if safe_name(row["id"]) == directory.name and row["viewport"] == viewport), None)
        if not isinstance(click_wrapper, str):
            return None
        probe_path = paths.get("networkProbe", directory / "network-probe.json")
        frames = click_failing_frames(_read_text(directory / "result.txt") or "", click_wrapper)
        receipt = cl.network_latency_receipt(_json(probe_path), frames)
        recomputed = {"reason": reason, "receipt": receipt} if receipt is not None else None
    else:
        return None
    if recomputed != {"reason": reason, "receipt": stored["receipt"]}:
        return None
    return recomputed


# --- coverage --------------------------------------------------------------------

FAMILIES = ("splash", "scroll", "click", "hover")


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def applicable_families(ref_dir: Path) -> dict[str, str]:
    """Motion families the recorded evidence says apply, each with its basis. Evidence only; a family with
    a result file is evaluated whether or not this lists it."""
    found: dict[str, str] = {}
    motion = _json(ref_dir / "motion.json")
    if isinstance(motion, dict):
        lifecycle = motion.get("loadLifecycle")
        if isinstance(lifecycle, dict):
            if lifecycle.get("status") == "partial":
                found["splash"] = "lifecycle window ended while overlays were visible"
            elif lifecycle.get("hasTransientOverlay") is True:
                found["splash"] = "motion.json loadLifecycle.hasTransientOverlay"
        if any(isinstance(motion.get(key), list) and motion[key] for key in ("scrollTrigger", "scrollTimelines")) \
                or motion.get("lenis"):
            found["scroll"] = "motion.json scroll-driven signals"
    spec = _json(ref_dir / "transition-spec.json")
    transitions = spec.get("transitions") if isinstance(spec, dict) else None
    for item in transitions if isinstance(transitions, list) else []:
        trigger = item.get("trigger") if isinstance(item, dict) else None
        if trigger == "scroll-input":
            found["scroll"] = "transition-spec.json declares observed real-input scroll"
        if isinstance(trigger, str):
            for family in ("click", "hover"):
                if re.match(rf"^{family}($|[- :])", trigger):
                    found.setdefault(family, "transition-spec.json declares a trigger")
    manifest = _json(ref_dir / "states" / "click" / "manifest.json")
    entries = manifest.get("entries") if isinstance(manifest, dict) else None
    if isinstance(entries, list) and any(
        isinstance(e, dict) and e.get("navigationOnly") is not True and (e.get("changedCount") or 0) > 0
        for e in entries
    ):
        found.setdefault("click", "states/click/manifest.json observed a same-page mutation")
    return found


def _family(status: str, detail: str = "", **extra: Any) -> dict[str, Any]:
    return {"status": status, "detail": detail, **extra}


def _splash_status(ref_dir: Path, text: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    section = mode_section(text, "Splash / intro")
    if not section:
        return _family("not-run", "no Splash / intro section in video-motion-result.txt"), [], \
            ["motion splash: no Splash / intro section in video-motion-result.txt"]
    match = VIDEO_RESULT_RE.search(section)
    if not match:
        if "✅ Splash / intro clean" in section:
            return _family("pass"), [], []
        return _family("incomplete", "no verdict line"), [], ["motion splash: no verdict line in the splash section"]
    if match.group("status") != "divergence":
        return _family("unmeasurable", match.group("status")), [], [f"motion splash: {match.group('status')}"]
    limit = read_receipt(ref_dir / "transitions" / "video-motion" / "splash", cl.REASON_LOAD_LATENCY)
    if limit is None:
        return _family("fail", "divergence without a validated receipt"), [], ["motion splash: divergence without a validated receipt"]
    return _family("limit", cl.REASON_LOAD_LATENCY), [{"row": "motion:splash", **limit}], []


_SCROLL_PASS_MARKERS = (
    "✅ Scroll-driven motion clean",
    "✅ structural motion trajectory passed",
    "✅ target-local scroll state-machine trajectory passed",
)


def _scroll_status(ref_dir: Path, text: str) -> tuple[dict[str, Any], list[str]]:
    """Scroll verdict from the mode's own lines; the wrapper's closing summary counts other modes too."""
    section = mode_section(text, "Scroll-driven motion")
    lines = section.splitlines()
    structural_closeout = not section and "✅ structural motion trajectory passed" in text
    if not section and not structural_closeout:
        return _family("not-run", "no Scroll-driven motion section in video-motion-result.txt"), \
            ["motion scroll: no Scroll-driven motion section in video-motion-result.txt"]
    problems: list[str] = []
    if any(line.startswith("❌ Scroll-driven motion") for line in lines):
        problems.append("motion scroll: failing or unmeasurable scroll row")
    elif not structural_closeout and not any(line.startswith(marker) for line in lines for marker in _SCROLL_PASS_MARKERS):
        problems.append("motion scroll: no verdict line in the scroll section")
    if any(line.startswith("❌ trajectory pre-filter") for line in mode_section(
            text, "pre-filter: settled-position trajectory probe").splitlines()):
        problems.append("motion scroll: trajectory pre-filter failed or was unmeasurable")
    trajectory = _read_text(ref_dir / "transitions" / "trajectory-result.txt") or ""
    if TRAJECTORY_FAIL_RE.search(trajectory) or TRAJECTORY_SUMMARY_FAIL_RE.search(trajectory):
        problems.append("motion scroll: trajectory sample exceeded the AE ceiling")
    unstable = TRAJECTORY_UNSTABLE_RE.search(trajectory)
    if unstable and not problems:
        unjudged = f"motion scroll: the reference differs from itself at {unstable[1]} trajectory position(s)"
        return _family("incomplete", unjudged), [unjudged]
    try:
        if scroll_input.declarations(ref_dir / "transition-spec.json"):
            state, detail = scroll_input.coverage(ref_dir / "transition-spec.json", ref_dir / "transitions/video-motion")
            if state != "pass":
                issues = [f"motion scroll: {item}" for item in detail]
                return _family(state, "; ".join(detail)), problems + issues
    except (OSError, ValueError, KeyError, TypeError) as error:
        return _family("incomplete", str(error)), problems + [f"motion scroll: {error}"]
    if problems == ["motion scroll: failing or unmeasurable scroll row"] and not any(
            line.startswith("❌ Scroll-driven motion") and "UNMEASURABLE" not in line for line in lines):
        return _family("unmeasurable", "the scroll recording was unmeasurable"), ["motion scroll: the scroll recording was unmeasurable"]
    if problems:
        return _family("fail", "; ".join(problems)), problems
    return _family("pass"), []


def _video_motion(ref_dir: Path, applicable: dict[str, str]) -> dict[str, tuple[dict[str, Any], list[dict[str, Any]], list[str]]]:
    path = ref_dir / "transitions" / "video-motion-result.txt"
    text = _read_text(path)
    out: dict[str, tuple[dict[str, Any], list[dict[str, Any]], list[str]]] = {}
    wanted = [f for f in ("splash", "scroll") if f in applicable or (text and mode_section(
        text, "Splash / intro" if f == "splash" else "Scroll-driven motion"))]
    for family in wanted:
        if text is None:
            detail = "video-motion-result.txt is missing"
            if family == "splash" and applicable.get(family) == "lifecycle window ended while overlays were visible":
                detail = applicable[family]
            out[family] = (_family("not-run", detail), [], [f"motion {family}: video-motion-compare has not run ({detail})"])
            continue
        if _VIDEO_SENTINEL not in text.splitlines():
            out[family] = (_family("incomplete", "completion sentinel is missing"), [],
                           [f"motion {family}: video-motion-result.txt has no completion sentinel"])
            continue
        if family == "splash":
            out[family] = _splash_status(ref_dir, text)
        else:
            status, problems = _scroll_status(ref_dir, text)
            out[family] = (status, [], problems)
    return out


def _click_status(
    ref_dir: Path, applicable: dict[str, str], not_before: float | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]] | None:
    path = ref_dir / "transitions" / "click-state-result.txt"
    text = _read_text(path)
    if text is None:
        if "click" in applicable:
            return _family("not-run", "click-state-result.txt is missing"), [], ["motion click: click-state-compare has not run"]
        return None
    problems: list[str] = []
    limits: list[dict[str, Any]] = []
    stale: set[tuple[str, str]] = set()
    diverged = unmeasurable = other = False
    for row in click_rows(text):
        written = _epoch(row["stamp"])
        # A row carries the time it was measured, so a row kept from an earlier invocation is judged by
        # its own age, not by the (newer) file it was merged into.
        if not_before is not None and written is not None and written < math.floor(not_before):
            stale.add((row["id"], row["viewport"]))
            problems.append(f"motion click {row['id']}: result row is older than the implementation it covers")
    seen: set[tuple[str, str, str]] = set()
    for match in CLICK_RESULT_RE.finditer(text):
        target, status, viewport = match.group("target"), match.group("status"), match.group("viewport")
        if (target, status, viewport) in seen or (target, viewport) in stale:
            continue
        seen.add((target, status, viewport))
        if status == "divergence":
            directory = ref_dir / "transitions" / "click-state"
            if viewport != "single":
                directory /= viewport
            limit = read_receipt(directory / safe_name(target), cl.REASON_NETWORK_LATENCY)
            if limit is not None:
                limits.append({"row": f"motion:click:{target}", **limit})
                continue
            why = probe_verdict_text(read_probe_verdict(directory / safe_name(target)))
            problems.append(f"motion click {target}: divergence without a validated receipt" + (f" ({why})" if why else ""))
            diverged = True
        else:
            unmeasurable = True
            problems.append(f"motion click {target}: UNMEASURABLE")
    for line in dict.fromkeys(CLICK_SETUP_RE.findall(text)):
        problems.append(f"motion click: {line.strip()[:120]}")
        if line.startswith("⚠️ UNMEASURABLE:"):
            unmeasurable = True
        else:
            other = True
    lines = [line for line in text.splitlines() if line.startswith(("✅ all ", "❌ ", "✅ no click-*"))]
    if not lines:
        return _family("incomplete", "no final verdict line (the run did not finish)"), limits, \
            problems + ["motion click: click-state-result.txt has no final verdict line (the run did not finish)"]
    if "discovery incomplete=1" in lines[-1]:
        problems.append("motion click: click discovery was incomplete")
        other = True
    if problems:
        # Only a measured divergence (or a missing target / unfinished discovery) is a failure; rows that
        # could not be measured are reported as such, and a row older than the implementation as stale.
        status = "fail" if diverged or other else "unmeasurable" if unmeasurable else "stale"
        return _family(status, "; ".join(problems[:3]), covered=len(limits)), limits, problems
    return _family("limit" if limits else "pass", cl.REASON_NETWORK_LATENCY if limits else ""), limits, []


def _hover_status(ref_dir: Path, applicable: dict[str, str]) -> tuple[dict[str, Any], list[str]] | None:
    text = _read_text(ref_dir / "transitions" / "hover-state-result.txt")
    if text is None:
        if "hover" in applicable:
            return _family("not-run", "hover-state-result.txt is missing"), ["motion hover: hover-state-compare has not run"]
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    closing = lines[-1] if lines else ""
    complete = closing.startswith(("✅ all ", "✅ no hover", "✅ fallback probe verified", "INCOMPLETE")) \
        or re.match(r"^(?:❌|⚠️) \d+/\d+ hover target-run", closing) \
        or (closing.startswith("❌ ") and not HOVER_RESULT_RE.match(closing))
    cap = re.search(r"^# cap: .*?kept (\d+) of (\d+)", text, re.MULTILINE)
    sampled: dict[str, Any] = {"sampled": {"kept": int(cap.group(1)), "total": int(cap.group(2))}} if cap else {}
    if not complete:
        return _family("incomplete", "no final verdict line (the run did not finish)", **sampled), \
            ["motion hover: hover-state-result.txt has no final verdict line (the run did not finish)"]
    rows = list(HOVER_RESULT_RE.finditer(text))
    gaps = list(HOVER_DECLARED_GAP_RE.finditer(text))
    setup = list(dict.fromkeys(MOTION_SETUP_RE.findall(text)))
    problems = [f"motion hover {m.group('target')}: {m.group('status')}" for m in rows]
    problems += [f"motion hover {m.group('selector')}: declared selector has no verdict" for m in gaps]
    problems += [f"motion hover: {line.strip()[:120]}" for line in setup]
    if closing.startswith("❌ fallback probe FAILED") or closing.startswith("INCOMPLETE"):
        problems.append(f"motion hover: {closing}")
    elif closing.startswith("❌ ") and not problems:
        problems.append(f"motion hover: {closing}")
    elif closing.startswith("⚠️ ") and not problems:
        setup.append("⚠️ UNMEASURABLE: hover closing verdict reports unmeasurable targets")
        problems.append(f"motion hover: {closing}")
    problems = list(dict.fromkeys(problems))
    if problems:
        # Rows that could not be measured are named unmeasurable, not failed; a measured divergence, a
        # declared selector with no verdict, or any other setup problem keeps the family at fail.
        unmeasured_only = not gaps and not closing.startswith(("❌ fallback", "INCOMPLETE", "❌ ")) and all(m.group("status").startswith("unmeasurable") for m in rows) \
            and all(line.lstrip("❌⚠️ ").startswith("UNMEASURABLE:") for line in setup)
        return _family("unmeasurable" if unmeasured_only else "fail", "; ".join(problems[:3]), **sampled), problems
    return _family("pass", **sampled), []


RESULT_FILES = {"splash": "video-motion-result.txt", "scroll": "video-motion-result.txt",
                "click": "click-state-result.txt", "hover": "hover-state-result.txt"}


def newest_impl_mtime(impl_root: Path | None) -> float | None:
    """Modification time of the newest implementation input (source, assets, config); None when unreadable."""
    if impl_root is None or not impl_root.is_dir():
        return None
    try:
        files = implementation_files(impl_root)
    except (OSError, RuntimeError):
        return None
    newest: float | None = None
    for path in files:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if newest is None or mtime > newest:
            newest = mtime
    return newest


def _mark_stale(
    ref_dir: Path, not_before: float, families: dict[str, dict[str, Any]],
    limits: list[dict[str, Any]], unresolved: list[str], revalidation: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Demote families whose result file was written before ``not_before`` (the newest implementation input).

    A result recorded against an older implementation says nothing about this one, so it neither
    passes nor carries a limit. Required families stay unresolved until rerun;
    old optional results are excluded from current coverage.
    """
    for family, state in list(families.items()):
        path = ref_dir / "transitions" / RESULT_FILES[family]
        stamp = _FILE_STAMP_RE.search(_read_text(path) or "")
        written = _epoch(stamp.group("ts")) if stamp else None
        try:
            if written is None:
                written = path.stat().st_mtime
        except OSError:
            continue
        if written >= math.floor(not_before) and state.get("status") != "stale":
            continue
        prefix = f"motion {family}"
        if not state.get("applicable"):
            # Optional old runs cannot certify the current clone, or expand its obligations.
            previous = state
            if family == "click" and state["status"] == "stale":
                historical = _click_status(ref_dir, {})
                if historical is not None:
                    previous = historical[0]
            revalidation.append({
                "family": family, "status": "revalidation-needed", "applicable": False,
                "previousStatus": previous["status"], "previousDetail": previous.get("detail", ""),
                "reason": "result file or retained rows are older than the implementation they cover",
                "resultFile": state["resultFile"],
                **({"sampled": state["sampled"]} if "sampled" in state else {}),
            })
            del families[family]
            unresolved = [item for item in unresolved if not item.startswith(prefix)]
            limits = [limit for limit in limits if not str(limit.get("row", "")).startswith(f"motion:{family}")]
            continue
        state["status"] = "stale"
        state["detail"] = "result file is older than the implementation it covers"
        unresolved = [item for item in unresolved if not item.startswith(prefix)]
        unresolved.append(f"motion {family}: result file is older than the implementation it covers")
        limits = [limit for limit in limits if not str(limit.get("row", "")).startswith(f"motion:{family}")]
        state.pop("covered", None)
    return limits, unresolved


def motion_coverage(ref_dir: Path, *, not_before: float | None = None) -> dict[str, Any]:
    """What the motion checks say about ``ref_dir`` right now.

    ``unresolved``: applicable or evaluated motion checks that did not run, did
    not finish, were unmeasurable, or failed without a validated receipt.
    ``limits``: failing rows covered by a validated receipt. ``evaluated``:
    families with a result file or an applicability basis. No motion evidence
    at all means ``evaluated`` is empty and the tier is Fast QA only.
    ``not_before``: result files written earlier than this time (the newest
    implementation input) are ``stale`` and unresolved when applicable, otherwise
    excluded from coverage so optional runs cannot certify the current clone.
    ``revalidationNeeded`` retains those exclusions and their historical outcome;
    it is disclosure, not an additional acceptance obligation.
    """
    applicable = applicable_families(ref_dir)
    families: dict[str, dict[str, Any]] = {}
    limits: list[dict[str, Any]] = []
    unresolved: list[str] = []
    revalidation: list[dict[str, Any]] = []
    for family, (status, found, problems) in _video_motion(ref_dir, applicable).items():
        families[family] = status
        limits += found
        unresolved += problems
    click = _click_status(ref_dir, applicable, not_before)
    if click:
        families["click"] = click[0]
        limits += click[1]
        unresolved += click[2]
    hover = _hover_status(ref_dir, applicable)
    if hover:
        families["hover"] = hover[0]
        unresolved += hover[1]
    for family in FAMILIES:
        if family in families:
            families[family]["applicable"] = family in applicable
            families[family]["resultFile"] = f"transitions/{RESULT_FILES[family]}"
    if not_before is not None:
        limits, unresolved = _mark_stale(ref_dir, not_before, families, limits, unresolved, revalidation)
    unresolved = list(dict.fromkeys(unresolved))
    text = coverage_text(families)
    if revalidation:
        text += "; excluded stale evidence — revalidation needed: " + "; ".join(
            f"{row['family']} (previous {row['previousStatus']}"
            + (f": {row['previousDetail']}" if row["previousDetail"] else "")
            + f"; {row['resultFile']})" for row in revalidation
        )
    return {"families": families, "limits": limits, "unresolved": unresolved,
            "evaluated": sorted(families), "text": text, "revalidationNeeded": revalidation}


def final_completion(report: dict[str, Any], ref_dir: Path, impl_root: Path | None = None) -> dict[str, Any]:
    """The completion tier from the Fast QA rows and the motion artifacts as they are now.

    Every consumer (the stored report, the repair plan, ``default_done``, the teardown) derives
    the tier here, from ``report``'s rows and the current ``transitions/*-result.txt`` files, never
    from a label stored earlier: Fast QA usually finishes before the motion checks, so its own
    stored block can describe older motion files. A motion result older than the newest
    implementation input is stale and cannot keep a limit tier or a pass. The implementation root
    follows the hook priority: environment override, recorded marker, explicit root, report root,
    then the project convention.
    """
    inputs = report.get("implementationInputs")
    recorded = inputs.get("root") if isinstance(inputs, dict) else None
    project_root = ref_dir.parents[2] if len(ref_dir.parents) > 2 else ref_dir.parent
    env_root = os.environ.get("UI_CLONE_IMPL_ROOT")
    marker = (_read_text(ref_dir / ".default-done-impl-root") or "").strip()
    if env_root and Path(env_root).expanduser().is_dir():
        root = Path(env_root).expanduser()
    elif marker:
        root = Path(marker).expanduser()
        if not root.is_absolute():
            root = project_root / root
    elif impl_root is not None:
        root = impl_root
    elif isinstance(recorded, str):
        root = Path(recorded)
    else:
        root = project_root / "impl"
    return cl.with_motion(cl.completion_tier(report), motion_coverage(ref_dir, not_before=newest_impl_mtime(root)))


def coverage_text(families: dict[str, dict[str, Any]]) -> str:
    if not families:
        return "Fast QA only; no applicable motion check was evaluated"
    parts = []
    for name in FAMILIES:
        if name not in families:
            continue
        part = f"{name} {families[name]['status']}"
        sampled = families[name].get("sampled")
        if isinstance(sampled, dict):
            part += f", sampled {sampled['kept']} of {sampled['total']}"
        parts.append(part)
    return "Fast QA plus motion checks (" + ", ".join(parts) + ")"


# --- CLI ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if args[:1] == ["splash"] and len(args) in (4, 5):
            ref_dir, splash_dir = Path(args[1]), Path(args[2])
            wrapper = _read_text(Path(args[3])) or ""
            section = mode_section(wrapper, "Splash / intro") or wrapper
            impl_lifecycle = Path(args[4]) if len(args) == 5 else None
            written = write_splash_receipt(ref_dir, splash_dir, section, impl_lifecycle)
            if written is None:
                why = cl.splash_load_latency_failure(
                    ref_dir, impl_lifecycle or default_impl_lifecycle(ref_dir), splash_dir, section)
                print("checker-limit receipt: none (failure not explained" + (f"; {why}" if why else "") + ")")
                return 0
        elif args[:1] == ["merge-click"] and len(args) == 3:
            prior, current = _read_text(Path(args[1])), _read_text(Path(args[2]))
            merged = merge_click_result(prior or "", current or "") if current else None
            if merged is None:
                print("click result merge: none (no finished run to merge into)")
                return 0
            if merged[0] != current:
                Path(args[2]).write_text(merged[0], encoding="utf-8")
            counts = merged[1]
            print(f"merged: retained={counts['retained']} total={counts['total']} "
                  f"fail={counts['fail']} unmeasurable={counts['unmeasurable']}")
            return 0
        elif args[:1] == ["click"] and len(args) == 6:
            wrapper = _read_text(Path(args[3])) or ""
            written = write_click_receipt(Path(args[1]), _json(Path(args[2])), click_section(wrapper, args[4], args[5]))
            if written is None:
                why = probe_verdict_text(read_probe_verdict(Path(args[1])))
                print("checker-limit receipt: none (failure not explained" + (f"; {why}" if why else "") + ")")
                return 0
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except OSError as exc:
        print(f"motion_receipts: {exc}", file=sys.stderr)
        return 2
    print(f"checker-limit receipt: {written}" if written else "checker-limit receipt: none (failure not explained)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
