/* Runtime inventory for animation systems, triggers, and input drivers. */

function instrumentMotion() {
  const W = window;
  if (W.__uiCloneMotionTrace) return;
  const trace = { intersectionObservers: [], animationFrames: 0, listeners: [], mutationObservers: 0 };
  W.__uiCloneMotionTrace = trace;
  try {
    const NativeObserver = W.IntersectionObserver;
    if (NativeObserver) {
      const WrappedObserver = function (callback, options) {
        const row = { options: serializable(options || {}), targets: [] };
        trace.intersectionObservers.push(row);
        const observer = new NativeObserver(callback, options);
        const nativeObserve = observer.observe.bind(observer);
        observer.observe = function (element) {
          row.targets.push(elementSelector(element));
          return nativeObserve(element);
        };
        return observer;
      };
      WrappedObserver.prototype = NativeObserver.prototype;
      W.IntersectionObserver = WrappedObserver;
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

function motionProbe() {
  const W = window;
  const D = document;
  const trace = W.__uiCloneMotionTrace;
  const out = {
    url: location.href,
    viewport: { w: W.innerWidth, h: W.innerHeight, dpr: W.devicePixelRatio || 1 },
    instrumented: !!trace,
    libraries: {}, gsap: null, scrollTrigger: [], waapi: [], keyframes: [], scrollTimelines: [],
    transitions: [], lenis: null, sliders: [], splitText: [], customProps: {}, notes: [],
    intersectionObservers: trace ? trace.intersectionObservers : undefined,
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
      out.waapi = D.getAnimations({ subtree: true }).slice(0, 400).map((animation) => {
        const effect = animation.effect;
        const timing = effect && effect.getTiming ? effect.getTiming() : {};
        return {
          target: effect && effect.target ? elementSelector(effect.target) : null,
          sourceType: animation.constructor && animation.constructor.name || 'Animation',
          animationName: animation.animationName || null,
          transitionProperty: animation.transitionProperty || null,
          playState: animation.playState,
          playbackRate: animation.playbackRate,
          currentTime: animation.currentTime,
          timing: serializable(timing),
          keyframes: effect && effect.getKeyframes ? serializable(effect.getKeyframes()) : [],
        };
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
