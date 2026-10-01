// preload-probe.js — pre-navigation runtime instrumentation.
//
// Registered as an agent-browser `--init-script` so it runs BEFORE any page
// script (CDP `Page.addScriptToEvaluateOnNewDocument` under the hood — see
// `agent-browser skills get core --full` "Init scripts"). Existing runtime
// extraction (extract-animation-runtime.js) inspects state AFTER load, so
// IntersectionObserver thresholds/targets, rAF usage, and scroll/resize/
// pointer listener registrations are inferred from post-hoc side effects
// (computed styles, DOM class flips) rather than measured directly at the
// call site. This probe wraps the three primitives the moment the page's
// own scripts start running, so reveal thresholds and rAF-driven motion are
// OBSERVED, not inferred.
//
// Writes results to `window.__uiClonePreloadProbe` (non-enumerable, frozen
// reference so page code cannot easily clobber it). A separate read-only
// eval (preload-probe-read.js) serializes it after capture settles.
//
// Bounded memory: every array below has a hard cap so a page that thrashes
// IntersectionObserver/rAF/listeners cannot grow this into a leak over a
// multi-second capture window.
(() => {
  if (window.__uiClonePreloadProbe) return;

  const MAX_OBSERVERS = 50;
  const MAX_TARGETS_PER_OBSERVER = 100;
  const MAX_LISTENERS = 200;
  const MAX_RAF_SECONDS = 300; // 5 minutes of per-second buckets
  const MAX_RAF_ORIGINS_PER_SECOND = 20;

  const probe = {
    intersectionObservers: [],
    rafCallsPerSecond: [],
    listeners: [],
    startedAt: Date.now(),
  };

  Object.defineProperty(window, "__uiClonePreloadProbe", {
    configurable: false,
    enumerable: false,
    value: probe,
    writable: false,
  });

  const selectorOf = (el) => {
    if (!el || typeof el !== "object" || !el.tagName) return null;
    const id = el.id ? "#" + el.id : "";
    const cls = typeof el.className === "string" && el.className
      ? "." + el.className.trim().split(/\s+/).slice(0, 3).join(".")
      : "";
    return el.tagName.toLowerCase() + id + cls;
  };

  // ── IntersectionObserver ──
  const NativeIntersectionObserver = window.IntersectionObserver;
  if (typeof NativeIntersectionObserver === "function") {
    const WrappedIntersectionObserver = function PatchedIntersectionObserver(callback, options) {
      const record = {
        root: options && options.root ? selectorOf(options.root) : null,
        rootMargin: (options && options.rootMargin) || "0px",
        threshold: options && "threshold" in options ? options.threshold : 0,
        targets: [],
        firstIntersections: [],
      };
      if (probe.intersectionObservers.length < MAX_OBSERVERS) {
        probe.intersectionObservers.push(record);
      }

      const wrappedCallback = function patchedCallback(entries, observer) {
        try {
          for (const entry of entries) {
            if (entry && entry.isIntersecting) {
              const sel = selectorOf(entry.target);
              if (
                record.firstIntersections.length < MAX_TARGETS_PER_OBSERVER
                && !record.firstIntersections.some((row) => row.selector === sel)
              ) {
                record.firstIntersections.push({
                  selector: sel,
                  ts: Math.round(performance.now()),
                });
              }
            }
          }
        } catch (_e) {
          // Never let instrumentation break the page's own observer callback.
        }
        return callback.call(this, entries, observer);
      };

      const instance = new NativeIntersectionObserver(wrappedCallback, options);
      const originalObserve = instance.observe.bind(instance);
      instance.observe = function patchedObserve(target) {
        if (record.targets.length < MAX_TARGETS_PER_OBSERVER) {
          record.targets.push(selectorOf(target));
        }
        return originalObserve(target);
      };
      return instance;
    };
    WrappedIntersectionObserver.prototype = NativeIntersectionObserver.prototype;
    window.IntersectionObserver = WrappedIntersectionObserver;
  }

  // ── requestAnimationFrame: callbacks/sec + bounded call-site sampling ──
  const NativeRequestAnimationFrame = window.requestAnimationFrame;
  if (typeof NativeRequestAnimationFrame === "function") {
    let second = 0;
    let count = 0;
    const originCounts = new Map();

    const flush = () => {
      if ((count > 0 || originCounts.size > 0) && probe.rafCallsPerSecond.length < MAX_RAF_SECONDS) {
        probe.rafCallsPerSecond.push({
          second,
          count,
          origins: Array.from(originCounts.entries())
            .slice(0, MAX_RAF_ORIGINS_PER_SECOND)
            .map(([origin, originCount]) => ({ origin, count: originCount })),
        });
      }
      count = 0;
      originCounts.clear();
      second += 1;
    };

    window.requestAnimationFrame = function patchedRequestAnimationFrame(callback) {
      count += 1;
      try {
        const stack = new Error().stack || "";
        // Line 0 is "Error", line 1 is this wrapper's own frame — the
        // caller is the next one.
        const line = stack.split("\n")[2] || stack.split("\n")[1] || "unknown";
        const origin = line.trim().slice(0, 160);
        originCounts.set(origin, (originCounts.get(origin) || 0) + 1);
      } catch (_e) {
        // Stack capture is best-effort evidence, never load-bearing.
      }
      return NativeRequestAnimationFrame.call(window, callback);
    };

    // setInterval is unpatched at this point (probe installs before page
    // scripts run), so this ticker is a clean 1Hz sampling clock.
    window.setInterval(flush, 1000);
  }

  // ── addEventListener: scroll/resize/pointer/touch registrations ──
  const trackedTypes = new Set([
    "scroll",
    "resize",
    "wheel",
    "pointerdown",
    "pointermove",
    "pointerup",
    "pointerenter",
    "pointerleave",
    "touchstart",
    "touchmove",
    "touchend",
    "mousemove",
  ]);
  const originalAddEventListener = EventTarget.prototype.addEventListener;
  const targetKindOf = (target) => {
    if (target === window) return "window";
    if (target === document) return "document";
    if (target && target.nodeType === 1) return selectorOf(target) || "element";
    return "other";
  };

  EventTarget.prototype.addEventListener = function patchedAddEventListener(type, listener, options) {
    if (trackedTypes.has(type) && probe.listeners.length < MAX_LISTENERS) {
      const passive = typeof options === "object" && options !== null ? options.passive === true : false;
      const capture = typeof options === "object" && options !== null
        ? options.capture === true
        : options === true;
      probe.listeners.push({
        type,
        passive,
        capture,
        targetKind: targetKindOf(this),
      });
    }
    return originalAddEventListener.call(this, type, listener, options);
  };
})();
