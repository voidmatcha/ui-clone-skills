/** Diagnostic only. No screenshots or forced animation state during sampling. */
import { randomUUID } from 'node:crypto';
import fs from 'node:fs/promises';
import { loadMotionRuntime } from './motion-runtime.mjs';
import { installHeroTilt } from './hero-tilt.mjs';
import { describeSubjects } from './hero-timing.mjs';
import { watchHandoff, summarizeHandoff } from './hero-handoff.mjs';
import { installHeroGpu } from './hero-gpu.mjs';
import { installHeroReadiness } from './hero-readiness.mjs';
import { detectHeroOmissions } from './hero-omissions.mjs';
import { compareHeroClocks } from './hero-clocks.mjs';
import { compareHeroWindows } from './hero-window.mjs';

const [reference, candidate, out, span, ...selectors] = process.argv.slice(2);
const durationMs = Number(span);
const probe = selectors[0] === '--observe';
if (probe) selectors.shift();
const option = selectors.indexOf('--handoff');
let handoff;
if (option !== -1) {
  const args = selectors.splice(option);
  const [, loader, target, className] = args;
  if (args.length !== 4 || args.slice(1).some(x => !x.trim() || x.length > 512) ||
      /\s/.test(className) || loader === target)
    throw Error('Expected trailing --handoff LOADER_CSS TARGET_CSS CLASS_NAME');
  handoff = { loader, target, className };
}
if (!out || !Number.isInteger(durationMs) || durationMs < 500 || durationMs > 15000 ||
    selectors.length < 1 || selectors.length > 12 || selectors.some(x => !x.trim() || x.length > 512))
  throw Error('Usage: hero-entry.mjs REF CLONE OUTPUT_JSON DURATION_MS [--observe] CSS [CSS ...] [--handoff LOADER_CSS TARGET_CSS CLASS_NAME]');
for (const raw of [reference, candidate]) {
  const url = new URL(raw);
  if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password)
    throw Error('Expected an HTTP(S) URL without credentials');
}
if (await fs.stat(out).catch(e => { if (e.code !== 'ENOENT') throw e; }))
  throw Error('Output already exists');
