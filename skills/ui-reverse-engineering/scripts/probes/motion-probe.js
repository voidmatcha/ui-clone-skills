/* Runtime inventory for animation systems, triggers, and input drivers. */

function instrumentMotion() {
  const W = window;
  if (W.__uiCloneMotionTrace) return;
  const trace = { intersectionObservers: [], animationFrames: 0, listeners: [], mutationObservers: 0 };
  W.__uiCloneMotionTrace = trace;
  // Snapshotting getAnimations() misses short transitions that finish before
  // recon settles. Keep separate element identities even for repeated cards.
  const identities = new WeakMap();
  const starts = trace.starts = { events: [], dropped: 0, writes: [], writesLimited: false };
  let nextId = 0;
  const recordStart = event => {
    if (!event.isTrusted || !event.target?.tagName) return;
    if (starts.events.length >= 384) { starts.dropped++; return; }
    if (!identities.has(event.target)) identities.set(event.target, ++nextId);
    const selector = elementSelector(event.target);
    const name = String(event.propertyName || event.animationName || '');
    starts.events.push({
      kind: event.type, name: name.slice(0, 128), id: identities.get(event.target),
      target: selector.slice(0, 384), pseudo: event.pseudoElement || '',
      shortened: selector.length > 384 || name.length > 128, ms: event.timeStamp,
    });
  };
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('transitionrun', recordStart, true);
    document.addEventListener('animationstart', recordStart, true);
    // JS-driven effects can skip CSS events. Style writes are leads only.
    // Read inline values without forcing style or layout, at most once per batch.
    if (typeof MutationObserver === 'function') {
      const seen = new WeakMap();
      let budget = 4096;
      const observer = new MutationObserver(records => {
        const batch = new Set();
        for (const { target } of records) {
          if (--budget < 0 || starts.writes.length >= 128) {
            starts.writesLimited = true;
            observer.disconnect();
            return;
          }
          if (batch.has(target) || !target.style) continue;
          batch.add(target);
          const style = target.style;
          const signature = [style.transform, style.translate, style.scale, style.rotate,
            style.opacity, style.clipPath].join('|');
          const previous = seen.get(target);
          if (previous === signature || previous === null) continue;
          if (previous === undefined) { seen.set(target, signature); continue; }
          seen.set(target, null);
          if (!identities.has(target)) identities.set(target, ++nextId);
          starts.writes.push({ id: identities.get(target),
            target: elementSelector(target).slice(0, 384), ms: performance.now() });
        }
      });
      observer.observe(document, { subtree: true, attributes: true, attributeFilter: ['style'] });
    }
  }
  try {
    const NativeObserver = W.IntersectionObserver;
    const NativeMutationObserver = W.MutationObserver;
    // A first delivery can contain every label. Allow a larger initial batch
    // while keeping the total entry budget fixed across all observers.
    const limits = { observers: 32, targets: 64, deliveries: 128, entries: 128, totalEntries: 4096,
      mutations: 32, thresholds: 32, string: 384 };
    const io = trace.intersectionTrace = { limits, dropped: {
      observers: 0, targets: 0, deliveries: 0, entries: 0, mutations: 0,
      thresholds: 0, strings: 0, errors: 0 }, deliveryCount: 0, entryCount: 0 };
    const finite = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
    const now = () => finite(performance.now());
    const clipped = value => {
      const text = String(value);
      if (text.length > limits.string) io.dropped.strings++;
      return text.slice(0, limits.string);
    };
    const identity = element => {
      if (!element || !element.tagName) return null;
      if (!identities.has(element)) identities.set(element, ++nextId);
      return { id: identities.get(element), target: clipped(elementSelector(element)) };
    };
    const box = rect => rect ? { x: finite(rect.x), y: finite(rect.y),
      width: finite(rect.width), height: finite(rect.height) } : null;
    if (NativeObserver) {
      W.IntersectionObserver = new Proxy(NativeObserver, {
        construct(Native, args, newTarget) {
          const callback = args[0];
          if (typeof callback !== 'function') return Reflect.construct(Native, args, newTarget);
          let row = null;
          function deliver(entries, observer) {
            let delivery = null, mutations = null, mutationReady = false;
            try {
              if (row && io.deliveryCount >= limits.deliveries) io.dropped.deliveries++;
              else if (row) {
                delivery = { deliveredMs: now(), entries: [], synchronousMutations: [],
                  mutationScope: 'synchronous callback batch; association is not causal',
                  mutationStatus: 'unavailable', callbackThrew: false };
                io.deliveryCount++;
                row.deliveries.push(delivery);
                const limit = Math.min(limits.entries, limits.totalEntries - io.entryCount);
                io.dropped.entries += Math.max(0, entries.length - limit);
                for (const entry of Array.prototype.slice.call(entries, 0, limit)) {
                  io.entryCount++;
                  delivery.entries.push({ ...identity(entry.target), timeMs: finite(entry.time),
                    ratio: finite(entry.intersectionRatio), isIntersecting: entry.isIntersecting === true,
                    box: box(entry.boundingClientRect), rootBounds: box(entry.rootBounds),
                    intersectionRect: box(entry.intersectionRect) });
                }
                if (typeof NativeMutationObserver === 'function' && typeof document !== 'undefined') {
                  mutations = new NativeMutationObserver(() => {});
                  mutations.observe(document, { subtree: true, attributes: true,
                    attributeFilter: ['class', 'style', 'hidden', 'aria-hidden', 'aria-expanded',
                      'aria-selected', 'data-in-view'] });
                  mutationReady = true;
                  delivery.mutationStatus = 'observing';
                }
              }
            } catch (_) { io.dropped.errors++; }
            let completed = false;
            try {
              const result = Reflect.apply(callback, this, arguments);
              completed = true;
              return result;
            } finally {
              if (delivery) delivery.callbackThrew = !completed;
              try {
                if (delivery) delivery.endedMs = now();
                if (mutations && mutationReady) {
                  const records = mutations.takeRecords();
                  io.dropped.mutations += Math.max(0, records.length - limits.mutations);
                  delivery.mutationStatus = records.length > limits.mutations ? 'limited' : 'observed';
                  for (const record of records.slice(0, limits.mutations)) {
                    if (record.type !== 'attributes') continue;
                    delivery.synchronousMutations.push({ ...identity(record.target),
                      attribute: clipped(record.attributeName) });
                  }
                }
              } catch (_) {
                io.dropped.errors++;
                if (delivery) delivery.mutationStatus = 'unavailable';
              } finally {
                try { mutations?.disconnect(); } catch (_) { io.dropped.errors++; }
              }
            }
          }
          const observer = Reflect.construct(Native, [deliver, ...args.slice(1)], newTarget);
          if (trace.intersectionObservers.length >= limits.observers) {
            io.dropped.observers++;
            return observer;
          }
          try {
            // Read normalized native options after construction. The caller's
            // options getters are evaluated only by the native constructor.
            const root = observer.root, margin = observer.rootMargin, thresholds = observer.thresholds;
            row = { options: { root: root ? clipped(elementSelector(root)) : null,
              rootMargin: clipped(margin), threshold: [] }, targets: [], targetRecords: [], deliveries: [] };
            trace.intersectionObservers.push(row);
            const { scrollMargin, trackVisibility, delay } = observer;
            if (typeof scrollMargin === 'string') row.options.scrollMargin = clipped(scrollMargin);
            if (typeof trackVisibility === 'boolean') row.options.trackVisibility = trackVisibility;
            if (Number.isFinite(delay)) row.options.delay = delay;
            if (Array.isArray(thresholds)) {
              io.dropped.thresholds += Math.max(0, thresholds.length - limits.thresholds);
              row.options.threshold = thresholds.slice(0, limits.thresholds).map(finite);
            }
            row.rootId = identity(root)?.id ?? null;
            const registered = new WeakSet();
            const nativeObserve = observer.observe;
            observer.observe = function (element) {
              const result = Reflect.apply(nativeObserve, this, arguments);
              try {
                if (this === observer && !registered.has(element)) {
                  registered.add(element);
                  if (row.targets.length >= limits.targets) io.dropped.targets++;
                  else {
                    const target = identity(element);
                    if (target) { row.targets.push(target.target); row.targetRecords.push(target); }
                  }
                }
              } catch (_) { io.dropped.errors++; }
              return result;
            };
          } catch (_) { io.dropped.errors++; }
          return observer;
        },
      });
    }
  } catch (_) {}
  try {
    const nativeFrame = W.requestAnimationFrame.bind(W);
    W.requestAnimationFrame = function (callback) {
      trace.animationFrames += 1;
      return nativeFrame(callback);
    };
  } catch (_) {}
  try {
    const patchTarget = (target, label) => {
      const nativeAdd = target.addEventListener.bind(target);
      target.addEventListener = function (type, listener, options) {
        if (/^(scroll|wheel|mousemove|pointermove|touchmove|resize|keydown)$/.test(type)) {
          trace.listeners.push({ on: label, type, passive: !!(options && typeof options === 'object' && options.passive) });
        }
        return nativeAdd(type, listener, options);
      };
    };
    patchTarget(W, 'window');
    patchTarget(document, 'document');
  } catch (_) {}
  try {
    const NativeMutationObserver = W.MutationObserver;
    if (NativeMutationObserver) {
      const WrappedMutationObserver = function (callback) {
        trace.mutationObservers += 1;
        return new NativeMutationObserver(callback);
      };
      WrappedMutationObserver.prototype = NativeMutationObserver.prototype;
      W.MutationObserver = WrappedMutationObserver;
    }
  } catch (_) {}
}

