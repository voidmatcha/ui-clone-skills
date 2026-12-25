import { observeInputFrames } from './motion-fit/live.js';
import { sampleFrameClock } from './scroll-clock.mjs';
import { bindScrollSubjects } from './scroll-subjects.mjs';

// Chromium only. Search the immediate scope of the native scroll listener for
// a matching class, never retain its script, scope bindings or unrelated nodes.
async function findController(send, inspectModule) {
  const evaluate = async expression => (await send('Runtime.evaluate', { expression })).result;
  const props = objectId => send('Runtime.getProperties', { objectId, ownProperties: true });
  const root = await evaluate('(() => window)()');
  async function listener() {
    const { listeners } = await send('DOMDebugger.getEventListeners', { objectId: root.objectId, depth: 1 });
    const handlers = listeners.filter(r => r.type === 'scroll').map(r => r.originalHandler || r.handler)
      .filter(h => h?.objectId && ['animatedScroll', 'targetScroll', 'actualScroll'].every(k => h.description?.includes(k)));
    if (handlers.length !== 1) throw Error('Expected a unique document scroll listener');
    return handlers[0];
  }
  const handler = await listener();
  async function verify() {
    const current = await listener();
    const same = await send('Runtime.callFunctionOn', {
      objectId: handler.objectId, arguments: [{ objectId: current.objectId }], returnByValue: true,
      functionDeclaration: 'function(other) {return (() => this === other)()}',
    });
    if (!same.result?.value) throw Error('Replaced document scroll listener');
  }
  // Require instance identity as well as shape, even for a named global.
  const match = async objectId => (await send('Runtime.callFunctionOn', {
    objectId, arguments: [{ objectId: handler.objectId }],
    functionDeclaration: `function(listener) { return (() => this.find(o =>
      o?.onNativeScroll === listener && typeof o.raf === 'function' &&
      typeof o.scrollTo === 'function' && o.options?.wrapper === window))() }`,
  })).result?.objectId;
  const exposed = await evaluate('(() => [window.lenis, window.__lenis])()');
  const direct = await match(exposed.objectId);
  if (direct) return { objectId: direct, verify, source: 'global' };
  if (!inspectModule) throw Error('No exposed document scroll controller');
  async function instance(cls) {
    // Do not enumerate arbitrary prototypes. Confirm a scroll implementation
    // in the class itself before asking for its instances.
    if (!cls?.objectId || cls.type !== 'function' ||
        !['animatedScroll', 'onNativeScroll', 'wheelMultiplier'].every(k => cls.description?.includes(k))) return;
    const proto = (await props(cls.objectId)).result.find(p => p.name === 'prototype')?.value;
    if (!proto?.objectId || proto.className === 'Function') return;
    const supported = await send('Runtime.callFunctionOn', {
      objectId: proto.objectId, returnByValue: true,
      functionDeclaration: 'function() {return (()=>this !== Object.prototype && typeof this.destroy === "function" && typeof this.scrollTo === "function")()}',
    });
    if (!supported.result?.value) return;
    const { objects } = await send('Runtime.queryObjects', { prototypeObjectId: proto.objectId });
    return match(objects.objectId);
  }
  const published = await instance(await evaluate('(() => window.Lenis)()'));
  if (published) return { objectId: published, verify, source: 'constructor' };
  const { internalProperties } = await props(handler.objectId);
  const scopes = internalProperties?.find(p => p.name === '[[Scopes]]')?.value;
  if (scopes?.objectId) {
    const list = (await props(scopes.objectId)).result;
    const scope = list.find(p => /^(Closure|Module)/.test(p.value?.description))?.value;
    if (scope?.objectId) {
      const classes = (await props(scope.objectId)).result.filter(({ value }) =>
        value?.type === 'function' && ['animatedScroll', 'onNativeScroll', 'wheelMultiplier']
          .every(k => value.description?.includes(k)));
      if (classes.length === 1) {
        const id = await instance(classes[0].value);
        if (id) return { objectId: id, verify, source: 'listener' };
      }
    }
  }
  throw Error('Document scroll controller unavailable');
}

