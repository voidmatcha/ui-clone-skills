// preload-probe-read.js — read-out IIFE for the pre-navigation preload probe.
//
// Fed to `agent-browser eval --stdin` AFTER preload-probe.js has been
// registered via `--init-script` and the page has been given time to settle
// (IntersectionObservers fire, rAF loops run a few ticks, listeners
// register). Returns a JSON string; capture-preload-probe.sh parses and
// writes it to `preload-probe.json`.
(() => {
  const probe = window.__uiClonePreloadProbe;
  if (!probe) {
    return JSON.stringify({
      captureStatus: "not-installed",
      captureError: {
        kind: "probe-missing",
        message: "window.__uiClonePreloadProbe was not present; the init script did not run before page scripts",
      },
      intersectionObservers: null,
      rafCallsPerSecond: null,
      listeners: null,
      generatedAt: new Date().toISOString(),
    });
  }

  return JSON.stringify({
    captureStatus: "ok",
    captureError: null,
    intersectionObservers: probe.intersectionObservers,
    rafCallsPerSecond: probe.rafCallsPerSecond,
    listeners: probe.listeners,
    startedAt: probe.startedAt,
    generatedAt: new Date().toISOString(),
  });
})()