const { chromium, playwrightVersion } = loadMotionRuntime();
const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
const browser = await chromium.launch(executablePath ? { executablePath } :
  { channel: process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome' });
const token = '__entry' + randomUUID().replaceAll('-', '');
const viewport = { width: 1440, height: 900 };
const report = {
  schemaVersion: 2, acceptanceEligible: false, diagnosticOnly: true,
  clock: 'domContentLoadedEventStart', durationMs, viewport, selectors, handoff, observe: probe,
  browserVersion: browser.version(), playwrightVersion, runs: {},
};

async function visit(url) {
  const page = await browser.newPage({ viewport, deviceScaleFactor: 1 });
  const run = { url, samples: [], preDclSamples: [], issues: [] };
  try {
    await page.addInitScript(installHeroTilt, { token });
    if (probe) {
      await page.addInitScript(installHeroGpu, { token, selectors });
      await page.addInitScript(installHeroReadiness, { token });
    }
    if (handoff) await page.addInitScript(watchHandoff, { token, ...handoff });
    await page.addInitScript(({ token, selectors, durationMs }) => (() => {
      if (window !== window.top) return;
      const state = window[token] = { samples: [], preDclSamples: [], preDclTruncated: false,
        issues: [], timeOrigin: performance.timeOrigin,
        cssEvents: [], cssEventsTruncated: false };
      const identity = new WeakMap();
      let serial = 0;
      function nodeId(el) {
        if (!identity.has(el)) identity.set(el, ++serial);
        return identity.get(el);
      }
      // A parser-created hero may already be halfway through its entry by DCL.
      function animationEvent(event) {
        if (state.done || !event.isTrusted || !(event.target instanceof Element)) return;
        const at = performance.now();
        const indices = [];
        try {
          selectors.forEach((q, i) => { if (event.target.matches(q)) indices.push(i); });
        } catch { return; } // Invalid selectors are reported by the first geometry sample.
        if (!indices.length) return;
        if (state.cssEvents.length >= 1024) {
          state.cssEventsTruncated = true;
          return;
        }
        state.cssEvents.push({
          at, indices, identity: nodeId(event.target), type: event.type,
          name: (event.animationName ?? event.propertyName).slice(0, 128),
          elapsedMs: event.elapsedTime * 1000, pseudo: event.pseudoElement,
        });
      }
      for (const type of ['animationstart', 'animationend', 'animationcancel',
        'transitionstart', 'transitionend', 'transitioncancel'])
        document.addEventListener(type, animationEvent, { capture: true, passive: true });
      const vectors = new WeakMap();
      // A fixed SVG viewport can contain an entire animated scene. Count only
      // sampled intervals with changed attributes, without exporting path data.
      function vectorEpoch(el) {
        if (!(el instanceof SVGSVGElement)) return null;
        if (!vectors.has(el)) {
          const counter = { epoch: 0, changed: false };
          const observer = new MutationObserver(records => {
            if (!counter.changed) counter.changed = records.some(r =>
              r.target.getAttribute(r.attributeName) !== r.oldValue);
          });
          observer.observe(el, { subtree: true, attributes: true, attributeOldValue: true,
            attributeFilter: ['transform', 'd', 'opacity', 'fill', 'stroke', 'stroke-dashoffset',
              'points', 'x', 'y', 'cx', 'cy', 'r', 'width', 'height', 'viewBox'] });
          vectors.set(el, counter);
        }
        const counter = vectors.get(el);
        if (counter.changed) counter.epoch++;
        counter.changed = false;
        return counter.epoch;
      }
      function read(selector) {
        const matches = document.querySelectorAll(selector);
        if (matches.length !== 1) return { count: matches.length };
        const el = matches[0], r = el.getBoundingClientRect(), css = getComputedStyle(el);
        let opacity = 1, depth = 0;
        const chain = [];
        for (let ancestor = el; ancestor; ancestor = ancestor.parentElement) {
          const style = ancestor === el ? css : getComputedStyle(ancestor);
          opacity *= Number(style.opacity);
          if (depth++ < 32) chain.push({ css: style, identity: nodeId(ancestor) });
        }
        const tilt = window[token + 'tilt'](chain, depth > 32);
        return {
          ...tilt, count: 1, identity: nodeId(el), x: r.x, y: r.y, w: r.width, h: r.height, opacity,
          imageReady: el instanceof HTMLImageElement ? el.complete && el.naturalWidth > 0 : null,
          visible: css.visibility === 'visible' && opacity > 0 && r.width > 0 && r.height > 0 &&
            r.right > 0 && r.bottom > 0 && r.x < innerWidth && r.y < innerHeight,
          clip: css.clipPath.slice(0, 256), transform: css.transform, vectorEpoch: vectorEpoch(el),
        };
      }
      function sample(rows) {
        const at = performance.now();
        try {
          const targets = selectors.map(read);
          rows.push({ at, targets, fonts: document.fonts.status, hidden: document.hidden,
            elapsedMs: performance.now() - at });
        } catch (error) {
          state.issues.push(String(error).slice(0, 180));
          state.done = true;
        }
        return at;
      }
      // Keep pre-DCL frames separate so a slow deferred script cannot shift
      // the requested post-DCL window. Never schedule two sampling loops.
      let started = false;
      function beforeDcl() {
        if (started || state.done) return;
        if (state.preDclSamples.length >= 600) {
          state.preDclTruncated = true;
          return;
        }
        if (document.body) sample(state.preDclSamples);
        requestAnimationFrame(beforeDcl);
      }
      function tick() {
        started = true;
        if (state.done) return;
        const dcl = performance.getEntriesByType('navigation')[0]?.domContentLoadedEventStart;
        if (!dcl || sample(state.samples) - dcl < durationMs) requestAnimationFrame(tick);
        else state.done = true;
      }
      requestAnimationFrame(beforeDcl);
      document.addEventListener('DOMContentLoaded', tick, { once: true, capture: true });
    })(), { token, selectors, durationMs });
    const response = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 40000 });
    run.status = response?.status();
    run.finalUrl = page.url();
    if (!response?.ok()) run.issues.push('Navigation failed');
    await page.waitForFunction(key => (() => window[key]?.done)(), token,
      { timeout: durationMs + 4000 }).catch(() => run.issues.push('Capture timeout'));
    if (probe) await page.waitForFunction(key => (() =>
      window[key + 'gpu']?.done && window[key + 'readiness']?.stoppedAt != null
    )(), token, { timeout: 2000 }).catch(() => run.issues.push('Incomplete optional probes'));
    const data = await page.evaluate(key => (() => {
      const nav = performance.getEntriesByType('navigation')[0];
      return { ...window[key], handoff: window[key + 'handoff'],
        gpu: window[key + 'gpu'], readiness: window[key + 'readiness'],
        dclMs: nav.domContentLoadedEventStart, loadMs: nav.loadEventStart,
        fcpMs: performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? null };
    })(), token);
    run.issues.push(...(data.issues || []));
    Object.assign(run, { ...data, issues: run.issues });
    const samples = [...run.preDclSamples, ...run.samples];
    for (const row of [...samples, ...(run.cssEvents || []), ...(run.handoff?.events || [])]) {
      row.ms = row.at - run.dclMs;
      if (Number.isFinite(run.fcpMs)) row.afterPaintMs = row.at - run.fcpMs;
    }
    if (page.url() !== run.finalUrl || !run.done || samples.some(s => s.hidden))
      run.issues.push('Visit interrupted or hidden');
    run.maxGapMs = Math.max(0, ...samples.map((s, i) => s.ms - (samples[i - 1]?.ms ?? 0)));
  } catch (err) {
    run.issues.push(String(err).slice(0, 300));
  } finally {
    await page.close();
  }
  if (handoff) run.handoff = summarizeHandoff(run);
  return run;
}

try {
  for (const [key, url] of [['r1', reference], ['c1', candidate], ['r2', reference]])
    report.runs[key] = await visit(url);
} finally {
  await browser.close();
}
report.subjects = describeSubjects(report);
report.omissions = detectHeroOmissions(report);
report.observedWindows = compareHeroWindows(report);
if (probe) report.clocks = compareHeroClocks(report);
await fs.writeFile(out, JSON.stringify(report) + '\n', { flag: 'wx' });
console.log(JSON.stringify(report.subjects.map(({ selector, status }) => ({ selector, status }))));
