"""Route coverage report: which reference routes does the clone appear to lack?

Fast QA certifies sampled rendered widths of ONE page. A client-routed clone
(for example a Vite preview that serves ``index.html`` for every path) answers
every URL with HTTP 200, so a status check cannot tell a missing route from a
real one. This module compares small rendered fingerprints of the routes the
reference home page links to (depth 1 only) against the same paths in the clone.

Evidence only: it writes ``routes.json`` / ``routes.md``, is never a pass signal,
and never touches ``fast-qa.json``, ``scope.acceptanceEligible`` or any exit
code of ``qa``. Requests are serial with a human-pace delay, public sites only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from ui_clone.fast import recon

DEFAULT_MAX_ROUTES = 12
DEFAULT_WIDTH = 1440
DEFAULT_HEIGHT = 900
ROUTE_DELAY_S = 1.5
SETTLE_MS = 1000
TEXT_TOLERANCE = 0.15
HASH_CHARS = 400

ASSET_EXTENSIONS = frozenset({
    "png", "jpg", "jpeg", "gif", "webp", "avif", "svg", "ico", "bmp", "pdf", "zip", "gz", "tar", "rar", "7z",
    "css", "js", "mjs", "map", "json", "xml", "txt", "mp4", "webm", "mov", "mp3", "wav", "woff", "woff2", "ttf",
    "otf", "eot", "dmg", "exe",
})
# First path segments a polite crawler leaves alone (robots-style common sense).
SKIP_SEGMENTS = frozenset({"admin", "wp-admin", "login", "logout", "cart", "checkout", "account"})
# 404-looking markers, matched as whole words only in a short title or heading (conservative: a long
# sentence that merely mentions "error response" or "not found" is real prose, not an error page).
NOT_FOUND_RE = re.compile(r"\b(404|not found|page not found|file not found|error response)\b", re.IGNORECASE)
NOT_FOUND_MAX_CHARS = 40

CLASSES = ("match", "differs", "clone-fallback", "clone-missing", "reference-unreachable", "unmeasurable")

NOTE = ("evidence only, not a pass: a fingerprint match says the clone renders a similar page at that path, not that "
        "it is faithful; the inventory is limited to links on the reference home page (depth 1)")

INVENTORY_SCRIPT = """(() => JSON.stringify({
  base: location.href,
  links: Array.from(document.querySelectorAll('a[href]')).map(a => ({
    raw: a.getAttribute('href') || '', href: a.href || ''
  }))
}))()"""

FINGERPRINT_SCRIPT = """(() => {
  const norm = s => (s || '').replace(/\\s+/g, ' ').trim();
  const text = norm(document.body ? document.body.innerText : '');
  const head = document.querySelector('h1') || document.querySelector('h2, h3, h4, h5, h6');
  const sample = text.slice(0, __N__);
  let h = 2166136261;
  for (let i = 0; i < sample.length; i++) { h ^= sample.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
  return JSON.stringify({
    path: location.pathname, title: norm(document.title), heading: norm(head ? head.textContent : ''),
    textLen: text.length, links: document.querySelectorAll('a[href]').length,
    hash: h.toString(16), sample: text.slice(0, 80)
  });
})()""".replace("__N__", str(HASH_CHARS))


def _host(netloc: str) -> str:
    host = netloc.lower().rsplit("@", 1)[-1]
    return host[4:] if host.startswith("www.") else host


def normalize_path(path: str) -> str:
    """Trailing slash and empty path normalized; query and hash already dropped."""
    path = path or "/"
    return path.rstrip("/") or "/"


def build_inventory(raw_links: list[dict[str, str]], base_url: str, *, max_routes: int) -> dict[str, Any]:
    """Same-origin internal routes in first-appearance order, with drop accounting."""
    base = urlsplit(base_url)
    skipped: dict[str, int] = {}
    seen: set[str] = set()
    routes: list[str] = []

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    for link in raw_links:
        raw = (link.get("raw") or "").strip()
        href = (link.get("href") or "").strip() or (urljoin(base_url, raw) if raw else "")
        if not raw or raw.startswith("#"):
            skip("fragment-or-empty")
            continue
        parts = urlsplit(href)
        if parts.scheme not in {"http", "https"}:
            skip("non-http-scheme")  # mailto:, tel:, javascript:, ...
            continue
        if _host(parts.netloc) != _host(base.netloc):
            skip("external-or-subdomain")
            continue
        path = normalize_path(parts.path)
        segments = [s for s in path.split("/") if s]
        if segments and segments[0].lower() in SKIP_SEGMENTS:
            skip("polite-skip")
            continue
        last = segments[-1] if segments else ""
        if "." in last and last.rsplit(".", 1)[-1].lower() in ASSET_EXTENSIONS:
            skip("asset-file")
            continue
        if path == "/":
            skip("home")
            continue
        if path in seen:
            skip("duplicate")
            continue
        seen.add(path)
        routes.append(path)
    kept = routes[:max(0, max_routes)]
    return {
        "found": len(routes), "routes": kept, "droppedByCap": len(routes) - len(kept), "skipped": skipped,
        "maxRoutes": max_routes,
    }


def _clean(fp: Any) -> dict[str, Any] | None:
    if not isinstance(fp, dict):
        return None
    return {
        "path": normalize_path(str(fp.get("path") or "/")),
        "title": " ".join(str(fp.get("title") or "").split()),
        "heading": " ".join(str(fp.get("heading") or "").split()),
        "textLen": int(fp.get("textLen") or 0), "links": int(fp.get("links") or 0),
        "hash": str(fp.get("hash") or ""), "sample": str(fp.get("sample") or ""),
    }


def looks_not_found(fp: dict[str, Any]) -> bool:
    return any(len(text) <= NOT_FOUND_MAX_CHARS and NOT_FOUND_RE.search(text) for text in (fp["title"], fp["heading"]))


def _len_close(a: int, b: int) -> bool:
    return abs(a - b) <= TEXT_TOLERANCE * max(a, b)


def same_page(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Home-equality used for fallback detection: title, heading and text hash."""
    return bool(a["title"] == b["title"] and a["heading"] == b["heading"] and a["hash"] == b["hash"])


def classify_route(ref_fp: Any, impl_fp: Any, *, ref_home: Any, impl_home: Any) -> dict[str, Any]:
    """One route's class and detail. Inputs are raw fingerprints (None when the probe failed)."""
    ref = _clean(ref_fp)
    impl = _clean(impl_fp)
    rhome, ihome = _clean(ref_home), _clean(impl_home)
    if ref is None or looks_not_found(ref):
        return {"class": "reference-unreachable", "differs": [],
                "detail": "reference probe failed" if ref is None else "reference page looks like a 404"}
    if impl is None:
        return {"class": "unmeasurable", "differs": [], "detail": "clone probe failed"}
    if looks_not_found(impl):
        return {"class": "clone-missing", "differs": [], "detail": "clone serves a 404-looking page for this route"}
    if rhome and ihome and same_page(impl, ihome) and not same_page(ref, rhome):
        return {"class": "clone-fallback", "differs": [],
                "detail": "clone renders its home page for a path whose reference page differs from the reference home"}
    differs = [name for name in ("path", "title", "heading") if ref[name] != impl[name]]
    if not _len_close(ref["textLen"], impl["textLen"]):
        differs.append("textLen")
    if not differs:
        return {"class": "match", "differs": [], "detail": "title, heading and text length agree"}
    # path-only differences (redirect targets) with equal content are still reported, as differs.
    return {"class": "differs", "differs": differs, "detail": "fingerprint fields differ: " + ", ".join(differs)}


def summary_line(inventoried: int, counts: dict[str, int], dropped_by_cap: int) -> str:
    cap = f" (+{dropped_by_cap} beyond --max-routes)" if dropped_by_cap else ""
    return (f"routes: {inventoried} inventoried{cap}, {counts.get('match', 0)} cloned-looking (match), "
            f"{counts.get('clone-fallback', 0)} clone-fallback, {counts.get('clone-missing', 0)} clone-missing, "
            f"{counts.get('differs', 0)} differs, "
            f"{counts.get('reference-unreachable', 0)} reference-unreachable, {counts.get('unmeasurable', 0)} "
            "unmeasurable (evidence only, not a pass)")


def _probe(browser: Any, url: str) -> dict[str, Any] | None:
    try:
        browser.open(url)
        browser.wait_ms(SETTLE_MS)
        data = browser.eval_json(FINGERPRINT_SCRIPT)
    except (recon.ReconError, RuntimeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def _open_at_width(browser: Any, url: str, width: int) -> None:
    """Launch first, then resize and reload so the first layout uses width."""
    browser.open(url)
    browser.set_viewport(width, DEFAULT_HEIGHT)
    browser.reload()


def run_routes(
    ref_url: str, impl_url: str, ref_browser: Any, impl_browser: Any, *, max_routes: int = DEFAULT_MAX_ROUTES,
    width: int = DEFAULT_WIDTH, sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Probe the reference home links in both sessions (serial, human pace); raises ReconError on setup failure."""
    _open_at_width(ref_browser, ref_url, width)
    _open_at_width(impl_browser, impl_url, width)
    ref_browser.wait_ms(SETTLE_MS)
    inv = ref_browser.eval_json(INVENTORY_SCRIPT)
    if not isinstance(inv, dict) or not isinstance(inv.get("links"), list):
        raise recon.ReconError("reference home inventory eval returned no link list")
    base = str(inv.get("base") or ref_url)
    inventory = build_inventory([x for x in inv["links"] if isinstance(x, dict)], base, max_routes=max_routes)
    ref_home = _probe(ref_browser, ref_url)
    impl_home = _probe(impl_browser, impl_url)
    ref_origin = "{0.scheme}://{0.netloc}".format(urlsplit(base))
    impl_origin = "{0.scheme}://{0.netloc}".format(urlsplit(impl_url))
    rows: list[dict[str, Any]] = []
    for route in inventory["routes"]:
        sleep(ROUTE_DELAY_S)
        ref_fp = _probe(ref_browser, ref_origin + route)
        impl_fp = _probe(impl_browser, impl_origin + route)
        verdict = classify_route(ref_fp, impl_fp, ref_home=ref_home, impl_home=impl_home)
        rows.append({"route": route, **verdict, "reference": _clean(ref_fp), "clone": _clean(impl_fp)})
    counts = {name: sum(1 for r in rows if r["class"] == name) for name in CLASSES}
    return {
        "evidenceOnly": True, "refUrl": ref_url, "implUrl": impl_url, "width": width, "inventory": inventory,
        "home": {"reference": _clean(ref_home), "clone": _clean(impl_home)}, "counts": counts, "routes": rows,
        "summary": summary_line(len(rows), counts, inventory["droppedByCap"]), "note": NOTE,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [f"# Route coverage: {report.get('component', '')}", "", f"{report['summary']}", "", f"_{report['note']}_", "",
             "| route | class | detail |", "| --- | --- | --- |"]
    for row in report["routes"]:
        lines.append(f"| `{row['route']}` | {row['class']} | {row['detail']} |")
    for name in ("clone-missing", "clone-fallback"):
        paths = [f"`{r['route']}`" for r in report["routes"] if r["class"] == name]
        if paths:
            lines += ["", f"{name} ({len(paths)}): " + ", ".join(paths)]
    skipped = report["inventory"]["skipped"]
    if skipped:
        lines += ["", "Skipped links: " + ", ".join(f"{k}={v}" for k, v in sorted(skipped.items()))]
    return "\n".join(lines) + "\n"


def write_report(out_dir: Path, report: dict[str, Any]) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out_dir / "routes.json", out_dir / "routes.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m ui_clone.fast routes")
    parser.add_argument("ref_url")
    parser.add_argument("impl_url")
    parser.add_argument("component")
    parser.add_argument("session")
    parser.add_argument("--ref-root", default="tmp/ref")
    parser.add_argument("--max-routes", type=int, default=DEFAULT_MAX_ROUTES)
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        recon.validate_component(args.component)
        recon.validate_url(args.ref_url)
        recon.validate_url(args.impl_url)
        out_dir = Path(args.ref_root).expanduser().resolve() / args.component
        ref_browser = recon.AgentBrowser(f"{args.session}-ref")
        impl_browser = recon.AgentBrowser(f"{args.session}-impl")
        try:
            report = run_routes(args.ref_url, args.impl_url, ref_browser, impl_browser,
                                max_routes=args.max_routes, width=args.width)
        finally:
            for browser in (ref_browser, impl_browser):
                try:
                    browser.close()
                except (recon.ReconError, RuntimeError, OSError):
                    pass
        report["component"] = args.component
        json_path, md_path = write_report(out_dir, report)
    except (ValueError, recon.ReconError, RuntimeError, OSError) as exc:
        print(f"routes: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote {json_path} and {md_path}")
    print(report["summary"], file=sys.stderr)
    return 0
