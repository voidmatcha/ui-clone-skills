/** Optional page init script. Observe a single loader node and reveal class. */
export function watchHandoff({ token, loader, target, className }) {
  return (() => {
    if (window !== top) return;
    const visibility = { samples: 0, clearFrames: 0, firstClear: null, last: null };
    const log = window[token + 'handoff'] = { issue: null, events: [], visibility };
    let frame = 0, mask, subject, removed, triggered;
    // DOM removal and class changes alone say nothing about a hidden parent.
    // This observes geometry and styles, never painting or occlusion by other layers.
    function state(el) {
      if (!el.isConnected) return 'detached';
      for (let node = el; node; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (style.display === 'none' || Number(style.opacity) === 0 ||
            (node === el && style.visibility !== 'visible')) return 'hidden';
      }
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) return 'empty';
      if (r.bottom <= 0 || r.right <= 0 || r.top >= innerHeight || r.left >= innerWidth)
        return 'offscreen';
      return 'in-view';
    }
    function countFrame() {
      if (log.issue || window[token]?.done) return observer.disconnect();
      frame++;
      if (mask && subject && triggered) {
        const loader = state(mask), target = state(subject);
        // An empty wrapper can still paint full-size descendants.
        const clear = ['hidden', 'detached', 'offscreen'].includes(loader) && target === 'in-view';
        const sample = { frame, afterTriggerMs: performance.now() - triggered.at, loader, target, clear };
        visibility.samples++;
        visibility.last = sample;
        if (clear) {
          visibility.firstClear ??= sample;
          visibility.clearFrames++;
        }
      }
      requestAnimationFrame(countFrame);
    }
    requestAnimationFrame(countFrame);
    function inspect() {
      if (window[token]?.done) return observer.disconnect();
      const at = performance.now();
      function mark(type) {
        const event = { type, frame, at };
        log.events.push(event);
        return event;
      }
      function stop(issue) {
        log.issue = issue;
        observer.disconnect();
      }
      try {
        const masks = document.querySelectorAll(loader);
        const elements = document.querySelectorAll(target);
        if (masks.length > 1 || elements.length > 1) return stop('ambiguous');
        if (mask && masks.length && masks[0] !== mask) return stop('loader-replaced');
        if (removed && mask.isConnected) return stop('loader-returned');
        if (subject && elements[0] !== subject) return stop('target-replaced');
        if (!mask && masks.length) {
          mask = masks[0];
          mark('attached');
        }
        if (!subject && elements.length) {
          subject = elements[0];
          if (subject.classList.contains(className)) return stop('already-triggered');
        }
        if (mask && !mask.isConnected && !removed) removed = mark('removed');
        if (subject?.classList.contains(className) && !triggered) triggered = mark('triggered');
      } catch {
        stop('invalid-selector');
      }
    }
    const observer = new MutationObserver(inspect);
    observer.observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] });
    inspect();
  })();
}

export function summarizeHandoff(run) {
  const { events = [], issue } = run.handoff ?? {};
  const removal = events.find(e => e.type === 'removed');
  const trigger = events.find(e => e.type === 'triggered');
  const visibility = run.handoff?.visibility ?? null;
  const out = { events, issue: issue ?? null, frameDelta: null, elapsedMs: null, visibility };
  if (!run.done || run.issues.length) out.issue = 'interrupted-visit';
  else if (!out.issue && (!removal || !trigger)) out.issue = 'missing-event';
  if (!out.issue) {
    out.frameDelta = trigger.frame - removal.frame;
    out.elapsedMs = trigger.at - removal.at;
  }
  return out;
}
