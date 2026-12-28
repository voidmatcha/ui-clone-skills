"""Visible authored text capture and comparison for the current Fast QA flow.

A bounded scroll sweep includes lazy sections. A separate phase window can
explain a missing block only when both pages demonstrate its recurrence.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, NamedTuple

from ui_clone.fast.text_phase import clock_reading_only, diagnose_phase

_COLLECT_JS = r"""(() => {
  const root = document.body || document.documentElement;
  const skippedTags = new Set([
    "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "META", "LINK",
  ]);
  const semanticTags = new Set([
    "H1", "H2", "H3", "H4", "H5", "H6", "P", "LI", "A", "BUTTON",
    "LABEL", "TD", "TH", "DT", "DD", "FIGCAPTION", "BLOCKQUOTE",
    "CAPTION", "LEGEND", "SUMMARY", "OPTION",
  ]);
  const blockDisplays = new Set([
    "block", "flex", "grid", "list-item", "table", "table-row",
    "table-cell", "flow-root",
  ]);
  const normalizeText = (value) => String(value || "")
    .normalize("NFC")
    .replace(/[\u200B\u2060]/g, "")
    .replace(/\u00A0/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  const colorAlpha = (value) => {
    const normalized = String(value || "").trim().toLowerCase();
    if (!normalized || normalized === "transparent") return 0;
    const slashAlpha = normalized.match(
      /\/\s*([0-9]*\.?[0-9]+)(%)?\s*\)$/,
    );
    if (slashAlpha) {
      const alpha = parseFloat(slashAlpha[1]);
      return slashAlpha[2] ? alpha / 100 : alpha;
    }
    const legacy = normalized.match(
      /^rgba\([^,]+,[^,]+,[^,]+,\s*([0-9]*\.?[0-9]+)\s*\)$/,
    );
    if (legacy) return parseFloat(legacy[1]);
    if (/^#[0-9a-f]{8}$/i.test(normalized)) {
      return parseInt(normalized.slice(7, 9), 16) / 255;
    }
    return 1;
  };
  const hasVisibleTextPaint = (element) => {
    const style = getComputedStyle(element);
    const textFill = (
      style.webkitTextFillColor ||
      style.getPropertyValue("-webkit-text-fill-color") ||
      ""
    ).trim();
    const backgroundClip = (
      style.backgroundClip ||
      style.webkitBackgroundClip ||
      style.getPropertyValue("-webkit-background-clip") ||
      ""
    ).toLowerCase();
    const hasTextBackground = (
      backgroundClip.split(",").some((value) => value.trim() === "text") &&
      (
        (style.backgroundImage || "").toLowerCase() !== "none" ||
        colorAlpha(style.backgroundColor) > 0.01
      )
    );
    if (hasTextBackground) return true;
    if (textFill) return colorAlpha(textFill) > 0.01;
    return colorAlpha(style.color) > 0.01;
  };
  const overlapsHorizontally = (a, b) => (
    a.right > b.left && a.left < b.right
  );
  const overlapsVertically = (a, b) => (
    a.bottom > b.top && a.top < b.bottom
  );
  const clipsDescendants = (style) => {
    const clips = (value) => value === "hidden" || value === "clip";
    return {
      horizontal: clips(style.overflowX) || clips(style.overflow),
      vertical: clips(style.overflowY) || clips(style.overflow),
    };
  };
  const isOpaque = (element) => {
    const style = getComputedStyle(element);
    if (parseFloat(style.opacity || "1") < 0.5) return false;
    if (["IMG", "VIDEO", "CANVAS", "IFRAME", "SVG"].includes(element.tagName)) {
      return true;
    }
    const alpha = colorAlpha(style.backgroundColor);
    return alpha >= 0.5 || (style.backgroundImage || "").includes("url(");
  };
  const isOccluded = (element, rects) => {
    let measured = 0;
    let blocked = 0;
    rects.forEach((rect) => {
      const points = [
        [rect.left + rect.width * 0.2, rect.top + rect.height / 2],
        [rect.left + rect.width * 0.5, rect.top + rect.height / 2],
        [rect.left + rect.width * 0.8, rect.top + rect.height / 2],
      ];
      points.forEach(([x, y]) => {
        if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return;
        measured += 1;
        const stack = document.elementsFromPoint(x, y);
        for (const candidate of stack) {
          if (
            candidate === element ||
            element.contains(candidate) ||
            candidate.contains(element)
          ) return;
          if (isOpaque(candidate)) {
            blocked += 1;
            return;
          }
        }
      });
    });
    return measured > 0 && blocked / measured >= 0.5;
  };
  const fullyClipped = (element, style) => {
    const match = (style.clipPath || "").match(/^inset\(([^)]+)\)/);
    if (!match || style.display === "contents") return false;
    const raw = match[1].split(/\s+round\s+/)[0].trim().split(/\s+/);
    if (!raw.length || raw.length > 4) return false;
    const values = [raw[0], raw[1] || raw[0], raw[2] || raw[0], raw[3] || raw[1] || raw[0]];
    const rect = element.getBoundingClientRect();
    const inset = (value, size) => {
      if (!/^-?(?:\d+\.?\d*|\.\d+)(?:px|%)?$/.test(value)) return NaN;
      return parseFloat(value) * (value.endsWith("%") ? size / 100 : 1);
    };
    const top = inset(values[0], rect.height), bottom = inset(values[2], rect.height);
    const left = inset(values[3], rect.width), right = inset(values[1], rect.width);
    return (rect.height > 0 && top + bottom >= rect.height) ||
      (rect.width > 0 && left + right >= rect.width);
  };
  const isHidden = (element) => {
    let current = element;
    while (current && current.nodeType === Node.ELEMENT_NODE) {
      if (
        current.hidden ||
        current.hasAttribute("inert") ||
        current.getAttribute("aria-hidden") === "true"
      ) return true;
      const style = getComputedStyle(current);
      if (
        style.display === "none" ||
        style.visibility === "hidden" ||
        style.visibility === "collapse" ||
        style.contentVisibility === "hidden" ||
        parseFloat(style.opacity || "1") <= 0.01 ||
        style.clip === "rect(0px, 0px, 0px, 0px)" ||
        fullyClipped(current, style)
      ) return true;
      const rect = current.getBoundingClientRect();
      if (
        style.display !== "contents" &&
        rect.width <= 1 &&
        rect.height <= 1 &&
        (style.overflow === "hidden" || style.position === "absolute")
      ) return true;
      current = current.parentElement;
    }
    return false;
  };
  const state = window.__uiCloneRuntimeTextState || {
    samples: [],
    initialBlocks: new WeakSet(),
    phaseSampleStartIndex: null,
  };
  window.__uiCloneRuntimeTextState = state;
  const isRenderedText = (node, allowCollapsedSeparator = false) => {
    const parent = node.parentElement;
    if (
      !parent ||
      parent.closest("[data-pseudo]") ||
      skippedTags.has(parent.tagName) ||
      isHidden(parent) ||
      !hasVisibleTextPaint(parent)
    ) return false;
    if (!(node.nodeValue || "")) return false;
    try {
      const range = document.createRange();
      range.selectNodeContents(node);
      const rects = [...range.getClientRects()].filter(
        (rect) => rect.width > 0 && rect.height > 0,
      );
      range.detach();
      // Only the collector may retain collapsed separators, between visible
      // text nodes in the same block. A whitespace span can itself have zero
      // width, so substituting the parent rectangle is insufficient.
      if (!rects.length) {
        return allowCollapsedSeparator && /^\s+$/.test(node.nodeValue || "");
      }
      const margin = 16;
      const horizontallyOffCanvas = rects.every(
        (rect) => rect.right <= -margin || rect.left >= innerWidth + margin,
      );
      const aboveCanvas = rects.every((rect) => rect.bottom + scrollY <= -margin);
      const belowDocument = rects.every(
        (rect) => rect.top + scrollY >= document.documentElement.scrollHeight + innerHeight,
      );
      if (horizontallyOffCanvas || aboveCanvas || belowDocument) return false;

      let ancestor = parent.parentElement;
      while (ancestor && ancestor !== document.documentElement) {
        const style = getComputedStyle(ancestor);
        const clippedAxes = clipsDescendants(style);
        if (
          style.display !== "contents" &&
          (clippedAxes.horizontal || clippedAxes.vertical)
        ) {
          const clipRect = ancestor.getBoundingClientRect();
          const intersectsClip = rects.some((rect) => (
            (!clippedAxes.horizontal || overlapsHorizontally(rect, clipRect)) &&
            (!clippedAxes.vertical || overlapsVertically(rect, clipRect))
          ));
          if (!intersectsClip) return false;
        }
        ancestor = ancestor.parentElement;
      }
      return !isOccluded(parent, rects);
    } catch (error) {
      throw new Error(`runtime text measurement failed: ${error}`);
    }
  };
  const blockFor = (element) => {
    let current = element;
    while (current && current !== root) {
      if (semanticTags.has(current.tagName)) return current;
      current = current.parentElement;
    }
    current = element;
    while (current && current !== root) {
      if (blockDisplays.has(getComputedStyle(current).display)) return current;
      current = current.parentElement;
    }
    return root;
  };

  const elementPath = (element) => {
    const parts = [];
    let current = element;
    while (current && current !== root) {
      let ordinal = 1;
      let sibling = current.previousElementSibling;
      while (sibling) {
        if (sibling.tagName === current.tagName) ordinal += 1;
        sibling = sibling.previousElementSibling;
      }
      parts.push(`${current.tagName.toLowerCase()}:nth-of-type(${ordinal})`);
      current = current.parentElement;
    }
    return parts.reverse().join(">");
  };
  const grouped = [];
  let activeBlock = null;
  let activeAnchor = null;
  let activeParts = [];
  let runOrdinals = new Map();
  const flush = () => {
    if (activeBlock && activeAnchor && activeParts.length) {
      const run = (runOrdinals.get(activeBlock) || 0) + 1;
      runOrdinals.set(activeBlock, run);
      grouped.push({
        anchor: activeAnchor,
        block: activeBlock,
        parts: activeParts,
        slot: `${elementPath(activeBlock)}::run(${run})`,
      });
    }
    activeBlock = null;
    activeAnchor = null;
    activeParts = [];
  };
  const collect = () => {
    grouped.length = 0;
    activeBlock = null;
    activeAnchor = null;
    activeParts = [];
    runOrdinals = new Map();
    let pendingSeparator = "";
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (!isRenderedText(node)) {
        if (activeBlock && blockFor(node.parentElement) === activeBlock &&
            isRenderedText(node, true)) {
          pendingSeparator += node.nodeValue || "";
        }
        continue;
      }
      const block = blockFor(node.parentElement);
      if (activeBlock !== null && block !== activeBlock) flush();
      if (activeBlock === block && pendingSeparator) activeParts.push(pendingSeparator);
      pendingSeparator = "";
      activeBlock = block;
      if (activeAnchor === null) activeAnchor = node;
      activeParts.push(node.nodeValue || "");
    }
    flush();
    const entries = [];
    grouped.forEach(({ anchor, block, parts, slot }) => {
      const text = normalizeText(parts.join(""));
      if (!text) return;
      const rect = block.getBoundingClientRect();
      if (
        state.samples.length === 0 &&
        rect.bottom > 0 &&
        rect.top < innerHeight &&
        rect.right > 0 &&
        rect.left < innerWidth
      ) {
        state.initialBlocks.add(block);
      }
      entries.push({
        slot,
        text,
        tag: block.tagName,
        initialViewport: state.initialBlocks.has(block),
        anchor,
      });
    });
    // The tree walker already visits text in document order.
    const records = entries.map(({ anchor, ...entry }) => entry);
    state.samples.push({ records, ms: performance.now(), atMs: Date.now() });
    return JSON.stringify({
      blocks: records.map(({ text }) => text),
      records,
      samples: state.samples.map(({ records: sample }) => sample),
      sampleTimesMs: state.samples.map(({ ms }) => ms),
      sampleTimes: state.samples.map(({ atMs }) => atMs),
      phaseSampleStartIndex: state.phaseSampleStartIndex,
      blockCount: records.length,
      actualUrl: location.href,
      pageReceipt: (() => {
        const navigation = performance.getEntriesByType("navigation")[0];
        const responseStatus = Number(navigation?.responseStatus || 0);
        const errorDocument = (
          !["http:", "https:"].includes(location.protocol) ||
          Boolean(document.querySelector(
            "#main-frame-error, .interstitial-wrapper, #sub-frame-error",
          ))
        );
        return {
          actualUrl: location.href,
          origin: location.origin,
          readyState: document.readyState,
          navigationType: String(navigation?.type || ""),
          responseStatus: Number.isInteger(responseStatus) ? responseStatus : 0,
          errorDocument,
        };
      })(),
    });
  };
  window.__uiCloneCollectRuntimeText = collect;
  return collect();
})()"""

_SWEEP_JS = r"""(async () => {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));
  const stableNeeded = 3;
  const started = performance.now();
  // A body pulled up by a negative margin is taller than the page can scroll.
  // Its height counts only when the body scrolls by itself, which this sweep
  // cannot do, so that such a page stays incomplete.
  const pageHeight = () => {
    const root = document.scrollingElement || document.documentElement;
    const body = document.body;
    const ownScroller = body !== root && /auto|scroll/.test(getComputedStyle(body).overflowY) &&
      getComputedStyle(document.documentElement).overflowY !== "visible";
    return ownScroller ? Math.max(root.scrollHeight, body.scrollHeight) : root.scrollHeight;
  };
  const stepPx = Math.max(320, Math.floor(innerHeight * 0.7));
  // 48 steps reach about 30,000 px on a desktop. Give a longer page the steps
  // it needs, within one bounded call; past that it still reports "incomplete".
  const maxSteps = Math.min(96, Math.max(48, Math.ceil(pageHeight() / stepPx) + stableNeeded + 1));
  const maxMs = 250 * maxSteps;
  let mutations = 0;
  let stable = 0;
  let previous = "";
  let steps = 0;
  const observer = new MutationObserver((records) => { mutations += records.length; });
  observer.observe(document.documentElement, {
    attributes: true,
    childList: true,
    characterData: true,
    subtree: true,
  });
  try {
    window.__uiCloneCollectRuntimeText?.();
    while (steps < maxSteps && performance.now() - started < maxMs) {
      const height = pageHeight();
      const maxY = Math.max(0, height - innerHeight);
      const nextY = Math.min(maxY, scrollY + stepPx);
      window.scrollTo(0, nextY);
      await nextFrame();
      await sleep(180);
      await nextFrame();
      window.__uiCloneCollectRuntimeText?.();
      const currentHeight = pageHeight();
      const signature = [
        currentHeight,
        (document.body.innerText || "").length,
        document.getElementsByTagName("*").length,
      ].join(":");
      const atEnd = scrollY >= Math.max(0, currentHeight - innerHeight) - 2;
      if (atEnd && mutations === 0 && signature === previous) stable += 1;
      else stable = 0;
      previous = signature;
      mutations = 0;
      steps += 1;
      if (atEnd && stable >= stableNeeded) break;
    }
  } finally {
    observer.disconnect();
  }
  const reachedEnd = scrollY >= Math.max(0, pageHeight() - innerHeight) - 2;
  window.__uiCloneCollectRuntimeText?.();
  // Phase comparison must start from a settled top-of-page state. Captured
  // pages commonly set `scroll-behavior: smooth`; a single 250 ms wait then
  // records a mid-reset viewport as a fake text phase (observed on GitHub
  // Docs: exact final copy, but 102 vs 70 transient blocks). Force an instant
  // reset and require two consecutive stable text catalogs before marking the
  // phase window. These pre-window samples remain available as diagnostics.
  const rootStyle = document.documentElement.style;
  const bodyStyle = document.body?.style;
  const priorRootScrollBehavior = rootStyle.getPropertyValue("scroll-behavior");
  const priorRootScrollPriority = rootStyle.getPropertyPriority("scroll-behavior");
  const priorBodyScrollBehavior = bodyStyle?.getPropertyValue("scroll-behavior") || "";
  const priorBodyScrollPriority = bodyStyle?.getPropertyPriority("scroll-behavior") || "";
  rootStyle.setProperty("scroll-behavior", "auto", "important");
  bodyStyle?.setProperty("scroll-behavior", "auto", "important");
  window.scrollTo({ top: 0, left: 0, behavior: "auto" });
  let topStable = 0;
  let topSignature = "";
  for (let topStep = 0; topStep < 16; topStep += 1) {
    await nextFrame();
    await sleep(150);
    if (Math.abs(scrollY) > 1) {
      window.scrollTo({ top: 0, left: 0, behavior: "auto" });
    }
    const rawTopSample = window.__uiCloneCollectRuntimeText?.() || "{}";
    let currentTopSignature = "";
    try {
      currentTopSignature = JSON.stringify(
        JSON.parse(rawTopSample).blocks || [],
      );
    } catch (_error) {
      currentTopSignature = "";
    }
    if (
      Math.abs(scrollY) <= 1 &&
      currentTopSignature &&
      currentTopSignature === topSignature
    ) {
      topStable += 1;
    } else {
      topStable = 0;
    }
    topSignature = currentTopSignature;
    if (topStable >= 2) break;
  }
  if (priorRootScrollBehavior) {
    rootStyle.setProperty(
      "scroll-behavior",
      priorRootScrollBehavior,
      priorRootScrollPriority,
    );
  } else {
    rootStyle.removeProperty("scroll-behavior");
  }
  if (bodyStyle) {
    if (priorBodyScrollBehavior) {
      bodyStyle.setProperty(
        "scroll-behavior",
        priorBodyScrollBehavior,
        priorBodyScrollPriority,
      );
    } else {
      bodyStyle.removeProperty("scroll-behavior");
    }
  }
  const observedCatalogs = new Set(window.__uiCloneRuntimeTextState.samples.map(sample => JSON.stringify(sample.records.map(record => record.text))));
  const phaseSamples = observedCatalogs.size > 1 ? 12 : 3;
  window.__uiCloneRuntimeTextState.phaseSampleStartIndex =
    window.__uiCloneRuntimeTextState.samples.length;
  for (let phaseStep = 0; phaseStep < phaseSamples; phaseStep += 1) {
    window.__uiCloneCollectRuntimeText?.();
    await sleep(phaseSamples === 12 ? 500 : 60);
    await nextFrame();
  }
  window.__uiCloneCollectRuntimeText?.();
  return JSON.stringify({
    steps,
    phaseSamples,
    quiescent: stable >= stableNeeded,
    reachedEnd,
    finalHeight: pageHeight(),
  });
})()"""


START_STABLE_S = 2.0
START_CAP_S = 8.0


def capture_text(session: str) -> dict[str, Any]:
    """Capture one already-open page and retain all measured text states."""
    from ui_clone.fast import qa

    # Copy can still be fading in after the loader is gone. Whichever page is read
    # first would then lack it, so start once the visible text has stopped changing.
    # A rotating headline never stops; it starts at the cap with one sample, as before.
    began = time.monotonic()
    shown: list[str] | None = None
    since = began
    while True:
        qa._eval_text(session, "(() => { delete window.__uiCloneRuntimeTextState; })()")
        initial = qa._unwrap_eval_json(qa._eval_text(session, _COLLECT_JS))
        now = time.monotonic()
        texts = initial.get("blocks") if isinstance(initial, dict) else None
        if texts != shown:
            shown, since = texts, now
        if texts is None or now - since >= START_STABLE_S or now - began >= START_CAP_S:
            break
        time.sleep(0.25)
    if not isinstance(initial, dict):
        raise ValueError("initial runtime text capture failed")
    sweep = qa._unwrap_eval_json(qa._eval_text(session, _SWEEP_JS))
    result = qa._unwrap_eval_json(qa._eval_text(session, _COLLECT_JS))
    if not isinstance(result, dict) or not isinstance(sweep, dict):
        raise ValueError("runtime text scroll/phase capture failed")
    result["sweep"] = sweep
    result["captureReceipt"] = result.pop("pageReceipt", {})
    return result


# A page has a scramble effect when at least this many slots show it.
SCRAMBLED_SLOTS = 3
SETTLED_SAMPLES = 3


def _catalog(capture: dict[str, Any]) -> set[tuple[str, ...]]:
    start = capture["phaseSampleStartIndex"]
    return {tuple(r["text"] for r in sample) for sample in capture["samples"][start:]}


def _handover_catalogs(capture: dict[str, Any]) -> set[tuple[str, ...]]:
    """Find states caught once while the page changed from one state to the next.

    Every text in such a sample stands at the same slot in the sample before or
    after it, and those two differ. A text of its own is never a handover. The
    position among siblings does not count, because a carousel that adds the
    next slide moves the others for that moment.
    """
    samples = capture["samples"][capture["phaseSampleStartIndex"]:]
    if any(len(_slotted(sample)) != len(sample) for sample in samples):
        return set()
    rows = [[(re.sub(r":nth-of-type\(\d+\)", "", r["slot"]), r["text"]) for r in sample] for sample in samples]
    catalogs = [tuple(r["text"] for r in sample) for sample in samples]
    return {
        catalogs[i] for i in range(1, len(rows) - 1)
        if catalogs.count(catalogs[i]) == 1 and catalogs[i - 1] != catalogs[i + 1]
        and set(rows[i]) <= set(rows[i - 1]) | set(rows[i + 1])
    }


def _growing_texts(capture: dict[str, Any]) -> set[str]:
    """Texts seen only while a letter-by-letter reveal was still adding to them.

    Each time such a text was seen, the next sample shows a longer text at the same
    slot that starts with it. A text that stays, or that ends the visit, is not one.
    """
    samples = [{r["slot"]: r["text"] for r in _slotted(sample)} for sample in capture["samples"]]
    seen: set[str] = set()
    kept: set[str] = set()
    for index, sample in enumerate(samples):
        following = samples[index + 1] if index + 1 < len(samples) else {}
        for slot, text in sample.items():
            later = following.get(slot, "")
            (seen if len(later) > len(text) and later.startswith(text) else kept).add(text)
    return seen - kept


def _cut_texts(capture: dict[str, Any]) -> set[str]:
    """Texts seen only while their element was partly outside the window, such as `]` of `[X/Twitter]`.

    Every slot that showed one did so in a single sample, and showed a longer text
    that starts or ends with it in more samples. A text that stays is not one.
    """
    seen: set[str] = set()
    kept: set[str] = set()
    counts: dict[str, dict[str, int]] = {}
    for sample in capture["samples"]:
        for record in _slotted(sample):
            shown = counts.setdefault(record["slot"], {})
            shown[record["text"]] = shown.get(record["text"], 0) + 1
    for shown in counts.values():
        for text, count in shown.items():
            whole = any(other > count and len(longer) > len(text) and (longer.startswith(text) or longer.endswith(text))
                        for longer, other in shown.items())
            (seen if count == 1 and whole else kept).add(text)
    return seen - kept


def _slotted(sample: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Records that say which element showed them. Without that, nothing about a change over time is proven."""
    return [record for record in sample if record.get("slot")]


