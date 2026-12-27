"""Compare CSS animation declarations and computed bindings at a settled viewport."""

from __future__ import annotations

import json
import re
from typing import Any

NUMERIC_TOLERANCE = 0.08

# CSS lists repeat to match animation-name. A comma inside an easing or quoted
# name is data. Keep the original slots (including none) when cycling the lists.
EXTRACT_JS = r"""(async () => {
  function split(value) {
    let start = 0, depth = 0, quote = '';
    const parts = [];
    for (let i = 0; i < value.length; i++) {
      const c = value[i];
      if (c === '\\') { i++; continue; }
      if (quote) { if (c === quote) quote = ''; continue; }
      if (c === '"' || c === "'") quote = c;
      else if (c === '(') depth++;
      else if (c === ')') depth--;
      else if (c === ',' && depth === 0) { parts.push(value.slice(start, i).trim()); start = i + 1; }
    }
    parts.push(value.slice(start).trim());
    return parts;
  }
  function animationName(raw) {
    // Chromium can serialize a quoted name as an escaped CSS identifier.
    const value = /^["']/.test(raw) ? raw.slice(1, -1) : raw;
    return value.replace(/\\(?:([0-9a-f]{1,6})\s?|(.))/gi, (_, hex, escaped) => {
      if (!hex) return escaped;
      const code = parseInt(hex, 16);
      return code === 0 || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)
        ? '\ufffd' : String.fromCodePoint(code);
    });
  }
  const keyframes = Object.create(null), bindings = Object.create(null);
  let unreadableSheets = 0;
  const definitions = new Map();
  const active = media => !media?.mediaText || matchMedia(media.mediaText).matches;
  // A page cannot read rules that a CDN served to a plain link, but the CDN often lets anyone fetch the same file.
  const copies = new Map();
  await Promise.all([...document.styleSheets].map(async sheet => {
    try { if (sheet.cssRules) return; } catch { /* another origin */ }
    if (!/^https?:/.test(sheet.href || '') || sheet.disabled || !active(sheet.media)) return;
    try {
      const reply = await fetch(sheet.href, {credentials: 'omit', signal: AbortSignal.timeout(5000)});
      const text = reply.ok ? await reply.text() : '@import';
      if (/@import/i.test(text)) return;  // a constructed sheet drops its imports
      const copy = new CSSStyleSheet();
      copy.replaceSync(text);
      copies.set(sheet, copy);
    } catch { /* stays unreadable */ }
  }));
  function readSheet(sheet) {
    if (!sheet || sheet.disabled || !active(sheet.media)) return;
    let rules;
    try { rules = (copies.get(sheet) || sheet).cssRules; } catch { unreadableSheets++; return; }
    walk(rules);
  }
  function walk(rules) {
    for (const rule of rules) {
      if (rule.type === CSSRule.KEYFRAMES_RULE) {
        definitions.set(rule.name, unreadableSheets);
        keyframes[rule.name] = Array.from(rule.cssRules, frame => {
          const step = {stop: frame.keyText};
          for (const prop of frame.style) step[prop] = frame.style.getPropertyValue(prop).trim();
          return step;
        });
      } else if (rule.type === CSSRule.IMPORT_RULE) {
        if (active(rule.media)) readSheet(rule.styleSheet);
      } else if (rule.cssRules) {
        if (rule.type === CSSRule.MEDIA_RULE && !active(rule.media)) continue;
        if (rule.type === CSSRule.SUPPORTS_RULE && !CSS.supports(rule.conditionText)) continue;
        walk(rule.cssRules);
      }
    }
  }
  for (const sheet of [...document.styleSheets, ...(document.adoptedStyleSheets || [])]) readSheet(sheet);
  const fields = {duration:'Duration', delay:'Delay', easing:'TimingFunction',
    iterations:'IterationCount', direction:'Direction', fill:'FillMode', playState:'PlayState', timeline:'Timeline',
    rangeStart:'RangeStart', rangeEnd:'RangeEnd'};
  const aliases = new Map([
    ['cubic-bezier(0, 0, 1, 1)', 'linear'], ['cubic-bezier(0.25, 0.1, 0.25, 1)', 'ease'],
    ['cubic-bezier(0.42, 0, 1, 1)', 'ease-in'], ['cubic-bezier(0, 0, 0.58, 1)', 'ease-out'],
    ['cubic-bezier(0.42, 0, 0.58, 1)', 'ease-in-out']
  ]);
  function record(el, pseudo) {
    const style = getComputedStyle(el, pseudo || null);
    if (!style.animationName || style.animationName === 'none') return;
    if (pseudo && (style.content === 'none' || style.content === 'normal')) return;
    const lists = Object.entries(fields).map(([k, suffix]) => [k, split(style['animation' + suffix] || '')]);
    const target = (el.getAttribute('aria-label') || el.getAttribute('alt') || el.textContent || '')
      .trim().replace(/\s+/g, ' ').slice(0, 160);
    split(style.animationName).forEach((raw, i) => {
      if (raw === 'none') return;
      const name = animationName(raw);
      const entry = {pseudo, target};
      for (const [key, list] of lists) entry[key] = list[i % list.length];
      entry.timeline ||= 'auto';
      entry.easing = aliases.get(entry.easing) || entry.easing;
      (bindings[name] ||= []).push(entry);
    });
  }
  for (const el of document.querySelectorAll('*')) {
    record(el, '');
    record(el, '::before');
    record(el, '::after');
  }
  const used = Object.keys(bindings);
  // A later opaque sheet can replace an otherwise readable same-name rule.
  const possibleOverrides = used.filter(name => definitions.has(name) && definitions.get(name) < unreadableSheets);
  return JSON.stringify({keyframes, used, bindings, unreadableSheets, possibleOverrides});
})()"""

