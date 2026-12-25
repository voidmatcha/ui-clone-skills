import { projectWheelScroll } from './motion-fit/wheel.js';

// Install on a fresh, isolated page before navigation. Observe the first
// callback of each display frame without replacing any browser API.
export async function installFrameClock(page) {
  await page.addInitScript(() => (() => {
    const key = Symbol.for('ui-clone.frame-clock');
    if (window !== window.top || window[key]) return;
    const request = window.requestAnimationFrame.bind(window);
    const now = Date.now, origin = Math.floor(performance.timeOrigin);
    let serial = 0, current;
    Object.defineProperty(window, key, { value: () => current });
    function stamp(ms) {
      current = Object.freeze({ serial: ++serial, display: ms, wall: now() - origin });
      request(stamp);
    }
    request(stamp);
  })());
}

// Serialized into the page. No input is dispatched during this observation.
// The observer belongs to one document and expires with the isolated page.
export function sampleFrameClock() {
  const read = window[Symbol.for('ui-clone.frame-clock')];
  if (typeof read !== 'function') throw Error('Install the frame clock before navigation');
  const frames = [];
  return new Promise((resolve, reject) => {
    let handle;
    const timer = setTimeout(() => {
      cancelAnimationFrame(handle);
      reject(Error('Clock calibration timeout'));
    }, 5000);
    const sample = ms => {
      try {
        const { time } = this.current();
        const { serial, display, wall } = read();
        frames.push({ serial, display, wall, raf: ms, controller: time });
        if (frames.length < 24) handle = requestAnimationFrame(sample);
        else {
          clearTimeout(timer);
          resolve(frames);
        }
      } catch (error) {
        clearTimeout(timer);
        reject(error);
      }
    };
    handle = requestAnimationFrame(sample);
  });
}

const diagnostic = { diagnosticOnly: true, acceptanceEligible: false };
const valid = n => Number.isFinite(n) && n >= 0;
const consecutive = (a, b) => Number.isSafeInteger(b.serial) && b.serial > 0 && valid(b.raf) &&
  (!a || (b.serial === a.serial + 1 && b.raf > a.raf));
const wallFrame = (a, b, repeated = false) => Number.isSafeInteger(b.wall) && valid(b.wall) &&
  b.raf === b.display && (!a || b.wall > a.wall || (repeated && b.wall === a.wall));

// Identify clock provenance from pre-input timestamps only. A ticker based
// on Date.now can start at any epoch. A wall read can straddle a 1 ms tick.
export function identifyFrameClock(frames) {
  if (!Array.isArray(frames) || frames.length !== 24) throw Error('Expected 24 calibration frames');
  const rows = Array.from(frames, f => ({ ...f }));
  const refuse = reason => Object.freeze({ ...diagnostic, mode: null, reason });
  if (rows.some((r, i) => !consecutive(rows[i - 1], r) || !valid(r.controller) ||
      (i && r.controller <= rows[i - 1].controller))) return refuse('discontinuous-clock');
  const range = values => Math.max(...values) - Math.min(...values);
  const raf = range(rows.map(r => r.controller - r.raf)) <= 1e-5;
  const wall = rows.every((r, i) => wallFrame(rows[i - 1], r) &&
    Math.abs(r.controller - Math.round(r.controller)) <= 1e-5) &&
    range(rows.map(r => r.controller - r.wall)) <= 1 + 1e-5;
  if (raf === wall) return refuse(raf ? 'ambiguous-clock' : 'unresolved-clock');
  return Object.freeze({ ...diagnostic, mode: raf ? 'raf' : 'wall' });
}

// Never consume post-input controller values, document offsets or layer
// positions. Keep the input anchor and every scheduled update, in order.
export function projectFrameClock({ calibration, trace, initial, plannedFrames }, rule) {
  const { mode, reason } = identifyFrameClock(calibration);
  if (!mode) throw Error('Unresolved frame clock: ' + reason);
  const { action, previousRafMs, input, frames } = trace;
  if (trace.error || !Array.isArray(frames) || !frames.length || frames.length > 256 ||
      frames.length !== plannedFrames) throw Error('Incomplete frame schedule');
  if (action?.type !== 'wheel' || action.deltaMode !== 0 || action.deltaX !== 0)
    throw Error('Expected a vertical pixel wheel');
  const rows = Array.from([input, ...frames], (f, i) => {
    if (f?.frame !== i) throw Error('Missing or reordered frame');
    const { frameSerial: serial, frameDisplayMs: display, frameWallMs: wall } = f.px;
    return { serial, display, wall, raf: i ? f.rafMs : previousRafMs };
  });
  const last = calibration.at(-1);
  if (rows[0].serial <= last.serial || rows[0].raf <= last.raf ||
      (mode === 'wall' && rows[0].wall <= last.wall)) throw Error('Stale clock anchor');
  const repeatedWallFrames = [];
  const times = rows.map((r, i) => {
    const previous = rows[i - 1];
    if (!consecutive(previous, r)) throw Error('Inconsistent frame clock');
    if (mode === 'wall' && !wallFrame(previous, r)) {
      // A delayed callback and the next update can run in one Date.now()
      // tick. Corroborate that pair with monotonic read times, never engine
      // data. Keep both display frames and project a zero-duration step.
      const before = frames[i - 2]?.ms, after = frames[i - 1]?.ms;
      if (i < 2 || !wallFrame(previous, r, true) || repeatedWallFrames.at(-1) === i - 1 ||
          !valid(before) || !valid(after) || before < previous.raf || after < r.raf ||
          after <= before || after - before >= 1) throw Error('Inconsistent frame clock');
      repeatedWallFrames.push(i);
    }
    return r[mode];
  });
  const result = projectWheelScroll(times.slice(1), { ...initial, deltaY: action.deltaY, previousMs: times[0] }, rule);
  return Object.freeze({ ...result, mode, repeatedWallFrames: Object.freeze(repeatedWallFrames) });
}
