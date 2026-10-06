"""Source-level randomness comparison: reference intervals versus clone intervals.

Pixel statistics cannot judge pages that re-randomize on every load, but the
random primitives and their literal ranges in the source are deterministic. This
module normalizes each primitive into a record (kind, interval, context key,
file, line), then compares reference and clone as multisets of intervals.

It is evidence only: ``ranges-covered`` says the same random intervals exist
somewhere in the clone source, never that they drive the same behavior, and it
never changes a pass flag or an exit code.

Tolerance: two intervals match when both bounds differ by at most
``REL_TOLERANCE`` (5%) x the wider interval's width plus ``ABS_EPSILON``.
Authors round and re-tune literals (+-15 versus +-16 shifts each bound 1 on a
width-30 range, 3.3%: the same intent), while neighbouring but different
ranges must stay apart: real Aardvark data has +-33 versus +-40 (7 on width 80,
8.75%), which a 10% tolerance wrongly merged. ``ABS_EPSILON`` keeps tiny ranges
(0..1, 0.4..1.1) from demanding exact float equality.
"""
from __future__ import annotations

import bisect
import os
import re
from pathlib import Path
from typing import Any

REL_TOLERANCE = 0.05
ABS_EPSILON = 0.05
# Fewer parseable reference intervals than this, or a smaller parseable share of
# all reference primitives, is too little data to call coverage either way.
MIN_PARSEABLE_REF = 2
MIN_PARSE_RATIO = 0.5
# Cap on listed records per side so a vendor bundle cannot bloat the report.
MAX_LISTED = 50
MAX_RECORDS = 2000

RANDOM_PRIMITIVES = re.compile(
    r"Math\.random\s*\(|gsap\.utils\.random\s*\(|crypto\.getRandomValues|(?<![\w.$])random\s*\(",
)
_NUM = r"-?(?:\d+(?:\.\d*)?|\.\d+)"
_GSAP_ARGS = re.compile(rf"random\s*\(\s*({_NUM})\s*,\s*({_NUM})\s*(?:,\s*{_NUM}\s*)?(?:,\s*(?:true|false)\s*)?\)")
_CENTERED = re.compile(rf"Math\.random\s*\(\s*\)\s*-\s*({_NUM})\s*\)\s*\*\s*({_NUM})(?![\w.$(\[])(?!\s*[*/])")
_SCALED = re.compile(
    rf"Math\.random\s*\(\s*\)\s*\*\s*({_NUM})(?![\w.$(\[])(?!\s*[*/])(?:\s*([+-])\s*({_NUM})(?![\w.$(\[])(?!\s*[*/]))?"
)
_PAREN_SCALE = re.compile(rf"\s*\)\s*\*\s*({_NUM})(?![\w.$(\[])(?!\s*[*/])")
_BARE = re.compile(r"Math\.random\s*\(\s*\)\s*(?=[,;)\]}]|$)")
_BARE_CENTER = re.compile(rf"Math\.random\s*\(\s*\)\s*-\s*({_NUM})(?![\w.$(\[])(?!\s*[*/])")
_ROUNDED = re.compile(r"Math\.(?:round|floor|ceil)\s*\(\s*$")
_ROUND_TAIL = re.compile(r"Math\.(?:round|floor|ceil)\s*\(\s*$")
_KEY_PROP = re.compile(r"""([A-Za-z_$][\w$]*)\s*:\s*["'(\s]*$""")
_KEY_ASSIGN = re.compile(r"""([A-Za-z_$][\w$]*)\s*=\s*[(\s]*$""")
_KEY_CSSVAR = re.compile(r"""setProperty\s*\(\s*["']([^"']+)["']\s*,\s*[(\s]*$""")
_CONTEXT_ALIASES = {"rotate": "rotation", "r": "rotation", "xpercent": "x", "ypercent": "y", "yoffset": "y",
                    "xoffset": "x", "opacity": "opacity", "autoalpha": "opacity"}
_CONTEXT_SUBSTRINGS = ("rotat", "scale", "delay", "duration", "opacity", "stagger")
_WINDOW = 160
# Selector strings near a primitive: querySelector(All) and gsap target arguments.
_SELECTOR_CALL = re.compile(
    r"""(?:querySelector(?:All)?|gsap\.(?:to|from|fromTo|set|quickTo|utils\.toArray|utils\.selector))"""
    r"""\s*\(\s*(["'`])((?:(?!\1)[^\\\n]){1,200})\1""")
