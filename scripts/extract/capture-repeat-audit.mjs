/** Six independent visits per experiment. Pixel scores are never available to this recorder. */
import { createHash, randomUUID } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import { loadMotionRuntime } from './motion-runtime.mjs';
import { preparePoses, readPose, seekPose } from './repeat-poses.mjs';

const [out, specPath, lane] = process.argv.slice(2);
const stream = lane === '--stream';
const output = stream ? 'stream.json' : 'capture.json';
const spec = JSON.parse(await fs.readFile(specPath, 'utf8'));
const { reference, candidate, options } = spec;
const { width, height, readyWaitMs, selector, plan } = options;
const { chromium, playwrightVersion } = loadMotionRuntime();
const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
const browser = await chromium.launch(executablePath ? { executablePath } :
  { channel: process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome' });
process.on('SIGINT', () => { void browser.close(); });
const capture = { ...spec, playwrightVersion, browserVersion: browser.version(), runs: {} };
const token = '__uiRepeat_' + randomUUID().replaceAll('-', '');
const wait = ms => new Promise(resolve => setTimeout(resolve, Math.max(ms, 0)));

async function arm(page, action) {
  await page.evaluate(({ token, selector, action, stateSelector, width, height }) => (() => {
    const unique = css => {
      const nodes = document.querySelectorAll(css);
      if (nodes.length !== 1) throw Error('Expected exactly one target for ' + css);
      return nodes[0];
    };
    const subject = unique(selector);
    const metric = action.metricSelector ? unique(action.metricSelector) : subject;
    const label = stateSelector ? unique(stateSelector) : null;
    const ledger = { events: [], samples: [], issues: [], raf: 0 };
    const problem = reason => {
      if (!ledger.issues.includes(reason)) ledger.issues.push(reason);
    };
    const observe = () => {
      const rect = subject.getBoundingClientRect();
      const css = getComputedStyle(subject);
      if (!subject.isConnected || !metric.isConnected || (label && !label.isConnected))
        problem('Observed element detached');
      if (document.hidden || innerWidth !== width || innerHeight !== height ||
          rect.width <= 0 || rect.height <= 0 || rect.right <= 0 || rect.bottom <= 0 ||
          rect.left >= width || rect.top >= height || css.visibility !== 'visible' || Number(css.opacity) === 0)
        problem('Target hidden, offscreen or viewport changed');
      const state = label?.textContent.trim().slice(0, 512) ?? '';
      if (label && !state) problem('Missing discrete state');
      let value;
      switch (action.metric) {
        case 'stateNumber': value = state.length ? Number(state) : NaN; break;
        case 'scrollY': value = scrollY; break;
        case 'scrollLeft':
          if (!metric.clientWidth || metric.scrollWidth <= metric.clientWidth)
            problem('Inner scroll target has no horizontal range');
          value = metric.scrollLeft;
          break;
        case 'scrollTop':
          if (!metric.clientHeight || metric.scrollHeight <= metric.clientHeight)
            problem('Inner scroll target has no vertical range');
          value = metric.scrollTop;
          break;
        case 'left': case 'top': value = metric.getBoundingClientRect()[action.metric]; break;
        case 'opacity': value = Number(getComputedStyle(metric).opacity); break;
        case 'radius': {
          const match = /^circle\((\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)px(?:\s|\))/.exec(getComputedStyle(metric).clipPath);
          value = match ? Number(match[1]) : NaN;
          break;
        }
        default: throw Error('Unknown observation metric');
      }
      if (!Number.isFinite(value)) problem('Metric unavailable');
      return { value, state };
    };
    const eventType = { press: 'pointerdown', release: 'pointerup', click: 'click', wheel: 'wheel' }[action.type];
    const read = () => {
      const observation = observe();
      return { ms: performance.now() - ledger.events[0].at, ...observation };
    };
    const tick = () => {
      const sample = read();
      if (sample.ms > ledger.samples.at(-1).ms) ledger.samples.push(sample);
      if (sample.ms < action.durationMs && ledger.samples.length < 4096)
        ledger.raf = requestAnimationFrame(tick);
    };
    const handler = e => {
      ledger.events.push({ at: performance.now(), type: e.type, trusted: e.isTrusted,
        deltaX: e.deltaX, deltaY: e.deltaY, deltaMode: e.deltaMode, x: e.clientX, y: e.clientY });
      if (ledger.events.length !== 1) return;
      ledger.samples.push({ ms: 0, ...observe() });
      ledger.raf = requestAnimationFrame(tick);
    };
    // Compositor scrolling can precede delivery to a passive wheel listener.
    // Retain the pre-input value without backdating it to the event timestamp.
    if (eventType === 'wheel' && ['scrollY', 'scrollTop', 'scrollLeft'].includes(action.metric))
      ledger.preInput = { at: performance.now(), ...observe() };
    addEventListener(eventType, handler, { capture: true, passive: true });
    window[token] = { ledger, read, stop() {
      cancelAnimationFrame(ledger.raf);
      ledger.final = read();
      removeEventListener(eventType, handler, true);
      delete window[token];
      return ledger;
    } };
  })(), { token, selector, action, stateSelector: plan.stateSelector, width, height });
}

async function screenshot(page, key, tag, observe) {
  const file = key + '/' + tag + '.png';
  const before = await observe();
  const image = await page.screenshot({ type: 'png', animations: 'allow', timeout: 18000 });
  const after = await observe();
  await fs.writeFile(path.join(out, file), image, { flag: 'wx' });
  return { file, sha256: createHash('sha256').update(image).digest('hex'), before, after };
}

async function perform(page, key, group, action, row) {
  if (action.type !== 'release') await page.mouse.move(action.x, action.y);
  await arm(page, action);
  if (action.type === 'wheel') await page.mouse.wheel(action.deltaX ?? 0, action.deltaY ?? 0);
  else if (action.type === 'press') await page.mouse.down();
  else if (action.type === 'release') await page.mouse.up();
  else await page.mouse.click(action.x, action.y);
  await page.waitForFunction(k => (() => window[k].ledger.events.length > 0)(), token, { timeout: 5000 });
  const read = () => page.evaluate(k => (() => window[k].read())(), token);
  const until = async ms => wait(ms - (await read()).ms);
  const shot = async name => {
    row.shots[name] = await screenshot(page, key, action.id + '-' + name, read);
  };
  if (group === 'visual') {
    for (const [i, ms] of action.timesMs.entries()) {
      await until(ms);
      await shot('time-' + i);
    }
  }
  if (group === 'phase') {
    for (const [i, mark] of action.phases.entries()) {
      // First directed crossing only. A missed crossing cannot be replaced by a later cycle.
      const crossed = await page.evaluate(({token,mark,duration}) => (() => new Promise(resolve => {
        const {ledger,read} = window[token];
        const poll = () => {
          const first = ledger.samples.findIndex(s => mark.direction === 'up'
            ? s.value >= mark.value : s.value <= mark.value);
          if (first >= 0) return resolve(first);
          if (read().ms >= duration) return resolve(-1);
          requestAnimationFrame(poll);
        };
        poll();
      }))(), {token,mark,duration: action.durationMs});
      if (crossed > 0) {
        await shot('phase-' + i);
        row.shots['phase-' + i].crossing = crossed;
      }
    }
  }
  await until(action.durationMs + 100);
  if (group === 'visual' && action.settled) {
    await shot('stable-a');
    await wait(121);
    await shot('stable-b');
  }
  Object.assign(row, await page.evaluate(k => (() => window[k].stop())(), token));
}

async function control(page, key, result) {
  const config = plan.controlled;
  result.prepared = await preparePoses(page, config);
  for (const [i, fraction] of config.fractions.entries()) {
    await seekPose(page, config, fraction);
    result.shots[i] = await screenshot(page, key, 'controlled-' + i,
      () => readPose(page, config, fraction));
  }
}

async function visit(key, group) {
  const url = key.startsWith('r') ? reference : candidate;
  const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 });
  const result = { url, issues: [], actions: {}, shots: {} };
  capture.runs[key][group] = result;
  try {
    const page = await context.newPage();
    page.on('pageerror', e => { if (result.issues.length < 5) result.issues.push(e.message.slice(0, 300)); });
    const response = await page.goto(url, {waitUntil: 'domcontentloaded', timeout: 55000});
    if (!response?.ok()) throw Error('Navigation failed ' + response?.status());
    result.finalUrl = page.url();
    if (plan.readySelector)
      await page.waitForSelector(plan.readySelector, {state: 'attached', strict: true, timeout: 35000});
    await page.waitForSelector(selector, {state: 'visible', strict: true, timeout: 18000});
    await page.evaluate(() => (async () => { await document.fonts.ready; })());
    await wait(readyWaitMs);
    // Observe the existing drawing surfaces without creating contexts or reading pixels.
    result.canvases = await page.evaluate(() => (() =>
      Array.from(document.querySelectorAll('canvas')).slice(0, 32).map(canvas => {
        const {x, y, width, height} = canvas.getBoundingClientRect();
        return {x, y, width, height, bufferWidth: canvas.width, bufferHeight: canvas.height};
      }))());
    if (group === 'controlled') return await control(page, key, result);
    if (group === 'visual') {
      const ready = () => page.evaluate(({ selector, stateSelector }) => (() => {
        const nodes = document.querySelectorAll(selector);
        const node = nodes.length === 1 && nodes[0];
        if (!node || !node.getClientRects().length || document.hidden) throw Error('Initial target unavailable');
        if (stateSelector && document.querySelectorAll(stateSelector).length !== 1)
          throw Error('Expected a single initial state');
        const state = stateSelector ? document.querySelector(stateSelector)?.textContent.trim().slice(0, 512) : '';
        if (stateSelector && !state) throw Error('Initial state unavailable');
        return { ms: performance.now(), state, value: scrollY };
      })(), {selector, stateSelector: plan.stateSelector});
      result.shots.a = await screenshot(page, key, 'initial-a', ready);
      await wait(121);
      result.shots.b = await screenshot(page, key, 'initial-b', ready);
    }
    const replay = async () => {
      for (const action of plan.actions) {
        const row = { shots: {} };
        result.actions[action.id] = row;
        await perform(page, key, group, action, row);
      }
    };
    if (stream) {
      const { recordStream } = await import('./repeat-stream.mjs');
      await recordStream(page, path.join(out, key, 'stream'), result, replay);
    } else await replay();
  } catch (e) {
    result.issues.push(String(e.message).slice(0, 500));
  } finally {
    await context.close();
  }
}

try {
  const groups = ['trace','visual'];
  if (plan.actions.some(a => a.phases.length)) groups.push('phase');
  if (plan.controlled) groups.push('controlled');
  for (const group of stream ? ['stream'] : groups) {
    for (const key of ['r1','c1','r2','c2','r3','c3']) {
      if (!capture.runs[key]) {
        if (!stream) await fs.mkdir(path.join(out, key));
        capture.runs[key] = {};
      }
      await visit(key, group);
      const temp = path.join(out, output + '.tmp');
      await fs.writeFile(temp, JSON.stringify(capture));
      await fs.rename(temp, path.join(out, output));
      console.log(group, key, capture.runs[key][group].issues.length);
    }
  }
} finally {
  await browser.close();
}
