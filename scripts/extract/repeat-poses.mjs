/** Pause and sample one explicitly identified CSS/WAAPI or GSAP animation. */
const records = new WeakMap();

function checked(config) {
  if (!config || !['waapi', 'gsap'].includes(config.kind) ||
      typeof config.selector !== 'string' || !config.selector.trim() || config.selector.length > 4096 ||
      typeof config.name !== 'string' || !config.name.trim() || config.name.length > 1024) {
    throw new Error('A kind, unique selector and exact animation name are required');
  }
  return {kind: config.kind, selector: config.selector, name: config.name};
}

async function operate(page, config, fraction, operation) {
  const wanted = checked(config);
  if (operation !== 'prepare' && (!Number.isFinite(fraction) || fraction < 0 || fraction > 1)) {
    throw new Error('Pose fraction must be finite and within 0..1');
  }
  let token = records.get(page);
  if (operation === 'prepare') {
    if (token) throw new Error('This page already has a prepared pose target');
    token = `repeat-pose-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  } else if (!token) throw new Error('Prepare the pose target before seeking or reading');
  const result = await page.evaluate(({wanted, fraction, operation, token}) => (() => {
    const fail = message => { throw new Error(message); };
    const finite = n => typeof n === 'number' && Number.isFinite(n);
    const key = Symbol.for('ui-clone.repeat.pose');
    const nodes = document.querySelectorAll(wanted.selector);
    if (nodes.length !== 1) fail('Pose selector is missing or ambiguous');
    const target = nodes[0];
    if (!target.isConnected || document.hidden) fail('Pose target is unavailable');
    const rect = target.getBoundingClientRect(), css = getComputedStyle(target);
    if (rect.width <= 0 || rect.height <= 0 || rect.bottom <= 0 || rect.right <= 0 ||
        rect.top >= innerHeight || rect.left >= innerWidth || css.display === 'none' ||
        css.visibility !== 'visible') fail('Pose target is not visible in the viewport');
    let record = window[key];
    const waapi = () => {
      const animations = target.getAnimations({subtree: false});
      const named = animations.filter(a => a.animationName === wanted.name || a.id === wanted.name);
      if (named.length !== 1) fail('WAAPI animation is missing or ambiguous');
      if (animations.some(a => a !== named[0] && a.playState !== 'finished' && a.playState !== 'idle')) {
        fail('Another animation affects the controlled target');
      }
      return named[0];
    };
    const gsap = () => {
      const api = window.gsap;
      if (!api || typeof api.getById !== 'function' ||
          typeof api.globalTimeline?.getChildren !== 'function') fail('GSAP timeline is inaccessible');
      const animation = api.getById(wanted.name);
      const matches = api.globalTimeline.getChildren(true, true, true)
        .filter(a => a.vars?.id === wanted.name);
      if (!animation || matches.length !== 1 || matches[0] !== animation) {
        fail('GSAP animation ID is missing or ambiguous');
      }
      if (!['pause', 'paused', 'totalTime', 'totalDuration', 'repeat', 'timeScale'].every(k =>
        typeof animation[k] === 'function')) fail('GSAP animation cannot be controlled');
      const members = typeof animation.getChildren === 'function'
        ? animation.getChildren(true, true, true) : [animation];
      const targets = members.flatMap(a => typeof a.targets === 'function' ? a.targets() : []);
      if (!targets.includes(target)) fail('GSAP animation does not control the selected target');
      return animation;
    };
    const animation = wanted.kind === 'waapi' ? waapi() : gsap();
    let duration, delay, timing;
    if (wanted.kind === 'waapi') {
      if (animation.timeline !== document.timeline || !finite(animation.playbackRate) || !(animation.playbackRate > 0) ||
          !animation.effect || animation.effect.target !== target || animation.effect.pseudoElement) fail('Unsupported WAAPI timeline or target');
      timing = animation.effect.getTiming();
      if (!finite(timing.duration) || timing.duration <= 0 || !finite(timing.iterations) ||
          timing.iterations <= 0 || timing.iterationStart !== 0 || !finite(timing.delay) ||
          !finite(timing.endDelay) || timing.endDelay < 0) fail('Unsupported or infinite WAAPI timing');
      duration = timing.duration * timing.iterations;
      delay = timing.delay;
    } else {
      if (animation.repeat() < 0 || !finite(animation.timeScale()) || !(animation.timeScale() > 0)) fail('Unsupported GSAP repetition or rate');
      duration = animation.totalDuration() * 1000;
      delay = 0;
      timing = {duration, repeat: animation.repeat(), timeScale: animation.timeScale()};
    }
    if (!finite(duration) || duration <= 0) fail('Animation has no finite duration');
    const fingerprint = JSON.stringify({timing, keyframes: wanted.kind === 'waapi' ? animation.effect.getKeyframes() : null});
    if (operation === 'prepare') {
      if (record) fail('Page already has a controlled pose');
      animation.pause();
      if (wanted.kind === 'waapi' && animation.pending) {
        // currentTime makes the pause synchronous and settles the pending task.
        animation.currentTime = delay;
      }
      record = {token, wanted: JSON.stringify(wanted), target, animation, fingerprint,
        duration, delay, rate: wanted.kind === 'waapi' ? animation.playbackRate : animation.timeScale(),
        fraction: null, expected: null, signature: null};
      window[key] = record;
      return {kind: wanted.kind, selector: wanted.selector, name: wanted.name,
        activeDurationMs: duration, delayMs: delay, scope: 'controlled-target'};
    }
    if (!record || record.token !== token || record.wanted !== JSON.stringify(wanted) ||
        record.target !== target || record.animation !== animation || record.fingerprint !== fingerprint) {
      fail('Controlled target, animation or timing changed');
    }
    const rate = wanted.kind === 'waapi' ? animation.playbackRate : animation.timeScale();
    const paused = wanted.kind === 'waapi' ? animation.playState === 'paused' : animation.paused();
    if (!paused || rate !== record.rate) fail('Controlled animation resumed or changed rate');
    const current = () => wanted.kind === 'waapi' ? animation.currentTime : animation.totalTime() * 1000;
    if (record.expected !== null && (!finite(current()) || Math.abs(current() - record.expected) > 0.001)) {
      fail('Controlled animation was externally advanced');
    }
    const expected = delay + fraction * duration;
    if (operation === 'seek') {
      if (wanted.kind === 'waapi') animation.currentTime = expected;
      else animation.totalTime(expected / 1000, true);
      if (!finite(current()) || Math.abs(current() - expected) > 0.001) fail('Animation seek readback differs');
      record.expected = expected;
      record.fraction = fraction;
    } else if (record.fraction !== fraction || record.expected === null) {
      fail('Read requires the exact previously requested pose');
    }
    const computed = getComputedStyle(target), bounds = target.getBoundingClientRect();
    const style = Object.fromEntries(['opacity', 'transform', 'filter', 'clipPath', 'backgroundColor',
      'color', 'visibility', 'display'].map(k => [k, computed[k]]));
    const geometry = Object.fromEntries(['x', 'y', 'width', 'height'].map(k => [k, bounds[k]]));
    if (Object.values(geometry).some(n => !finite(n))) fail('Nonfinite target geometry');
    const signature = JSON.stringify({style, geometry, text: target.textContent});
    if (operation === 'read' && record.signature !== signature) fail('Target drifted across pose capture');
    if (operation === 'seek') record.signature = signature;
    return {kind: wanted.kind, selector: wanted.selector, name: wanted.name, fraction,
      localTimeMs: current(), activeDurationMs: duration, delayMs: delay,
      style, geometry, scope: 'controlled-target'};
  })(), {wanted, fraction, operation, token});
  if (operation === 'prepare') records.set(page, token);
  return result;
}

export const preparePoses = (page, config) => operate(page, config, null, 'prepare');
export const seekPose = (page, config, fraction) => operate(page, config, fraction, 'seek');
export const readPose = (page, config, fraction) => operate(page, config, fraction, 'read');
