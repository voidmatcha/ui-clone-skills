import assert from 'node:assert/strict';
import test from 'node:test';
import { connectScrollController } from '../skills/visual-debug/scripts/scroll-controller.mjs';

// Mimic the global-controller CDP path without injecting code in a browser.
// The serialized rule resolver is executed against an isolated window stand-in.
function client(scrollTo, stall) {
  const window = {};
  const controller = {
    scrollTo, time: 100, limit: 500, animatedScroll: 0, targetScroll: 0,
    options: { wrapper: window, smoothWheel: true, wheelMultiplier: 1, lerp: 0.1 },
  };
  let reads = 0, binding, released = false;
  const session = {
    async detach() { released = true; },
    async send(method, params) {
      if (method === 'Runtime.evaluate') return { result: { objectId: 'global' } };
      if (method === 'DOMDebugger.getEventListeners') {
        if (stall === 'identity' && reads) return new Promise(() => {});
        return { listeners: [{ type: 'scroll', handler: {
          objectId: 'listener', description: 'animatedScroll targetScroll actualScroll',
        } }] };
      }
      if (method === 'Runtime.releaseObjectGroup') return {};
      assert.equal(method, 'Runtime.callFunctionOn');
      if (params.objectId === 'global') return { result: { objectId: 'instance' } };
      if (params.objectId === 'listener') return { result: { value: true } };
      if (params.objectId === 'instance') {
        const bind = Function('window', 'document', 'return (' + params.functionDeclaration + ')')(window, {});
        binding = bind.call(controller);
        return { result: { objectId: 'binding' } };
      }
      assert.equal(params.objectId, 'binding');
      if (params.functionDeclaration.includes('this.rule')) return { result: { value: binding.rule } };
      if (stall === 'clock') return new Promise(() => {});
      return { result: { value: { ms: ++reads, reason: null, limitPx: 500 } } };
    },
  };
  return {
    context: () => ({ newCDPSession: async () => session }),
    waitForTimeout: () => Promise.resolve(), released: () => released,
  };
}

test('only rounding of the scroll destination establishes the rounding rule', async () => {
  const variants = [
    [function scrollTo(t) { t = Math.round(t); this.targetScroll = t; }, true],
    [function scrollTo(t) { let speed = 0.5; speed = Math.round(speed); this.targetScroll = t; }, false],
    [function scrollTo(t) {
      // t = Math.round(t)
      this.targetScroll = t;
    }, false],
    [function scrollTo($t) { $t = Math.round($t); this.targetScroll = $t; }, true],
    [function scrollTo(t) { this.label = 't = Math.round(t)'; this.targetScroll = t; }, false],
    [t => { const floor = Math.floor(0); t = Math.round(t); return Math.max(t, floor); }, true],
    [function scrollTo(t) { t = Math.round(t) + 10; this.targetScroll = t; }, false],
  ];
  for (const [method, expected] of variants) {
    const probe = await connectScrollController(client(method));
    try {
      assert.equal(probe.rule.roundTarget, expected);
    } finally {
      await probe.close();
    }
  }
});

for (const stage of ['clock', 'identity']) {
  test('preflight deadline also bounds a stalled ' + stage + ' read', async () => {
    const page = client(function scrollTo(t) { this.targetScroll = t; }, stage);
    const probe = await connectScrollController(page);
    let timer;
    try {
      const failed = new Promise((_, reject) => {
        timer = setTimeout(() => reject(Error('unbounded preflight')), 1000);
      });
      await assert.rejects(Promise.race([probe.waitForReady(40), failed]), /Controller readiness timeout/);
    } finally {
      clearTimeout(timer);
      await probe.close();
    }
    assert.ok(page.released());
  });
}