// Serialized into an existing page. Sample the declared curve before input;
// never infer a clock or easing by searching later scroll positions.
function describe() {
  const o = this.options;
  if (o.wrapper !== window || o.gestureOrientation === 'horizontal' || o.orientation === 'horizontal' || o.infinite || !o.smoothWheel ||
      !Number.isFinite(this.time) || !Number.isFinite(o.wheelMultiplier) || o.wheelMultiplier <= 0)
    throw Error('Unsupported scrolling mode');
  if (o.duration != null && !Number.isFinite(o.duration)) throw Error('Invalid duration');
  const durationMs = (o.duration ?? 0) * 1000;
  // Only recognize the direct assignment to the destination parameter.
  // Older builds retain a commented-out assignment in unminified source.
  const source = Function.prototype.toString.call(this.scrollTo)
    .replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\/\*[\s\S]*?\*\/|\/\/[^\r\n]*/g, ' ');
  const target = /^\s*([$\w]+)\s*=>/.exec(source)?.[1] ??
    /^[^(]*\(\s*([$\w]+)\s*[,)]/.exec(source)?.[1];
  const assignments = /(?:^|[^\w$.])([$\w]+)\s*=\s*Math\.round\(\s*\1\s*\)(?=\s*[,;})]|\s*$|[ \t]*[\r\n])/g;
  const rounding = Array.from(source.matchAll(assignments)).some(match => match[1] === target);
  const base = { wheelMultiplier: o.wheelMultiplier, roundTarget: rounding };
  if (durationMs > 0 && Number.isFinite(durationMs) && typeof o.easing === 'function') {
    // Exact endpoints are handled by the controller. Sample the limits
    // from inside the interval to preserve easing jumps at 0 or 1.
    const samples = Array.from({ length: 1025 }, (_, i) =>
      o.easing(i === 0 ? Number.EPSILON : i === 1024 ? 1 - Number.EPSILON : i / 1024));
    if (!samples.every(Number.isFinite)) throw Error('Invalid easing');
    return { ...base, durationMs, samples };
  }
  if (durationMs !== 0 || !Number.isFinite(o.lerp) || o.lerp <= 0) throw Error('Unknown controller rule');
  return { ...base, lerp: o.lerp };
}

// Keep identity checks in the page. No function or object from the page is
// retained after the CDP group is released.
function bindRule(describe) {
  const options = this.options, node = document.scrollingElement;
  const { onNativeScroll, scrollTo, raf } = this;
  const keys = ['wrapper', 'orientation', 'gestureOrientation', 'infinite', 'smoothWheel',
    'wheelMultiplier', 'duration', 'easing', 'lerp'];
  const values = keys.map(k => options[k]);
  return {
    rule: describe.call(this),
    current: (inspect = false) => {
      if (node !== document.scrollingElement || this.options !== options ||
          keys.some((k, i) => !Object.is(options[k], values[i])) ||
          this.onNativeScroll !== onNativeScroll || this.scrollTo !== scrollTo || this.raf !== raf)
        throw Error('Changed controller');
      const reason = this.isStopped ? 'stopped' : this.isLocked ? 'locked' :
        !(this.limit > 0 && Number.isFinite(this.limit)) ? 'missing scroll range' : null;
      if (inspect) return { reason, ms: this.time, limitPx: this.limit };
      if (reason) throw Error('Controller ' + reason);
      return this;
    },
  };
}

function arm(observe, read, count, timeoutMs, frameClock, bind, plan) {
  const node = document.scrollingElement, aborter = new AbortController();
  const stamp = frameClock && window[Symbol.for('ui-clone.frame-clock')];
  this.current();
  let initial, binding;
  const capture = observe('wheel', () => {
    const controller = this.current();
    initial ??= { startPx: controller.animatedScroll, targetPx: controller.targetScroll, limitPx: controller.limit };
    if (!Object.values(initial).every(Number.isFinite) || controller.limit !== initial.limitPx)
      throw Error('Invalid or changed controller bounds');
    const clock = stamp && stamp();
    // Bind on the trusted event, after the lead-in, separately on each leg.
    if (plan) binding ??= bind(plan);
    return [
      { node, key: 'controllerMs', value: controller.time },
      { node, key: 'documentPx', value: node.scrollTop },
      ...(clock ? [
        { node, key: 'frameSerial', value: clock.serial },
        { node, key: 'frameDisplayMs', value: clock.display },
        { node, key: 'frameWallMs', value: clock.wall },
      ] : []),
      ...(binding ? binding.readAvailable() : read()),
    ];
  }, count, timeoutMs, aborter.signal);
  const subjects = () => binding ? { subjects: binding.subjects } : {};
  const result = capture.then(trace => ({ trace, initial, ...subjects() }),
    err => ({ error: err.message, partial: err.partial, ...subjects() }));
  result.cancel = () => aborter.abort();
  return result;
}