_SEL_TOKEN = re.compile(r"""\[\s*([A-Za-z_][\w:-]*)|(?<![\w-])([.#])(-?[A-Za-z_][\w-]*)""")
_SCAN = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`|[{}]""", re.S)
_CALL_HEAD = re.compile(
    r"""(?<![\w$])(?:[\w$]+\??\.)*(?:set|to|from|fromTo)\s*\(\s*([^,(){}]+?|"[^"]*"|'[^']*')\s*$""")
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_RECEIVER = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\??\.")
_ARG_IDENT = re.compile(r"\(\s*([A-Za-z_$][\w$]*)\s*[,)]")
_ALIAS = re.compile(r"^\s*([A-Za-z_$][\w$]*)\s*$")
RESOLVE_DEPTH = 3
MAX_SCOPE_LEVELS = 8
MAX_SCOPE_CHARS = 600_000
_DEFINITION_CHARS = 400

Interval = tuple[float, float]


def context_key(prefix: str) -> str | None:
    """Property being randomized, from the text just before the primitive."""
    prefix = _ROUND_TAIL.sub("", prefix.rsplit("\n", 1)[-1][-_WINDOW:])
    for pattern in (_KEY_CSSVAR, _KEY_PROP, _KEY_ASSIGN):
        found = pattern.search(prefix)
        if found:
            raw = found.group(1).lstrip("-_$").lower()
            if raw in _CONTEXT_ALIASES:
                return _CONTEXT_ALIASES[raw]
            for needle in _CONTEXT_SUBSTRINGS:
                if needle in raw:
                    return "rotation" if needle == "rotat" else needle
            return raw or None
    return None


def _ordered(a: float, b: float) -> Interval:
    return (min(a, b), max(a, b))


def parse_interval(text: str, pos: int) -> tuple[str, Interval | None, float | None]:
    """Kind, interval (None when not literal) and step for the primitive at ``pos``."""
    head = text[pos:pos + _WINDOW]
    before = text[max(0, pos - 40):pos]
    if head.startswith("crypto.getRandomValues"):
        return "crypto.getRandomValues", None, None
    if head.startswith("Math.random"):
        rounded = _ROUNDED.search(before) is not None
        kind = "Math.round(Math.random)" if rounded else "Math.random"
        paren = before.rstrip().endswith("(") and not rounded
        found = _SCALED.match(head)
        if found:
            span = float(found.group(1))
            offset = 0.0
            if found.group(2):
                offset = float(found.group(3)) * (1 if found.group(2) == "+" else -1)
            lo, hi = offset, span + offset
            scale = _PAREN_SCALE.match(head, found.end()) if paren else None
            if scale:
                factor = float(scale.group(1))
                lo, hi = lo * factor, hi * factor
            return kind, _ordered(lo, hi), None
        found = _CENTERED.match(head)
        if found and paren:
            centre, factor = float(found.group(1)), float(found.group(2))
            return kind, _ordered(-centre * factor, (1 - centre) * factor), None
        found = _BARE_CENTER.match(head)
        if found and not paren:
            centre = float(found.group(1))
            return kind, _ordered(-centre, 1 - centre), None
        if _BARE.match(head):
            return kind, (0.0, 1.0), None
        return kind, None, None
    kind = "gsap.utils.random" if head.startswith("gsap.utils.random") else "random"
    found = _GSAP_ARGS.match(head[head.index("random"):])
    if not found:
        return kind, None, None
    step = re.match(rf"random\s*\(\s*{_NUM}\s*,\s*{_NUM}\s*,\s*({_NUM})", head[head.index("random"):])
    return kind, _ordered(float(found.group(1)), float(found.group(2))), float(step.group(1)) if step else None


def selector_tokens(selector: str) -> list[str]:
    """Attribute names, class names and ids of a CSS selector; empty when it has none (tag-only, dynamic)."""
    if "${" in selector:
        return []
    return [m.group(1) or m.group(3) for m in _SEL_TOKEN.finditer(selector)]


class _BlockIndex:
    """Brace-matched block structure of one source text (string and comment aware)."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.opens: list[int] = []
        self.closes: list[int] = []
        self.parents: list[int] = []
        self.open_of_close: dict[int, int] = {}
        stack: list[int] = []
        for match in _SCAN.finditer(text):
            ch = match.group()
            if ch == "{":
                self.parents.append(stack[-1] if stack else -1)
                self.opens.append(match.start())
                self.closes.append(len(text))
                stack.append(len(self.opens) - 1)
            elif ch == "}" and stack:
                idx = stack.pop()
                self.closes[idx] = match.start()
                self.open_of_close[match.start()] = self.opens[idx]

    def enclosing(self, pos: int) -> list[int]:
        """Indexes of blocks containing ``pos``, innermost first."""
        idx = bisect.bisect_left(self.opens, pos) - 1
        while idx >= 0 and self.closes[idx] <= pos:
            idx = self.parents[idx]
        out: list[int] = []
        while idx >= 0:
            out.append(idx)
            idx = self.parents[idx]
        return out


def _call_target(index: _BlockIndex, open_pos: int) -> str | None:
    """First argument of the gsap-style call whose object argument opens at ``open_pos``."""
    text, j = index.text, open_pos
    for _ in range(3):  # fromTo(target, {from}, {to}): hop over earlier sibling objects
        k = j
        while k > 0 and text[k - 1].isspace():
            k -= 1
        if k == 0 or text[k - 1] != ",":
            return None
        k -= 1
        while k > 0 and text[k - 1].isspace():
            k -= 1
        if k > 0 and text[k - 1] == "}" and (k - 1) in index.open_of_close:
            j = index.open_of_close[k - 1]
            continue
        found = _CALL_HEAD.search(text[max(0, k - 300):k])
        return found.group(1).strip() if found else None
    return None


def _definition(index: _BlockIndex, scopes: list[int], name: str) -> str | None:
    """Right-hand side of ``const|let|var name = ...`` in the innermost enclosing block that defines it."""
    pattern = re.compile(rf"(?<![\w$.])(?:const|let|var)\s+{re.escape(name)}\s*=(?!=)\s*")
    for idx in scopes[:MAX_SCOPE_LEVELS]:
        lo, hi = index.opens[idx], index.closes[idx]
        if hi - lo > MAX_SCOPE_CHARS:
            continue
        found = pattern.search(index.text, lo, hi)
        if found:
            return index.text[found.end():found.end() + _DEFINITION_CHARS].split(";", 1)[0]
    return None


def _query_selectors(expr: str) -> list[str]:
    return [m.group(2).strip() for m in _SELECTOR_CALL.finditer(expr) if selector_tokens(m.group(2))]


def resolve_target_selectors(index: _BlockIndex, pos: int) -> list[str]:
    """Selectors that locate the element targeted by the gsap call enclosing ``pos`` (empty when unresolved)."""
    scopes = index.enclosing(pos)
    arg: str | None = None
    for idx in scopes[:MAX_SCOPE_LEVELS]:
        arg = _call_target(index, index.opens[idx])
        if arg:
            break
    if not arg:
        return []
    if arg[0] in "\"'":
        return [arg[1:-1]] if selector_tokens(arg[1:-1]) else []
    first = _IDENT.match(arg)
    if not first:
        return []
    found: list[str] = []
    visited: set[str] = set()
    queue = [(first.group(), 0)]
    while queue:
        name, depth = queue.pop(0)
        if name in visited or depth > RESOLVE_DEPTH:
            continue
        visited.add(name)
        expr = _definition(index, scopes, name)
        if expr is None:
            continue
        found.extend(s for s in _query_selectors(expr) if s not in found)
        queue.extend((m.group(1), depth + 1) for pat in (_RECEIVER, _ARG_IDENT, _ALIAS) for m in pat.finditer(expr))
    return found


def selector_in_dom(selector: str, dom_text: str) -> bool:
    """True when any token of ``selector`` occurs in the captured DOM text (conservative: a hit anywhere counts)."""
    for token in selector_tokens(selector):
        if re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", dom_text):
            return True
    return False


def primitives_in_text(text: str, rel_file: str) -> list[dict[str, Any]]:
    """One normalized record per randomness primitive in ``text``."""
    newlines = [m.start() for m in re.finditer("\n", text)]
    index: _BlockIndex | None = None
    records: list[dict[str, Any]] = []
    for match in RANDOM_PRIMITIVES.finditer(text):
        kind, interval, step = parse_interval(text, match.start())
        record: dict[str, Any] = {
            "file": rel_file, "line": bisect.bisect_left(newlines, match.start()) + 1, "kind": kind,
            "interval": [round(interval[0], 6), round(interval[1], 6)] if interval else None,
            "context": context_key(text[max(0, match.start() - _WINDOW):match.start()]) if interval else None,
        }
        if step is not None:
            record["step"] = step
        if interval:
            index = index or _BlockIndex(text)
            record["targetSelectors"] = resolve_target_selectors(index, match.start())
        records.append(record)
    return records


def collect_primitives(root: Path | None, *, suffixes: tuple[str, ...], skip_dirs: set[str],
                       max_files: int, max_bytes: int) -> list[dict[str, Any]]:
    """Walk ``root`` like the source scanner and return primitive records."""
    if root is None or not root.is_dir():
        return []
    records: list[dict[str, Any]] = []
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if scanned >= max_files:
                break
            if path.suffix not in suffixes:
                continue
            try:
                if path.stat().st_size > max_bytes:
                    continue
                text = path.read_text(errors="ignore")
            except OSError:
                continue
            scanned += 1
            records.extend(primitives_in_text(text, str(path.relative_to(root))))
            if len(records) >= MAX_RECORDS:
                return records[:MAX_RECORDS]
    return records


def intervals_match(a: list[float], b: list[float]) -> bool:
    tol = REL_TOLERANCE * max(a[1] - a[0], b[1] - b[0]) + ABS_EPSILON
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def _brief(record: dict[str, Any]) -> dict[str, Any]:
    return {k: record[k] for k in ("file", "line", "kind", "interval", "context") if k in record}


def _annotate_route_gated(record: dict[str, Any], dom_text: str | None) -> dict[str, Any]:
    """Brief record plus a route-gate verdict from the selectors that locate the randomized element.

    ``routeGatedLikely`` is set only when the resolved target selectors are non-empty and every one is
    absent from the captured DOM; ``routeGateReason`` says why a record was left unmarked.
    """
    brief = _brief(record)
    if dom_text is None or "targetSelectors" not in record:
        return brief
    selectors = record["targetSelectors"]
    if not selectors:
        brief["routeGateReason"] = "unresolved-target"
    elif any(selector_in_dom(sel, dom_text) for sel in selectors):
        brief["routeGateReason"] = "target-present-in-dom"
    else:
        brief.update({"routeGatedLikely": True, "absentSelectors": list(selectors),
                      "routeGateReason": "target-selectors-absent"})
    return brief


def compare_records(ref: list[dict[str, Any]], impl: list[dict[str, Any]], *, impl_scanned: bool = True,
                    dom_text: str | None = None) -> dict[str, Any]:
    """Compare reference and clone primitives; deterministic, evidence only."""
    ref_p = [r for r in ref if r.get("interval")]
    impl_p = [r for r in impl if r.get("interval")]
    matched: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    ref_only: list[dict[str, Any]] = []
    used: set[int] = set()  # clone records consumed one-to-one (multiset view)
    for record in ref_p:
        hits = [(i, c) for i, c in enumerate(impl_p) if intervals_match(record["interval"], c["interval"])]
        same_ctx = [h for h in hits if record.get("context") and h[1].get("context") == record["context"]]
        pool = same_ctx or hits
        if not pool:
            ref_only.append(record)
            continue
        free = [h for h in pool if h[0] not in used]
        used.add((free or pool)[0][0])
        matched.append((record, (free or pool)[0][1], "context" if same_ctx else "interval"))
    covered_impl = {id(c) for _, c, _ in matched}
    impl_only = [c for c in impl_p if not any(
        intervals_match(c["interval"], r["interval"]) for r in ref_p) and id(c) not in covered_impl]
    ref_ratio = len(ref_p) / len(ref) if ref else 0.0
    impl_ratio = len(impl_p) / len(impl) if impl else 0.0
    coverage = (len(ref_p) - len(ref_only)) / len(ref_p) if ref_p else 0.0
    reason: str | None = None
    if not ref:
        status, reason = "unparseable", "no-reference-primitives"
    elif not impl_scanned:
        status, reason = "unparseable", "no-impl-root"
    elif len(ref_p) < MIN_PARSEABLE_REF or ref_ratio < MIN_PARSE_RATIO:
        status, reason = "unparseable", "too-few-parseable-reference-intervals"
    else:
        status = "ranges-missing" if ref_only else "ranges-covered"
    result: dict[str, Any] = {
        "status": status, "reason": reason,
        "counts": {"refTotal": len(ref), "refParseable": len(ref_p), "implTotal": len(impl),
                   "implParseable": len(impl_p)},
        "refParseRatio": round(ref_ratio, 3), "implParseRatio": round(impl_ratio, 3),
        "matched": len(matched), "contextMatched": sum(1 for _, _, how in matched if how == "context"),
        "multisetMatched": len(used), "coverage": round(coverage, 3),
        "refOnly": [_annotate_route_gated(r, dom_text) for r in ref_only[:MAX_LISTED]],
        "implOnly": [_brief(r) for r in impl_only[:MAX_LISTED]],
        "refOnlyCount": len(ref_only), "implOnlyCount": len(impl_only),
        "implUnparsed": [_brief(r) for r in impl if not r.get("interval")][:MAX_LISTED],
        "tolerance": {"relative": REL_TOLERANCE, "absolute": ABS_EPSILON},
        "note": ("deterministic source evidence, not a pass: covered means the same random intervals exist "
                 "somewhere in the clone source, not that they drive the same behavior; coverage is by distinct "
                 "interval (many reference copies may share one clone primitive, see multisetMatched)"),
    }
    if status == "ranges-missing" and impl and impl_ratio < MIN_PARSE_RATIO:
        result["caveat"] = "clone parse ratio is low: refOnly may be clone randomness with non-literal arguments"
    return result