def _overlapping_texts(capture: dict[str, Any], peak: Counter[str], other: Counter[str]) -> set[str]:
    """Texts shown once too often in a single sample, while one slide handed over to the next.

    The sample before shows the text in the old slot, the sample after in the
    new one, and only the sample between shows both. A real copy stays.
    """
    places = [Counter((record["text"], record["slot"]) for record in _slotted(sample)) for sample in capture["samples"]]
    found: set[str] = set()
    for text in (peak - other):
        most = [index for index, seen in enumerate(places) if sum(count for (shown, _), count in seen.items() if shown == text) == peak[text]]
        if peak[text] != other[text] + 1 or not other[text] or len(most) != 1 or not 0 < most[0] < len(places) - 1:
            continue
        before, during, after = ({slot for shown, slot in places[at] if shown == text} for at in (most[0] - 1, most[0], most[0] + 1))
        if before != after and during == before | after and len(during) == peak[text] and len(before) == len(after) == other[text]:
            found.add(text)
    return found


def _slot_runs(capture: dict[str, Any]) -> dict[str, list[tuple[str, int]]]:
    """Per slot, the texts it showed in order and for how many samples each stayed."""
    runs: dict[str, list[tuple[str, int]]] = {}
    for sample in capture["samples"]:
        for record in _slotted(sample):
            row = runs.setdefault(record["slot"], [])
            if row and row[-1][0] == record["text"]:
                row[-1] = (record["text"], row[-1][1] + 1)
            else:
                row.append((record["text"], 1))
    return runs