// A fresh, short-lived CDP session owns every handle. Caller supplies an
// isolated page. The optional reader must be a self-contained page function.
export async function connectScrollController(page, { inspectModule = false } = {}) {
  if (typeof inspectModule !== 'boolean') throw new TypeError('Expected a boolean inspectModule');
  const session = await page.context().newCDPSession(page);
  const send = (method, params) => session.send(method, {
    ...params,
    ...(['Runtime.evaluate', 'Runtime.callFunctionOn', 'Runtime.queryObjects'].includes(method)
      ? { objectGroup: 'scroll-controller' } : {}),
  });
  let closed = false, recording = false;
  let arming;
  async function cancel() {
    if (!arming) return;
    const pending = await arming.catch(() => null);
    if (pending?.result?.subtype === 'promise') {
      await send('Runtime.callFunctionOn', {
        objectId: pending.result.objectId, functionDeclaration: 'function() {return (() => this.cancel())()}',
      }).catch(() => {});
    }
  }
  async function close() {
    if (closed) return;
    closed = true;
    await cancel();
    await send('Runtime.releaseObjectGroup', { objectGroup: 'scroll-controller' }).catch(() => {});
    await session.detach().catch(() => {});
  }
  try {
    const { objectId, source, verify } = await findController(send, inspectModule);
    const binding = await send('Runtime.callFunctionOn', {
      objectId, functionDeclaration: 'function() {return (() => (' + bindRule + ').call(this, (' + describe + ')))()}',
    });
    const bindingId = binding.result?.objectId;
    if (binding.exceptionDetails || !bindingId) throw Error('Unsupported document scroll rule');
    const description = await send('Runtime.callFunctionOn', {
      objectId: bindingId, functionDeclaration: 'function() {return (() => this.rule)()}', returnByValue: true,
    });
    const rule = description.result?.value;
    if (description.exceptionDetails || !rule) throw Error('Unsupported document scroll rule');
    if (rule.samples) Object.freeze(rule.samples);
    Object.freeze(rule);
    // Optional preflight, before choosing subjects. Never dispatch a test
    // input, skip an observed frame or silently retry a gesture.
    async function waitForReady(timeoutMs = 5000) {
      if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > 120000)
        throw Error('Invalid readiness timeout');
      const start = performance.now();
      let previous, reason = 'no advancing clock';
      const timeout = () => Error('Controller readiness timeout (' + reason + ')');
      // A busy renderer can stall a single CDP round trip indefinitely.
      // Use one absolute budget across state reads, identity checks and waits.
      const bounded = async run => {
        const left = timeoutMs - (performance.now() - start);
        if (left <= 0) throw timeout();
        let timer;
        const expired = new Promise((_, reject) => {
          timer = setTimeout(() => reject(timeout()), Math.ceil(left));
        });
        try {
          return await Promise.race([run(), expired]);
        } finally {
          clearTimeout(timer);
        }
      };
      while (performance.now() - start < timeoutMs) {
        if (closed || recording) throw Error('Controller unavailable or already recording');
        const reply = await bounded(() => send('Runtime.callFunctionOn', {
          objectId: bindingId, returnByValue: true,
          functionDeclaration: 'function() {return (() => this.current(true))()}',
        }));
        if (reply.exceptionDetails || !reply.result?.value) throw Error('Changed controller');
        const state = reply.result.value;
        reason = state.reason || 'no stable range and advancing clock';
        if (!state.reason && Number.isFinite(state.ms) && previous &&
            previous.limitPx === state.limitPx && state.ms > previous.ms) {
          await bounded(verify);
          if (closed || recording) throw Error('Controller unavailable or already recording');
          const waitMs = performance.now() - start;
          if (waitMs >= timeoutMs) break;
          return { waitMs, limitPx: state.limitPx, diagnosticOnly: true, acceptanceEligible: false };
        }
        previous = state.reason || !Number.isFinite(state.ms) ? null : state;
        const left = timeoutMs - (performance.now() - start);
        if (left > 0) await bounded(() => page.waitForTimeout(Math.min(left, 50)));
      }
      throw timeout();
    }
    async function recordWheel(deltaY, {
      read, subjects, count = 60, timeoutMs = 15000, leadMs = 350, frameClock = false,
    } = {}) {
      if (closed || recording) throw Error('Controller unavailable or already recording');
      if (!Number.isFinite(deltaY) || !deltaY || (read !== undefined && typeof read !== 'function') ||
          typeof frameClock !== 'boolean' ||
          (subjects !== undefined && (read !== undefined || !Array.isArray(subjects) ||
            !subjects.length || subjects.length > (frameClock ? 14 : 15))) ||
          !Number.isSafeInteger(count) || count < 1 || count > 256 ||
          !Number.isSafeInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > 120000 ||
          !Number.isSafeInteger(leadMs) || leadMs < 0 || leadMs >= timeoutMs) throw Error('Invalid wheel options');
      recording = true;
      try {
        let calibration;
        if (frameClock) {
          const reply = await send('Runtime.callFunctionOn', {
            objectId: bindingId, returnByValue: true, awaitPromise: true,
            functionDeclaration: 'function() {return (() => (' + sampleFrameClock + ').call(this))()}',
          });
          calibration = reply.result?.value;
          if (reply.exceptionDetails || !Array.isArray(calibration) || calibration.length !== 24)
            throw Error('Frame clock calibration failed. Install it before navigation and check controller readiness');
          if (closed) throw Error('Controller closed');
        }
        await verify();
        if (closed) throw Error('Controller closed');
        arming = send('Runtime.callFunctionOn', {
          objectId: bindingId, arguments: [{ value: subjects ?? null }],
          functionDeclaration: 'function(plan) {return (() => (' + arm + ').call(this, (' +
            observeInputFrames + '), (' + Function.prototype.toString.call(read ?? (() => [])) + '),' +
            count + ',' + timeoutMs + ',' + frameClock + ',(' + (subjects ? bindScrollSubjects : 'null') + '),plan))()}',
        });
        const armed = await arming;
        if (closed) throw Error('Controller closed');
        if (armed.exceptionDetails || armed.result?.subtype !== 'promise') {
          const description = armed.exceptionDetails?.exception?.description || '';
          const known = /^(?:Error: )?(Changed controller|Controller (?:stopped|locked|missing scroll range))\b/.exec(description);
          throw Error('Wheel probe failed to arm' + (known ? ' (' + known[1] + ')' : ''));
        }
        await page.waitForTimeout(leadMs);
        if (closed) throw Error('Controller closed');
        await page.mouse.wheel(0, deltaY);
        const result = await send('Runtime.awaitPromise', { promiseObjectId: armed.result.objectId, returnByValue: true });
        arming = undefined;
        const data = result.result?.value;
        if (!data?.trace) throw Object.assign(new Error(data?.error || 'Incomplete wheel observation'),
          { partial: data?.partial, subjects: data?.subjects });
        const { action } = data.trace;
        if (action.deltaMode !== 0 || action.deltaX !== 0 || action.deltaY !== deltaY || data.trace.previousRafMs === null)
          throw Error('Unexpected wheel input or missing display anchor');
        await verify();
        return calibration ? { ...data, calibration, plannedFrames: count } : data;
      } finally {
        await cancel();
        arming = undefined;
        recording = false;
      }
    }
    return { source, rule, waitForReady, recordWheel, close, diagnosticOnly: true, acceptanceEligible: false };
  } catch (error) {
    await close();
    throw error;
  }
}
