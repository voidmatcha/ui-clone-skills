#!/usr/bin/env python3
"""Agent-browser click-state capture with navigation guards."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urlparse

DISCOVERY_JS = r"""(() => {
  const CAP = 25;
  const selectors = [
    "button",
    "a[href]",
    "[role='button']",
    "summary",
    "[aria-expanded]",
    "[data-state]",
    "[onclick]",
    "input[type='checkbox']",
    "input[type='radio']",
    "[tabindex]:not([tabindex='-1'])"
  ];
  const seen = new Set();
  const out = [];
  const esc = (value) => {
    if (window.CSS && CSS.escape) return CSS.escape(value);
    return String(value).replace(/[^a-zA-Z0-9_-]/g, "\\$&");
  };
  const attrValue = (value) => String(value)
    .replace(/\\/g, "\\\\")
    .replace(/"/g, '\\"');
  const unique = (selector, el) => {
    try {
      const matches = document.querySelectorAll(selector);
      return matches.length === 1 && matches[0] === el;
    } catch (error) {
      return false;
    }
  };
  const siblingSegment = (el) => {
    const tag = el.tagName.toLowerCase();
    const cls = typeof el.className === "string"
      ? el.className.trim().split(/\s+/).filter(Boolean).slice(0, 2)
      : [];
    const base = tag + cls.map(c => "." + esc(c)).join("");
    let nth = 1;
    let sibling = el;
    while ((sibling = sibling.previousElementSibling)) {
      if (sibling.tagName === el.tagName) nth++;
    }
    return base + ":nth-of-type(" + nth + ")";
  };
  const cssPath = (el) => {
    if (el.id) {
      const idSelector = "#" + esc(el.id);
      if (unique(idSelector, el)) return idSelector;
    }
    const attrKeys = ["data-testid", "data-test", "data-state", "aria-controls", "aria-label"];
    for (const key of attrKeys) {
      const value = el.getAttribute(key);
      if (value) {
        const attrSelector = el.tagName.toLowerCase() + "[" + key + "=\"" + attrValue(value) + "\"]";
        if (unique(attrSelector, el)) return attrSelector;
      }
    }
    const parts = [];
    let current = el;
    while (current && current.nodeType === Node.ELEMENT_NODE) {
      parts.unshift(siblingSegment(current));
      const selector = parts.join(" > ");
      if (unique(selector, el)) return selector;
      current = current.parentElement;
    }
    return "";
  };
  for (const sel of selectors) {
    let nodes;
    try { nodes = document.querySelectorAll(sel); } catch (e) { continue; }
    for (const el of nodes) {
      if (seen.has(el)) continue;
      seen.add(el);
      const rect = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      if (rect.width < 2 || rect.height < 2 || style.visibility === "hidden" || style.display === "none") {
        continue;
      }
      const selector = cssPath(el);
      if (!selector || !unique(selector, el)) continue;
      const href = el.href || el.getAttribute("href") || "";
      const target = el.getAttribute("target") || "";
      const download = el.hasAttribute("download");
      const expanded = el.getAttribute("aria-expanded");
      const dataState = el.getAttribute("data-state");
      const triggerType = href ? "click-navigation" :
        (expanded !== null || dataState !== null ? "click-toggle" : "click-action");
      out.push({
        id: "",
        name: (el.getAttribute("aria-label") || el.textContent || selector).trim().slice(0, 80),
        selector,
        selectorMatchCount: document.querySelectorAll(selector).length,
        triggerType,
        href,
        target,
        download,
      });
      if (out.length >= CAP) break;
    }
    if (out.length >= CAP) break;
  }
  return { candidates: out, candidatesFound: out.length, candidatesCappedAt: CAP };
})()"""


SNAPSHOT_JS = r"""(() => {
  const cheapHash = (str) => {
    let h = 5381;
    for (let i = 0; i < str.length; i++) h = ((h << 5) + h) + str.charCodeAt(i);
    return h >>> 0;
  };
  const body = document.body || { className: "", outerHTML: "", innerText: "" };
  const html = document.documentElement;
  const visibleSections = [];
  const nodes = document.querySelectorAll("section,[data-section],main > *,dialog,[role='dialog'],[aria-expanded]");
  for (const el of nodes) {
    try {
      const r = el.getBoundingClientRect();
      if (r.bottom > 0 && r.top < window.innerHeight && r.width > 20 && r.height > 10) {
        const id = el.id ? "#" + el.id : "";
        const cls = typeof el.className === "string"
          ? "." + el.className.trim().split(/\s+/).filter(Boolean).slice(0, 2).join(".")
          : "";
        visibleSections.push({
          selector: el.tagName.toLowerCase() + id + cls,
          top: Math.round(r.top),
          height: Math.round(r.height),
          ariaExpanded: el.getAttribute("aria-expanded"),
          dataState: el.getAttribute("data-state")
        });
        if (visibleSections.length >= 30) break;
      }
    } catch (e) {}
  }
  return {
    url: location.href,
    bodyClass: body.className || "",
    htmlClass: html.className || "",
    domHash: cheapHash(html.outerHTML || ""),
    domLength: (html.outerHTML || "").length,
    visibleTextHash: cheapHash((body.innerText || "").slice(0, 5000)),
    visibleSections,
  };
})()"""


def _run_agent(session: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["agent-browser", "--session", session, *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"agent-browser {' '.join(args[:2])} failed for session={session}: {proc.stderr}"
        )
    return proc


def _peel_json(raw: str) -> Any:
    data = json.loads(raw)
    if isinstance(data, dict) and isinstance(data.get("data"), dict) and "result" in data["data"]:
        data = data["data"]["result"]
        if isinstance(data, str):
            data = json.loads(data)
    if isinstance(data, dict) and "result" in data and isinstance(data["result"], dict | str):
        data = data["result"]
        if isinstance(data, str):
            data = json.loads(data)
    return data


def _eval_json(session: str, js: str) -> dict[str, Any]:
    proc = _run_agent(session, "eval", "--json", js)
    data = _peel_json(proc.stdout)
    if not isinstance(data, dict):
        raise RuntimeError(f"agent-browser eval returned non-object payload: {type(data).__name__}")
    return data


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urlparse(url)
    return (parsed.scheme, parsed.hostname or "", parsed.port)


def _without_fragment(url: str) -> str:
    return urldefrag(url).url


def _classify_navigation(ref_url: str, after_url: str) -> str:
    if not after_url:
        return "unknown"
    if _origin(ref_url) != _origin(after_url):
        return "external"
    if _without_fragment(ref_url) != _without_fragment(after_url):
        return "same-origin-navigation"
    if ref_url != after_url:
        return "hash-navigation"
    return "same-page"


def _skip_reason(candidate: dict[str, Any]) -> str | None:
    href = str(candidate.get("href") or "").strip()
    if bool(candidate.get("download")):
        return "download"
    target = str(candidate.get("target") or "").lower()
    if target == "_blank":
        return "new-tab"
    scheme = urlparse(href).scheme.lower()
    if scheme in {"mailto", "tel", "sms", "javascript", "data", "blob", "file"}:
        return f"non-http-scheme:{scheme or 'relative'}"
    return None


def _safe_id(candidate: dict[str, Any], index: int) -> str:
    raw = str(candidate.get("id") or "").strip()
    if raw:
        safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in raw)
        return safe[:40] or f"click-{index}"
    selector = str(candidate.get("selector") or f"click-{index}")
    return hashlib.sha256(selector.encode("utf-8")).hexdigest()[:8]


def _unique_id(candidate: dict[str, Any], index: int, used: set[str]) -> str:
    base = _safe_id(candidate, index)
    candidate_id = base
    selector = str(candidate.get("selector") or "")
    suffix = hashlib.sha256(selector.encode("utf-8")).hexdigest()[:8]
    if candidate_id in used:
        candidate_id = f"{base[:31]}-{suffix}"
    serial = 2
    while candidate_id in used:
        candidate_id = f"{base[:29]}-{suffix}-{serial}"
        serial += 1
    used.add(candidate_id)
    return candidate_id


def _dom_changed(before: dict[str, Any], after: dict[str, Any]) -> tuple[bool, list[str]]:
    signals: list[str] = []
    for key in ("domHash", "domLength", "visibleTextHash", "bodyClass", "htmlClass", "visibleSections"):
        if before.get(key) != after.get(key):
            signals.append(key)
    return bool(signals), signals


def _restore_if_needed(session: str, ref_url: str, after_url: str) -> bool:
    if not after_url or after_url == ref_url:
        return True
    _run_agent(session, "back", check=False)
    _run_agent(session, "wait", "500", check=False)
    current = _run_agent(session, "get", "url", check=False).stdout.strip()
    if _origin(ref_url) != _origin(current) or _without_fragment(ref_url) != _without_fragment(current):
        if _run_agent(session, "open", ref_url, check=False).returncode != 0:
            return False
        if _run_agent(session, "wait", "500", check=False).returncode != 0:
            return False
        current = _run_agent(session, "get", "url", check=False).stdout.strip()
    return _origin(ref_url) == _origin(current) and _without_fragment(ref_url) == _without_fragment(current)


def _navigation_type_for_skip(reason: str) -> str:
    if reason == "download":
        return "download-navigation"
    if reason == "new-tab":
        return "new-tab-navigation"
    if reason.startswith("non-http-scheme:"):
        return "non-http-navigation"
    return "unknown"


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


class _CaptureProgress:
    def __init__(self, outdir: Path) -> None:
        self.outdir = outdir
        self.sessions: set[str] = set()
        self.phase = "discovery-open"
        self.selector: str | None = None
        self.entries: list[dict[str, Any]] = []
        self.records: list[dict[str, Any]] = []
        self.discovery: dict[str, Any] = {}
        self.sampling: dict[str, Any] = {"stoppedEarly": False}
        self.error: dict[str, Any] | None = None

    def run(self, session: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        self.phase = args[0]
        if args[0] == "open":
            # Register before opening: even a timed-out open may create the session.
            self.sessions.add(session)
        result = _run_agent(session, *args, check=check)
        if args[0] == "close" and result.returncode == 0:
            self.sessions.discard(session)
        return result

    def evaluate(self, session: str, js: str, phase: str) -> dict[str, Any]:
        self.phase = phase
        return _eval_json(session, js)

    def persist(self, *, complete: bool = False) -> None:
        status = "complete" if complete else "incomplete"
        manifest: dict[str, Any] = {
            "entries": self.entries, "schemaVersion": 1, "status": status,
            "sampling": self.sampling,
        }
        summary: dict[str, Any] = {
            "checked": complete,
            "status": status,
            "candidatesFound": int(self.discovery.get("candidatesFound") or len(self.discovery.get("candidates") or [])),
            "candidatesProcessed": len(self.records),
            "candidatesCappedAt": int(self.discovery.get("candidatesCappedAt") or 25),
            "externalNavigation": sum(record["navigationType"] == "external" for record in self.records),
            "skippedNavigation": sum(bool(record.get("declaredOnly")) for record in self.records),
            "samePageMutations": sum(bool(record["domMutation"]["changed"]) for record in self.records),
            "sampling": self.sampling,
            "schemaVersion": 1,
        }
        if self.error is not None:
            manifest["error"] = self.error
            summary["error"] = self.error
        _atomic_json(self.outdir / "manifest.json", manifest)
        _atomic_json(self.outdir / "summary.json", summary)

    def fail(self, error: Exception) -> None:
        # Do not serialize subprocess arguments/output (eval source or sensitive URLs).
        self.error = {"phase": self.phase, "selector": self.selector, "type": type(error).__name__}
        print(f"capture-click: incomplete {json.dumps(self.error, ensure_ascii=True)}", file=sys.stderr)


def capture(url: str, base_session: str, ref_dir: Path) -> int:
    if shutil.which("agent-browser") is None:
        print("capture-click: agent-browser not found in PATH", file=sys.stderr)
        return 2
    outdir = ref_dir / "states" / "click"
    outdir.mkdir(parents=True, exist_ok=True)
    progress = _CaptureProgress(outdir)
    complete = False
    try:
        progress.persist()
        _capture(url, base_session, ref_dir, progress)
        complete = True
    except Exception as error:
        progress.fail(error)
    finally:
        for session in sorted(progress.sessions):
            try:
                progress.phase = "cleanup-close"
                result = _run_agent(session, "close", check=False)
                if result.returncode != 0:
                    raise RuntimeError("agent-browser close failed")
            except Exception as error:
                complete = False
                if progress.error is None:
                    progress.fail(error)
        progress.persist(complete=complete)
    return 0 if complete else 2


def _capture(url: str, base_session: str, ref_dir: Path, progress: _CaptureProgress) -> None:
    outdir = progress.outdir

    discovery_session = f"{base_session}-click-discovery"
    progress.run(discovery_session, "open", url)
    progress.run(discovery_session, "wait", "1500")
    discovery = progress.evaluate(discovery_session, DISCOVERY_JS, "discovery-eval")
    progress.discovery = discovery
    candidates = discovery.get("candidates") or []
    if not isinstance(candidates, list):
        candidates = []
    progress.run(discovery_session, "close", check=False)
    progress.persist()

    manifest_entries = progress.entries
    records = progress.records
    mutation_budget = int(os.environ.get("UI_CLONE_CLICK_DISCOVERY_MUTATIONS", "0"))
    if mutation_budget < 0:
        raise ValueError("UI_CLONE_CLICK_DISCOVERY_MUTATIONS must be nonnegative")
    seen_selectors: set[str] = set()
    used_ids: set[str] = set()
    candidate_sample = candidates[: int(discovery.get("candidatesCappedAt") or 25)]
    for index, candidate in enumerate(candidate_sample):
        if not isinstance(candidate, dict):
            continue
        selector = str(candidate.get("selector") or "")
        if not selector or selector in seen_selectors:
            continue
        match_count = candidate.get("selectorMatchCount")
        if match_count is not None and match_count != 1:
            continue
        seen_selectors.add(selector)
        progress.selector = selector
        candidate_id = _unique_id(candidate, index, used_ids)
        skip_reason = _skip_reason(candidate)
        if skip_reason is not None:
            navigation_type = _navigation_type_for_skip(skip_reason)
            record = {
                "id": candidate_id,
                "name": candidate.get("name", ""),
                "selector": selector,
                "triggerType": candidate.get("triggerType") or "click-navigation",
                "href": candidate.get("href") or "",
                "target": candidate.get("target") or "",
                "eventDriver": "agent-browser.click.skipped",
                "navigationType": navigation_type,
                "navigationOnly": True,
                "declaredOnly": True,
                "clickSucceeded": False,
                "guard": {
                    "isolatedSession": True,
                    "session": None,
                    "urlBefore": url,
                    "urlAfter": None,
                    "restored": True,
                    "skippedReason": skip_reason,
                },
                "bodyClassBefore": "",
                "bodyClassAfter": "",
                "htmlClassBefore": "",
                "htmlClassAfter": "",
                "domMutation": {"changed": False, "signals": []},
                "schemaVersion": 1,
            }
            file_name = f"click-{candidate_id}.json"
            _atomic_json(outdir / file_name, record)
            records.append(record)
            manifest_entries.append({
                "id": candidate_id,
                "file": file_name,
                "selector": selector,
                "triggerType": record["triggerType"],
                "navigationType": navigation_type,
                "navigationOnly": True,
                "changedCount": 0,
                "schemaVersion": 1,
            })
            progress.persist()
            continue
        session = f"{base_session}-click-{index}"
        progress.run(session, "open", url)
        progress.run(session, "wait", "1500")
        before = progress.evaluate(session, SNAPSHOT_JS, "candidate-before-snapshot")
        # The initial request can redirect before the control is available.
        before_url = str(before.get("url") or url)
        click_proc = progress.run(session, "click", selector, check=False)
        progress.run(session, "wait", "500", check=False)
        observed_url = progress.run(session, "get", "url", check=False).stdout.strip()
        after = progress.evaluate(session, SNAPSHOT_JS, "candidate-after-snapshot")
        after_url = observed_url or str(after.get("url") or "")
        navigation_type = _classify_navigation(before_url, after_url)
        progress.phase = "candidate-restore"
        restored = bool(after_url) and _restore_if_needed(session, before_url, after_url)
        progress.run(session, "close", check=False)

        navigation_only = navigation_type in {"external", "same-origin-navigation", "hash-navigation"}
        changed, signals = _dom_changed(before, after)
        if navigation_only or not after_url or click_proc.returncode != 0:
            changed = False
            signals = []
        record = {
            "id": candidate_id,
            "name": candidate.get("name", ""),
            "selector": selector,
            "triggerType": candidate.get("triggerType") or "click-action",
            "href": candidate.get("href") or "",
            "target": candidate.get("target") or "",
            "eventDriver": "agent-browser.click",
            "navigationType": navigation_type,
            "navigationOnly": navigation_only,
            "clickSucceeded": click_proc.returncode == 0,
            "guard": {
                "isolatedSession": True,
                "session": session,
                "urlBefore": before_url,
                "urlAfter": after_url,
                "restored": restored,
            },
            "bodyClassBefore": before.get("bodyClass", ""),
            "bodyClassAfter": after.get("bodyClass", ""),
            "htmlClassBefore": before.get("htmlClass", ""),
            "htmlClassAfter": after.get("htmlClass", ""),
            "domMutation": {
                "changed": changed,
                "signals": signals,
                "domHashBefore": before.get("domHash"),
                "domHashAfter": after.get("domHash"),
                "domLengthBefore": before.get("domLength"),
                "domLengthAfter": after.get("domLength"),
            },
            "schemaVersion": 1,
        }
        file_name = f"click-{candidate_id}.json"
        _atomic_json(outdir / file_name, record)
        records.append(record)
        manifest_entries.append({
            "id": candidate_id,
            "file": file_name,
            "selector": selector,
            "triggerType": record["triggerType"],
            "navigationType": navigation_type,
            "navigationOnly": navigation_only,
            "changedCount": 1 if changed else 0,
            "schemaVersion": 1,
        })
        progress.persist()
        if mutation_budget and changed and not navigation_only:
            mutations = sum(bool(record["domMutation"]["changed"]) for record in records)
            if mutations >= mutation_budget and index + 1 < len(candidate_sample):
                progress.sampling = {
                    "stoppedEarly": True,
                    "reason": "same-page-mutation-budget",
                    "requestedMutations": mutation_budget,
                    "observedMutations": mutations,
                    "remainingCandidates": len(candidate_sample) - index - 1,
                }
                progress.persist()
                break

    spec_py = Path(__file__).with_name("state-structure-spec.py")
    if spec_py.is_file():
        progress.phase = "state-structure-spec"
        progress.selector = None
        subprocess.run(["python3", str(spec_py), str(ref_dir)], check=True)

    print(f"capture-click: wrote {len(records)} click candidate(s) to {outdir}/", file=sys.stderr)


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("Usage: capture-click.sh <url> <session> <ref_dir>", file=sys.stderr)
        return 1
    return capture(argv[1], argv[2], Path(argv[3]))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