function elementSelector(element) {
  if (!element || !element.tagName) return String(element);
  if (element.id) return '[id=\'' + String(element.id).replace(/\\/g, '\\\\').replace(/'/g, "\\'") + '\']';
  const classes = typeof element.className === 'string' ? element.className.trim().split(/\s+/).filter(Boolean).slice(0, 3) : [];
  return element.tagName.toLowerCase() + classes.map((name) => '[class~=\'' + name.replace(/\\/g, '\\\\').replace(/'/g, "\\'") + '\']').join('');
}

function serializable(value, depth) {
  const level = depth || 0;
  if (value == null || typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return value;
  if (typeof value === 'function') return '[function]';
  if (typeof window !== 'undefined' && value === window) return '[window]';
  if (typeof document !== 'undefined' && value === document) return '[document]';
  if (value && value.nodeType) return elementSelector(value);
  if (level > 3) return '[truncated]';
  if (Array.isArray(value)) return value.slice(0, 20).map((item) => serializable(item, level + 1));
  if (typeof value === 'object') {
    const result = {};
    for (const key of Object.keys(value).slice(0, 40)) {
      if (key.startsWith('_') || key === 'parent') continue;
      try { result[key] = serializable(value[key], level + 1); } catch (_) {}
    }
    return result;
  }
  return String(value);
}

// CSS Typed OM values often expose no enumerable own properties. Preserve
// their units instead of coercing scroll percentages into milliseconds.
function motionTimelineValue(value, depth = 0) {
  if (value == null) return null;
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string') return value;
  if (depth > 3) return { type: 'unknown', truncated: true };
  if (Array.isArray(value)) return value.slice(0, 20).map((item) => motionTimelineValue(item, depth + 1));
  if (typeof value !== 'object') return { type: 'unknown' };
  if ('rangeName' in value || 'offset' in value) {
    return {
      rangeName: typeof value.rangeName === 'string' ? value.rangeName : null,
      offset: motionTimelineValue(value.offset, depth + 1),
    };
  }
  const type = value.constructor && value.constructor.name || 'unknown';
  if (typeof value.value === 'number' && typeof value.unit === 'string') {
    return { type: 'CSSUnitValue', value: Number.isFinite(value.value) ? value.value : null, unit: value.unit };
  }
  // CSSMathValue subclasses may have no single numeric value or unit.
  if (type.startsWith('CSS') && typeof value.toString === 'function') {
    return { type, cssText: String(value).slice(0, 512) };
  }
  return { type: 'unknown' };
}

function motionProbe() {
  const W = window;
  const D = document;
  const trace = W.__uiCloneMotionTrace;
  const out = {
    url: location.href,
    viewport: { w: W.innerWidth, h: W.innerHeight, dpr: W.devicePixelRatio || 1 },
    instrumented: !!trace,
    starts: trace?.starts,
    libraries: {}, gsap: null, scrollTrigger: [], waapi: [], keyframes: [], scrollTimelines: [],
    transitions: [], lenis: null, sliders: [], splitText: [], customProps: {}, notes: [],
    intersectionObservers: trace ? trace.intersectionObservers : undefined,
    intersectionTrace: trace?.intersectionTrace,
    listeners: trace ? trace.listeners : undefined,
    rafCalls: trace ? trace.animationFrames : undefined,
    mutationObservers: trace ? trace.mutationObservers : undefined,
  };
  const globals = {
    gsap: 'gsap', ScrollTrigger: 'ScrollTrigger', Lenis: 'Lenis', LocomotiveScroll: 'LocomotiveScroll',
    Swiper: 'Swiper', Splide: 'Splide', Flickity: 'Flickity', Embla: 'EmblaCarousel',
    anime: 'anime', motion: 'motion', THREE: 'THREE', PIXI: 'PIXI', lottie: 'lottie', rive: 'rive',
    barba: 'barba', Swup: 'Swup', Webflow: 'Webflow', Alpine: 'Alpine',
  };
  for (const [name, globalName] of Object.entries(globals)) {
    try {
      const value = W[globalName];
      if (value !== undefined) out.libraries[name] = value && (value.version || value.VERSION || (value.core && value.core.version)) || true;
    } catch (_) {}
  }
  try {
    if (D.querySelector('#__next,[data-reactroot]') || Object.keys(D.body || {}).some((key) => key.startsWith('__react'))) out.libraries.react = true;
    if (D.querySelector('#__nuxt,[data-v-app],[data-server-rendered]')) out.libraries.vue = true;
    if (D.querySelector('[data-framer-name],[data-framer-component-type]')) out.libraries.framer = true;
    if (D.querySelector('[data-wf-page],.w-nav,.w-slider')) out.libraries.webflow = true;
  } catch (_) {}
  try {
    const gsap = W.gsap;
    if (gsap) {
      const root = gsap.globalTimeline;
      const children = root && root.getChildren ? root.getChildren(true, true, true) : [];
      out.gsap = {
        version: gsap.version || null,
        defaults: serializable(gsap.defaults && gsap.defaults()),
        tweens: children.slice(0, 400).map((item) => ({
          kind: item.getChildren ? 'timeline' : 'tween',
          targets: item.targets ? item.targets().slice(0, 8).map(elementSelector) : [],
          duration: item.duration && item.duration(), delay: item.delay && item.delay(),
          repeat: item.repeat && item.repeat(), vars: serializable(item.vars || {}),
        })),
      };
    } else if (Array.isArray(W.gsapVersions)) {
      out.libraries.gsap = W.gsapVersions.join(',') + ' (bundled)';
      out.gsap = { version: W.gsapVersions[0] || null, bundled: true, tweens: [], stampedTargets: Array.from(D.querySelectorAll('*')).filter((element) => element._gsap).slice(0, 200).map(elementSelector) };
      out.notes.push('GSAP is bundled without a public runtime handle; recover parameters from bundle evidence.');
    }
  } catch (error) { out.notes.push('GSAP scan failed: ' + error.message); }
  try {
    const ScrollTrigger = W.ScrollTrigger || (W.gsap && W.gsap.plugins && W.gsap.plugins.ScrollTrigger);
    if (ScrollTrigger && ScrollTrigger.getAll) {
      out.scrollTrigger = ScrollTrigger.getAll().slice(0, 200).map((trigger) => ({
        id: trigger.vars && trigger.vars.id || null,
        trigger: elementSelector(trigger.trigger), pin: elementSelector(trigger.pin),
        start: trigger.vars && trigger.vars.start, end: trigger.vars && trigger.vars.end,
        scrub: trigger.vars && trigger.vars.scrub, snap: serializable(trigger.vars && trigger.vars.snap),
        markers: !!(trigger.vars && trigger.vars.markers),
      }));
    }
  } catch (error) { out.notes.push('ScrollTrigger scan failed: ' + error.message); }
  try {
    if (D.getAnimations) {
      out.waapi = D.getAnimations({ subtree: true }).slice(0, 400).map((animation, index) => {
        const unavailableFields = [];
        const read = (field, get) => {
          try {
            const value = get();
            return value == null ? null : value;
          } catch (_) {
            unavailableFields.push(field);
            return null;
          }
        };
        const effect = read('effect', () => animation.effect);
        const timeline = read('timeline', () => animation.timeline);
        const name = read('timeline.kind', () => timeline && timeline.constructor && timeline.constructor.name);
        const kind = ['DocumentTimeline', 'ScrollTimeline', 'ViewTimeline'].includes(name) ? name
          : timeline && read('timeline.document', () => timeline === D.timeline) ? 'DocumentTimeline' : 'unknown';
        const describeElement = (element) => element ? elementSelector(element) : null;
        const timelineInfo = {
          kind,
          source: read('timeline.source', () => describeElement(timeline && timeline.source)),
          subject: read('timeline.subject', () => describeElement(timeline && timeline.subject)),
          axis: read('timeline.axis', () => timeline && timeline.axis),
          // inset is not exposed by every ViewTimeline implementation.
          inset: read('timeline.inset', () => motionTimelineValue(timeline && timeline.inset)),
          startOffset: read('timeline.startOffset', () => motionTimelineValue(timeline && timeline.startOffset)),
          endOffset: read('timeline.endOffset', () => motionTimelineValue(timeline && timeline.endOffset)),
          currentTime: read('timeline.currentTime', () => motionTimelineValue(timeline && timeline.currentTime)),
        };
        const computedTiming = read('computedTiming', () => effect && effect.getComputedTiming ? effect.getComputedTiming() : null);
        const row = {
          target: read('target', () => describeElement(effect && effect.target)),
          sourceType: read('sourceType', () => animation.constructor && animation.constructor.name) || 'Animation',
          animationName: read('animationName', () => animation.animationName) || null,
          transitionProperty: read('transitionProperty', () => animation.transitionProperty) || null,
          playState: read('playState', () => animation.playState),
          playbackRate: read('playbackRate', () => animation.playbackRate),
          currentTime: read('currentTime', () => motionTimelineValue(animation.currentTime)),
          timeline: timelineInfo,
          rangeStart: read('rangeStart', () => motionTimelineValue(animation.rangeStart)),
          rangeEnd: read('rangeEnd', () => motionTimelineValue(animation.rangeEnd)),
          computedTiming: { progress: read('computedTiming.progress', () => computedTiming && computedTiming.progress) },
          timing: read('timing', () => serializable(effect && effect.getTiming ? effect.getTiming() : {})),
          keyframes: read('keyframes', () => effect && effect.getKeyframes ? serializable(effect.getKeyframes()) : []),
          unavailableFields,
        };
        if (kind === 'ScrollTimeline' || kind === 'ViewTimeline') {
          out.scrollTimelines.push({
            source: 'waapi', waapiIndex: index, target: row.target, timeline: timelineInfo,
            rangeStart: row.rangeStart, rangeEnd: row.rangeEnd,
          });
        }
        return row;
      });
    }
  } catch (error) { out.notes.push('WAAPI scan failed: ' + error.message); }
  try {
    for (const sheet of Array.from(D.styleSheets)) {
      let rules;
      try { rules = sheet.cssRules; } catch (_) { continue; }
      const visit = (list) => {
        for (const rule of Array.from(list || [])) {
          const constructorName = rule.constructor && rule.constructor.name;
          if (constructorName === 'CSSKeyframesRule') out.keyframes.push({ name: rule.name, cssText: rule.cssText.slice(0, 4000), sheet: sheet.href || 'inline' });
          if (rule.cssRules) visit(rule.cssRules);
        }
      };
      visit(rules);
    }
  } catch (error) { out.notes.push('CSS animation scan failed: ' + error.message); }
  try {
    const candidates = Array.from(D.querySelectorAll('*')).slice(0, 6000);
    for (const element of candidates) {
      const style = getComputedStyle(element);
      if (style.transitionDuration && style.transitionDuration !== '0s') {
        out.transitions.push({ target: elementSelector(element), property: style.transitionProperty, duration: style.transitionDuration, delay: style.transitionDelay, timing: style.transitionTimingFunction });
        if (out.transitions.length >= 200) break;
      }
      if (style.animationTimeline && style.animationTimeline !== 'auto') out.scrollTimelines.push({ target: elementSelector(element), timeline: style.animationTimeline, range: style.animationRange || null });
    }
  } catch (_) {}
  try {
    const lenis = W.lenis || W.__lenis;
    const root = D.documentElement;
    const lenisClass = !!(root && root.classList && root.classList.contains('lenis'));
    if (lenis) out.lenis = { options: serializable(lenis.options || {}), isScrolling: lenis.isScrolling, isSmooth: lenis.isSmooth, velocity: lenis.velocity };
    else if (W.Lenis) out.lenis = { constructorPresent: true };
    else if (W.lenisVersion || lenisClass) {
      // Bundled Lenis exposes no instance, but sets globalThis.lenisVersion and html.lenis.
      out.lenis = { bundled: true, version: W.lenisVersion || null, htmlClass: lenisClass };
      out.libraries.Lenis = (W.lenisVersion || 'unknown') + ' (bundled)';
      out.notes.push('Lenis is bundled without a public instance; recover options from bundle evidence.');
    }
  } catch (_) {}
  try {
    out.sliders = Array.from(D.querySelectorAll('.swiper,.splide,.flickity-enabled,[data-embla]')).slice(0, 50).map((element) => ({ target: elementSelector(element), kind: element.matches('.swiper') ? 'swiper' : element.matches('.splide') ? 'splide' : element.matches('.flickity-enabled') ? 'flickity' : 'embla' }));
    out.splitText = Array.from(D.querySelectorAll('[class*=char],[class*=word],[data-split],[aria-label]')).filter((element) => element.children && element.children.length > 1).slice(0, 100).map((element) => ({ target: elementSelector(element), children: element.children.length }));
  } catch (_) {}
  if (out.intersectionTrace && Object.values(out.intersectionTrace.dropped).some(count => count > 0)) {
    out.notes.push('Partial intersection evidence. Check intersectionTrace.dropped before mapping triggers.');
  }
  return out;
}

function motionSummary() {
  const report = motionProbe();
  const animationStack = Object.keys(report.libraries).filter((name) => ['gsap', 'ScrollTrigger', 'Lenis', 'LocomotiveScroll', 'anime', 'motion'].includes(name));
  return {
    instrumented: report.instrumented,
    animationStack,
    libraries: report.libraries,
    counts: {
      gsapTweens: report.gsap && report.gsap.tweens ? report.gsap.tweens.length : 0,
      scrollTriggers: report.scrollTrigger.length, waapi: report.waapi.length,
      keyframes: report.keyframes.length, transitions: report.transitions.length,
      intersectionObservers: report.intersectionObservers ? report.intersectionObservers.length : null,
    },
    hasSmoothScroll: !!report.lenis || !!report.libraries.LocomotiveScroll,
    inputDrivers: Array.from(new Set((report.listeners || []).map((row) => row.type))),
    notes: report.notes,
  };
}

if (typeof module !== 'undefined' && module.exports) module.exports = { instrumentMotion, motionProbe, motionSummary };