_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_ARGUMENT = rf"{_NUMBER}(?:[a-zA-Z]+|%)?"
_TRANSFORM = re.compile(
    rf"(?:[a-zA-Z][a-zA-Z0-9]*\(\s*{_ARGUMENT}(?:\s*,\s*{_ARGUMENT})*\s*\)\s*)+"
)
_LITERAL = re.compile(rf"(?<![a-zA-Z0-9]){_NUMBER}")


# Strings, comments, escapes and unquoted urls are data. Their commas stay as written.
_COMMA = re.compile(
    r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|/\*.*?\*/|\\.|url\(\s*[^"'\s](?:\\.|[^)\\])*\))|\s*,\s*""",
    re.DOTALL | re.IGNORECASE,
)


# A shadow may leave out its blur and spread. Browsers keep the short form inside a keyframe.
_SHADOW_LENGTHS = re.compile(rf"(?<![\w.,(+-]){_NUMBER}px(?:\s+{_NUMBER}px){{1,3}}(?![\w.%])")


def _canonical(prop: str, value: str) -> str:
    """Drop space around commas, which browsers keep as written inside var() values."""
    if prop.startswith("--"):
        return value  # a script can read the exact text of a custom property
    if prop == "box-shadow" and "var(" not in value and "calc(" not in value:
        value = _SHADOW_LENGTHS.sub(lambda match: " ".join((*match[0].split(), "0px", "0px")[:4]), value)
    return _COMMA.sub(lambda match: match[1] or ",", value)


def values_equivalent(ref_value: str, impl_value: str, prop: str, tol: float) -> bool:
    """Tolerate numeric drift only within a matching function, argument and unit structure."""
    ref_value, impl_value = _canonical(prop, ref_value), _canonical(prop, impl_value)
    if ref_value == impl_value:
        return True
    ref, impl = ref_value.strip(), impl_value.strip()
    if prop == "stroke-dashoffset":
        # SVG user units and px serialize differently but denote the same length here.
        a, b = ref.removesuffix("px"), impl.removesuffix("px")
        return bool(re.fullmatch(_NUMBER, a) and re.fullmatch(_NUMBER, b) and float(a) == float(b))
    if prop == "opacity":
        return bool(
            re.fullmatch(_NUMBER, ref)
            and re.fullmatch(_NUMBER, impl)
            and abs(float(ref) - float(impl)) <= tol
        )
    if prop != "transform" or not _TRANSFORM.fullmatch(ref) or not _TRANSFORM.fullmatch(impl):
        return False
    ref, impl = re.sub(r"\s+", "", ref), re.sub(r"\s+", "", impl)
    if _LITERAL.sub("#", ref) != _LITERAL.sub("#", impl):
        return False
    return all(
        abs(float(a) - float(b)) <= tol
        for a, b in zip(_LITERAL.findall(ref), _LITERAL.findall(impl), strict=True)
    )


def _steps_by_stop(steps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_stop: dict[str, dict[str, Any]] = {}
    for step in steps:
        for raw in str(step["stop"]).split(","):
            stop = raw.strip()
            stop = {"from": "0%", "to": "100%"}.get(stop, stop)
            by_stop.setdefault(stop, {}).update(step)
    return by_stop


def keyframe_step_diffs(
    ref_steps: list[dict[str, Any]],
    impl_steps: list[dict[str, Any]],
    tol: float = NUMERIC_TOLERANCE,
) -> list[dict[str, Any]]:
    """Property-level diffs between one shared @keyframes rule's steps."""
    ref_by_stop = _steps_by_stop(ref_steps)
    impl_by_stop = _steps_by_stop(impl_steps)
    diffs: list[dict[str, Any]] = []
    for stop in sorted(set(ref_by_stop) | set(impl_by_stop)):
        ref_step = ref_by_stop.get(stop, {})
        impl_step = impl_by_stop.get(stop, {})
        for prop in sorted((set(ref_step) | set(impl_step)) - {"stop"}):
            ref_value = str(ref_step.get(prop, ""))
            impl_value = str(impl_step.get(prop, ""))
            if not values_equivalent(ref_value, impl_value, prop, tol):
                diffs.append({"stop": stop, "prop": prop, "ref": ref_value, "impl": impl_value})
    return diffs


def keyframes_diff_result(
    ref_keyframes: dict[str, list[dict[str, Any]]],
    ref_used: set[str],
    impl_keyframes: dict[str, list[dict[str, Any]]],
    tol: float = NUMERIC_TOLERANCE,
) -> dict[str, Any]:
    """Pure decision: only keyframes actually referenced by a ref
    element's animation-name are checked — an unused @keyframes block (dead
    CSS, a different breakpoint, a disabled variant) is not a fidelity gap."""
    used_and_defined = sorted(name for name in ref_used if name in ref_keyframes)
    missing = [name for name in used_and_defined if name not in impl_keyframes]
    different: list[dict[str, Any]] = []
    for name in used_and_defined:
        if name in missing:
            continue
        diffs = keyframe_step_diffs(ref_keyframes[name], impl_keyframes[name], tol)
        if diffs:
            different.append({"name": name, "diffs": diffs})
    ok = not missing and not different
    if ok:
        detail = (
            f"{len(used_and_defined)} used keyframe rule(s) match"
            if used_and_defined
            else "no keyframe rules in use on ref"
        )
    else:
        parts = []
        if missing:
            parts.append(f"missing from impl: {', '.join(missing[:6])}")
        if different:
            parts.append(
                f"{len(different)} shared rule(s) differ: {', '.join(d['name'] for d in different[:6])}"
            )
        detail = "; ".join(parts)
    return {
        "name": "keyframes-diff",
        "pass": ok,
        "detail": detail,
        "missing": missing,
        "different": different,
    }


_BINDING_FIELDS = (
    "duration",
    "delay",
    "easing",
    "iterations",
    "direction",
    "fill",
    "playState",
    "timeline",
    "pseudo",
)


def _valid_rules(data: Any) -> bool:
    return (
        isinstance(data, dict)
        and isinstance(data.get("keyframes"), dict)
        and type(data.get("unreadableSheets", 0)) is int
        and data.get("unreadableSheets", 0) >= 0
        and isinstance(data.get("possibleOverrides", []), list)
        and all(isinstance(n, str) for n in data.get("possibleOverrides", []))
        and isinstance(data.get("used"), list)
        and all(isinstance(n, str) for n in data["used"])
        and all(
            isinstance(steps, list)
            and all(
                isinstance(s, dict)
                and isinstance(s.get("stop"), str)
                and s["stop"].strip()
                and all(isinstance(value, str) for value in s.values())
                for s in steps
            )
            for steps in data["keyframes"].values()
        )
    )


def _has_ranges(row: dict[str, Any]) -> bool:
    return row["timeline"] not in ("auto", "none")


def _valid_bindings(data: dict[str, Any]) -> bool:
    groups = data.get("bindings")
    return (
        isinstance(groups, dict)
        and set(groups) == set(data["used"])
        and all(
            isinstance(rows, list)
            and rows
            and all(
                isinstance(row, dict)
                and all(
                    isinstance(row.get(k), str) and (k == "pseudo" or row[k].strip())
                    for k in _BINDING_FIELDS
                )
                and (
                    not _has_ranges(row)
                    or all(
                        isinstance(row.get(k), str) and row[k].strip()
                        for k in ("rangeStart", "rangeEnd")
                    )
                )
                for row in rows
            )
            for rows in groups.values()
        )
    )


def _rule_aliases(ref: dict[str, Any], impl: dict[str, Any]) -> dict[str, str]:
    """Pair generated names only for one-to-one, exact normalized declarations."""

    def signatures(data: dict[str, Any], other: dict[str, Any]) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {}
        for name in sorted(set(data["used"]) - set(other["used"])):
            steps = data["keyframes"].get(name)
            if not steps:
                continue
            normalized = {
                stop: {k: _canonical(k, v) for k, v in props.items() if k != "stop"}
                for stop, props in _steps_by_stop(steps).items()
            }
            groups.setdefault(json.dumps(normalized, sort_keys=True), []).append(name)
        return groups

    sources, candidates = signatures(ref, impl), signatures(impl, ref)
    return {
        names[0]: candidates[key][0]
        for key, names in sources.items()
        if len(names) == 1 and len(candidates.get(key, [])) == 1
    }


def compare_captures(ref: Any, impl: Any, tol: float = NUMERIC_TOLERANCE) -> dict[str, Any]:
    """Compare active rules and per-name computed lists in document order.

    Order is evidence for stagger, not proof of element identity. This check
    cannot replace input replay or determine when an animation actually fired.
    """
    if not _valid_rules(ref) or not _valid_rules(impl):
        return {
            "name": "keyframes-diff",
            "pass": False,
            "status": "unmeasurable",
            "detail": "keyframes extraction failed on one or both sides",
        }
    used = set(ref["used"])
    aliases = _rule_aliases(ref, impl)
    rules = dict(impl["keyframes"])
    for source, candidate in aliases.items():
        rules[source] = rules[candidate]
    result = keyframes_diff_result(ref["keyframes"], used, rules, tol)
    result["renamed"] = aliases
    unresolved = sorted(used.difference(ref["keyframes"]))
    unreadable = {"ref": ref.get("unreadableSheets", 0), "impl": impl.get("unreadableSheets", 0)}
    unresolved_impl = (
        sorted(set(impl["used"]) - impl["keyframes"].keys()) if unreadable["impl"] else []
    )
    overrides = sorted(
        set(ref.get("possibleOverrides", [])) | set(impl.get("possibleOverrides", []))
    )
    problems = [] if result["pass"] else [result["detail"]]
    if overrides:
        problems.append("later unreadable sheet may override: " + ", ".join(overrides[:6]))
    if unresolved:
        problems.append("no readable reference definition: " + ", ".join(unresolved[:6]))
    if unresolved_impl:
        problems.append("no readable implementation definition: " + ", ".join(unresolved_impl[:6]))
    diffs: list[dict[str, Any]] = []
    measured = _valid_bindings(ref) and _valid_bindings(impl)
    if not measured:
        problems.append("missing or invalid computed animation bindings")
    else:
        names = used | (set(impl["used"]) - set(aliases.values()))
        for name in sorted(names):
            left = ref["bindings"].get(name, [])
            right = impl["bindings"].get(aliases.get(name, name), [])
            if len(left) != len(right):
                diffs.append({"name": name, "prop": "count", "ref": len(left), "impl": len(right)})
                continue
            for index, (a, b) in enumerate(zip(left, right, strict=True)):
                fields: tuple[str, ...] = _BINDING_FIELDS
                if _has_ranges(a) and _has_ranges(b):
                    fields = (*fields, "rangeStart", "rangeEnd")
                if a.get("target") and b.get("target"):
                    fields = (*fields, "target")
                for prop in fields:
                    if a[prop] != b[prop]:
                        diffs.append(
                            {
                                "name": name,
                                "index": index,
                                "prop": prop,
                                "ref": a[prop],
                                "impl": b[prop],
                            }
                        )
    if diffs:
        problems.append(
            f"{len(diffs)} binding difference(s): "
            + ", ".join(f"{d['name']}.{d['prop']}" for d in diffs[:6])
        )
    status = (
        "unmeasurable"
        if unresolved or unresolved_impl or overrides or not measured
        else "mismatch"
        if problems
        else "match"
    )
    result.update(
        {
            "pass": not problems,
            "status": status,
            "unresolved": unresolved,
            "unresolvedImpl": unresolved_impl,
            "unreadableSheets": unreadable,
            "possibleOverrides": overrides,
            "bindingDiffCount": len(diffs),
            "bindingDiffs": diffs[:30],
            "comparedRules": len(used - set(unresolved) - set(result["missing"])),
        }
    )
    if problems:
        result["detail"] = "; ".join(problems)
    if any(unreadable.values()):
        result["detail"] += (
            f"; unreadable stylesheets ref={unreadable['ref']}, impl={unreadable['impl']}"
        )
    return result
