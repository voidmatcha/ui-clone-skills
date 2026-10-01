"""Pre-navigation preload probe wraps IntersectionObserver/rAF/listeners.

Mirrors the node-harness pattern in test_scroll_input_capture.py: eval the
real preload-probe.js against a minimal fake DOM/browser environment and
assert on window.__uiClonePreloadProbe, so the probe logic is proven without
a real browser.
"""

import json
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/extract/preload-probe.js"

HARNESS = """
const fs = require('fs');

class FakeEventTarget {}
FakeEventTarget.prototype.addEventListener = function (type, listener, options) {
  this.__calls = this.__calls || [];
  this.__calls.push([type, listener, options]);
};
global.EventTarget = FakeEventTarget;

const window = new FakeEventTarget();
const document = new FakeEventTarget();
global.window = window;
global.document = document;
global.performance = { now: () => 123 };

function FakeIntersectionObserver(callback, options) {
  this.callback = callback;
  this.options = options;
  this.observeCalls = [];
}
FakeIntersectionObserver.prototype.observe = function (target) {
  this.observeCalls.push(target);
};
window.IntersectionObserver = FakeIntersectionObserver;

const rafRegistered = [];
window.requestAnimationFrame = (cb) => {
  rafRegistered.push(cb);
  return rafRegistered.length;
};
let capturedFlush = null;
window.setInterval = (fn) => {
  capturedFlush = fn;
  return 1;
};

eval(fs.readFileSync(process.argv[1], 'utf8'));

const probe = window.__uiClonePreloadProbe;

// --- IntersectionObserver ---
const seenCallbacks = [];
const cb = (entries) => seenCallbacks.push(entries);
const observer = new window.IntersectionObserver(cb, { root: null, rootMargin: '10px', threshold: [0, 0.5] });
const target1 = { tagName: 'DIV', id: 'hero', className: 'foo bar', nodeType: 1 };
observer.observe(target1);
// Fire an intersection via the wrapped callback (stored on the instance by
// the fake constructor as `callback`).
observer.callback([{ isIntersecting: true, target: target1 }], observer);
// A second, non-intersecting entry must not be recorded.
observer.callback([{ isIntersecting: false, target: target1 }], observer);

// --- requestAnimationFrame ---
window.requestAnimationFrame(() => {});
window.requestAnimationFrame(() => {});
capturedFlush(); // simulate one 1s tick

// --- addEventListener ---
window.addEventListener('scroll', () => {}, { passive: true });
document.addEventListener('resize', () => {});
window.addEventListener('click', () => {}); // untracked type
new EventTarget().addEventListener('touchmove', () => {}, { capture: true });

console.log(JSON.stringify({
  intersectionObservers: probe.intersectionObservers,
  observeCallForwarded: observer.observeCalls.length === 1 && observer.observeCalls[0] === target1,
  callbackForwarded: seenCallbacks.length === 2,
  rafForwarded: rafRegistered.length === 2,
  rafCallsPerSecond: probe.rafCallsPerSecond,
  listeners: probe.listeners,
}));
"""


def _run() -> dict:
    result = subprocess.run(
        ["node", "-e", HARNESS, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    data: dict = json.loads(result.stdout)
    return data


def test_intersection_observer_wrapper_records_options_targets_and_first_intersections() -> None:
    data = _run()
    assert data["observeCallForwarded"] is True
    assert data["callbackForwarded"] is True
    observers = data["intersectionObservers"]
    assert len(observers) == 1
    entry = observers[0]
    assert entry["root"] is None
    assert entry["rootMargin"] == "10px"
    assert entry["threshold"] == [0, 0.5]
    assert entry["targets"] == ["div#hero.foo.bar"]
    # Only the isIntersecting=true entry is recorded, and only once.
    assert entry["firstIntersections"] == [{"selector": "div#hero.foo.bar", "ts": 123}]


def test_raf_wrapper_forwards_calls_and_counts_per_second_bucket() -> None:
    data = _run()
    assert data["rafForwarded"] is True
    buckets = data["rafCallsPerSecond"]
    assert len(buckets) == 1
    assert buckets[0]["second"] == 0
    assert buckets[0]["count"] == 2
    assert isinstance(buckets[0]["origins"], list)


def test_listener_wrapper_tracks_only_scroll_family_types_with_declared_passive_capture() -> None:
    data = _run()
    listeners = data["listeners"]
    assert {"type": "scroll", "passive": True, "capture": False, "targetKind": "window"} in listeners
    assert {"type": "resize", "passive": False, "capture": False, "targetKind": "document"} in listeners
    assert not any(row["type"] == "click" for row in listeners)
    assert {"type": "touchmove", "passive": False, "capture": True, "targetKind": "other"} in listeners