def _without_scramble(capture: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Replace random letters of a scramble effect by the text around them, and count the slots that prove one.

    Only an interlude counts: the slot shows a text for several samples, then other
    texts that do not stay, then the first text again for several samples.
    """
    seen: dict[str, list[tuple[int, str]]] = {}
    for index, sample in enumerate(capture["samples"]):
        for record in _slotted(sample):
            seen.setdefault(record["slot"], []).append((index, record["text"]))
    calm: dict[tuple[int, str], str] = {}
    proven = 0
    for slot, shown in seen.items():
        runs: list[list[tuple[int, str]]] = []
        for item in shown:
            if runs and runs[-1][-1][1] == item[1]:
                runs[-1].append(item)
            else:
                runs.append([item])
        stays = [position for position, run in enumerate(runs) if len(run) >= SETTLED_SAMPLES]
        for start, end in zip(stays, stays[1:]):
            between = [item for run in runs[start + 1:end] for item in run]
            if not between or runs[start][0][1] != runs[end][0][1]:
                continue
            proven += len({text for _, text in between}) > 1
            calm.update({(index, slot): runs[start][0][1] for index, _ in between})
    samples = [[{**record, "text": calm.get((index, record.get("slot", "")), record["text"])} for record in sample]
               for index, sample in enumerate(capture["samples"])]
    return {**capture, "samples": samples}, proven


def _scrambled_edges(capture: dict[str, Any]) -> dict[str, tuple[str, set[str]]]:
    """Per slot, the one text that stayed and the texts seen while it was scrambled in or out.

    Each of those lasted one sample, is no longer than the text that stayed and starts with the same two letters.
    """
    found: dict[str, tuple[str, set[str]]] = {}
    for slot, row in _slot_runs(capture).items():
        stayed = {text for text, count in row if count >= SETTLED_SAMPLES}
        passing = [(text, count) for text, count in row if text not in stayed]
        if len(stayed) != 1 or len({text for text, _ in passing}) < 2:
            continue
        whole = next(iter(stayed))
        if all(count == 1 and len(text) <= len(whole) and len(text) > 2 and text[:2] == whole[:2] for text, count in passing):
            found[slot] = (whole, {text for text, _ in passing})
    return found


def _without_edges(capture: dict[str, Any], edges: dict[str, tuple[str, set[str]]], wholes: set[str]) -> dict[str, Any]:
    def calm(record: dict[str, Any]) -> dict[str, Any]:
        whole, passing = edges.get(record.get("slot", ""), ("", set()))
        return {**record, "text": whole} if whole in wholes and record["text"] in passing else record
    records = [calm(record) for record in capture["records"]]
    return {**capture, "records": records, "blocks": [record["text"] for record in records],
            "samples": [[calm(record) for record in sample] for sample in capture["samples"]]}


def _blinking(capture: dict[str, Any]) -> set[tuple[str, str]]:
    """Pairs of texts that one slot shows in turn and that differ in marks only, like 09:30 and 09 30."""
    pairs: set[tuple[str, str]] = set()
    for row in _slot_runs(capture).values():
        for (first, _), (second, _), (third, _) in zip(row, row[1:], row[2:]):
            if (first == third and len(first) == len(second) and any(char.isalnum() for char in first)
                    and all(a == b or not (a.isalnum() or b.isalnum()) for a, b in zip(first, second))):
                pairs.add((min(first, second), max(first, second)))
    return pairs


def _without_blinking(capture: dict[str, Any], pairs: set[tuple[str, str]]) -> dict[str, Any]:
    one = {second: first for first, second in pairs}
    def same(record: dict[str, Any]) -> dict[str, Any]:
        return {**record, "text": one.get(record["text"], record["text"])}
    return {**capture, "blocks": [one.get(text, text) for text in capture["blocks"]],
            "records": [same(record) for record in capture["records"]],
            "samples": [[same(record) for record in sample] for sample in capture["samples"]]}


CLOCK = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d):([0-5]\d)(?![\d:])")
# A page may draw a second late, and each page rounds its own.
CLOCK_SLACK_S = 2.0


def _join_clocks(capture: dict[str, Any]) -> dict[str, Any]:
    """Read a clock whose hours, colons, minutes and seconds each have their own element as one text."""
    def joined(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        at = 0
        while at < len(records):
            parts = records[at:at + 5]
            text = "".join(str(part["text"]).strip() for part in parts)
            if (len(parts) == 5 and [part["text"].strip() for part in parts[1::2]] == [":", ":"] and CLOCK.fullmatch(text)
                    and all(part.get("slot") for part in parts) and len({part["slot"].rpartition(">")[0] for part in parts}) == 1):
                rows.append({**parts[0], "text": text})
                at += 5
            else:
                rows.append(records[at])
                at += 1
        return rows
    records = joined(capture["records"])
    return {**capture, "records": records, "blocks": [record["text"] for record in records],
            "samples": [joined(sample) for sample in capture["samples"]]}


def _apart(first: float, second: float) -> float:
    """Seconds between two times of day."""
    gap = abs(first - second) % 86400
    return min(gap, 86400 - gap)


def _live_clocks(capture: dict[str, Any]) -> dict[str, float]:
    """Texts with a clock that runs, as the text around it and how far it is from the time of its samples.

    One slot must show at least two times, all of them equally far from the
    computer's clock. A stopped clock or a counter does not do that.
    """
    times = capture.get("sampleTimes")
    if not isinstance(times, list) or len(times) != len(capture["samples"]):
        return {}
    shown: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for at, sample in zip(times, capture["samples"]):
        for record in _slotted(sample):
            found = CLOCK.findall(record["text"])
            if len(found) == 1:
                hours, minutes, seconds = (int(part) for part in found[0])
                ahead = hours * 3600 + minutes * 60 + seconds - at / 1000
                shown.setdefault((record["slot"], CLOCK.sub("<clock>", record["text"])), []).append((record["text"], ahead % 86400))
    clocks: dict[str, float] = {}
    broken: set[str] = set()
    for (_, around), rows in shown.items():
        if len({text for text, _ in rows}) < 2 or any(_apart(ahead, rows[0][1]) > CLOCK_SLACK_S for _, ahead in rows) \
                or _apart(clocks.get(around, rows[0][1]), rows[0][1]) > CLOCK_SLACK_S:
            broken.add(around)
        clocks[around] = rows[0][1]
    return {around: ahead for around, ahead in clocks.items() if around not in broken}


NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# How many samples or seconds the start and the length of a count may differ between the pages.
# A page read less often than every half second gets one of its own sample gaps instead.
COUNT_SLACK_SAMPLES = 2
COUNT_SLACK_S = 0.5


class _Count(NamedTuple):
    slot: str
    shown: Counter[str]  # The passing numbers and for how many samples each was read.
    start: float
    length: float
    slack: float
    timed: bool

    def like(self, other: _Count) -> bool:
        """The same start and length, about as many numbers, and the same rests."""
        slack = max(self.slack, other.slack)
        rests = {text for text in self.shown | other.shown if max(self.shown[text], other.shown[text]) >= SETTLED_SAMPLES}
        return (self.timed == other.timed and abs(self.start - other.start) <= slack and abs(self.length - other.length) <= slack
                and abs(len(self.shown) - len(other.shown)) <= COUNT_SLACK_SAMPLES
                and all(abs(self.shown[text] - other.shown[text]) <= COUNT_SLACK_SAMPLES for text in rests))


def _counters(capture: dict[str, Any]) -> dict[tuple[str, str, str], list[_Count]]:
    """Slots that count from one number to another and stop there, by text around, start and end.

    The numbers only rise or only fall, and the last one stays. A slot that two
    elements share proves nothing.
    """
    shown: dict[str, list[tuple[int, str]]] = {}
    shared: set[str] = set()
    for index, sample in enumerate(capture["samples"]):
        copies = Counter(record["slot"] for record in _slotted(sample))
        shared |= {slot for slot, count in copies.items() if count > 1}
        for record in _slotted(sample):
            shown.setdefault(record["slot"], []).append((index, record["text"]))
    times = capture.get("sampleTimesMs") or []
    found: dict[tuple[str, str, str], list[_Count]] = {}
    for slot, seen in shown.items():
        texts = [text for _, text in seen]
        around = {NUMBER.sub("<number>", text) for text in texts}
        if slot in shared or len(around) != 1 or any(len(NUMBER.findall(text)) != 1 for text in texts):
            continue
        values = [float(NUMBER.findall(text)[0].replace(",", "")) for text in texts]
        steps = [b - a for a, b in zip(values, values[1:]) if a != b]
        passing = Counter(text for text in texts if text not in {texts[0], texts[-1]})
        if len(steps) < 2 or not (min(steps) > 0 or max(steps) < 0) or len(set(texts[-SETTLED_SAMPLES:])) != 1:
            continue
        changes = [at for at, (a, b) in enumerate(zip(values, values[1:]), 1) if a != b]
        timed = bool(times) and len(times) == len(capture["samples"])
        at_s = [times[index] / 1000 if timed else float(index) for index, _ in seen]
        slack = max(COUNT_SLACK_S, *(b - a for a, b in zip(at_s, at_s[1:changes[-1] + 1]))) if timed else COUNT_SLACK_SAMPLES
        start, end = at_s[changes[0]], at_s[changes[-1]]
        found.setdefault((around.pop(), texts[0], texts[-1]), []).append(
            _Count(slot, passing, start - at_s[0], end - start, slack, timed))
    return found


def _same_counters(ref: dict[str, Any], impl: dict[str, Any]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """The passing numbers of each slot that counts between the same two numbers on both pages at the same time and pace."""
    ref_found, impl_found = _counters(ref), _counters(impl)
    passing: tuple[dict[str, set[str]], dict[str, set[str]]] = ({}, {})
    for key in ref_found.keys() & impl_found.keys():
        pair = ref_found[key], impl_found[key]
        if len(pair[0]) == len(pair[1]) and all(a.like(b) for a, b in zip(*pair)):
            for side, rows in zip(passing, pair):
                side.update({row.slot: set(row.shown) for row in rows})
    return passing


def _without_counting(capture: dict[str, Any], passing: dict[str, set[str]]) -> dict[str, Any]:
    """Show every passing number as the number the slot ends on."""
    last = {record["slot"]: record["text"] for sample in capture["samples"] for record in _slotted(sample) if record["slot"] in passing}
    def calm(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**record, "text": last[record["slot"]]} if record["text"] in passing.get(record.get("slot", ""), ()) else record for record in records]
    records = calm(capture["records"])
    return {**capture, "records": records, "blocks": [record["text"] for record in records],
            "samples": [calm(sample) for sample in capture["samples"]]}


def _without_clocks(capture: dict[str, Any], around: set[str]) -> dict[str, Any]:
    def same(text: str) -> str:
        bare = CLOCK.sub("<clock>", text)
        return bare if bare in around else text
    def calm(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**record, "text": same(record["text"])} for record in records]
    return {**capture, "blocks": [same(text) for text in capture["blocks"]], "records": calm(capture["records"]),
            "samples": [calm(sample) for sample in capture["samples"]]}


def _scroll_catalog(
    capture: dict[str, Any],
) -> tuple[Counter[str], dict[tuple[str, ...], set[tuple[str, ...]]]]:
    """Retain simultaneous copy counts and order without aligning unrelated frames."""
    peak: Counter[str] = Counter()
    orders: dict[tuple[str, ...], set[tuple[str, ...]]] = {}
    for sample in capture["samples"]:
        text = tuple(record["text"] for record in sample)
        peak |= Counter(text)
        orders.setdefault(tuple(sorted(text)), set()).add(text)
    return peak, orders


def _cycle(capture: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any] | None:
    """Prove recurrence of the same text at the same DOM slot in one page."""
    runs: list[tuple[int, bool, int]] = []
    for index in range(capture["phaseSampleStartIndex"], len(capture["samples"])):
        sample = capture["samples"][index]
        at_slot = [r for r in sample if r["slot"] == candidate["slot"]]
        if at_slot and (len(at_slot) != 1 or at_slot[0]["text"] != candidate["text"]):
            return None
        present = bool(at_slot)
        if runs and runs[-1][1] == present:
            run_start, state, length = runs[-1]
            runs[-1] = (run_start, state, length + 1)
        else:
            runs.append((index, present, 1))
    for first, middle, last in zip(runs, runs[1:], runs[2:]):
        if first[1] == last[1] and first[1] != middle[1]:
            present_run = first if first[1] else middle
            absent_run = middle if first[1] else first
            return {
                "present": present_run[0],
                "absent": absent_run[0],
                "recurred": last[0],
                "polarity": "present-absent-present" if first[1] else "absent-present-absent",
                "absenceLength": absent_run[2],
            }
    return _repeated_cycle(capture, candidate)


def _repeated_cycle(capture: dict[str, Any], candidate: dict[str, Any], returns: int = 2) -> dict[str, Any] | None:
    """Prove over the whole visit that a line comes and goes, as in a terminal that prints, clears and prints again.

    One return could be a reveal that follows the scroll, so two are needed. A line that is missing at the end must
    not have been away for longer than it was between two earlier appearances.
    """
    runs: list[list[int]] = []
    for index, sample in enumerate(capture["samples"]):
        at_slot = [record["text"] for record in sample if record["slot"] == candidate["slot"]]
        if at_slot and at_slot != [candidate["text"]]:
            return None
        if runs and runs[-1][1] == len(at_slot):
            runs[-1][2] += 1
        else:
            runs.append([index, len(at_slot), 1])
    shown = [position for position, run in enumerate(runs) if run[1]]
    away = [run for run in runs[shown[0]:shown[-1]] if not run[1]] if shown else []
    if len(away) < returns or (not runs[-1][1] and runs[-1][2] > max(run[2] for run in away)):
        return None
    return {"present": runs[shown[0]][0], "absent": away[0][0], "recurred": runs[shown[1]][0],
            "polarity": "present-absent-present", "absenceLength": away[0][2]}


def _cycle_proof(ref: dict[str, Any], impl: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any] | None:
    """Where both pages show, hide and show again a text that only one of them had at the end."""
    if candidate["initialViewport"] or candidate["tag"] in {"H1", "H2", "H3", "P", "A", "BUTTON"}:
        return None
    ref_cycle, impl_cycle = (_cycle(capture, candidate) for capture in (ref, impl))
    if ref_cycle is None or impl_cycle is None:
        return None
    return {
        "candidate": candidate,
        "matchedReferenceCandidatePresentSample": ref_cycle["present"],
        "matchedReferenceCandidateAbsentStartSample": ref_cycle["absent"],
        "matchedReferenceCandidateRecurredSample": ref_cycle["recurred"],
        "referenceCyclePolarity": ref_cycle["polarity"],
        "referenceAbsenceRunLength": ref_cycle["absenceLength"],
        "matchedImplementationCandidateSample": impl_cycle["present"],
        "matchedImplementationCandidateAbsentStartSample": impl_cycle["absent"],
        "matchedImplementationCandidateRecurredSample": impl_cycle["recurred"],
        "implementationCyclePolarity": impl_cycle["polarity"],
    }


def _steady_catalogs(ref: dict[str, Any], impl: dict[str, Any]) -> bool:
    """Whether the sampled states agree once lines are left out that both pages repeatedly show and hide."""
    windows = [capture["samples"][capture["phaseSampleStartIndex"]:] for capture in (ref, impl)]
    samples = [sample for window in windows for sample in window]
    seen = {(record["slot"], record["text"]): record for sample in samples for record in sample}
    held = [{(record["slot"], record["text"]) for record in sample} for sample in samples]
    passing = {key for key, record in seen.items()
               if not all(key in sample for sample in held) and not record["initialViewport"]
               # One return is enough here, because the caller proved the repetition and both pages show the line.
               and all(_repeated_cycle(capture, record, returns=1) for capture in (ref, impl))}
    left, right = ({tuple(record["text"] for record in sample if (record["slot"], record["text"]) not in passing)
                    for sample in window} for window in windows)
    return left == right


def compare_text(ref: dict[str, Any], impl: dict[str, Any]) -> dict[str, Any]:
    """Compare ordered text without dropping unmatched elements or values."""
    violations: list[dict[str, Any]] = []
    for side, capture in (("ref", ref), ("impl", impl)):
        receipt = capture.get("captureReceipt", {})
        status = receipt.get("responseStatus", 0)
        start = capture.get("phaseSampleStartIndex")
        if (
            not isinstance(capture.get("blocks"), list)
            or not isinstance(capture.get("records"), list)
            or len(capture["blocks"]) != len(capture["records"])
            or type(start) is not int
            or start < 0
            or start >= len(capture.get("samples", [])) - 2
            or receipt.get("errorDocument")
            or not 200 <= status < 400
        ):
            violations.append(
                {
                    "kind": f"{side}-capture-invalid",
                    "detail": "visible text or navigation evidence missing",
                }
            )
        if not capture.get("sweep", {}).get("reachedEnd", False):
            violations.append(
                {
                    "kind": f"{side}-scroll-incomplete",
                    "detail": "bounded sweep did not reach document end",
                }
            )
    phase: dict[str, Any] = {"accepted": False, "reason": "exact-match"}
    ref_page, impl_page = ref, impl
    if not violations:
        ref, impl = _join_clocks(ref), _join_clocks(impl)
        ref_clocks, impl_clocks = _live_clocks(ref), _live_clocks(impl)
        running = {around for around, ahead in ref_clocks.items()
                   if around in impl_clocks and _apart(ahead, impl_clocks[around]) <= CLOCK_SLACK_S}
        if running:
            ref, impl = _without_clocks(ref, running), _without_clocks(impl, running)
        ref_passing, impl_passing = _same_counters(ref, impl)
        if ref_passing:
            ref, impl = _without_counting(ref, ref_passing), _without_counting(impl, impl_passing)
    if not violations and (blinking := _blinking(ref) & _blinking(impl)):
        ref, impl = _without_blinking(ref, blinking), _without_blinking(impl, blinking)
    if not violations:
        (calm_ref, ref_slots), (calm_impl, impl_slots) = _without_scramble(ref), _without_scramble(impl)
        if min(ref_slots, impl_slots) >= SCRAMBLED_SLOTS:
            ref, impl = calm_ref, calm_impl
        # Letters drawn at random while a text appears or leaves. Both pages must settle on the same text.
        ref_edges, impl_edges = _scrambled_edges(ref), _scrambled_edges(impl)
        if wholes := {whole for whole, _ in ref_edges.values()} & {whole for whole, _ in impl_edges.values()}:
            ref, impl = _without_edges(ref, ref_edges, wholes), _without_edges(impl, impl_edges, wholes)
    ref_blocks, impl_blocks = ref.get("blocks", []), impl.get("blocks", [])
    if not violations:
        ref_catalog, impl_catalog = _catalog(ref), _catalog(impl)
        ref_peak, ref_orders = _scroll_catalog(ref)
        impl_peak, impl_orders = _scroll_catalog(impl)
        only_ref_text = set(ref_peak - impl_peak) - _growing_texts(ref) - _cut_texts(ref) - _overlapping_texts(ref, ref_peak, impl_peak)
        only_impl_text = set(impl_peak - ref_peak) - _growing_texts(impl) - _cut_texts(impl) - _overlapping_texts(impl, impl_peak, ref_peak)
        if only_ref_text or only_impl_text:
            violations.append({"kind": "scroll-window-text-catalog-mismatch", "refOnly": sorted(only_ref_text)[:20],
                               "implOnly": sorted(only_impl_text)[:20],
                               **({"note": "only the time shown by a clock differs; the pages were read at different moments"}
                                  if clock_reading_only(sorted(only_ref_text), sorted(only_impl_text)) else {})})
        if any(ref_orders[key] != impl_orders[key] for key in ref_orders.keys() & impl_orders.keys()):
            violations.append({"kind": "scroll-window-text-order-mismatch"})
        if ref_blocks == impl_blocks:
            # Only one page may have been sampled in the middle of a change.
            only_ref, only_impl = ref_catalog - impl_catalog, impl_catalog - ref_catalog
            if not (only_ref <= _handover_catalogs(ref) and only_impl <= _handover_catalogs(impl)):
                violations.append({"kind": "phase-window-text-catalog-mismatch"})
        else:
            phase["reason"] = "unproven-variance"
            proof = []
            matcher = SequenceMatcher(a=ref_blocks, b=impl_blocks, autojunk=False)
            for kind, r0, r1, i0, i1 in matcher.get_opcodes():
                if kind == "equal":
                    continue
                rows = [_cycle_proof(ref, impl, candidate) for candidate in ref["records"][r0:r1] or impl["records"][i0:i1]]
                if (r1 > r0) == (i1 > i0) or None in rows:
                    break
                proof += rows
            else:
                if proof and (ref_catalog == impl_catalog or _steady_catalogs(ref, impl)):
                    phase = {
                        "accepted": True,
                        "advisory": "bounded rendered phase variance confirmed",
                        "proof": proof,
                    }
            if not phase["accepted"]:
                violations.append({"kind": "canonical-block-sequence-mismatch"})
    return {
        "status": "fail" if violations else "pass",
        "ref": ref_page,
        "impl": impl_page,
        "actualRefUrl": ref.get("actualUrl"),
        "actualImplUrl": impl.get("actualUrl"),
        "captureReceipt": {"ref": ref.get("captureReceipt"), "impl": impl.get("captureReceipt")},
        "phaseVariance": phase,
        "phaseDiagnosis": diagnose_phase(ref, impl),
        "violations": violations,
    }


def _capture_url(
    url: str, width: int, side: str, out_dir: Path, entry: dict[str, Any] | None,
    intro_settle_ms: int | None = None,
) -> dict[str, Any]:
    from ui_clone.fast import qa, scroll_entry

    session = "text-" + uuid.uuid4().hex[:16]
    try:
        qa._open_at_width(session, url, width)
        if qa._inner_width(session) != width:
            raise ValueError(f"{side} text capture viewport differs from QA")
        if not qa.wait_intro_settle(session, out_dir / side / "intro", intro_settle_ms):
            raise ValueError(f"{side} text capture did not settle")
        if entry is not None:
            before = entry["before"][side]
            expected = "button" if entry.get("activated") is True else "absent"
            if (entry.get("status") not in ("pass", "fail")
                    or before != {"url": url, "state": expected}):
                raise ValueError(f"{side} text capture lacks measured entry state")
            scroll_entry.replay(session, side, out_dir / side / "entry", entry["selector"],
                                {side: url, "state": expected})
        result = capture_text(session)
        if result.get("actualUrl") != url:
            raise ValueError(f"{side} text capture changed destination: opened {url}, read {result.get('actualUrl')!r}")
        return result
    finally:
        qa._run_agent_browser(["agent-browser", "--session", session, "close"])


def _failure(exc: Exception) -> dict[str, Any]:
    return {
        "name": "runtime-text-sequence",
        "pass": False,
        "status": "unmeasurable",
        "detail": f"runtime text capture failed: {exc}",
    }


def check_urls(
    ref_url: str, impl_url: str, out_dir: Path, *, width: int = 1440,
    entry: dict[str, Any] | None = None, intro_settle_ms: int | None = None,
) -> dict[str, Any]:
    """Capture fresh, uniquely owned sessions without altering QA measurement pages."""
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            ref_future = pool.submit(_capture_url, ref_url, width, "ref", out_dir, entry, intro_settle_ms)
            impl_future = pool.submit(_capture_url, impl_url, width, "impl", out_dir, entry, intro_settle_ms)
            artifact = compare_text(ref_future.result(), impl_future.result())
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "runtime-text-sequence.json").write_text(
            json.dumps(artifact, indent=2), encoding="utf-8"
        )
        sequence = artifact["phaseDiagnosis"]["sequence"]
        review = "separate-windows" if sequence["dwell"] == "separate-windows" else sequence["status"]
        detail = ", ".join(v["kind"] for v in artifact["violations"])
        if artifact["status"] == "pass":
            detail = "Rendered text checks passed"
            if sequence["review"]:
                detail += ". Review transition samples separately"
        return {
            "name": "runtime-text-sequence",
            "phaseClassification": artifact["phaseDiagnosis"]["classification"],
            **({"phaseReview": review} if sequence["review"] else {}),
            "pass": artifact["status"] == "pass",
            "status": "unmeasurable"
            if any(
                v["kind"].endswith(("-capture-invalid", "-scroll-incomplete"))
                for v in artifact["violations"]
            )
            else artifact["status"],
            "detail": detail,
            "artifact": str(out_dir / "runtime-text-sequence.json"),
        }
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return _failure(exc)


def check_text(
    ref_session: str, impl_session: str, out_dir: Path, *, entry: dict[str, Any] | None = None,
    intro_settle_ms: int | None = None,
) -> dict[str, Any]:
    """Resolve observed URLs, then delegate to independently captured pages."""
    from ui_clone.fast import qa

    pages = [
        qa._unwrap_eval_json(
            qa._eval_text(session, "(() => JSON.stringify({url: location.href}))()")
        )
        for session in (ref_session, impl_session)
    ]
    urls: list[str] = []
    for page in pages:
        url = page.get("url") if isinstance(page, dict) else None
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return _failure(ValueError("missing observed HTTP(S) page URL"))
        if entry is None:
            # Earlier checks scroll the page, and many sites put the section they
            # reach in the address. A new visit starts from the page itself; a
            # "#/path" is a route and stays.
            base, mark, fragment = url.partition("#")
            url = url if fragment.startswith(("/", "!")) else base
        urls.append(url)
    width = qa._inner_width(ref_session)
    if width <= 0:
        return _failure(ValueError("missing observed viewport width"))
    return check_urls(urls[0], urls[1], out_dir, width=width, entry=entry, intro_settle_ms=intro_settle_ms)


def main() -> int:
    """Invoke the same check independently for focused browser regressions."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref_url")
    parser.add_argument("impl_url")
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--intro-settle-ms", type=int, help="introSettleMs from recon.json, for a page with a loader")
    args = parser.parse_args()
    row = check_urls(args.ref_url, args.impl_url, args.out_dir, width=args.width, intro_settle_ms=args.intro_settle_ms)
    print(json.dumps(row))
    return 0 if row["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
